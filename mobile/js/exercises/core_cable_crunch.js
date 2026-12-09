// Kneeling cable crunch (side view recommended; angles and lengths in 3D from any view) - counterpart of
// formlens/exercises/core_cable_crunch.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// Pose landmarks have no spine points, so spinal flexion is separated from hip
// flexion by comparing two lines that a rigid trunk would rotate together:
//   chord  hip -> shoulder   (rotates by hinge + ~half of the spinal flexion)
//   neck   shoulder -> ear   (follows the top of the spine: hinge + all of it)
// curl    = how much further the neck line has rotated than the chord
// hinge   = closing of the hip (chord vs thigh) that the curl does not explain
// shorten = shortening of the 3D hip - shoulder distance (ribs toward pelvis)
import { rangeInRep } from "./common.js";
import { defineExercise } from "./base.js";
import { interpKeyframes } from "../engine/ghost.js";

const wrap = (a) => (((a + 180) % 360) + 360) % 360 - 180;
const chord = (c) => c.incline("hip", "shoulder");

/** Rounding of the back vs the start posture (deg, + = curled forward). */
function curl(c) {
  return c.relativeToBaseline("cable_crunch:curl", wrap(c.incline("shoulder", "ear") - chord(c)));
}

/** Hip flexion vs the start posture that is not explained by the curl (deg). */
function hinge(c) {
  const rel = wrap(chord(c) - c.incline("knee", "hip"));
  return c.relativeToBaseline("cable_crunch:hip", rel) - curl(c);
}

/** Shortening of the hip - shoulder distance (3D) vs the start posture (%). */
function shorten(c) {
  const d = c.distCm("hip", "shoulder");
  return 100.0 * (1.0 - d / Math.max(c.baseline("cable_crunch:trunk_len", d), 1e-6));
}

/** Fore-aft travel of the hip over the knee vs the start posture (cm, + = forward).
 *  A fore-aft offset: measurable from the side / oblique views only. */
function hipShift(c) {
  return c.relativeToBaseline("cable_crunch:hip_shift", c.aheadCm("knee", "hip"));
}

export default defineExercise({
  key: "cable_crunch",

  metricFns: { curl, hinge, shorten, hip_shift: hipShift },
  featureFns: { hip_shift: (ctx, rep) => rangeInRep(ctx, ctx.series.hip_shift, rep) },

  // forward rotation of the trunk chord: grows with a curl and with a hinge alike
  excursion(c) { return chord(c); },

  ghostAngles(c, t, progress) {
    const a = interpKeyframes(this.ghostKeyframes, progress);
    // the hips stay where they were at the start: thigh pinned to the start posture
    a.thigh = c.baseline("cable_crunch:ghost_thigh", c.incline("knee", "hip", null, t));
    return a;
  },
});
