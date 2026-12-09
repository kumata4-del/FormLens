// Back extension on a 45-degree / horizontal hyperextension bench (side view) -
// counterpart of formlens/exercises/back_extension.py.
// Spec-driven: thresholds, deductions, messages, variants and ghost keyframes
// come from specs/ (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// The legs are fixed on the bench and the torso hinges at the hip, so every
// angle is measured relative to the leg line (the bench angle cancels out). The
// athlete is face-down: the sign of flexion comes from the trunk's own anterior
// side (c.anterior3 in 3D, c.backNormal in the 2D fallback), not from the facing
// direction, which is ill-defined for a prone body. All angles come from the 3D
// world landmarks, so they read the same from any camera position; only the
// lumbar silhouette needs the side view.
import { theta } from "./common.js";
import { defineExercise } from "./base.js";
import { interpKeyframes } from "../engine/ghost.js";
import { UP3 } from "../engine/context.js";
import * as G from "../engine/geometry.js";

const TOP_PAD_S = 0.4;        // the lockout of a rep extends a little past its end frame
const TOP_ZONE_DEG = 20.0;    // "at the top": hip within this many degrees of the leg line
const HORIZONTAL_DEG = 67.5;

/** Signed hip angle between the leg line (knee -> hip) and the trunk
 *  (hip -> shoulder), deg: 0 = body in one line, + = hinged forward,
 *  - = extended past the leg line (hyperextension). */
function hipFlexion(c) {
  if (c.ok3d()) {
    const leg = c.vec3("knee", "hip");
    const tr = G.unit3(c.vec3("hip", "shoulder"));
    return Math.atan2(-G.dot3(leg, c.anterior3()), G.dot3(leg, tr)) * G.DEG;
  }
  const uLeg = G.unit(G.sub(c.P("hip"), c.P("knee")));
  const uTr = G.unit(G.sub(c.P("shoulder"), c.P("hip")));
  return Math.atan2(G.dot(uLeg, c.backNormal()), G.dot(uLeg, uTr)) * G.DEG;
}

/** Head-to-hip line: angle of the neck (shoulder -> ear) against the trunk,
 *  relative to the start posture (deg, + = curling forward, - = craning back). */
function spineLine(c) {
  let a;
  if (c.ok3d()) {
    const nk = c.vec3("shoulder", "ear");
    const tr = G.unit3(c.vec3("hip", "shoulder"));
    a = Math.atan2(G.dot3(nk, c.anterior3()), G.dot3(nk, tr)) * G.DEG;
  } else {
    const uTr = G.unit(G.sub(c.P("shoulder"), c.P("hip")));
    const uNk = G.unit(G.sub(c.P("ear"), c.P("shoulder")));
    a = Math.atan2(-G.dot(uNk, c.backNormal()), G.dot(uNk, uTr)) * G.DEG;
  }
  return c.relativeToBaseline("back_extension:spine_line", a);
}

/** Aggregate a metric over the lockout that belongs to this rep: frames from the
 *  bottom of the rep to just past its end in which the body is back within
 *  TOP_ZONE_DEG of the leg line (the whole way up if it never is). */
function top(ctx, key, rep, agg) {
  const a = rep.turn, b = Math.min(ctx.T, rep.end + Math.trunc(TOP_PAD_S * ctx.fps));
  const s = ctx.series[key] || [], hip = ctx.series.hip || [];
  const all = [], zone = [];
  for (let t = a; t < b; t++) {
    const v = s[t];
    if (!Number.isFinite(v)) continue;
    all.push(v);
    if (hip[t] < TOP_ZONE_DEG) zone.push(v);
  }
  const v = zone.length ? zone : all;
  return v.length ? agg(v) : NaN;
}

/** Leg line (knee -> hip) from vertical, folded to 0..90 (90 = horizontal bench);
 *  median over the recorded history. */
function isHorizontal(ctx) {
  const inc = [];
  for (let t = 0; t < ctx.T; t++) {
    const a = Math.abs(ctx.incline("knee", "hip", null, t));
    inc.push(a > 90 ? 180 - a : a);
  }
  return G.median(inc, 45.0) > HORIZONTAL_DEG;
}

export default defineExercise({
  key: "back_extension",

  metricFns: {
    hip: hipFlexion,
    hyper: (c) => -hipFlexion(c),      // extension past the leg line (deg, + = hyperextended)
    spine_line: spineLine,
  },
  featureFns: {
    over_ext: (ctx, rep) => top(ctx, "hyper", rep, G.maxOf),
    // lumbar silhouette: the rule is declared views ["side"] in the spec
    arch: (ctx, rep) => top(ctx, "low_back", rep, G.minOf),
  },
  variantFns: { horizontal: isHorizontal },

  excursion(c) { return hipFlexion(c); },

  // The spec keyframes describe the hinge on a nominal bench (trunk at progress
  // 0 = leg line). Here the same hip flexion is applied to the athlete's real leg
  // line, toward the athlete's anterior side. With 3D landmarks the result is a
  // sagittal angle the ghost projects for the current camera position.
  ghostAngles(c, t, progress) {
    const a = interpKeyframes(this.ghostKeyframes, progress);
    if (!("trunk" in a) || !this.ghostKeyframes.length) return a;
    const flex = a.trunk - this.ghostKeyframes[0][1].trunk;
    let trunk;
    if (c.ok3d(t)) {
      const leg = c.incline("knee", "hip", null, t);
      const tr = c.incline("hip", "shoulder", null, t) / G.DEG;
      // direction in which the sagittal angle grows, at the trunk: is it the anterior side?
      const grow = G.add3(G.mul3(c.fwd3, Math.cos(tr)), G.mul3(UP3, -Math.sin(tr)));
      const k = G.dot3(c.anterior3(t), grow) >= 0 ? 1 : -1;
      trunk = leg + k * flex;
    } else {
      const hip = c.P("hip", null, t), knee = c.P("knee", null, t), sh = c.P("shoulder", null, t);
      const uLeg = G.unit(G.sub(hip, knee)), uTr = G.unit(G.sub(sh, hip));
      const k = G.dot(c.backNormal(null, t), G.perp(uTr)) >= 0 ? 1 : -1;
      const r = -k * flex / G.DEG;                 // rotate away from the back
      const d = G.add(G.mul(uLeg, Math.cos(r)), G.mul(G.perp(uLeg), Math.sin(r)));
      trunk = theta(c, d);
    }
    if (!Number.isFinite(trunk)) return {};
    const out = { ...a, trunk };
    if ("neck" in a) out.neck = trunk + (a.neck - a.trunk);
    return out;
  },
});
