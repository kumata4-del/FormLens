// Deadlift - conventional / sumo (side view recommended, any view measured) -
// counterpart of formlens/exercises/legs_deadlift.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// Trunk, hip and knee are 3D angles (world landmarks), the same from every
// camera position. View-limited by physics: the bar over the mid-foot (fore-aft:
// side / oblique), the stance width (left-right: not from the pure side view),
// the bar tilt (left vs right hand height: one arm hides the other side-on) and
// the lumbar silhouette (side only).
//
// The rep starts with the bar on the floor (concentric first), so the "start
// posture" is the loaded hinge position; the lumbar contour is scored as an
// absolute curvature (spec: relative = false).
import { barAheadCm, lrHeightDiffCm, trunkLean, yUpCm } from "./common.js";
import { defineExercise, SPECS } from "./base.js";
import { interpKeyframes } from "../engine/ghost.js";
import * as G from "../engine/geometry.js";

// ---- shared hinge helpers (also used by the Romanian deadlift) ---------------

/** Hip extension angle (deg, 180 = trunk and thigh in line) within the
 *  sagittal plane: the 3D trunk and thigh inclinations against each other.
 *  Unlike the plain 3D joint angle it does not count the abduction of a wide
 *  (sumo) stance as missing extension, and it is what a side view shows. */
export const hipAngle = (c) => 180.0 - Math.abs(c.incline("hip", "shoulder") - c.incline("knee", "hip"));
export const kneeAngle = (c) => c.angle("hip", "knee", "ankle");

/** Median of fn(t) around frame rep[attr] of every completed rep (history). */
export function repMedian(ctx, fn, attr, before, after) {
  return ctx.reps.map((r) => {
    const v = [];
    for (let t = Math.max(0, r[attr] - before); t < Math.min(ctx.T, r[attr] + after); t++) v.push(fn(t));
    return G.median(v);
  });
}

/** Python reads ctx.variant (the final, whole-clip variant). Live, the variant
 *  is only known once the first rep has been scored; until then a provisional
 *  classification on the history is used, refreshed every 15 frames. */
const provisional = new WeakMap();
export function variantKey(ex, c) {
  if (c.variant) return c.variant.key;
  const p = provisional.get(c);
  if (p && p.ex === ex && c.t - p.t < 15 && c.t >= p.t) return p.key;
  let key = null;
  try { key = ex.classifyVariant(c).key; } catch (e) { key = null; }
  provisional.set(c, { ex, t: c.t, key });
  return key;
}

// ---- variant: conventional / sumo -------------------------------------------

/** Ankle spread / shoulder width along the athlete's left-right axis (3D;
 *  image x from the front without it). Not from the pure side view, where
 *  that axis is the camera's depth axis. */
function stanceRatio(c, t = c.t) {
  let sw, aw;
  if (c.ok3d(t)) {
    sw = Math.abs(c.lateralCm("shoulder", "shoulder", "right", "left", t));
    aw = Math.abs(c.lateralCm("ankle", "ankle", "right", "left", t));
  } else {
    sw = Math.abs(c.P("shoulder", "left", t)[0] - c.P("shoulder", "right", t)[0]);
    aw = Math.abs(c.P("ankle", "left", t)[0] - c.P("ankle", "right", t)[0]);
  }
  return aw / Math.max(sw, 1.0);
}

/** Apparent (image) thigh / shank length with the bar on the floor, relative
 *  to the same ratio at lockout: ~1 for a sagittal pull, clearly < 1 when the
 *  thighs are abducted toward the camera axis (sumo). An image-plane cue for
 *  the side view only (see isSumo). */
function thighForeshortening(ctx) {
  const r = (t) => G.dist(ctx.P("hip", null, t), ctx.P("knee", null, t))
    / Math.max(G.dist(ctx.P("knee", null, t), ctx.P("ankle", null, t)), 1.0);
  const a = repMedian(ctx, r, "start", 3, 2), b = repMedian(ctx, r, "turn", 2, 3);
  const q = [];
  a.forEach((x, i) => { if (Number.isFinite(x) && Number.isFinite(b[i]) && b[i] > 0) q.push(x / b[i]); });
  return q.length ? G.median(q) : NaN;
}

/** Trunk inclination with the bar on the floor (deg from vertical). */
function startTorso(ctx) {
  return G.median(repMedian(ctx, (t) => Math.abs(ctx.incline("hip", "shoulder", null, t)), "start", 3, 2));
}

/** Wide stance. The stance width is a left-right distance: measured (3D)
 *  whenever the camera sees that axis; side-on it lies along the camera axis,
 *  and the picture shows the abduction as foreshortened thighs instead. */
function isSumo(ctx) {
  if (ctx.view !== "side") {      // both feet visible: stance width decides
    const v = [];
    for (let t = 0; t < ctx.T; t++) v.push(stanceRatio(ctx, t));
    return G.median(v, 0.0) > 1.4;
  }
  // side view: abducted thighs look foreshortened and the torso is more upright
  const f = thighForeshortening(ctx), torso = startTorso(ctx);
  return Number.isFinite(f) && Number.isFinite(torso) && f < 0.88 && torso < 60;
}

// ---- hips shooting up -----------------------------------------------------------

/** Forward tipping of the torso (deg) while the hips rise at the start of the
 *  pull: from the lowest hip position of the set-up (looked for up to 0.8 s
 *  before the bar leaves the floor, not earlier than the previous rep) to the
 *  most inclined torso before lockout. */
function hipShoot(ctx, rep) {
  const torso = ctx.series.torso || [];
  let lo = Math.max(0, rep.start - Math.round(0.8 * ctx.fps));
  const prev = ctx.reps.filter((r) => r.end <= rep.start).map((r) => r.end);
  if (prev.length) lo = Math.max(lo, prev[prev.length - 1]);
  lo = Math.min(lo, rep.start);
  let i0 = -1, best = -Infinity;
  for (let t = lo; t <= rep.start; t++) {
    const y = ctx.P("hip", null, t)[1];
    if (Number.isFinite(y) && y > best) { best = y; i0 = t; }
  }
  if (i0 < 0) return NaN;
  const end = (rep.phases.CON || [rep.start, rep.turn])[1];
  const ref = G.mean(torso.slice(Math.max(0, i0 - 1), i0 + 2));
  const seg = G.finite(torso.slice(i0, Math.max(end, i0 + 1)));
  return seg.length && Number.isFinite(ref) ? Math.max(...seg) - ref : NaN;
}

export default defineExercise({
  key: "deadlift",

  metricFns: {
    bar: (c) => barAheadCm(c, "wrist"),
    torso: (c) => trunkLean(c),
    torso_rise: (c) => Math.max(c.relativeToBaseline("deadlift:torso_rise", trunkLean(c)), 0.0),
    hip: hipAngle,
    knee: kneeAngle,
    stance: (c) => stanceRatio(c),
    bar_tilt: (c) => lrHeightDiffCm(c, "wrist"),
  },
  featureFns: { hip_shoot: hipShoot },
  variantFns: { sumo: isSumo },

  excursion(c) { return yUpCm(c, "wrist"); },

  ghostAngles(c, t, progress) {
    if (variantKey(this, c) === "sumo") {
      // abducted legs are foreshortened in the sagittal ghost model: the legs
      // follow the athlete, only the torso and arms are idealised
      return interpKeyframes((SPECS.exercises[this.key].ghost || {}).keyframes_sumo || [], progress);
    }
    return interpKeyframes(this.ghostKeyframes, progress);
  },
});
