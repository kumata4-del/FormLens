// Incline press, barbell or dumbbell (side view) - counterpart of
// formlens/exercises/chest_incline_press.py.
// Spec-driven: thresholds, deductions, messages and variants come from the
// shared spec (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// Everything is measured on the 3D body, so the camera may stand anywhere: the
// trunk line is parallel to the back pad (its angle to the horizontal = bench
// angle); the forearm must stay vertical to the floor (its inclination within
// the sagittal plane, signed toward the head); elbow flare = the 3D angle
// between the upper arm and the trunk axis; depth = the elbow's distance behind
// the trunk line; heights are vertical image travel. Only the elbow's position
// under the wrist *along the body* (elbow_x, a wobble of a few centimetres)
// needs the side or an oblique view: from the head or foot end it lies on the
// camera's depth axis. Without 3D landmarks the side-view image formulas are
// used (2D fallback).
import * as G from "../engine/geometry.js";
import { UP3 } from "../engine/context.js";
import { riseCm, yDownCm } from "./common.js";
import { armGhostLines, forearmTilt, smooth1d, towardHead } from "./press.js";
import { defineExercise } from "./base.js";

export { smooth1d };

const LOW_INCLINE_DEG = 24.0;

/** Trunk (= back pad) angle above the horizontal (deg). */
const benchAngle = (c) => c.elevation("hip", "shoulder");

/** Elbow behind the hip-shoulder line (cm, + = deeper than the trunk line). */
const elbowDepth = (c) => c.offsetFromTrunk("elbow");

/** Angle between the upper arm and the trunk axis (deg): 45-70 = tucked,
 *  90 = elbows level with the shoulders. */
function elbowFlare(c) {
  if (c.ok3d()) return c.angleBetween("shoulder", "hip", "shoulder", "elbow");
  // 2D (side view): the along-trunk component of the foreshortened upper arm
  // and its true length (seen at lockout, where the arm is vertical)
  const sh = c.P("shoulder");
  const u = G.unit(G.sub(c.P("hip"), sh));
  const along = G.dot(G.sub(c.P("elbow"), sh), u);
  const L = Math.max(c.segLen("shoulder", "elbow"), 1.0);
  return Math.acos(G.clamp(along / L, -1, 1)) * G.DEG;
}

/** Elbow position under the wrist along the body (cm, + = toward the head).
 *  Fore-aft quantity: side / oblique views. */
const elbowX = (c) => c.aheadCm("wrist", "elbow") * towardHead(c);

/** Peak-to-peak (p97 - p3) of the 1.5-5 Hz band of a signal: fast smoothing
 *  (0.2 s) minus slow smoothing (0.8 s). */
export function wobbleRange(values, fps) {
  const x = G.finite(values);
  if (x.length < 7) return NaN;
  const fast = smooth1d(x, fps, 0.2), slow = smooth1d(x, fps, 0.8);
  const r = fast.map((v, i) => v - slow[i]);
  return G.percentile(r, 97) - G.percentile(r, 3);
}

const elbowWobble = (ctx, rep) => wobbleRange((ctx.series.elbow_x || []).slice(rep.start, rep.end), ctx.fps);

export default defineExercise({
  key: "incline_press",

  metricFns: {
    bench: benchAngle,
    forearm: (c) => forearmTilt(c),
    elbow_depth: elbowDepth,
    elbow_flare: elbowFlare,
    elbow_x: elbowX,
    hip_lift: (c) => riseCm(c, "hip"),
  },
  featureFns: { elbow_wobble: elbowWobble },
  // Python: median of the bench angle over the whole clip
  variantFns: { low_incline: (ctx) => G.median(ctx.series.bench || [], 90.0) < LOW_INCLINE_DEG },

  excursion(c) { return yDownCm(c, "wrist"); },

  /** Ideal arm path: lockout straight above the shoulder -> elbow tucked
   *  (60 deg to the trunk) a little behind the trunk line, forearm vertical. */
  ghostLines(c, ghost, t, progress) {
    const p = G.clamp(Number.isFinite(progress) ? progress : 0, 0, 1);
    if (ghost.has3d && c.w[t]) {
      const tr = c.vec3("hip", "shoulder", null, t);
      const n = G.norm3(tr);
      const back = G.mul3(c.anterior3(t), -1);
      if (!(n > 1e-6) || !G.ok3(back)) return null;
      const feet = G.mul3(tr, -1 / n);
      const upper = G.add3(G.mul3(UP3, 1 - p), G.mul3(G.add3(G.mul3(feet, 0.5), G.mul3(back, 0.2)), p));
      return armGhostLines(c, ghost, t, (Lu, Lf) => [G.mul3(upper, Lu), G.mul3(UP3, Lf)]);
    }
    const sh = c.P("shoulder", null, t), hip = c.P("hip", null, t);
    if (!G.ok(sh) || !G.ok(hip)) return null;
    const nb = c.backNormal(null, t);
    if (!G.ok(nb)) return null;
    const u = G.unit(G.sub(hip, sh));
    const Lu = ghost.lengths.upper_arm || 0, Lf = ghost.lengths.forearm || 0;
    const btm = G.mul(G.add(G.mul(u, 0.5), G.mul(nb, 0.2)), Lu * p);
    const elbow = G.add(G.add(sh, [0, -Lu * (1 - p)]), btm);
    const wrist = G.add(elbow, [0, -Lf]);
    return [[hip, sh], [sh, elbow], [elbow, wrist]];
  },
});
