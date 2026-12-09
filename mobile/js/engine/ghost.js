// Proportional "ghost" skeleton (port of formlens/core/ghost_model.py).
// Ideal posture = absolute segment inclinations (deg from straight up,
// + toward the facing direction) at keyframes of rep progress (0 start, 1 turn).
import * as G from "./geometry.js";

export const GHOST_EDGES = [
  ["ankle", "knee", "shank"], ["knee", "hip", "thigh"], ["hip", "shoulder", "trunk"],
  ["shoulder", "head", "neck"], ["shoulder", "elbow", "upper_arm"], ["elbow", "wrist", "forearm"],
  ["ankle", "toe", "foot"],
];
export const NODE_LANDMARK = { ankle: "ankle", knee: "knee", hip: "hip", shoulder: "shoulder",
  elbow: "elbow", wrist: "wrist", head: "ear", toe: "foot_index" };

export function interpKeyframes(keyframes, progress) {
  if (!keyframes || !keyframes.length) return {};
  const p = G.clamp(Number.isFinite(progress) ? progress : 0, 0, 1);
  if (p <= keyframes[0][0]) return { ...keyframes[0][1] };
  for (let i = 0; i < keyframes.length - 1; i++) {
    const [p0, a0] = keyframes[i], [p1, a1] = keyframes[i + 1];
    if (p >= p0 && p <= p1) {
      const w = (p - p0) / Math.max(p1 - p0, 1e-9);
      const out = {};
      for (const k of new Set([...Object.keys(a0), ...Object.keys(a1)])) {
        out[k] = k in a0 && k in a1 ? (1 - w) * a0[k] + w * a1[k] : (a0[k] ?? a1[k]);
      }
      return out;
    }
  }
  return { ...keyframes[keyframes.length - 1][1] };
}

const dirOf = (theta, facing) => {
  const r = theta / G.DEG;
  return [facing * Math.sin(r), -Math.cos(r)];
};

/** Ideal-movement skeleton with the athlete's own proportions.
 *
 *  With 3D world landmarks the model lives in the athlete's sagittal plane and
 *  is projected into the picture for the current camera position: an ideal
 *  segment at angle theta points along sin(theta)*forward + cos(theta)*up in
 *  the world, keeps the athlete's own left-right splay, and is drawn through
 *  the image axes. Side-on this is the classic profile ghost; from the front
 *  the same movement shows as the joints travelling up and down. Without 3D it
 *  is the 2D profile model (valid from the side only). */
export class GhostModel {
  /** @param ctx LiveContext */
  constructor(ctx, side, facing, root = "ankle") {
    this.ctx = ctx; this.side = side; this.facing = facing; this.root = root;
    this.has3d = !!(ctx.has3d && ctx.fwd3 && Number.isFinite(ctx.pxPerM));
    this.view = ctx.view;
    this._len = { left: this._measure("left"), right: this._measure("right") };
    this.lengths = this._len[side];
    this.adj = {};
    for (const [a, b, s] of GHOST_EDGES) {
      (this.adj[a] ||= []).push([b, s, 1]);
      (this.adj[b] ||= []).push([a, s, -1]);
    }
  }
  /** Draw the left and the right chain (any view but the pure side view). */
  get bothSides() { return this.has3d && this.view !== "side"; }
  _measure(side) {
    const out = {};
    for (const [a, b, seg] of GHOST_EDGES) {
      out[seg] = this.has3d ? this.ctx.segLen3(NODE_LANDMARK[a], NODE_LANDMARK[b], side)
        : this.ctx.segLen(NODE_LANDMARK[a], NODE_LANDMARK[b], side);
    }
    return out;
  }
  _p(node, t, side = null) { return this.ctx.P(NODE_LANDMARK[node], side || this.side, t); }
  _w(node, t, side) { return this.ctx.W(NODE_LANDMARK[node], side, t); }
  /** Sagittal inclination of every segment as the athlete holds it now. */
  actualAngles(t, side = null) {
    side = side || this.side;
    const out = {};
    const d3 = this.has3d && this.ctx.w[t];
    for (const [a, b, seg] of GHOST_EDGES) {
      if (d3) {
        const v = G.sub3(this._w(b, t, side), this._w(a, t, side));
        out[seg] = Math.atan2(G.dot3(v, this.ctx.fwd3), -v[1]) * G.DEG;
      } else out[seg] = G.inclineFromVertical(this._p(a, t, side), this._p(b, t, side), this.facing);
    }
    return out;
  }
  /** Image vector (px) of segment `seg` held at sagittal angle theta. */
  segVec(seg, theta, t, side = null) {
    side = side || this.side;
    const L = this._len[side][seg];
    if (!(this.has3d && this.ctx.w[t])) return G.mul(dirOf(theta, this.facing), L);
    const [a, b] = GHOST_EDGES.find((e) => e[2] === seg);
    const u = G.sub3(this._w(b, t, side), this._w(a, t, side));
    const n = G.norm3(u);
    const lat = this.ctx.lat3, f = this.ctx.fwd3;
    const ul = n > 1e-6 ? G.clamp(G.dot3(u, lat) / n, -0.9, 0.9) : 0;
    const k = Math.sqrt(1 - ul * ul);
    const th = theta / G.DEG, sn = Math.sin(th), cs = Math.cos(th);
    // world direction k*(sin*F + cos*UP) + ul*LAT seen through the image axes
    return [L * (k * sn * f[0] + ul * lat[0]), L * (k * (sn * f[1] - cs) + ul * lat[1])];
  }
  /** Forward kinematics -> {node: [x,y]} for one side's chain. Segments listed
   *  in `ideal` take the ideal angle, the others follow the athlete. */
  pose(t, ideal, side = null) {
    side = side || this.side;
    const want = {};
    for (const [k, v] of Object.entries(ideal || {})) if (v != null && Number.isFinite(v)) want[k] = v;
    const d3 = this.has3d && this.ctx.w[t];
    const actual = d3 ? null : this.actualAngles(t, side);
    const pos = { [this.root]: this._p(this.root, t, side) };
    const q = [this.root];
    while (q.length) {
      const n = q.shift();
      for (const [m, seg, sgn] of this.adj[n] || []) {
        if (m in pos) continue;
        if (seg in want) pos[m] = G.add(pos[n], G.mul(this.segVec(seg, want[seg], t, side), sgn));
        else if (d3) {                 // follow the athlete exactly as seen
          const d = G.sub(this._p(m, t, side), this._p(n, t, side));
          pos[m] = G.ok(d) ? G.add(pos[n], d) : pos[n];
        } else pos[m] = G.add(pos[n], G.mul(G.mul(dirOf(actual[seg], this.facing), this._len[side][seg]), sgn));
        q.push(m);
      }
    }
    return pos;
  }
  /** Ghost lines for the current camera position: the near-side chain in a
   *  side view, both chains joined at the shoulders and hips otherwise. */
  figure(t, ideal, both = null) {
    if (both == null) both = this.bothSides;
    if (!both) return GhostModel.lines(this.pose(t, ideal));
    const left = this.pose(t, ideal, "left"), right = this.pose(t, ideal, "right");
    const out = [...GhostModel.lines(left), ...GhostModel.lines(right)];
    for (const n of ["shoulder", "hip"]) if (n in left && n in right) out.push([left[n], right[n]]);
    return out;
  }
  static lines(pos) {
    return GHOST_EDGES.filter(([a, b]) => a in pos && b in pos).map(([a, b]) => [pos[a], pos[b]]);
  }
}
