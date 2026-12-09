// Overhead triceps extension (side view, standing or seated) - counterpart of
// formlens/exercises/arms_overhead_extension.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from the shared spec (specs.generated.js); this file only supplies the
// measuring functions, keyed like the spec.
import { elbowDriftCm, rangeInRep, trunkLean } from "./common.js";
import { armTrack } from "./arms_curl.js";
import { defineExercise } from "./base.js";
import * as G from "../engine/geometry.js";

/** Upper arm vs straight up (deg): 0 = elbow directly above the shoulder,
 *  + = elbow tipped forward. */
const upperArmFromUp = (c) => c.incline("shoulder", "elbow");

/** Trunk lean relative to the start posture (deg, - = leaning back). */
const torso = (c) => c.relativeToBaseline("overhead_triceps_extension:torso", trunkLean(c));

const elbowFix = (ctx, rep) => rangeInRep(ctx, ctx.series.elbow_drift, rep);

const EXTENDING_DEG_S = 50;    // elbow still opening faster than this: the lockout is not reached yet

/** Elbow extension reached when the rep is finished: largest elbow angle from
 *  the turnaround until padS after the rep end.
 *
 *  Live, a rep is counted (and scored provisionally) on its way back, while
 *  the elbow is still opening: the lockout does not exist yet. Until the arm
 *  has come to rest the value is NaN (not measured, no deduction) instead of
 *  the angle passed so far, which would read as a missed lockout on every rep;
 *  the exact segmentation that follows measures it. */
export function lockoutEnd(ctx, rep, padS = 0.3) {
  const pad = Math.trunc(padS * ctx.fps);
  const s = ctx.series.elbow || [];
  const v = G.finite(s.slice(rep.turn, Math.min(ctx.T, rep.end + pad)));
  if (!v.length) return NaN;
  if (rep.provisional) {
    const k = Math.max(1, Math.round(0.1 * ctx.fps));
    const a = s[ctx.T - 1], b = s[ctx.T - 1 - k];
    const dt = ctx.times[ctx.T - 1] - ctx.times[ctx.T - 1 - k];
    if (!(Number.isFinite(a) && Number.isFinite(b) && dt > 0) || (a - b) / dt > EXTENDING_DEG_S) return NaN;
  }
  return G.maxOf(v);
}

/** Thighs nearer horizontal than vertical (3D: whatever way they point). */
function seated(ctx) {
  const thigh = [];
  for (let t = 0; t < ctx.T; t++) thigh.push(ctx.offVertical("hip", "knee", null, t));
  return G.median(thigh, 0) > 55;
}

export default defineExercise({
  ...armTrack,
  key: "overhead_triceps_extension",

  metricFns: {
    elbow: (c) => c.angle("shoulder", "elbow", "wrist"),
    upper_arm: upperArmFromUp,
    elbow_drift: (c) => elbowDriftCm(c),
    torso,
  },
  featureFns: { elbow_fix: elbowFix, lockout: (ctx, rep) => lockoutEnd(ctx, rep) },
  variantFns: { seated },

  excursion(c) { return 180.0 - c.angle("shoulder", "elbow", "wrist"); },
});
