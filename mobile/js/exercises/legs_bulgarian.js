// Bulgarian split squat (any camera position) - counterpart of
// formlens/exercises/legs_bulgarian.py. Front leg auto-detected.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// Every metric is read from the 3D world landmarks of the front leg (the one
// whose foot is on the floor: selectSide), so the set scores the same from the
// side, at an angle and from the front. Only the lumbar silhouette (side view)
// and the knee-in offset (a left-right distance: not from the pure side view)
// depend on the camera position.
import { trunkLean, yDownCm } from "./common.js";
import { defineExercise } from "./base.js";
import * as G from "../engine/geometry.js";

/** Knee valgus (cm, + = toward the mid-line): left-right offset of the knee
 *  from the hip-ankle line at the height of the knee. 3D: along the athlete's
 *  left-right axis (the same from the front, the back and at an angle);
 *  without 3D: image x (front / back view only). */
export function kneeInCm(c, side = null) {
  const s = side || c.side;
  if (c.ok3d()) {
    const hip = c.W("hip", s), knee = c.W("knee", s), ankle = c.W("ankle", s);
    const t = G.clamp((knee[1] - hip[1]) / Math.max(ankle[1] - hip[1], 1e-6), 0, 1);
    const lat = c.lat3;                                  // athlete's right -> left
    const h = G.dot3(hip, lat), k = G.dot3(knee, lat), a = G.dot3(ankle, lat);
    return c.mToCm((k - (h + (a - h) * t)) * (s === "right" ? 1 : -1));
  }
  const hip = c.P("hip", s), knee = c.P("knee", s), ankle = c.P("ankle", s);
  const t = G.clamp((knee[1] - hip[1]) / Math.max(ankle[1] - hip[1], 1e-6), 0, 1);
  const lineX = hip[0] + (ankle[0] - hip[0]) * t;
  let towardMid = Math.sign(c.mid("hip")[0] - hip[0]);
  if (towardMid === 0) towardMid = 1;
  return c.cm((knee[0] - lineX) * towardMid);
}

export default defineExercise({
  key: "bulgarian_squat",

  metricFns: {
    knee: (c) => c.angle("hip", "knee", "ankle"),
    torso: (c) => trunkLean(c),
    hip_drop: (c) => c.relativeToBaseline("bulg:hip_drop", yDownCm(c, "hip")),
    knee_in: (c) => kneeInCm(c),
  },
  variantFns: { upright: (c) => G.median(c.series.torso || [], 0.0) < 15 },

  /** The front leg: its foot is on the floor, the rear one on the bench (image
   *  height - true to scale from every camera position; clip median). */
  selectSide(c) {
    const l = c.clipMedian("bulg:ankle_y_l", c.P("ankle", "left")[1]);
    const r = c.clipMedian("bulg:ankle_y_r", c.P("ankle", "right")[1]);
    const fin = (v) => (Number.isFinite(v) ? v : 0);   // nanmedian_safe default
    return fin(l) >= fin(r) ? "left" : "right";
  },

  excursion(c) { return yDownCm(c, "hip"); },

  detect(f) {
    return G.band(f.ankle_height_diff, 0.35, null, 0.3) * G.band(f.trunk_incl, 0, 45, 20)
      * G.band(f.hip_motion, 0.2, null, 0.2) * G.band(f.wrist_over_head, null, 0.2, 0.3)
      * G.band(f.elbow_rng, null, 40, 40);
  },
});
