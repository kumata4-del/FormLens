// Upright row (front view, both arms) - counterpart of formlens/exercises/shoulders_upright_row.py.
// Spec-driven: thresholds, deductions, messages and variants come from
// specs/parts/shoulders.json (specs.generated.js); this file only supplies the
// measuring functions and the ghost.
//
// Camera position: the elbow elevation is the inclination of the 3D upper arm
// within the frontal plane (what a front view shows directly), the grip width is
// the 3D left-right distance of the hands, the bar height / elbow-over-wrist
// checks are vertical distances - all read the same from the side. Only the left /
// right comparisons (elbow height difference, lateral trunk sway) need a view
// across the body and are skipped in a side view.
import { shrugCm, yUpCm } from "./common.js";
import { defineExercise } from "./base.js";
import { DOWN3, hipBounce, imgVec, lin3, out3, trunkTilt } from "./shoulders_side_raise.js";
import { UP3 } from "../engine/context.js";
import * as G from "../engine/geometry.js";

/** Upper arm from straight down within the frontal plane (deg): 0 = hanging,
 *  90 = elbow on the shoulder line, > 90 = elbow above the shoulder. The 3D upper
 *  arm is projected onto the athlete's frontal plane (lateral / vertical axes) -
 *  exactly the angle a camera in front sees, whatever the elbows flare forward -
 *  so it does not change with the camera position. */
function elbowElevation(c, side) {
  if (c.ok3d()) {
    const v = c.vec3("shoulder", "elbow", side);
    return Math.atan2(Math.abs(G.dot3(v, c.lat3)), -G.dot3(v, UP3)) * G.DEG;
  }
  const d = G.sub(c.P("elbow", side), c.P("shoulder", side));
  return Math.atan2(Math.abs(d[0]), d[1]) * G.DEG;
}

const armMean = (c) => 0.5 * (elbowElevation(c, "left") + elbowElevation(c, "right"));
const armDiff = (c) => Math.abs(elbowElevation(c, "left") - elbowElevation(c, "right"));

/** Elbow height above the wrist (cm), the lower of the two sides (np.fmin). */
function elbowOverWrist(c) {
  const l = c.upCm("wrist", "elbow", "left");
  const r = c.upCm("wrist", "elbow", "right");
  if (!Number.isFinite(l)) return r;
  if (!Number.isFinite(r)) return l;
  return Math.min(l, r);
}

/** Grip width / shoulder width (medians over the recorded history): left-right
 *  distance of the hands over that of the shoulders (3D lateral axis; image x
 *  without 3D). */
function gripRatio(ctx) {
  const gw = [], sw = [];
  for (let t = 0; t < ctx.T; t++) {
    gw.push(Math.abs(ctx.lateralCm("wrist", "wrist", "right", "left", t)));
    sw.push(Math.abs(ctx.lateralCm("shoulder", "shoulder", "right", "left", t)));
  }
  const g = G.median(gw), s = G.median(sw);
  return Number.isFinite(g) && Number.isFinite(s) && s > 1.0 ? g / s : NaN;
}

function isWideGrip(ctx) {
  const r = gripRatio(ctx);
  return Number.isFinite(r) && r > 1.3;
}

export default defineExercise({
  key: "upright_row",

  metricFns: {
    arm: armMean,
    elbow_wrist: elbowOverWrist,
    shrug: (c) => shrugCm(c, true),
    arm_diff: armDiff,
    tilt: (c) => trunkTilt(c, "upright_row:tilt"),
  },
  featureFns: { bounce: hipBounce },
  variantFns: { wide_grip: isWideGrip },

  excursion(c) { return yUpCm(c, "wrist"); },     // bar height (mid-wrist in frontal views)

  strobeTracks(c) {
    if (c.view === "front" || c.view === "back") return [c.P("wrist", "left"), c.P("wrist", "right")];
    return [c.P("wrist")];
  },

  /** Ideal: elbows travel up and out to the shoulder line, hands stay on the
   *  athlete's bar path below the elbows. The upper arm keeps the athlete's own
   *  forward flare; with 3D landmarks the frontal-plane movement is projected
   *  for the current camera position. */
  ghostLines(c, ghost, t, progress) {
    const p = Number.isFinite(progress) ? G.clamp(progress, 0, 1) : 0;
    const a = (10 + (85 - 10) * p) / G.DEG;
    const hip = c.mid("hip", t);
    if (ghost.has3d && c.ok3d(t)) {
      const lines = [[hip, G.add(hip, [0, -0.5 * (ghost._len.left.trunk + ghost._len.right.trunk)])]];
      for (const side of ["left", "right"]) {
        const sh = c.P("shoulder", side, t);
        const u = c.vec3("shoulder", "elbow", side, t);
        const n = G.norm3(u);
        const uf = n > 1e-6 ? G.clamp(G.dot3(u, c.fwd3) / n, -0.9, 0.9) : 0;
        const k = Math.sqrt(1 - uf * uf);
        const d = G.add3(lin3(k * Math.sin(a), out3(c, side), k * Math.cos(a), DOWN3), G.mul3(c.fwd3, uf));
        const el = G.add(sh, G.mul(imgVec(d), ghost._len[side].upper_arm));
        const wr = [c.P("wrist", side, t)[0], el[1] + ghost._len[side].forearm * (0.9 - 0.65 * p)];
        lines.push([sh, el], [el, wr]);
      }
      lines.push([c.P("shoulder", "left", t), c.P("shoulder", "right", t)]);
      return lines;
    }
    if (!this.ghostViews.includes(c.view)) return null;
    const midSh = c.mid("shoulder", t);
    const lines = [[hip, G.add(hip, [0, -c.segLen("hip", "shoulder")])]];
    for (const side of ["left", "right"]) {
      const sh = c.P("shoulder", side, t);
      const out = Math.sign(sh[0] - midSh[0]) || (side === "left" ? 1 : -1);
      const r = G.dist(c.P("elbow", side, t), sh);
      const el = G.add(sh, G.mul([out * Math.sin(a), Math.cos(a)], r));
      const lf = c.segLen("elbow", "wrist", side);
      const wr = [c.P("wrist", side, t)[0], el[1] + lf * (0.9 - 0.65 * p)];
      lines.push([sh, el], [el, wr]);
    }
    lines.push([c.P("shoulder", "left", t), c.P("shoulder", "right", t)]);
    return lines;
  },
});
