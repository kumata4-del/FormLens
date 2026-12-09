// Romanian deadlift (side view recommended, any view measured) - counterpart
// of formlens/exercises/legs_rdl.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// Hip, trunk and knee are 3D angles. The bar-to-leg distance is a fore-aft
// offset: measured from the side and at an angle (image offset corrected with
// the 3D left-right part), not from the front / back, where it lies along the
// camera axis.
import { trunkLean, yDownCm } from "./common.js";
import { defineExercise } from "./base.js";
import { hipAngle, kneeAngle } from "./legs_deadlift.js";
import * as G from "../engine/geometry.js";

/** Fore-aft distance (cm) from the leg line (hip - knee - ankle) to the bar
 *  (wrist) at the height of the bar; + = bar in front of the leg. Heights are
 *  image heights (true to scale from any side), the fore-aft offsets come from
 *  c.aheadCm. */
function legGapCm(c) {
  const w = c.P("wrist"), hip = c.P("hip"), knee = c.P("knee"), ank = c.P("ankle");
  const y = w[1];
  const xKnee = c.aheadCm("hip", "knee");                  // leg line relative to the hip
  let xLeg;
  if (y <= knee[1]) {
    xLeg = xKnee * G.clamp((y - hip[1]) / Math.max(knee[1] - hip[1], 1e-6), 0, 1);
  } else {
    xLeg = xKnee + c.aheadCm("knee", "ankle") * G.clamp((y - knee[1]) / Math.max(ank[1] - knee[1], 1e-6), 0, 1);
  }
  return c.aheadCm("hip", "wrist") - xLeg;
}

export default defineExercise({
  key: "romanian_deadlift",

  metricFns: {
    hip_flex: (c) => 180.0 - hipAngle(c),
    torso: (c) => trunkLean(c),
    knee: kneeAngle,
    // relative to the start posture (bar resting on the thighs): + = drifting away
    bar_gap: (c) => c.relativeToBaseline("rdl:bar_gap", legGapCm(c)),
  },

  excursion(c) { return yDownCm(c, "wrist"); },
});
