// Chest fly: dumbbell fly (lying) / cable fly (standing), front or
// front-oblique view - counterpart of formlens/exercises/chest_fly.py.
// Spec-driven: thresholds, deductions, messages and variants come from the
// shared spec (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// Everything is measured on the 3D body (world landmarks), in the frame of the
// shoulder girdle, so the camera may stand anywhere:
//   girdle axis   the line through both shoulders (right -> left), per frame
//   closed dir    the vertical, made perpendicular to that line: straight *up*
//                 when lying (the dumbbells meet above the chest), straight
//                 *down* when standing (arms hanging)
//   arm opening   upper arm vs the closed direction within the vertical plane
//                 through the shoulder line (0 = closed, 90 = level with the
//                 shoulders, > 90 = beyond). Counted only while the upper arm
//                 lies near that plane (>= 60 % of its length).
//   elbow angle   the 3D joint angle
//   shoulder tilt elevation of the shoulder line vs the start posture - a left /
//                 right height difference, which needs both shoulders in view
//                 (front / back / oblique)
// Lying vs standing is the inclination of the 3D trunk axis.
// Rep = open (eccentric, stretch) then close (concentric), for both variants.
// Without 3D landmarks the image formulas are used (2D fallback: frontal views
// only; there the elbow angle falls back on the projected reach when a segment
// points at the camera).
import * as G from "../engine/geometry.js";
import { UP3 } from "../engine/context.js";
import { rangeInRep } from "./common.js";
import { defineExercise } from "./base.js";

const PIVOT_K = 1.0;       // excursion pivot: this many shoulder widths behind the closed direction
const GATE_OPEN = 0.6;     // upper arm must show >= 60 % of its length for the opening angle to count
const LYING_DEG = 40.0;    // trunk axis further than this from the vertical = lying on a bench
const REFRESH = 15;        // frames between live re-estimates of the clip statistics

// vectors of either dimension (image px / world metres)
const dotN = (a, b) => a.reduce((s, v, i) => s + v * b[i], 0);
const subN = (a, b) => a.map((v, i) => v - b[i]);
const addN = (a, b) => a.map((v, i) => v + b[i]);
const mulN = (a, k) => a.map((v) => v * k);
const normN = (a) => Math.sqrt(dotN(a, a));

// Python takes segment lengths (p90) and the lying / standing decision over
// the whole clip. LiveContext.segLen is frozen when the first rep starts - for
// a cable fly that is before the arms were ever seen at full length - so the
// statistics are kept here on the whole history instead: refreshed every
// REFRESH frames for the HUD / ghost, and recomputed on demand (fresh = true)
// when a rep is scored (the final pass re-scores every rep on the whole set).
const stats = new WeakMap();
function statsOf(c) {
  let s = stats.get(c);
  if (!s) stats.set(c, (s = { len: {}, lying: null }));
  return s;
}
const stale = (c, e, fresh) => !e || (e.T !== c.T && (fresh || c.T - e.T >= REFRESH || e.T > c.T));

/** p90 length (px) of segment a-b over the whole history (Context.seg_len). */
export function histLen(c, a, b, side = null, fresh = false) {
  const s = statsOf(c), k = `${a}|${b}|${side || c.side}`;
  if (stale(c, s.len[k], fresh)) {
    const L = [];
    for (let t = 0; t < c.T; t++) L.push(G.dist(c.P(a, side, t), c.P(b, side, t)));
    s.len[k] = { T: c.T, v: G.percentile(L, 90, 1.0) };
  }
  return s.len[k].v;
}

// ---- shoulder girdle frame --------------------------------------------------------

/** 2D girdle at frame t: mid shoulder, axis right->left shoulder,
 *  perpendicular pointing image-down, width (px). */
function girdle(c, t = c.t) {
  const sl = c.P("shoulder", "left", t), sr = c.P("shoulder", "right", t);
  const d = G.sub(sl, sr), w = G.norm(d);
  const ax = G.mul(d, 1 / Math.max(w, 1e-9));
  let perp = [-ax[1], ax[0]];
  if (perp[1] < 0) perp = G.mul(perp, -1);
  return { ms: G.mid(sl, sr), ax, perp, w };
}

/** 3D girdle at frame t: mid shoulder (m), unit axis right->left shoulder,
 *  unit vertical perpendicular to it pointing up, shoulder width (m). */
function girdle3(c, t = c.t) {
  const sl = c.W("shoulder", "left", t), sr = c.W("shoulder", "right", t);
  const d = G.sub3(sl, sr), w = G.norm3(d);
  const ax = G.mul3(d, 1 / w);
  const up = G.unit3(G.sub3(UP3, G.mul3(ax, G.dot3(ax, UP3))));
  return { ms: G.mid3(sl, sr), ax, up, w };
}

/** Lying on a bench (dumbbell fly) vs standing (cable fly): the 3D trunk axis
 *  is far from the vertical. 2D: seen from the foot end the trunk is
 *  foreshortened to less than 0.8 shoulder widths; from an oblique position it
 *  is far from vertical in the image. */
function isLying(c, fresh = false) {
  const s = statsOf(c);
  if (stale(c, s.lying, fresh)) {
    let v;
    if (c.has3d && c.fwd3) {
      const off = [];
      for (let t = 0; t < c.T; t++) if (c.w[t]) off.push(c.offVertical("hip", "shoulder", null, t));
      v = G.median(off, 90.0) > LYING_DEG;
    } else {
      const sw = [], trunk = [], tilt = [];
      for (let t = 0; t < c.T; t++) {
        const ms = c.mid("shoulder", t), mh = c.mid("hip", t), d = G.sub(ms, mh);
        sw.push(G.dist(c.P("shoulder", "left", t), c.P("shoulder", "right", t)));
        trunk.push(G.norm(d));
        tilt.push(Math.abs(Math.atan2(d[0], -d[1]) * G.DEG));
      }
      const w = G.median(sw), tr = G.median(trunk), ti = G.median(tilt, 0.0);
      v = !(Number.isFinite(w) && Number.isFinite(tr) && w > 0) ? true : (tr / w < 0.8 || ti > 50.0);
    }
    s.lying = { T: c.T, v };
  }
  return s.lying.v;
}

/** Measuring frame at frame t: d3 (world metres) or the image (px).
 *  ms mid shoulder, ax girdle axis, ref closed direction (arms together), w width. */
function frameAt(c, t = c.t) {
  const lying = isLying(c);
  if (c.ok3d(t)) {
    const g = girdle3(c, t);
    return { d3: true, ms: g.ms, ax: g.ax, ref: lying ? g.up : G.mul3(g.up, -1), w: g.w };
  }
  const g = girdle(c, t);
  return { d3: false, ms: g.ms, ax: g.ax, ref: lying ? G.mul(g.perp, -1) : g.perp, w: g.w };
}
const outDir = (f, side) => (side === "left" ? f.ax : mulN(f.ax, -1));
const pt = (c, f, name, side, t) => (f.d3 ? c.W(name, side, t) : c.P(name, side, t));

/** Upper arm vs the closed direction within the vertical plane through the
 *  shoulder line (deg). */
function armOpen(c, side, t = c.t) {
  const f = frameAt(c, t);
  const ua = subN(pt(c, f, "elbow", side, t), pt(c, f, "shoulder", side, t));
  return Math.atan2(dotN(ua, outDir(f, side)), dotN(ua, f.ref)) * G.DEG;
}

const armOpenMean = (c) => 0.5 * (armOpen(c, "left") + armOpen(c, "right"));
const armDiff = (c) => Math.abs(armOpen(c, "left") - armOpen(c, "right"));
const elbowMean = (c) => 0.5 * (c.angle("shoulder", "elbow", "wrist", "left") + c.angle("shoulder", "elbow", "wrist", "right"));

/** Tilt of the shoulder line relative to the start posture (deg, + = the
 *  athlete's left shoulder lower). Left / right height difference: front /
 *  back / oblique views. */
function shoulderTilt(c) {
  let a;
  if (c.ok3d()) {
    const d = G.sub3(c.W("shoulder", "left"), c.W("shoulder", "right"));
    const up = G.dot3(d, UP3);
    a = Math.atan2(-up, Math.sqrt(Math.max(G.dot3(d, d) - up * up, 0)) + 1e-9) * G.DEG;
  } else {
    let { ax } = girdle(c);
    if (ax[0] < 0) ax = G.mul(ax, -1);
    a = Math.atan2(ax[1], ax[0]) * G.DEG;
  }
  return a - c.baseline("chest_fly:tilt", a);
}

/** Opening of the whole arm as an angle about a pivot placed PIVOT_K shoulder
 *  widths behind the closed direction (deg), within the vertical plane through
 *  the shoulder line: monotonic from hands together to arms wide and beyond,
 *  and well conditioned wherever the hands are. */
function handSpread(c, side) {
  const f = frameAt(c);
  const v = subN(pt(c, f, "wrist", side, c.t), subN(f.ms, mulN(f.ref, PIVOT_K * f.w)));
  return Math.atan2(dotN(v, outDir(f, side)), dotN(v, f.ref)) * G.DEG;
}

/** Angle at the shoulder between the upper arm and the line to the other
 *  shoulder (deg): ~90 with the arms together in front of the chest, ~180 with
 *  the arms wide. The joint movement of a fly (rep witness). */
function armVsGirdle(c, side, t = c.t) {
  const other = side === "left" ? "right" : "left";
  if (c.ok3d(t)) {
    return G.angle3(c.vec3("shoulder", "elbow", side, t), G.sub3(c.W("shoulder", other, t), c.W("shoulder", side, t)));
  }
  return G.jointAngle(c.P("elbow", side, t), c.P("shoulder", side, t), c.P("shoulder", other, t));
}

// ---- rule features ------------------------------------------------------------

/** Share of the upper arm that lies in the plane the opening is measured in:
 *  the vertical plane through the shoulder line (3D) / the image (2D, projected
 *  length relative to its in-plane p90 length). */
function shown(ctx, side, t) {
  const f = frameAt(ctx, t);
  if (f.d3) {
    const ua = ctx.vec3("shoulder", "elbow", side, t);
    return Math.hypot(G.dot3(ua, outDir(f, side)), G.dot3(ua, f.ref)) / G.norm3(ua);
  }
  return G.dist(ctx.P("shoulder", side, t), ctx.P("elbow", side, t)) / Math.max(histLen(ctx, "shoulder", "elbow", side, true), 1.0);
}

/** Largest opening of one arm in the rep, counted only while the upper arm
 *  lies near the plane of the measurement. Recomputed on the frames of the rep
 *  with the lying / standing decision of the whole history (as Python does). */
function peakOpen(ctx, rep, side) {
  isLying(ctx, true);
  let best = NaN;
  for (let t = rep.start; t < Math.min(rep.end, ctx.T); t++) {
    const a = armOpen(ctx, side, t);
    if (!Number.isFinite(a) || !(shown(ctx, side, t) >= GATE_OPEN)) continue;
    if (!(best >= a)) best = a;
  }
  return best;
}

const openPeak = (ctx, rep) => 0.5 * (peakOpen(ctx, rep, "left") + peakOpen(ctx, rep, "right"));
const symmetry = (ctx, rep) => Math.abs(peakOpen(ctx, rep, "left") - peakOpen(ctx, rep, "right"));

/** Elbow angle (deg): the 3D joint angle. 2D: the projected joint angle while
 *  both segments show >= 85 % of their length, the angle implied by the
 *  projected shoulder-wrist reach when one of them shows <= 60 %, a linear
 *  blend in between. */
function elbowTrue(ctx, side, t) {
  if (ctx.ok3d(t)) return ctx.angle("shoulder", "elbow", "wrist", side, t);
  const s = ctx.P("shoulder", side, t), e = ctx.P("elbow", side, t), w = ctx.P("wrist", side, t);
  const lu = Math.max(histLen(ctx, "shoulder", "elbow", side, true), 1.0);
  const lf = Math.max(histLen(ctx, "elbow", "wrist", side, true), 1.0);
  const flat = G.jointAngle(s, e, w);
  const reach = G.dist(s, w);
  const byReach = Math.acos(G.clamp((lu * lu + lf * lf - reach * reach) / (2 * lu * lf), -1, 1)) * G.DEG;
  const k = G.clamp((Math.min(G.dist(s, e) / lu, G.dist(e, w) / lf) - 0.6) / 0.25, 0.0, 1.0);
  return k * flat + (1 - k) * byReach;
}

/** Elbow angle at the stretched position (mean of both arms). */
function elbowBend(ctx, rep) {
  const v = [];
  for (let t = Math.max(0, rep.turn - 1); t < Math.min(ctx.T, rep.turn + 2); t++) {
    v.push(0.5 * (elbowTrue(ctx, "left", t) + elbowTrue(ctx, "right", t)));
  }
  return G.mean(v);
}

const elbowKeep = (ctx, rep) => rangeInRep(ctx, ctx.series.elbow, rep);

export default defineExercise({
  key: "chest_fly",

  metricFns: {
    arm_open: armOpenMean,
    arm_l: (c) => armOpen(c, "left"),
    arm_r: (c) => armOpen(c, "right"),
    arm_diff: armDiff,
    elbow: elbowMean,
    tilt: shoulderTilt,
  },
  featureFns: { elbow_keep: elbowKeep, elbow_bend: elbowBend, shoulder_open: openPeak, symmetry },
  variantFns: { cable: (ctx) => !isLying(ctx, true) },

  excursion(c) {
    const l = handSpread(c, "left"), r = handSpread(c, "right");
    if (!Number.isFinite(l)) return r;
    if (!Number.isFinite(r)) return l;
    return 0.5 * (l + r);
  },

  /** Rep witness (spec rep_angle: elbow - shoulder - other shoulder, both
   *  arms): the upper arm swings from in front of the chest out to the side. No
   *  angle between three joints of one side changes in a fly (the elbow is
   *  held, the arm stays square to the trunk). */
  repAngleAt(c, t = c.t) { return 0.5 * (armVsGirdle(c, "left", t) + armVsGirdle(c, "right", t)); },

  strobeTracks(c) { return [c.P("wrist", "left"), c.P("wrist", "right")]; },
  velocityTrack(c) { return c.P("wrist"); },

  /** Ideal fly in the vertical plane through the shoulder line: the arms open
   *  in an arc to the height of the shoulders with a fixed slight elbow bend.
   *  The 3D arc is drawn through the image axes, so it fits every camera
   *  position; in 2D it is the frontal picture. */
  ghostLines(c, ghost, t, progress) {
    const p = G.clamp(Number.isFinite(progress) ? progress : 0, 0, 1);
    const a = (8.0 + (90.0 - 8.0) * p) / G.DEG, fa = a - 22.0 / G.DEG;
    let ax, ref, len;
    if (ghost.has3d) {
      if (!c.w[t]) return null;
      const g = girdle3(c, t);
      ax = g.ax;
      ref = isLying(c) ? g.up : G.mul3(g.up, -1);
      len = (side, seg) => ghost._len[side][seg] || 0;
    } else {
      if (!this.ghostViews.includes(c.view)) return null;
      const g = girdle(c, t);
      ax = g.ax;
      ref = isLying(c) ? G.mul(g.perp, -1) : g.perp;
      len = (side, seg) => (seg === "upper_arm" ? histLen(c, "shoulder", "elbow", side) : histLen(c, "elbow", "wrist", side));
    }
    const ms = c.mid("shoulder", t), mh = c.mid("hip", t);
    if (!G.ok(ms) || !ax.every(Number.isFinite) || !ref.every(Number.isFinite)) return null;
    const dir = (out, ang) => addN(mulN(out, Math.sin(ang)), mulN(ref, Math.cos(ang)));   // image x, y = world x, y
    const lines = [];
    for (const side of ["left", "right"]) {
      const out = side === "left" ? ax : mulN(ax, -1), sh = c.P("shoulder", side, t);
      const el = G.add(sh, G.mul(dir(out, a), len(side, "upper_arm")));
      const wr = G.add(el, G.mul(dir(out, fa), len(side, "forearm")));
      lines.push([sh, el], [el, wr]);
    }
    lines.push([c.P("shoulder", "left", t), c.P("shoulder", "right", t)]);
    lines.push([ms, mh]);
    return lines;
  },
});
