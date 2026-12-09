// Hammer curl (side view) - counterpart of formlens/exercises/arms_hammer_curl.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/exercises.json (specs.generated.js); this file only supplies
// the measuring functions, keyed like the spec.
import { elbowDriftCm, upperArmFromDown } from "./common.js";
import { armTrack, lrCorrRaw, lrCorrLive, swing, elbowFix, extension } from "./arms_curl.js";
import { defineExercise } from "./base.js";

export default defineExercise({
  ...armTrack,
  key: "hammer_curl",

  metricFns: {
    elbow: (c) => c.angle("shoulder", "elbow", "wrist"),
    elbow_drift: (c) => elbowDriftCm(c),
    upper_arm: (c) => upperArmFromDown(c),
    swing,
  },
  featureFns: { elbow_fix: elbowFix, extension },
  variantFns: { alternating: (c) => lrCorrRaw(c) < -0.2 },

  excursion(c) {
    let flex = 180.0 - c.angle("shoulder", "elbow", "wrist");
    if (lrCorrLive(c) < -0.2) {
      const other = 180.0 - c.angle("shoulder", "elbow", "wrist", c.otherSide);
      flex = !Number.isFinite(flex) ? other : !Number.isFinite(other) ? flex : Math.max(flex, other);
    }
    return flex;
  },
});
