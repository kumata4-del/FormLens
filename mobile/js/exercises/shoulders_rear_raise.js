// Rear (rear-delt) raise: bent-over dumbbell / standing cable (side or back view)
// - counterpart of formlens/exercises/shoulders_rear_raise.py.
// Spec-driven: thresholds, deductions, messages and variants come from
// specs/parts/shoulders.json (specs.generated.js); this file only supplies the
// measuring functions and the ghost.
//
// The arms open sideways - out of the image plane in a side view, within it in a
// back view. With the 3D world landmarks everything is measured on the body, not
// in the picture, so the same set reads the same from any camera position:
//  * trunk inclination / its change, the sideways opening of the arms (angle
//    between the upper arm and the sagittal plane), the elbow angle and the elbow
//    height relative to the shoulders (vertical) are measured from every view;
//  * the elbow against the back plane (elbow_back) and its drift along the trunk
//    toward the hips (drift) are fore-aft offsets of the bent-over body: from the
//    front / back they lie on the camera's depth axis -> side / oblique only;
//  * a shrug of the bent-over athlete moves the shoulders along that same axis,
//    so the bent-over shrug rule is side / oblique only as well (the standing
//    cable raise shrugs vertically and is scored from every view).
// Without 3D landmarks the former 2D estimates are used (trunk inclination and
// arm opening from foreshortening), valid in the side and the back view only.
import { rangeInRep, shrugCm, theta, trunkLean } from "./common.js";
import { defineExercise } from "./base.js";
import { DOWN3, imgVec, lin3, out3 } from "./shoulders_side_raise.js";
import { GhostModel } from "../engine/ghost.js";
import * as G from "../engine/geometry.js";

const ANTHRO_TRUNK = 0.288, ANTHRO_UPPER_ARM = 0.186, ANTHRO_FOREARM = 0.146;
const CABLE_MAX_TORSO = 35.0;     // median trunk inclination below this = standing (cable) variant
const GHOST_BASE = { trunk: ["hip", "shoulder"], thigh: ["knee", "hip"], shank: ["ankle", "knee"] };
const HIST = 1800;                // frames of history used for the running clip statistics

const frontal = (c) => c.view === "front" || c.view === "back";

/** Body height in pixels according to the calibration. */
const bodyPx = (c) => c.calib.heightCm * c.calib.pxPerCm;

/** +1 / -1: image direction pointing away from the midline. */
function outward(c, side, t = c.t) {
  return Math.sign(c.P("shoulder", side, t)[0] - c.mid("shoulder", t)[0]) || (side === "left" ? 1 : -1);
}

// per-context running statistics (Python computes them over the whole clip)
const STATE = new WeakMap();
function state(c) {
  let s = STATE.get(c);
  if (!s) { s = { seg: {}, rest: null, restDir: {}, variant: null }; STATE.set(c, s); }
  return s;
}

/** 2D fallback - true (unforeshortened) length of an arm segment in px: the longest
 *  projection seen (p95), but never less than 85 % of the anthropometric
 *  length, because in some views the arm never lies in the image plane before
 *  the first rep. Python takes the p95 over the whole clip; live it is the p95
 *  of the history so far (not frozen with the clip statistics: seen from
 *  behind, the cable raise only shows the full arm at the top of a rep). */
function segRefPx(c, a, b, side, ratio) {
  const e = (state(c).seg[`${a}|${b}|${side}`] ||= { d: [], at: -1, obs: 0 });
  for (let t = e.d.length; t < c.T; t++) e.d.push(G.dist(c.P(a, side, t), c.P(b, side, t)));
  if (e.at !== c.T) {
    e.obs = G.percentile(e.d.length > HIST ? e.d.slice(-HIST) : e.d, 95, 0);
    e.at = c.T;
  }
  return Math.max(e.obs, 0.85 * ratio * bodyPx(c));
}

/** Trunk inclination from vertical (deg, 0 = upright, 90 = horizontal). */
function torso(c) {
  if (!c.ok3d() && frontal(c)) {       // 2D: from the foreshortening of the trunk
    const v = c.mid("hip")[1] - c.mid("shoulder")[1];        // projected trunk height
    return Math.acos(G.clamp(v / (ANTHRO_TRUNK * bodyPx(c)), -1, 1)) * G.DEG;
  }
  return Math.abs(trunkLean(c));
}

/** Trunk rotation toward upright / backward relative to the start posture (deg).
 *  (2D, from the front / back: only observable while the trunk is clearly
 *  foreshortened, i.e. bent over; for an upright trunk it reads 0 there.) */
function rise(c) {
  if (!c.ok3d() && frontal(c)) {
    const x = torso(c);
    const b = c.baseline("rear_raise:torso_frontal", x);
    return b >= CABLE_MAX_TORSO ? b - x : 0;
  }
  const x = trunkLean(c);
  return c.baseline("rear_raise:lean", x) - x;
}

/** Sideways opening of one upper arm at frame t in 3D (deg): the angle between
 *  the arm and the sagittal plane, + = away from the mid-line. */
function open3(c, side, t = c.t) {
  const u = c.vec3("shoulder", "elbow", side, t);
  return Math.asin(G.clamp(G.dot3(u, out3(c, side)) / G.norm3(u), -1, 1)) * G.DEG;
}

function open(c, side) {
  if (c.ok3d()) return open3(c, side);
  const d = G.sub(c.P("elbow", side), c.P("shoulder", side));
  const L = segRefPx(c, "shoulder", "elbow", side, ANTHRO_UPPER_ARM);
  if (frontal(c)) return Math.asin(G.clamp(outward(c, side) * d[0] / L, -1, 1)) * G.DEG;   // 2D: lateral reach
  return Math.acos(G.clamp(G.norm(d) / L, 0, 1)) * G.DEG;                                   // 2D: foreshortening
}

/** Sideways opening of the upper arms (deg): 0 = in the sagittal plane
 *  (hanging / pointing forward), 90 = pointing straight out to the side. Mean of
 *  both arms (3D). Without 3D: estimated from the lateral reach (frontal views,
 *  both arms) or the foreshortening of the near arm (side views). */
function armOpen(c) {
  if (c.ok3d() || frontal(c)) return 0.5 * (open(c, "left") + open(c, "right"));
  return open(c, c.side);
}

/** Elbow relative to the hip-shoulder line (cm, + = behind the back plane). */
const elbowBack = (c) => c.offsetFromTrunk("elbow");

/** Elbow travel along the trunk toward the hips, relative to the start (cm). */
function drift(c) {
  let s;
  if (c.ok3d()) {
    s = c.mToCm(G.dot3(c.vec3("shoulder", "elbow"), G.unit3(c.vec3("shoulder", "hip"))));
  } else {
    const hip = c.P("hip"), sh = c.P("shoulder"), el = c.P("elbow");
    s = c.cm(G.dot(G.sub(el, sh), G.unit(G.sub(hip, sh))));
  }
  return s - c.baseline("rear_raise:drift", s);
}

/** Elbow height relative to the shoulder line (cm, + = above), both arms. */
function elbowLevel(c) {
  return 0.5 * (c.upCm("shoulder", "elbow", "left") + c.upCm("shoulder", "elbow", "right"));
}

/** Elbow angle (deg), mean of both arms. (2D, side view: the arm points out of
 *  the picture, its image angle means nothing -> not measured.) */
function elbowAngle(c) {
  if (c.ok3d() || frontal(c)) {
    return 0.5 * (c.angle("shoulder", "elbow", "wrist", "left") + c.angle("shoulder", "elbow", "wrist", "right"));
  }
  return NaN;
}

/** Vertical hip travel within the rep (cm): knee / hip drive. */
function hipBounce(ctx, rep) {
  const y = [], fr = frontal(ctx);
  for (let t = rep.start; t < rep.end; t++) y[t] = ctx.cm((fr ? ctx.mid("hip", t) : ctx.P("hip", null, t))[1]);
  return rangeInRep(ctx, y, rep);
}

const isCable = (ctx) => G.median(ctx.series.torso || [], 90.0) < CABLE_MAX_TORSO;

/** 2D fallback - wrist position relative to the shoulder (px) with the arm in
 *  the image plane, i.e. in the start posture: median over the frames in which
 *  the projected arm is longest. Python uses the whole clip; live it follows the
 *  history until the first rep starts and is then kept for the set. */
function restRef(c) {
  const s = state(c);
  if (s.rest && s.rest.frozen) return s.rest.ref;
  const a = Math.max(0, c.T - HIST);
  const rel = [], d = [];
  for (let t = a; t < c.T; t++) {
    const r = G.sub(c.P("wrist", null, t), c.P("shoulder", null, t));
    rel.push(r); d.push(G.norm(r));
  }
  const thr = G.percentile(d, 85, 0);
  const xs = [], ys = [];
  for (let i = 0; i < rel.length; i++) if (d[i] >= thr) { xs.push(rel[i][0]); ys.push(rel[i][1]); }
  const ref = [G.median(xs, 0), G.median(ys, 0)];
  s.rest = { ref, frozen: c.frozen };
  return ref;
}

/** Direction of the upper arm in the start posture (world unit vector): median
 *  over the frames in which the arm is least opened (hanging in the bent-over
 *  raise, reaching forward in the cable raise). Python takes the whole clip;
 *  live it follows the history until the first rep starts and is then kept. */
function restDir(c, side) {
  const s = state(c);
  const e = s.restDir[side];
  if (e && (e.frozen || e.at === c.T)) return e.dir;
  const us = [], ops = [];
  for (let t = Math.max(0, c.T - HIST); t < c.T; t++) {
    if (!c.ok3d(t)) continue;
    const u = G.unit3(c.vec3("shoulder", "elbow", side, t));
    const op = open3(c, side, t);
    if (G.ok3(u) && Number.isFinite(op)) { us.push(u); ops.push(op); }
  }
  const thr = G.percentile(ops, 15, Infinity);
  const xs = [], ys = [], zs = [];
  for (let i = 0; i < us.length; i++) if (ops[i] <= thr) { xs.push(us[i][0]); ys.push(us[i][1]); zs.push(us[i][2]); }
  let dir = G.unit3([G.median(xs, 0), G.median(ys, 0), G.median(zs, 0)]);
  if (!G.ok3(dir)) dir = [...DOWN3];
  s.restDir[side] = { dir, frozen: c.frozen && us.length > 0, at: c.T };
  return dir;
}

/** How far the upper arms have swung away from their start direction (deg, 3D,
 *  mean of both arms): the rep signal. It also follows a rep in which the elbows
 *  are dragged back instead of opened (rowing), which the opening angle alone
 *  would miss. */
function armTravel(c) {
  if (c.ok3d()) {
    return 0.5 * (G.angle3(c.vec3("shoulder", "elbow", "left"), restDir(c, "left"))
      + G.angle3(c.vec3("shoulder", "elbow", "right"), restDir(c, "right")));
  }
  if (frontal(c)) return armOpen(c);      // 2D: lateral reach of the upper arms
  // 2D side view: travel of the hand away from where it is in the start posture,
  // relative to the shoulder, as the angle it subtends at the shoulder
  const rel = G.sub(c.P("wrist"), c.P("shoulder"));
  const ref = restRef(c);
  const chord = G.norm(G.sub(rel, ref)) / Math.max(G.norm(ref), 1e-6);
  return 2 * Math.asin(G.clamp(0.5 * chord, 0, 1)) * G.DEG;
}

/** Angle at the shoulder between the upper arm and the line to the other
 *  shoulder (deg): ~90 with the arm hanging / reaching forward, -> 180 with the
 *  arm opened straight out to the side. The joint angle of the rear raise. */
function horizontalAbduction(c, side, t = c.t) {
  const other = side === "left" ? "right" : "left";
  return G.angle3(c.vec3("shoulder", "elbow", side, t), G.sub3(c.W("shoulder", other, t), c.W("shoulder", side, t)));
}

// Python reads ctx.variant (the final, whole-clip variant). Live, the variant is
// only known once the first rep has been scored; until then use a provisional
// classification on the history, refreshed every 15 frames (as in the row).
function variantKey(ex, c) {
  if (c.variant) return c.variant.key;
  const s = state(c);
  if (s.variant && c.t - s.variant.t < 15 && c.t >= s.variant.t) return s.variant.key;
  let key = null;
  try { key = ex.classifyVariant(c).key; } catch (e) { key = null; }
  s.variant = { t: c.t, key };
  return key;
}

export default defineExercise({
  key: "rear_raise",

  metricFns: {
    torso,
    rise,
    shrug: (c) => shrugCm(c),
    arm: armOpen,
    elbow_back: elbowBack,
    drift,
    elbow_level: elbowLevel,
    elbow: elbowAngle,
  },
  featureFns: { bounce: hipBounce },
  variantFns: { cable: isCable },

  /** Swing of the upper arms away from the start posture (deg): a 3D angle, so
   *  the rep is seen whether the arms open across the picture or toward the camera. */
  excursion(c) { return armTravel(c); },

  /** spec rep_angle.joints = [elbow, shoulder, (other) shoulder]: the third joint
   *  is on the opposite side, which the generic helper cannot address. 2D: the
   *  shoulder line is a point in a side view -> no witness there. */
  repAngleAt(c, t = c.t) {
    if (!c.ok3d(t)) return NaN;
    return 0.5 * (horizontalAbduction(c, "left", t) + horizontalAbduction(c, "right", t));
  },

  /** One hand (the mid-point of both stands still from behind). */
  velocityTrack(c) { return c.P("wrist"); },

  strobeTracks(c) {
    if (frontal(c)) return [c.P("wrist", "left"), c.P("wrist", "right")];
    return [c.P("wrist")];
  },

  /** Ideal: trunk frozen in the start posture, arms opening straight out to
   *  the side up to the shoulder line (drawn as the projection of that 3D
   *  movement for the camera position and the variant). */
  ghostLines(c, ghost, t, progress) {
    const p = Number.isFinite(progress) ? G.clamp(progress, 0, 1) : 0;
    const phi = (6 + (88 - 6) * p) / G.DEG;             // sideways opening of the arm
    const lag = phi - (8 / G.DEG) * Math.sin(phi);      // forearm: soft elbow
    const cable = variantKey(this, c) === "cable";
    if (ghost.has3d && c.ok3d(t)) {
      // start-posture segment inclinations (Python: nanmedian over ctx.baseline_frames())
      const base = {};
      for (const [seg, [a, b]] of Object.entries(GHOST_BASE)) {
        base[seg] = c.baseline(`rear_raise:ghost3:${seg}`, c.incline(a, b, null, t));
      }
      const sides = ghost.bothSides ? ["left", "right"] : [ghost.side];
      const poses = {}, lines = [];
      for (const side of sides) {
        const pos = ghost.pose(t, base, side);
        const o = out3(c, side);
        let du, df;
        if (cable) {        // arms on the shoulder line, reaching forward -> sideways
          du = G.add3(lin3(Math.cos(phi), c.fwd3, Math.sin(phi), o), G.mul3(DOWN3, 0.10));
          df = G.add3(lin3(Math.cos(lag), c.fwd3, Math.sin(lag), o), G.mul3(DOWN3, 0.06));
        } else {            // arms hang -> swing up sideways to the shoulder line
          du = lin3(Math.cos(phi), DOWN3, Math.sin(phi), o);
          df = lin3(Math.cos(lag), DOWN3, Math.sin(lag), o);
        }
        pos.elbow = G.add(pos.shoulder, G.mul(imgVec(du), ghost._len[side].upper_arm));
        pos.wrist = G.add(pos.elbow, G.mul(imgVec(df), ghost._len[side].forearm));
        poses[side] = pos;
        lines.push(...GhostModel.lines(pos));
      }
      if (sides.length === 2) for (const n of ["shoulder", "hip"]) lines.push([poses.left[n], poses.right[n]]);
      return lines;
    }
    if (!this.ghostViews.includes(c.view)) return null;
    if (frontal(c)) {
      const hip = c.mid("hip", t);
      const sh = {};
      for (const side of ["left", "right"]) {
        const off = G.sub(c.P("shoulder", side, t), hip);
        sh[side] = G.add(hip, [c.baseline(`rear_raise:ghost_sh:${side}:x`, off[0]),
          c.baseline(`rear_raise:ghost_sh:${side}:y`, off[1])]);
      }
      const lines = [[hip, G.mid(sh.left, sh.right)], [sh.left, sh.right]];
      for (const side of ["left", "right"]) {
        const out = outward(c, side, t);
        const lu = segRefPx(c, "shoulder", "elbow", side, ANTHRO_UPPER_ARM);
        const lf = segRefPx(c, "elbow", "wrist", side, ANTHRO_FOREARM);
        let el, wr;
        if (cable) {        // arms stay on the shoulder line, reaching forward -> sideways
          el = G.add(sh[side], G.mul([out * Math.sin(phi), 0.10], lu));
          wr = G.add(el, G.mul([out * Math.sin(lag), 0.06], lf));
        } else {            // arms hang -> swing up to the shoulder line
          el = G.add(sh[side], G.mul([out * Math.sin(phi), Math.cos(phi)], lu));
          wr = G.add(el, G.mul([out * Math.sin(lag), Math.cos(lag)], lf));
        }
        lines.push([sh[side], el], [el, wr]);
      }
      return lines;
    }
    // start-posture segment directions (Python: nanmedian over ctx.baseline_frames())
    const base = {};
    for (const [seg, [a, b]] of Object.entries(GHOST_BASE)) {
      base[seg] = c.baseline(`rear_raise:ghost:${seg}`, theta(c, G.sub(c.P(b, null, t), c.P(a, null, t))));
    }
    const pos = ghost.pose(t, base);
    const lu = ghost.lengths.upper_arm, lf = ghost.lengths.forearm;
    let el, wr;
    if (cable) {
      el = G.add(pos.shoulder, G.mul([c.facing * Math.cos(phi), 0.10], lu));
      wr = G.add(el, G.mul([c.facing * Math.cos(lag), 0.06], lf));
    } else {
      el = G.add(pos.shoulder, G.mul([0, Math.cos(phi)], lu));
      wr = G.add(el, G.mul([0, Math.cos(lag)], lf));
    }
    pos.elbow = el; pos.wrist = wr;
    return GhostModel.lines(pos);
  },
});
