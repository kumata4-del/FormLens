// Incline dumbbell curl (side view) - counterpart of formlens/exercises/arms_incline_curl.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from the shared spec (specs.generated.js); this file only supplies the
// measuring functions, keyed like the spec.
//
// The athlete sits reclined with the arms hanging straight down, i.e. behind
// the trunk line, so the elbow is measured against the trunk line (hip-shoulder),
// not against vertical.
import { trunkLean } from "./common.js";
import { armTrack } from "./arms_curl.js";
import { defineExercise } from "./base.js";
import * as G from "../engine/geometry.js";

/** Upper arm relative to the trunk line (deg): 0 = along the trunk toward the
 *  hip, - = elbow behind the trunk line, + = elbow in front of it. */
export function armVsTrunk(c, side = null) {
  const mag = c.angle("hip", "shoulder", "elbow", side);
  return c.offsetFromTrunk("elbow", side) > 0 ? -mag : mag;     // offset: + = posterior
}

/** Forward travel of the upper arm against the trunk line since the bottom
 *  (start) position (deg, + = elbow coming forward). */
const elbowFwd = (c) => c.relativeToBaseline("incline_curl:arm_trunk", armVsTrunk(c));

/** Trunk angle relative to the start posture (deg, + = sitting up off the pad). */
const torso = (c) => c.relativeToBaseline("incline_curl:torso", trunkLean(c));

/** Elbow extension at the bottom this rep was started from: largest elbow
 *  angle from padS before the rep start up to the top of the curl. */
function extension(ctx, rep, padS = 0.4) {
  const pad = Math.trunc(padS * ctx.fps);
  const v = G.finite((ctx.series.elbow || []).slice(Math.max(0, rep.start - pad), rep.turn + 1));
  return v.length ? G.maxOf(v) : NaN;
}

export default defineExercise({
  ...armTrack,
  key: "incline_curl",

  metricFns: {
    elbow: (c) => c.angle("shoulder", "elbow", "wrist"),
    arm_trunk: (c) => armVsTrunk(c),
    elbow_fwd: elbowFwd,
    torso,
  },
  featureFns: { extension },

  excursion(c) { return 180.0 - c.angle("shoulder", "elbow", "wrist"); },
});
