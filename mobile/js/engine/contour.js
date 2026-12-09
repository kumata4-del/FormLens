// Lumbar curvature from the person segmentation mask (port of formlens/core/contour.py).
// mask: {data: Float32Array (0..1, row-major), width, height, scale, scaleX?, scaleY?}
// where scaleX/scaleY = mask px per image px (falls back to scale when isotropic).
import * as G from "./geometry.js";

export class LumbarROI {
  constructor(sRange = [0.12, 0.55], depth = 0.45, nRays = 12) {
    this.sRange = sRange; this.depth = depth; this.nRays = nRays;
  }
}

function segDist(p, a, b) {
  const ab = G.sub(b, a);
  const t = G.clamp(G.dot(G.sub(p, a), ab) / Math.max(G.dot(ab, ab), 1e-9), 0, 1);
  return G.dist(p, G.add(a, G.mul(ab, t)));
}

function sample(m, x, y) {
  const { data, width: W, height: H } = m;
  if (!(x >= 0 && y >= 0 && x <= W - 1 && y <= H - 1)) return 0;
  const x0 = Math.floor(x), y0 = Math.floor(y);
  const x1 = Math.min(x0 + 1, W - 1), y1 = Math.min(y0 + 1, H - 1);
  const fx = x - x0, fy = y - y0;
  const v00 = data[y0 * W + x0], v10 = data[y0 * W + x1], v01 = data[y1 * W + x0], v11 = data[y1 * W + x1];
  return (v00 * (1 - fx) + v10 * fx) * (1 - fy) + (v01 * (1 - fx) + v11 * fx) * fy;
}

/** -> {s, d (image px), edge (image px)} or null */
export function backEdgePoints(mask, hip, shoulder, backNormal, roi = new LumbarROI(), exclude = []) {
  if (!mask || !G.ok(hip) || !G.ok(shoulder) || !G.ok(backNormal)) return null;
  const sx = mask.scaleX ?? mask.scale, sy = mask.scaleY ?? mask.scale;
  if (!(sx > 0 && sy > 0)) return null;
  const L = G.dist(shoulder, hip);
  const Lm = Math.hypot((shoulder[0] - hip[0]) * sx, (shoulder[1] - hip[1]) * sy);
  if (L < 1e-6 || Lm < 8) return null;
  const u = G.mul(G.sub(shoulder, hip), 1 / L);
  const nb = G.unit(backNormal);
  const step = 1 / Math.max(Math.hypot(nb[0] * sx, nb[1] * sy), 1e-9);
  const n = roi.nRays;
  const R = Math.floor((roi.depth * L) / step) + 1;
  const ex = exclude.filter(([a, b]) => G.ok(a) && G.ok(b));
  let k = 2;
  for (const [, , r] of ex) k = Math.max(k, Math.floor((r / step) * 0.5));
  const s = [], d = [], edge = [];
  for (let i = 0; i < n; i++) {
    const si = roi.sRange[0] + (roi.sRange[1] - roi.sRange[0]) * (n === 1 ? 0 : i / (n - 1));
    const c = G.add(hip, G.mul(u, si * L));
    s.push(si);
    const vals = new Float32Array(R);
    for (let r = 0; r < R; r++) {
      const px = c[0] + r * step * nb[0], py = c[1] + r * step * nb[1];
      vals[r] = sample(mask, px * sx, py * sy);
    }
    let di = NaN;
    if (vals[0] >= 0.5) {
      let j = -1;
      for (let r = 0; r < R; r++) if (vals[r] < 0.5) { j = r; break; }
      if (j > 0) {
        let blocked = false;
        for (let r = Math.max(0, j - k); r < Math.min(R, j + k + 1) && !blocked; r++) {
          const p = [c[0] + r * step * nb[0], c[1] + r * step * nb[1]];
          for (const [a, b, rad] of ex) if (segDist(p, a, b) < rad) { blocked = true; break; }
        }
        if (!blocked) {
          const v0 = vals[j - 1], v1 = vals[j];
          di = ((j - 1) + (v0 - 0.5) / Math.max(v0 - v1, 1e-6)) * step;
        }
      }
    }
    d.push(di);
    edge.push(Number.isFinite(di) ? G.add(c, G.mul(nb, di)) : null);
  }
  return { s, d, edge };
}

/** quadratic least squares y = c0 x^2 + c1 x + c2 */
function polyfit2(x, y) {
  let s0 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, t0 = 0, t1 = 0, t2 = 0;
  for (let i = 0; i < x.length; i++) {
    const xi = x[i], x2 = xi * xi;
    s0 += 1; s1 += xi; s2 += x2; s3 += x2 * xi; s4 += x2 * x2;
    t0 += y[i]; t1 += xi * y[i]; t2 += x2 * y[i];
  }
  // solve [[s4,s3,s2],[s3,s2,s1],[s2,s1,s0]] c = [t2,t1,t0]
  const A = [[s4, s3, s2, t2], [s3, s2, s1, t1], [s2, s1, s0, t0]];
  for (let c = 0; c < 3; c++) {
    let p = c;
    for (let r = c + 1; r < 3; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
    [A[c], A[p]] = [A[p], A[c]];
    if (Math.abs(A[c][c]) < 1e-12) return null;
    for (let r = 0; r < 3; r++) {
      if (r === c) continue;
      const f = A[r][c] / A[c][c];
      for (let k = c; k < 4; k++) A[r][k] -= f * A[c][k];
    }
  }
  return [A[0][3] / A[0][0], A[1][3] / A[1][1], A[2][3] / A[2][2]];
}

/** Signed lumbar arc angle (deg, + rounded) and the edge points used. */
export function lumbarCurvatureDeg(mask, hip, shoulder, backNormal, roi = new LumbarROI(), exclude = []) {
  const res = backEdgePoints(mask, hip, shoulder, backNormal, roi, exclude);
  if (!res) return [NaN, null];
  const idx = res.d.map((v, i) => (Number.isFinite(v) ? i : -1)).filter((i) => i >= 0);
  if (idx.length < Math.max(5, Math.floor(0.5 * res.s.length))) return [NaN, null];
  const L = G.dist(shoulder, hip);
  const x = idx.map((i) => res.s[i] * L), y = idx.map((i) => res.d[i]);
  const c = polyfit2(x, y);
  if (!c) return [NaN, null];
  const f = (v) => c[0] * v * v + c[1] * v + c[2];
  const x0 = x[0], x1 = x[x.length - 1], xm = (x0 + x1) / 2;
  const sag = f(xm) - (f(x0) + f(x1)) / 2;
  const chord = Math.hypot(x1 - x0, f(x1) - f(x0));
  if (chord < 1e-6) return [NaN, null];
  return [4 * Math.atan(2 * sag / chord) * G.DEG, idx.map((i) => res.edge[i])];
}
