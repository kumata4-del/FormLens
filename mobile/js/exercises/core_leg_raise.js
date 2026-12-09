// Hanging leg raise / knee raise (side view) - counterpart of
// formlens/exercises/core_leg_raise.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
import { padded } from "./common.js";
import { defineExercise } from "./base.js";
import { interpKeyframes } from "../engine/ghost.js";
import * as G from "../engine/geometry.js";

const KNEE_RAISE_BELOW = 130.0;   // knee angle at the top below this = knee raise

/** Leg elevation relative to the trunk (deg): 0 = hanging straight, 90 = thigh
 *  perpendicular to the trunk; beyond the active hip range the extra degrees
 *  come from the pelvis curling up (posterior tilt). */
const hipFlex = (c) => 180.0 - c.angle("shoulder", "hip", "knee");

/** Pendulum angle of the body under the bar: hands -> hip line from the plumb
 *  line within the sagittal plane (3D), relative to the dead hang
 *  (deg, + = hips ahead of the hands). */
function pendulum(c) {
  const a = c.fromDown("wrist", "hip");
  return a - c.baseline("hanging_leg_raise:swing", a);
}

/** Pendulum travel during the rep and 0.3 s either side. */
const swingRange = (ctx, rep) => padded(ctx, "swing", rep, 0.3, G.robustRange);

function isKneeRaise(ctx) {
  const knee = ctx.series.knee || [];
  const tops = ctx.reps.map((r) => knee[r.turn]);
  return tops.length > 0 && G.median(tops) < KNEE_RAISE_BELOW;
}

export default defineExercise({
  key: "hanging_leg_raise",

  metricFns: {
    hip_flex: hipFlex,
    swing: pendulum,
    knee: (c) => c.angle("hip", "knee", "ankle"),
    elbow: (c) => c.angle("shoulder", "elbow", "wrist"),
  },
  featureFns: { swing: swingRange },
  variantFns: { knee_raise: isKneeRaise },

  excursion(c) { return hipFlex(c); },

  ghostAngles(c, t, progress) {
    const a = interpKeyframes(this.ghostKeyframes, progress);
    // knee raise: the lower leg hangs from the knee (follows the athlete). Before
    // the first rep is scored the variant is unknown: follow a knee that is bending.
    const kneeRaise = c.variant ? c.variant.key === "knee_raise"
      : c.angle("hip", "knee", "ankle", null, t) < KNEE_RAISE_BELOW;
    if (kneeRaise) delete a.shank;
    return a;
  },
});
