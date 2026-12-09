// Leg press (side view recommended): 45-degree sled or horizontal machine -
// counterpart of formlens/exercises/legs_leg_press.py.
// Spec-driven: thresholds, deductions, messages, variants and the ghost
// settings come from specs/ (specs.generated.js); this file only supplies the
// measuring functions, keyed like the spec.
//
// The back is hidden by the seat, so the silhouette cannot show the lumbar
// spine; the pelvis rolling off the pad is measured as the travel of the hip
// joint relative to the shoulder, which stays on the back rest.
//
// Knee and hip are 3D joint angles (any camera position); the rep signal is the
// 3D knee flexion and the sled speed the rate of change of the 3D hip-foot
// distance, so neither shrinks when the camera is not side-on. The pelvis
// travel contains a fore-aft part: it is measured from the side and at an
// angle, not from the front / back (camera axis).
import { padded } from "./common.js";
import { defineExercise, SPECS } from "./base.js";
import * as G from "../engine/geometry.js";

const kneeAngle = (c) => c.angle("hip", "knee", "ankle");

/** Travel of the hip joint relative to the shoulder since the start posture
 *  (cm): the pelvis tucking under / lifting off the seat. Fore-aft part from
 *  c.aheadCm (image offset, corrected for the camera yaw), vertical part from
 *  the image height. */
function hipLiftCm(c) {
  const fore = c.relativeToBaseline("leg_press:hip_fore", c.aheadCm("shoulder", "hip"));
  const up = c.relativeToBaseline("leg_press:hip_up", c.upCm("shoulder", "hip"));
  return Math.hypot(fore, up);
}

/** [forward, up] of a joint within the sagittal plane: the 3D world landmark
 *  (metres), or the image (px) without 3D. */
function sagittal(c, name, t = c.t) {
  if (c.ok3d(t)) {
    const w = c.W(name, null, t);
    return [G.dot3(w, c.fwd3), -w[1]];
  }
  const p = c.P(name, null, t);
  return [p[0] * c.facing, -p[1]];
}

/** [thigh, shank] length in the units of sagittal(). */
function legLengths(c, t = c.t) {
  if (c.ok3d(t)) return [c.segLen3("hip", "knee") / c.pxPerM, c.segLen3("knee", "ankle") / c.pxPerM];
  return [c.segLen("hip", "knee"), c.segLen("knee", "ankle")];
}

/** Knee of a two-link leg (thigh lt from the hip, shank ls from the ankle): of
 *  the two solutions the one closer to `near`. */
function kneeIk(hip, ankle, lt, ls, near) {
  const d = G.sub(ankle, hip);
  let dist = G.norm(d);
  if (!Number.isFinite(dist) || dist < 1e-6) return null;
  const u = [d[0] / dist, d[1] / dist];
  dist = Math.min(dist, 0.999 * (lt + ls));
  const a = (lt * lt - ls * ls + dist * dist) / (2 * dist);
  const h = Math.sqrt(Math.max(lt * lt - a * a, 0.0));
  const n = [-u[1], u[0]];
  const c1 = [hip[0] + u[0] * a + n[0] * h, hip[1] + u[1] * a + n[1] * h];
  const c2 = [hip[0] + u[0] * a - n[0] * h, hip[1] + u[1] * a - n[1] * h];
  return G.dist(c1, near) <= G.dist(c2, near) ? c1 : c2;
}

/** Sagittal inclination (deg from up, + forward) of a [forward, up] vector. */
const fromUp = (v) => Math.atan2(v[0], v[1]) * G.DEG;

const anchors = new WeakMap();      // context -> first hip-foot distance (m)

export default defineExercise({
  key: "leg_press",

  metricFns: {
    knee: kneeAngle,
    depth: (c) => 180.0 - kneeAngle(c),
    hip_lift: hipLiftCm,
    hip: (c) => c.angle("shoulder", "hip", "knee"),
  },
  // largest knee angle around the rep, including the pauses at the top
  featureFns: { lockout: (ctx, rep) => padded(ctx, "knee", rep, 0.4, G.maxOf) },

  excursion(c) { return 180.0 - kneeAngle(c); },

  /** Sled travel: the 3D distance from the hip (fixed on the seat) to the
   *  foot, as a one-dimensional track (px on the image scale). Its rate of
   *  change is the sled speed from any camera position - the image path of the
   *  foot would shrink with the camera yaw. Without 3D: the foot in the image
   *  (side view). Measured from the first distance seen, so that a re-estimate
   *  of the scale before the clip statistics are frozen does not move the track. */
  velocityTrack(c) {
    if (!c.ok3d()) return Object.getPrototypeOf(this).velocityTrack.call(this, c);
    const d = G.norm3(c.vec3("hip", "ankle"));
    if (!Number.isFinite(d)) return [NaN, NaN];
    if (!anchors.has(c)) anchors.set(c, d);
    // = (distCm - first distCm) * pxPerCm
    return [0, -(d - anchors.get(c)) * c.pxPerM];
  },
  /** The trail on the HUD stays on the foot. */
  strobeTracks(c) { return [c.P("ankle")]; },

  /** Machine independent ideal: the foot travels along the athlete's own
   *  hip -> foot line of the start posture until the knee reaches the
   *  `bottom_knee` angle of the spec; thigh and shank follow by IK. Solved
   *  within the sagittal plane (3D), so the ghost is projected correctly for
   *  any camera position. */
  ghostAngles(c, t, progress) {
    const g = SPECS.exercises[this.key].ghost || {};
    const target = Number.isFinite(g.bottom_knee) ? g.bottom_knee : 90.0;
    const hip = sagittal(c, "hip", t), knee = sagittal(c, "knee", t), ank = sagittal(c, "ankle", t);
    const rail = [c.baseline("leg_press:rail_x", ank[0] - hip[0]), c.baseline("leg_press:rail_y", ank[1] - hip[1])];
    const d0 = G.norm(rail);
    const [lt, ls] = legLengths(c, t);
    if (!(Number.isFinite(d0) && d0 > 1e-6 && G.ok(hip) && G.ok(knee))) return {};
    const d1 = Math.min(d0, Math.sqrt(lt * lt + ls * ls - 2 * lt * ls * Math.cos(target / G.DEG)));
    const d = d0 + (d1 - d0) * G.clamp(progress, 0, 1);
    const foot = [hip[0] + rail[0] / d0 * d, hip[1] + rail[1] / d0 * d];
    const k = kneeIk(hip, foot, lt, ls, knee);
    if (!k) return {};
    return { thigh: fromUp(G.sub(hip, k)), shank: fromUp(G.sub(k, foot)) };
  },
});
