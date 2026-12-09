// Face pull (cable + rope, side view) - counterpart of formlens/exercises/back_face_pull.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// The hands travel from the pulley to the face while the elbows flare out to the
// sides: seen from the side the upper arm is foreshortened and the elbow ends up
// next to the shoulder. Everything but the fore-aft elbow offset (elbow_pull,
// side / oblique only) is measured from the 3D world landmarks or the image
// vertical, so it reads the same from any camera position: the rep signal is the
// shoulder's horizontal abduction (witnessed by the elbow angle), the elbow
// height is a vertical distance, the forearm angle (external rotation) is 3D.
import { trunkLean } from "./common.js";
import { defineExercise } from "./base.js";
import { GhostModel } from "../engine/ghost.js";
import * as G from "../engine/geometry.js";

/** Direction of the upper arm in the horizontal plane (deg): 0 = pointing
 *  straight ahead (reaching for the pulley), 90 = straight out to the side,
 *  > 90 = elbow behind the shoulder line. 3D; without world landmarks the lateral
 *  part is recovered from the foreshortening of the upper arm in the side view. */
export function horizontalAbduction(c, side = null) {
  if (c.ok3d()) {
    const v = c.vec3("shoulder", "elbow", side);
    const out = (side || c.side) === "left" ? 1 : -1;       // lat3 runs right -> left
    return Math.atan2(out * G.dot3(v, c.lat3), G.dot3(v, c.fwd3)) * G.DEG;
  }
  const d = G.sub(c.P("elbow", side), c.P("shoulder", side));
  const L = c.segLen("shoulder", "elbow", side);
  const lat = Math.sqrt(Math.max(L * L - G.dot(d, d), 0));
  return Math.atan2(lat, d[0] * c.facing) * G.DEG;
}

const IDEAL_ABD = [9.2, 95.7];      // ideal horizontal abduction (deg) at progress 0 / 1

/** Ideal upper arm / forearm directions at `progress` as unit vectors in body
 *  axes [forward, up, outward]. `progress` is the rep progress of the excursion,
 *  i.e. of the horizontal abduction: the arm reaches for the pulley at 0; at 1
 *  the elbow sits just behind the shoulder line, flared straight out to the
 *  side, and the forearm is upright (the rotation comes late in the pull: it
 *  follows the elbow's travel toward the shoulder line, not the angle). */
export function idealArm(progress) {
  const q = G.clamp(Number.isFinite(progress) ? progress : 0, 0, 1);
  const h = (IDEAL_ABD[0] + (IDEAL_ABD[1] - IDEAL_ABD[0]) * q) / G.DEG;
  const u = 0.12 * (1 - q);                    // slightly above the shoulder line while reaching
  const k = Math.sqrt(1 - u * u);
  const upper = [k * Math.cos(h), u, k * Math.sin(h)];
  const travel = G.clamp((0.98 - upper[0]) / 1.08, 0, 1);       // fore-aft elbow travel 0..1
  const a = (84 - 80 * travel ** 1.5) / G.DEG; // forearm from vertical
  return [upper, [Math.sin(a), Math.cos(a), 0]];
}

/** Ideal elbow / wrist in a pure side view (image px): the sagittal projection
 *  of idealArm(). */
export function ghostArm(shoulder, progress, lu, lf, facing) {
  const [upper, fore] = idealArm(progress);
  const elbow = [shoulder[0] + facing * upper[0] * lu, shoulder[1] - upper[1] * lu];
  const wrist = [elbow[0] + facing * fore[0] * lf, elbow[1] - fore[1] * lf];
  return [elbow, wrist];
}

export default defineExercise({
  key: "face_pull",

  metricFns: {
    // elbow height relative to the shoulder line (cm, + = above the shoulder): vertical
    elbow_height: (c) => c.upCm("shoulder", "elbow"),
    // forearm (elbow -> wrist) from straight up: 0 = upright, + = wrist in front of the elbow
    ext_rot: (c) => c.incline("elbow", "wrist"),
    // fore-aft elbow position relative to the shoulder (cm, + = in front);
    // declared views ["side", "oblique"]: from the front it is the depth axis
    elbow_pull: (c) => c.aheadCm("shoulder", "elbow"),
    torso: (c) => trunkLean(c),
    // trunk lean relative to the start posture (deg, - = leaning back)
    swing: (c) => c.relativeToBaseline("face_pull:swing", trunkLean(c)),
  },

  // elbows travel from in front of the shoulders out to the sides (deg)
  excursion(c) { return horizontalAbduction(c); },

  // Trunk / neck from the spec keyframes; the arm is the ideal 3D arm (elbow
  // flaring out to the side, which the sagittal keyframe model cannot express)
  // projected into the picture for the current camera position.
  ghostLines(c, ghost, t, progress) {
    const ideal = this.ghostAngles(c, t, progress);
    if (!(ghost.has3d && c.w[t])) {
      if (!this.ghostViews.includes(c.view)) return null;
      const pos = ghost.pose(t, ideal);
      const [elbow, wrist] = ghostArm(pos.shoulder, progress, ghost.lengths.upper_arm, ghost.lengths.forearm, ghost.facing);
      pos.elbow = elbow;
      pos.wrist = wrist;
      return GhostModel.lines(pos);
    }
    const [upper, fore] = idealArm(progress);
    const fwd = c.fwd3, lat = c.lat3;
    const sides = ghost.bothSides ? ["left", "right"] : [c.side];
    const lines = [], poses = {};
    for (const s of sides) {
      const pos = ghost.pose(t, ideal, s);
      const out = s === "left" ? 1 : -1;
      // body axes -> image: forward / outward seen through the image x, y axes; up = -y
      const img = (d, L) => [L * (d[0] * fwd[0] + out * d[2] * lat[0]), L * (d[0] * fwd[1] - d[1] + out * d[2] * lat[1])];
      pos.elbow = G.add(pos.shoulder, img(upper, ghost._len[s].upper_arm));
      pos.wrist = G.add(pos.elbow, img(fore, ghost._len[s].forearm));
      poses[s] = pos;
      lines.push(...GhostModel.lines(pos));
    }
    if (poses.left && poses.right) for (const n of ["shoulder", "hip"]) lines.push([poses.left[n], poses.right[n]]);
    return lines;
  },
});
