// Lunge - back (reverse) / front (forward), from any camera position -
// counterpart of formlens/exercises/legs_lunge.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// The front and the rear leg are identified on every frame (alternating legs
// work) from the 3D fore-aft position of the two feet, and every angle is a 3D
// joint / segment angle of that leg, so no measurement depends on which side
// faces the camera or on where the camera stands. View-limited are only the
// knee-in offset (a left-right distance: not from the pure side view) and the
// back / front classification (which foot travels over the floor is not
// visible along the camera axis: a frontal clip is always called a back lunge).
import { rangeInRep } from "./common.js";
import { defineExercise } from "./base.js";
import { kneeInCm as legKneeInCm } from "./legs_bulgarian.js";
import { GhostModel } from "../engine/ghost.js";
import * as G from "../engine/geometry.js";

const FRONTAL = ["front", "back"];
const SPLIT_CM = 15.0;          // feet farther apart than this (fore-aft): a split stance

/** How far the left foot is ahead of the right one (cm). 3D: the two ankles
 *  along the athlete's forward axis (world landmarks) - the same from every
 *  camera position. Without 3D: image x along the facing direction in a
 *  sagittal view; in a frontal view the front foot is the lower one. */
function leadCm(c, t = c.t) {
  if (c.ok3d(t)) return c.mToCm(G.dot3(G.sub3(c.W("ankle", "left", t), c.W("ankle", "right", t)), c.fwd3));
  const la = c.P("ankle", "left", t), ra = c.P("ankle", "right", t);
  return c.cm(FRONTAL.includes(c.view) ? la[1] - ra[1] : (la[0] - ra[0]) * c.facing);
}
/** Minimum fore-aft foot distance that counts as a split stance (the 2D
 *  frontal cue - one foot lower in the image - is a much smaller number). */
const splitCm = (c, t = c.t) => (!c.ok3d(t) && FRONTAL.includes(c.view) ? 4.0 : SPLIT_CM);

const frontSide = (c) => (leadCm(c) >= 0 ? "left" : "right");
const rearSide = (c) => (leadCm(c) >= 0 ? "right" : "left");

const hipYCm = (c) => c.cm(c.mid("hip")[1]);

/** Forward lunge when the front foot is the one that travels (the rear foot
 *  stays planted); a reverse lunge steps the rear foot back. Looked at from up
 *  to 1 s before each rep (the step precedes the descent).
 *
 *  Travel over the floor is an image measurement (the world landmarks are
 *  hip-centred and cannot tell which foot moved): both feet are scaled alike at
 *  any oblique angle, so the comparison holds from the side and obliquely; from
 *  the front / back the feet travel along the camera axis. */
function isFrontLunge(ctx) {
  if (FRONTAL.includes(ctx.view)) return false;
  const travel = (x) => G.percentile(x, 97, 0.0) - G.percentile(x, 3, 0.0);
  let votes = 0, n = 0, prevEnd = 0;
  for (const r of ctx.reps) {
    const lo = Math.min(Math.max(prevEnd, r.start - Math.round(1.0 * ctx.fps), 0), r.start);
    prevEnd = r.end;
    const xl = [], xr = [], ld = [];
    for (let t = lo; t <= Math.min(r.turn, ctx.T - 1); t++) {
      xl.push(ctx.P("ankle", "left", t)[0]);
      xr.push(ctx.P("ankle", "right", t)[0]);
    }
    for (let t = Math.max(lo, r.turn - 2); t < Math.min(ctx.T, r.turn + 3); t++) ld.push(leadCm(ctx, t));
    const leftFront = G.median(ld, 0.0) >= 0;
    if ((travel(xl) > travel(xr)) === leftFront) votes++;
    n++;
  }
  return n > 0 && votes * 2 > n;
}

export default defineExercise({
  key: "lunge",

  metricFns: {
    front_knee: (c) => c.angle("hip", "knee", "ankle", frontSide(c)),
    rear_knee: (c) => c.angle("hip", "knee", "ankle", rearSide(c)),
    // forward lean of the trunk (mid hip -> mid shoulder), deg from vertical
    torso: (c) => c.incline("hip", "shoulder"),
    // forward inclination of the front shank (deg from vertical)
    shin: (c) => c.incline("ankle", "knee", frontSide(c)),
    hip_drop: (c) => c.relativeToBaseline("lunge:hip_drop", hipYCm(c)),
    // valgus of the front knee: left-right offset toward the mid-line from the hip-ankle line (cm)
    knee_in: (c) => legKneeInCm(c, frontSide(c)),
  },
  featureFns: { sway: (ctx, rep) => rangeInRep(ctx, ctx.series.torso, rep) },
  variantFns: { front: isFrontLunge },

  /** Python picks the front leg of the deepest frames of the whole clip. Live,
   *  the side is fixed when the first rep starts: the front leg of a split
   *  stance taken before that, otherwise the default (camera side). Only the
   *  fallback side of the ghost depends on it. */
  selectSide(c) {
    const m = c.clipMedian("lunge:lead", leadCm(c));
    if (!Number.isFinite(m) || Math.abs(m) < splitCm(c)) return null;
    return m >= 0 ? "left" : "right";
  },

  excursion(c) { return hipYCm(c); },

  /** The keyframes model the front leg: the ghost stands on whichever leg is
   *  in front at this frame (alternating legs), one chain only. */
  ghostLines(c, ghost, t, progress) {
    if (!ghost.has3d && !this.ghostViews.includes(c.view)) return null;
    const ideal = this.ghostAngles(c, t, progress);
    if (!ideal || !Object.keys(ideal).length) return null;
    const ld = leadCm(c, t);
    let side = c.side;
    if (Number.isFinite(ld) && Math.abs(ld) > splitCm(c, t)) side = ld >= 0 ? "left" : "right";
    return GhostModel.lines(ghost.pose(t, ideal, side));
  },
});
