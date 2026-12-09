// Hip thrust (side view recommended, any view measured): shoulders on a bench,
// feet on the floor - counterpart of formlens/exercises/legs_hip_thrust.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// The athlete is supine, so "which way they face" is ambiguous; every angle
// here is a 3D angle defined from the vertical and from where the head is (the
// trunk axis), never from the facing sign.
import { riseCm, yUpCm } from "./common.js";
import { defineExercise } from "./base.js";
import { interpKeyframes } from "../engine/ghost.js";
import * as G from "../engine/geometry.js";

/** +1 where the head lies toward the body's "forward" axis (c.fwd3 / the
 *  facing sign), -1 where it lies behind. */
function headSign(c) {
  const s = c.ok3d()
    ? Math.sign(G.dot3(c.vec3("hip", "shoulder"), c.fwd3))
    : Math.sign(c.P("shoulder")[0] - c.P("hip")[0]) * c.facing;
  return s === 0 ? 1 : s;
}

/** [along the body's fore-aft axis, up] of a joint: the 3D world landmark
 *  projected onto the sagittal plane; without 3D the image (camera-side joint
 *  for mid_<joint>: the far side is hidden side-on). */
function sagittal(c, name) {
  if (c.ok3d()) {
    const w = c.W(name);
    return [G.dot3(w, c.fwd3), -w[1]];
  }
  const p = c.P(name.startsWith("mid_") ? name.slice(4) : name);
  return [p[0], -p[1]];
}

/** Shoulder-hip-knee angle (deg) within the sagittal plane, unfolded by the
 *  vertical: < 180 while the hip is below the shoulder-knee line, > 180 once it
 *  is pushed above the line (lumbar hyperextension). Knees pushed out to the
 *  sides do not count as missing extension. */
function hipExt(c) {
  const sh = sagittal(c, "mid_shoulder"), hip = sagittal(c, "mid_hip"), knee = sagittal(c, "knee");
  const ang = G.jointAngle(sh, hip, knee);
  let dx = knee[0] - sh[0];
  if (Math.abs(dx) < 1e-6) dx = 1e-6;
  const t = G.clamp((hip[0] - sh[0]) / dx, 0, 1);
  const lineUp = sh[1] + (knee[1] - sh[1]) * t;
  return hip[1] > lineUp ? 360.0 - ang : ang;
}

/** Trunk angle to the horizontal (deg); + = hips lower than the shoulders. */
function torsoFromHorizontal(c) { return c.elevation("hip", "shoulder"); }

/** Shank from the vertical (deg); + = the knee leans toward the head (feet too
 *  far away), - = the knee travels past the ankle (feet too close). */
function shinAngle(c) { return c.incline("ankle", "knee") * headSign(c); }

export default defineExercise({
  key: "hip_thrust",

  metricFns: {
    hip_ext: hipExt,
    torso_h: torsoFromHorizontal,
    shin: shinAngle,
    knee: (c) => c.angle("hip", "knee", "ankle"),
    hip_rise: (c) => riseCm(c, "hip"),
  },

  excursion(c) { return yUpCm(c, "hip"); },

  /** The keyframes are written for an athlete whose "forward" axis points to
   *  the feet (chin tucked, the usual estimate); mirrored when the head is on
   *  the forward side. */
  ghostAngles(c, t, progress) {
    const a = interpKeyframes(this.ghostKeyframes, progress);
    const head = c.clipMedian("hip_thrust:head", headSign(c));
    if (!Number.isFinite(head) || head < 0) return a;
    const out = {};
    for (const k of Object.keys(a)) out[k] = -a[k];
    return out;
  },
});
