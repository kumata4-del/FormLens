// Lying triceps extension / skull crusher (side view, supine on a flat bench) -
// counterpart of formlens/exercises/arms_lying_extension.py.
// Spec-driven: thresholds, deductions and messages come from the shared spec
// (specs.generated.js); this file only supplies the measuring functions and
// the ideal arm path (ghost).
//
// "Forward" is ill-defined for a supine athlete: the engine's forward axis
// (c.fwd3, the horizontal axis of the sagittal plane) runs along the body,
// toward the head *or* the feet - it is signed by the nose-vs-ears offset when
// that shows in the picture and by the left / right landmarks when the camera
// looks along the body. Nothing here depends on that sign: the upper arm is
// measured against the trunk line (shoulder joint angle, 3D) and the ghost
// takes "toward the head" from the trunk itself.
import { rangeInRep } from "./common.js";
import { armTrack } from "./arms_curl.js";
import { lockoutEnd } from "./arms_overhead_extension.js";
import { defineExercise } from "./base.js";
import * as G from "../engine/geometry.js";

const IDEAL_TILT = 10.0;      // ideal upper-arm tilt toward the head (deg)
const IDEAL_TOP = 175.0;      // ideal elbow angle at lockout
const IDEAL_BOTTOM = 55.0;    // ideal elbow angle at the bottom

/** Upper arm vs the perpendicular of the trunk (deg): 0 = straight up from the
 *  shoulder, + = elbow toward the head, - = toward the feet. */
const upperArmTilt = (c) => c.angle("hip", "shoulder", "elbow") - 90.0;

/** Upper-arm angle relative to the start (lockout) position (deg). */
const armDrift = (c) => c.relativeToBaseline("lying_triceps_extension:upper_arm", upperArmTilt(c));

const armFix = (ctx, rep) => rangeInRep(ctx, ctx.series.upper_arm, rep);

export default defineExercise({
  ...armTrack,
  key: "lying_triceps_extension",

  metricFns: {
    elbow: (c) => c.angle("shoulder", "elbow", "wrist"),
    upper_arm: upperArmTilt,
    arm_drift: armDrift,
  },
  featureFns: { arm_fix: armFix, lockout: (ctx, rep) => lockoutEnd(ctx, rep) },

  excursion(c) { return 180.0 - c.angle("shoulder", "elbow", "wrist"); },

  /** Ideal arm: upper arm fixed slightly toward the head, the forearm folding
   *  toward the head around a still elbow.
   *
   *  Built in the trunk's own frame and handed to the keyframe ghost as
   *  sagittal segment angles (deg from straight up, + along the engine's
   *  forward axis), which projects them for the current camera position.
   *  `s` says whether that axis points to the head (+1) or the feet (-1). */
  ghostAngles(c, t, progress) {
    const incl = c.incline("hip", "shoulder", null, t);
    if (!Number.isFinite(incl)) return {};
    const s = incl >= 0 ? 1 : -1;
    const base = incl - s * 90.0;                       // perpendicular of the trunk on the ceiling side
    const p = G.clamp(Number.isFinite(progress) ? progress : 0, 0, 1);
    const fold = 180.0 - (IDEAL_TOP + (IDEAL_BOTTOM - IDEAL_TOP) * p);
    return { upper_arm: base + s * IDEAL_TILT, forearm: base + s * (IDEAL_TILT + fold) };
  },
});
