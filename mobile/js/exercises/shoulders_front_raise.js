// Front raise (side view) - counterpart of formlens/exercises/shoulders_front_raise.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/parts/shoulders.json (specs.generated.js); this file only
// supplies the measuring functions, keyed like the spec.
//
// Camera position: every quantity is a 3D joint angle, a sagittal inclination or
// a vertical distance, so nothing is view-limited.
import { rangeInRep, trunkLean } from "./common.js";
import { defineExercise } from "./base.js";

/** Shoulder->wrist line from straight down within the sagittal plane (deg):
 *  0 = hanging, 90 = hand on the shoulder line, + = in front of the body. */
const armAngle = (c, side = null) => c.fromDown("shoulder", "wrist", side);

/** Hand height relative to the shoulder line (cm, + = above). */
const handHeight = (c) => c.upCm("shoulder", "wrist");

/** Trunk lean relative to the start posture (deg, - = leaning back). */
const swing = (c) => c.relativeToBaseline("front_raise:swing", trunkLean(c));

/** Change of the elbow angle within the rep (deg). */
const elbowStability = (ctx, rep) => rangeInRep(ctx, ctx.series.elbow, rep);

/** Vertical hip travel within the rep (cm): knee / hip drive. */
function hipBounce(ctx, rep) {
  const y = [];
  for (let t = rep.start; t < rep.end; t++) y[t] = ctx.cm(ctx.P("hip", null, t)[1]);
  return rangeInRep(ctx, y, rep);
}

export default defineExercise({
  key: "front_raise",

  metricFns: {
    arm: (c) => armAngle(c),
    hand: handHeight,
    swing,
    elbow: (c) => c.angle("shoulder", "elbow", "wrist"),
  },
  featureFns: { elbow_stab: elbowStability, bounce: hipBounce },

  excursion(c) { return armAngle(c); },
});
