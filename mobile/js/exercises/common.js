// Shared per-frame metric helpers - port of formlens/exercises/_common.py.
// Every function takes the live context `c` and returns the value at frame c.t.
// Helpers that take (ctx, key|values, rep) work on recorded history (rule features).
import * as G from "../engine/geometry.js";

export { band } from "../engine/geometry.js";

const sideKey = (side) => side || "";

/** Absolute direction of a vector in ghost convention (deg from up, + facing). */
export function theta(c, vec) { return Math.atan2(vec[0] * c.facing, -vec[1]) * G.DEG; }

/** Vertical position in cm (larger = lower). */
export function yDownCm(c, joint, side = null) {
  if ((c.view === "front" || c.view === "back") && side == null && !joint.startsWith("mid_")) return c.cm(c.mid(joint)[1]);
  return c.cm(c.P(joint, side)[1]);
}
export function yUpCm(c, joint, side = null) { return -yDownCm(c, joint, side); }

/** Upward displacement (cm) of a joint relative to the start posture. */
export function riseCm(c, joint, side = null) {
  const y = yDownCm(c, joint, side);
  return c.baseline(`rise:${joint}:${sideKey(side)}`, y) - y;
}

/** Forward lean of hip->shoulder from vertical (deg, + = forward). */
export function trunkLean(c, side = null) { return c.incline("hip", "shoulder", side); }
export function trunkFromVerticalAbs(c) { return Math.abs(c.incline("hip", "shoulder")); }

/** Horizontal bar offset from midfoot (cm, + = toward toes). */
export function barVsMidfootCm(c, bar) { return c.dxCm(c.midfoot(), bar); }

/** Fore-aft offset of the bar (a joint, default the wrist) from the mid-foot
 *  (cm, + = toward the toes): image in a side view, 3D projection when oblique. */
export function barAheadCm(c, joint = "wrist", side = null) { return c.aheadCm("midfoot", joint, side); }

/** Deviation of b from the straight a-c line (deg). + = b sags toward the
 *  front of the body (hips drop in a plank), - = b rises toward the back. */
export function bodyLineDev(c, a = "shoulder", b = "hip", cc = "ankle", side = null) { return c.lineDev(a, b, cc, side); }

/** Shoulder elevation (cm) vs the start posture (ear-shoulder distance shrinking => +). */
export function shrugCm(c, both = false) {
  let d;
  if (c.ok3d()) d = c.distCm("shoulder", "ear");          // neck length: mid-ear to mid-shoulder in 3D
  else if (both || c.view === "front" || c.view === "back") {
    d = c.cm(0.5 * (G.dist(c.P("ear", "left"), c.P("shoulder", "left")) + G.dist(c.P("ear", "right"), c.P("shoulder", "right"))));
  } else d = c.cm(G.dist(c.P("ear"), c.P("shoulder")));
  return c.baseline(`shrug:${both}`, d) - d;
}

/** Upper arm vs straight down (deg), + = elbow forward of the shoulder. */
export function upperArmFromDown(c, side = null) { return c.fromDown("shoulder", "elbow", side); }

/** Forearm deviation from vertical (deg, 0 = vertical either way). */
export function forearmFromVertical(c, side = null) { return c.offVertical("elbow", "wrist", side); }

/** Fore-aft elbow travel relative to the shoulder vs start (cm). */
export function elbowDriftCm(c, side = null) {
  const x = c.aheadCm("shoulder", "elbow", side);
  return x - c.baseline(`elbow_drift:${sideKey(side)}`, x);
}

export function lrHeightDiffCm(c, joint) { return c.cm(Math.abs(c.P(joint, "left")[1] - c.P(joint, "right")[1])); }

/** Arm abduction (deg): angle between trunk-down and upper arm (3D when available). */
export function abduction(c, side) {
  if (c.ok3d()) return c.angle("hip", "shoulder", "elbow", side);
  const down = G.sub(c.P("hip", side), c.P("shoulder", side));
  const arm = G.sub(c.P("elbow", side), c.P("shoulder", side));
  const n = G.norm(down) * G.norm(arm);
  return n > 0 ? Math.acos(G.clamp(G.dot(down, arm) / n, -1, 1)) * G.DEG : NaN;
}

// ---- history helpers (rule features / variants) ----------------------------

export function repValues(ctx, key, rep) {
  const s = ctx.series[key] || [];
  return G.finite(s.slice(rep.start, rep.end));
}

/** Median over reps of an aggregation of a metric (variant decisions). */
export function setMedian(ctx, key, agg = G.minOf) {
  const vals = [];
  for (const r of ctx.reps) {
    const v = repValues(ctx, key, r);
    if (v.length) vals.push(agg(v));
  }
  return vals.length ? G.median(vals) : NaN;
}

/** Aggregate a metric over the rep plus pad_s seconds either side. */
export function padded(ctx, key, rep, padS = 0.4, agg = G.maxOf) {
  const pad = Math.trunc(padS * ctx.fps);
  const s = ctx.series[key] || [];
  const v = G.finite(s.slice(Math.max(0, rep.start - pad), Math.min(ctx.T, rep.end + pad)));
  return v.length ? agg(v) : NaN;
}

/** p97 - p3 of values within the rep. */
export function rangeInRep(ctx, values, rep) {
  const v = G.finite((values || []).slice(rep.start, rep.end));
  return v.length ? G.percentile(v, 97) - G.percentile(v, 3) : NaN;
}
