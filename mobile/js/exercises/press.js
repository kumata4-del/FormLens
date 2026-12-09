// Shared helpers for the chest group: lying presses (bench / dumbbell / incline),
// push-up, and the arm ghost of pressing movements - port of formlens/exercises/_press.py.
//
// A lying athlete has no stable "forward": c.fwd3 is the horizontal axis
// perpendicular to the shoulder line, i.e. the body's long axis on the floor,
// and its sign comes from the nose-vs-ears offset in the picture - noise for a
// face that points at the ceiling. The directions that mean something for a
// lying lift are "toward the head" (horizontal part of the trunk axis
// hip -> shoulder) and "up"; towardHead() gives the sign that turns the
// fore-aft primitives (c.aheadCm / c.incline) into head-ward ones.
import * as G from "../engine/geometry.js";
import { UP3 } from "../engine/context.js";
import { band } from "./common.js";

const STAT_FRAMES = 900;

// ---- body axes of a lying athlete ---------------------------------------------

/** +1 if the head is toward screen-right when lying, else -1 (clip median; 2D fallback). */
export function headDir(c) {
  const s = c.clipMedian("head_dir", c.P("shoulder")[0] - c.P("hip")[0]);
  return Number.isFinite(s) && s < 0 ? -1 : 1;
}

/** Clip median of the 3D trunk axis hip -> shoulder (metres). */
export function trunk3(c) {
  if (!("press_trunk3" in c._cache)) {
    const n = c.T, lo = Math.max(0, n - STAT_FRAMES), step = Math.max(1, Math.floor((n - lo) / 200));
    const x = [], y = [], z = [];
    for (let k = lo; k < n; k += step) {
      if (!c.w[k]) continue;
      const v = c.vec3("hip", "shoulder", null, k);
      x.push(v[0]); y.push(v[1]); z.push(v[2]);
    }
    c._cache.press_trunk3 = [G.median(x, 0), G.median(y, 0), G.median(z, 0)];
  }
  return c._cache.press_trunk3;
}

/** Unit horizontal vector toward the head (the floor projection of the trunk axis). */
export function head3(c) {
  const t = trunk3(c);
  const n = Math.hypot(t[0], t[2]);
  if (!(n > 1e-6)) return c.fwd3;            // trunk exactly vertical: not a lying lift
  return [t[0] / n, 0, t[2] / n];
}

/** +1 / -1: sign that makes a fore-aft value (c.aheadCm, c.incline; + = along
 *  c.fwd3) positive toward the head. */
export function towardHead(c) {
  if (c.has3d && c.fwd3) return G.dot3(trunk3(c), c.fwd3) >= 0 ? 1 : -1;
  return headDir(c) * c.facing;
}

// ---- metrics -------------------------------------------------------------------------

/** Bar (wrist) offset from the shoulder along the body, + toward the head (cm).
 *  Fore-aft quantity: side / oblique views (from the head or foot end it is the
 *  camera's depth axis). */
export function barXRelCm(c, side = null, t = c.t) {
  return c.aheadCm("shoulder", "wrist", side, t) * towardHead(c);
}

/** Bar (wrist) height above the shoulder joint (cm). */
export function barHeightCm(c, side = null) { return c.upCm("shoulder", "wrist", side); }

/** Elbow below the shoulder joint (cm, + = lower / deeper). */
export function elbowBelowCm(c, side = null) { return -c.upCm("shoulder", "elbow", side); }

/** Forearm from the floor vertical within the sagittal plane (deg): + = wrist
 *  toward the head side of the elbow, - = toward the feet. */
export function forearmTilt(c, side = null) {
  if (c.ok3d()) return c.incline("elbow", "wrist", side) * towardHead(c);
  const d = G.sub(c.P("wrist", side), c.P("elbow", side));
  return Math.atan2(d[0] * headDir(c), -d[1]) * G.DEG;
}

// ---- rule features -----------------------------------------------------------------

/** Bar shift along the body from lockout to the chest (cm, + = toward the feet). */
export function jCurve(ctx, rep) {
  const x = ctx.series.bar_x;
  return G.mean(x.slice(Math.max(0, rep.start - 1), rep.start + 2)) - x[rep.turn];
}

/** Mean bar speed during the last 0.12 s of the eccentric (m/s, vertical). */
export function bounce(ctx, rep) {
  const [s, e] = rep.phases.ECC || [rep.start, rep.start];
  const k = Math.max(1, Math.trunc(0.12 * ctx.fps));
  const seg = ctx.series._speed.slice(Math.max(s, e - k), e);
  return seg.length ? G.mean(seg) : NaN;
}

/** Wrist wander along the body during the lockout pauses around the rep (cm):
 *  the horizontal shake a side camera sees. Fore-aft quantity (side / oblique
 *  views); the left-right part is taken out with the 3D landmarks, because the
 *  dumbbells legitimately arc outward as soon as the descent starts. */
export function topSway(ctx, rep) {
  const pad = Math.trunc(0.5 * ctx.fps);
  const idx = [];
  for (let i = Math.max(0, rep.start - pad); i <= rep.start; i++) idx.push(i);
  for (let i = rep.end - 1; i < Math.min(ctx.T, rep.end + pad); i++) idx.push(i);
  const x = G.finite(idx.filter((i) => ctx.phase[i] === "HOLD").map((i) => ctx.aheadCm("shoulder", "wrist", null, i)));
  if (x.length < 3) return NaN;
  return G.percentile(x, 95) - G.percentile(x, 5);
}

// ---- ghost ------------------------------------------------------------------------------

/** Ghost lines of an ideal arm given in the athlete's sagittal plane, drawn for
 *  the current camera position (3D ghost only).
 *
 *  arm(Lu, Lf) -> [upper, fore]: 3D vectors (world axes, px on the image scale)
 *  shoulder -> elbow and elbow -> wrist *without* their left-right part, for an
 *  arm with upper-arm / forearm lengths Lu / Lf. The upper arm of a press is
 *  not a sagittal link (the elbows point outward): what is missing to its true
 *  length is put on the lateral axis, outward on each side - invisible from the
 *  side, the flare of the elbows from every other position.
 *  foreOut: sign of the forearm's own lateral part (0 = forearm in the sagittal
 *  plane of the elbow, +1 hands wider than the elbows, -1 narrower). */
export function armGhostLines(c, ghost, t, arm, foreOut = 0) {
  const lat = c.lat3;
  const lines = [], shs = [], hips = [];
  for (const side of (ghost.bothSides ? ["left", "right"] : [c.side])) {
    const sh = c.P("shoulder", side, t), hip = c.P("hip", side, t);
    if (!G.ok(sh) || !G.ok(hip)) return null;
    const out = side === "left" ? lat : G.mul3(lat, -1);
    const Lu = ghost._len[side].upper_arm || 0, Lf = ghost._len[side].forearm || 0;
    let [e, w] = arm(Lu, Lf);
    e = G.add3(e, G.mul3(out, Math.sqrt(Math.max(Lu * Lu - G.dot3(e, e), 0))));
    w = G.add3(w, G.mul3(out, foreOut * Math.sqrt(Math.max(Lf * Lf - G.dot3(w, w), 0))));
    const elbow = [sh[0] + e[0], sh[1] + e[1]];
    const wrist = [elbow[0] + w[0], elbow[1] + w[1]];
    lines.push([hip, sh], [sh, elbow], [elbow, wrist]);
    shs.push(sh); hips.push(hip);
  }
  if (shs.length === 2) lines.push([shs[0], shs[1]], [hips[0], hips[1]]);
  return lines;
}

/** Ideal lying-press arm path: lockout straight above the shoulder; at the
 *  bottom the elbow sits `shift` upper-arm lengths toward the feet and `drop`
 *  below the shoulder, the rest of the upper arm pointing out to the side
 *  (elbows 45-70 deg from the torso), the forearm vertical under the bar. */
export function pressGhostLines(c, ghost, t, progress, drop = 0.35, shift = 0.3) {
  const p = G.clamp(Number.isFinite(progress) ? progress : 0, 0, 1);
  if (ghost.has3d) {
    const upper = G.add3(G.mul3(head3(c), -shift * p), G.mul3(UP3, (1 - p) - drop * p));
    return armGhostLines(c, ghost, t, (Lu, Lf) => [G.mul3(upper, Lu), G.mul3(UP3, Lf)]);
  }
  // 2D: the sagittal picture (the upper arm is foreshortened)
  const sh = c.P("shoulder", null, t), hip = c.P("hip", null, t);
  if (!G.ok(sh) || !G.ok(hip)) return null;
  const head = headDir(c);
  const Lu = ghost.lengths.upper_arm || 0, Lf = ghost.lengths.forearm || 0;
  const elbow = G.add(sh, [-head * shift * Lu * p, -Lu * (1 - p) + drop * Lu * p]);
  const wrist = G.add(elbow, [0, -Lf]);
  return [[hip, sh], [sh, elbow], [elbow, wrist]];
}

/** Quadratic Savitzky-Golay filter with scipy's mode="interp" edges
 *  (formlens geometry.smooth_1d on a finite array; same code as core_plank.js). */
export function smooth1d(x, fps, windowS) {
  const n = x.length;
  let win = Math.round(windowS * fps) | 1;
  win = Math.max(win, 5);
  if (n < win) win = n % 2 === 1 ? n : n - 1;
  if (win <= 2) return x.slice();
  const m = (win - 1) / 2;
  const den = (2 * m - 1) * (2 * m + 1) * (2 * m + 3);
  const c0 = 3 * (3 * m * m + 3 * m - 1);
  const out = new Array(n);
  for (let i = m; i < n - m; i++) {
    let acc = 0;
    for (let k = -m; k <= m; k++) acc += (c0 - 15 * k * k) / den * x[i + k];
    out[i] = acc;
  }
  // edges: least-squares quadratic through the first / last `win` samples
  const fitEdge = (a, idx) => {
    let s0 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, b0 = 0, b1 = 0, b2 = 0;
    for (let k = 0; k < win; k++) {
      const u = k, y = x[a + k];
      s0 += 1; s1 += u; s2 += u * u; s3 += u * u * u; s4 += u * u * u * u;
      b0 += y; b1 += u * y; b2 += u * u * y;
    }
    const M = [[s0, s1, s2, b0], [s1, s2, s3, b1], [s2, s3, s4, b2]];
    for (let col = 0; col < 3; col++) {
      let p = col;
      for (let r = col + 1; r < 3; r++) if (Math.abs(M[r][col]) > Math.abs(M[p][col])) p = r;
      [M[col], M[p]] = [M[p], M[col]];
      for (let r = 0; r < 3; r++) {
        if (r === col) continue;
        const f = M[r][col] / M[col][col];
        for (let k = col; k < 4; k++) M[r][k] -= f * M[col][k];
      }
    }
    const cf = [M[0][3] / M[0][0], M[1][3] / M[1][1], M[2][3] / M[2][2]];
    for (const i of idx) { const u = i - a; out[i] = cf[0] + cf[1] * u + cf[2] * u * u; }
  };
  const head = [], tail = [];
  for (let i = 0; i < m; i++) { head.push(i); tail.push(n - m + i); }
  fitEdge(0, head);
  fitEdge(n - win, tail);
  return out;
}

export function lyingDetect(f) {
  return band(f.trunk_incl, 65, null, 20) * band(f.face_up, 0.02, null, 0.08)
    * band(f.wrist_over_shoulder, 0.7, null, 0.3) * band(f.elbow_rng, 35, null, 25)
    * band(f.knee_med, null, 150, 30) * band(f.hip_motion, null, 0.15, 0.15)
    // a press moves the shoulder joint (a lying triceps extension keeps the upper arm parked)
    * band(f.shoulder_rng, 18, null, 12);
}
