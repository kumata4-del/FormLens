// Ab wheel roll-out, kneeling (side view recommended; measured in 3D from any view) - counterpart of
// formlens/exercises/core_ab_rollout.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
import { bodyLineDev } from "./common.js";
import { defineExercise } from "./base.js";
import * as G from "../engine/geometry.js";

const REACH_CHAIN = [["hip", "knee"], ["hip", "shoulder"], ["shoulder", "elbow"], ["elbow", "wrist"]];

/** Knee -> hand distance as a percentage of the athlete's maximum reach
 *  (thigh + trunk + arm length): ~45 % kneeling over the wheel, ~95 % when the
 *  body is stretched out parallel to the floor. A ratio of 3D lengths (world
 *  landmarks), so it reads the same from every camera position. */
function reachPct(c) {
  if (c.ok3d()) {
    // segLen3: median 3D length on the image scale (px) -> metres
    const full = REACH_CHAIN.reduce((s, [a, b]) => s + c.segLen3(a, b), 0) / c.pxPerM;
    return 100.0 * G.norm3(G.sub3(c.W("wrist"), c.W("knee"))) / Math.max(full, 1e-6);
  }
  const full = REACH_CHAIN.reduce((s, [a, b]) => s + c.segLen(a, b), 0);
  return 100.0 * G.dist(c.P("knee"), c.P("wrist")) / Math.max(full, 1.0);
}

/** Knee -> hand distance (cm, 3D): how far the wheel has rolled out. */
const reachCm = (c) => c.distCm("knee", "wrist");

export default defineExercise({
  key: "ab_rollout",

  metricFns: {
    // pelvis vs the straight shoulder - knee line: + = sags toward the floor, - = hips piked
    hip_line: (c) => bodyLineDev(c, "shoulder", "hip", "knee"),
    reach: reachPct,
    hip: (c) => c.angle("shoulder", "hip", "knee"),
    elbow: (c) => c.angle("shoulder", "elbow", "wrist"),
  },

  // the wheel travels along the floor, away from the knees: the 3D knee - hand
  // distance grows with it whichever way the athlete faces the camera
  excursion(c) { return reachCm(c); },
});
