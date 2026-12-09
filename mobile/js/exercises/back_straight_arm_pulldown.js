// Straight-arm pulldown (cable, standing, side view) - counterpart of
// formlens/exercises/back_straight_arm_pulldown.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
import { padded, rangeInRep, trunkLean } from "./common.js";
import { defineExercise } from "./base.js";
import { interpKeyframes } from "../engine/ghost.js";
import * as G from "../engine/geometry.js";

/** Hip-shoulder-elbow angle (deg): ~150 arms overhead, ~10 arms at the thighs. */
const shoulderAngle = (c) => c.angle("hip", "shoulder", "elbow");

export default defineExercise({
  key: "straight_arm_pulldown",

  metricFns: {
    elbow: (c) => c.angle("shoulder", "elbow", "wrist"),
    shoulder: shoulderAngle,
    torso: (c) => trunkLean(c),
    // trunk lean relative to the start posture (deg, + = folding further forward)
    swing: (c) => c.relativeToBaseline("straight_arm_pulldown:swing", trunkLean(c)),
  },
  featureFns: {
    elbow_fix: (ctx, rep) => rangeInRep(ctx, ctx.series.elbow, rep),
    sway: (ctx, rep) => rangeInRep(ctx, ctx.series.torso, rep),
    // the stretched position sits at the rep boundaries -> look a little beyond them
    rom_top: (ctx, rep) => padded(ctx, "shoulder", rep, 0.3, G.maxOf),
  },

  excursion(c) { return 180.0 - shoulderAngle(c); },

  // Spec keyframes are written for the nominal trunk lean they list; the ghost
  // keeps the athlete's own start lean (any lean inside the good band is fine)
  // and the finish follows it, arms along the body.
  // Python takes the median over the start frames of every rep; live it is the
  // running start-posture baseline.
  ghostAngles(c, t, progress) {
    const a = interpKeyframes(this.ghostKeyframes, progress);
    const own = c.baseline("straight_arm_pulldown:ghost:trunk", c.incline("hip", "shoulder", null, t));
    if (!Number.isFinite(own) || !("trunk" in a)) return a;
    const shift = own - a.trunk;
    const q = G.clamp(Number.isFinite(progress) ? progress : 0, 0, 1);
    const out = { ...a, trunk: own };
    for (const seg of ["upper_arm", "forearm"]) if (seg in out) out[seg] += shift * q;
    if ("neck" in out) out.neck += shift;
    return out;
  },
});
