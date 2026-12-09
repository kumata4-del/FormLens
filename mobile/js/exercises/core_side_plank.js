// Side plank (front / back view recommended, isometric mode) - counterpart of
// formlens/exercises/core_side_plank.py.
// Spec-driven: thresholds, deductions, messages and variants come from
// specs/ (specs.generated.js); this file only supplies the measuring functions.
//
// The athlete lies on one side: the left / right joints of every pair are
// stacked and the head - shoulder - pelvis - ankle line runs through the pair
// mid-points. Everything is measured there, in the 3D world landmarks, so it
// reads the same whether the camera faces the chest / back (recommended),
// stands at the head / feet end or in between:
//   straightness (pelvis, head)  angle at the mid-point, signed by the vertical
//   rotation                     shoulder line turned out of the vertical plane
//                                through the trunk axis (3D roll about the body)
//   heights                      image y (true to scale from every position)
// Only the offset of the support shoulder from its elbow / hand along the body
// is lost from the head / feet end, where it is the camera's depth axis.
// The support side is the lower shoulder of the frame, so no metric depends on
// which side is "near". Without world landmarks the same formulas run on the
// image points (valid from the front / back).
import { defineExercise } from "./base.js";
import { verticalSpeedCmS } from "./core_plank.js";
import { UP3 } from "../engine/context.js";
import * as G from "../engine/geometry.js";

const STRAIGHT_ARM_DROP = 0.55;   // wrist below the elbow by this fraction of the shoulder-elbow drop
const STILL_CM_S = 20.0;          // vertical pelvis speed below which the athlete is "holding"

// ---- small vector helpers that work on [x, y] and [x, y, z] alike ---------------
const vsub = (a, b) => a.map((v, i) => v - b[i]);
const vadd = (a, b) => a.map((v, i) => v + b[i]);
const vmul = (a, k) => a.map((v) => v * k);
const vdot = (a, b) => a.reduce((s, v, i) => s + v * b[i], 0);
const vnorm = (a) => Math.sqrt(vdot(a, a));
const vok = (a) => !!a && a.every((v) => Number.isFinite(v));
/** Interior angle ABC (deg) in 2D or 3D. */
function vangle(a, b, c) {
  const v1 = vsub(a, b), v2 = vsub(c, b);
  const n = vnorm(v1) * vnorm(v2);
  return n > 0 ? Math.acos(G.clamp(vdot(v1, v2) / n, -1, 1)) * G.DEG : NaN;
}

// ---- camera position of a side-lying body ----------------------------------------

/** Horizontal unit vector along the body (median of hip -> shoulder over the
 *  recent history), or null. Cached with the clip statistics. */
function bodyAxis(c) {
  if ("side_plank:axis" in c._cache) return c._cache["side_plank:axis"];
  const tx = [], tz = [];
  for (let t = Math.max(0, c.T - 900); t < c.T; t++) {
    if (!c.w[t]) continue;
    const v = c.vec3("hip", "shoulder", null, t);
    tx.push(v[0]); tz.push(v[2]);
  }
  const f = [G.median(tx, 0), 0, G.median(tz, 0)];
  const n = G.norm3(f);
  const out = n > 1e-6 ? G.mul3(f, 1 / n) : null;
  c._cache["side_plank:axis"] = out;
  return out;
}

// ---- points: 3D world (metres) when available, else the image (px) ----------------

/** Pair mid-point, [x, y, z] metres / [x, y] px; y points down in both. */
const midPt = (c, joint, t = c.t) => (c.ok3d(t) ? c.W("mid_" + joint, null, t) : c.mid(joint, t));
const sidePt = (c, joint, side, t = c.t) => (c.ok3d(t) ? c.W(joint, side, t) : c.P(joint, side, t));

/** +1 where p lies below (toward the floor of) the infinite line a-b, else -1. */
function below(p, a, b) {
  const ab = vsub(b, a);
  const k = vdot(vsub(p, a), ab) / Math.max(vdot(ab, ab), 1e-12);
  const s = Math.sign(p[1] - (a[1] + ab[1] * k));
  return s === 0 ? 1 : s;
}

/** Side of the support (lower) shoulder at frame t: image height. */
function supportSide(c, t = c.t) {
  return c.P("shoulder", "left", t)[1] >= c.P("shoulder", "right", t)[1] ? "left" : "right";
}

// ---- metrics ------------------------------------------------------------------------

/** Pelvis deviation from the straight shoulder - ankle line (deg):
 *  + = pelvis sags toward the floor, - = pelvis hiked up. */
function hipLine(c, t = c.t) {
  const sh = midPt(c, "shoulder", t), hp = midPt(c, "hip", t), an = midPt(c, "ankle", t);
  return below(hp, sh, an) * (180 - vangle(sh, hp, an));
}

/** Head relative to the pelvis - shoulder line (deg): + = head hangs toward the floor. */
function headLine(c) {
  const hp = midPt(c, "hip"), sh = midPt(c, "shoulder"), ear = midPt(c, "ear");
  return below(ear, hp, sh) * (180 - vangle(hp, sh, ear));
}

/** Trunk roll about the body axis (deg, unsigned): how far the shoulder line is
 *  turned out of the vertical plane through the trunk axis - 0 = shoulders
 *  stacked, + = chest turned toward the floor or the ceiling.
 *  2D fallback: the stacked shoulders look narrower than at the start of the
 *  hold (projected width = width * cos(roll)). */
function rotation(c) {
  if (!c.ok3d()) {
    const w = G.dist(c.P("shoulder", "left"), c.P("shoulder", "right"));
    const r = w / c.baseline("side_plank:shoulder_w", w);
    return Math.acos(G.clamp(r, 0, 1)) * G.DEG;
  }
  const u = G.unit3(c.vec3("hip", "shoulder"));
  let s = G.sub3(c.W("shoulder", "left"), c.W("shoulder", "right"));
  s = G.sub3(s, G.mul3(u, G.dot3(s, u)));                // shoulder line across the trunk axis
  const n = G.unit3(G.cross3(u, UP3));                   // horizontal, across the trunk: where the chest faces
  const r = Math.abs(G.dot3(s, n)) / G.norm3(s);
  return Number.isFinite(r) ? Math.asin(G.clamp(r, 0, 1)) * G.DEG : NaN;
}

/** Forearm drop / upper-arm drop of the support arm (heights in the image):
 *  ~0.8 with a straight arm (hand on the floor), ~0.2 on the forearm (it lies
 *  on the floor). */
function armDrop(c, t = c.t) {
  const s = supportSide(c, t);
  const sh = c.P("shoulder", s, t), el = c.P("elbow", s, t), wr = c.P("wrist", s, t);
  return (wr[1] - el[1]) / Math.max(el[1] - sh[1], 1.0);
}

/** Offset of the support shoulder from its support point along the body (cm):
 *  the elbow on the forearm, the wrist with a straight arm.
 *
 *  Read off the image; the part of the image offset that comes from the
 *  shoulder standing in front of / behind the support point (known from the 3D
 *  landmarks) is taken out, so it is exact facing the chest / back and still
 *  right at an angle. From the head / feet end the body axis is the camera's
 *  depth axis: declared views front / back / oblique and skipped there. */
function supportX(c) {
  const s = supportSide(c);
  const joint = armDrop(c) > STRAIGHT_ARM_DROP ? "wrist" : "elbow";
  const img = c.cm(c.P("shoulder", s)[0] - c.P(joint, s)[0]);
  const f = c.ok3d() ? bodyAxis(c) : null;
  if (!f) return Math.abs(img);
  const d = G.sub3(c.W("shoulder", s), c.W(joint, s));
  let along;
  if (Math.abs(f[0]) < 0.35) along = c.mToCm(G.dot3(d, f));   // head / feet end: only the depth estimate is left
  else {
    const across = G.cross3(UP3, f);                           // horizontal, across the body
    along = (img - c.mToCm(G.dot3(d, across)) * across[0]) / f[0];
  }
  return Math.abs(along);
}

function isStraightArm(ctx) {
  const h = ctx.hold;
  const a = h && h.found ? h.start : 0, b = h && h.found ? (h.end ?? ctx.T) : ctx.T;
  const v = [];
  for (let t = a; t < b; t++) v.push(armDrop(ctx, t));
  return G.median(v, 0) > STRAIGHT_ARM_DROP;
}

/** Centred moving median whose window shrinks symmetrically at the ends. It
 *  follows a ramp (the sag) and a single step exactly, so neither counts as tremor. */
function movingMedian(y, half) {
  const n = y.length, out = new Array(n);
  for (let i = 0; i < n; i++) {
    const m = Math.min(half, i, n - 1 - i);
    out[i] = G.median(y.slice(i - m, i + m + 1));
  }
  return out;
}

/** Pelvis tremor (cm): spread of the pelvis height around its 1 s moving median. */
function hipShake(ctx, w) {
  const y = [];
  for (let t = w.start; t < w.end; t++) {
    const v = ctx.cm(ctx.mid("hip", t)[1]);
    if (Number.isFinite(v)) y.push(v);
  }
  if (y.length < 5) return NaN;
  const med = movingMedian(y, Math.round(0.5 * ctx.fps));
  return G.std(y.map((v, i) => v - med[i]));
}

export default defineExercise({
  key: "side_plank",

  metricFns: { hip_line: (c) => hipLine(c), head: headLine, rotation, support_x: supportX },
  featureFns: { shake: hipShake },
  variantFns: { straight_arm: isStraightArm },

  /** The support side (lower shoulder) is the one the HUD treats as "near". */
  selectSide(c) {
    const d = [];
    for (let t = Math.max(0, c.T - 900); t < c.T; t++) d.push(c.P("shoulder", "left", t)[1] - c.P("shoulder", "right", t)[1]);
    return G.median(d, 0) >= 0 ? "left" : "right";
  },

  /** Per-frame hold test (stillness: see core_plank.verticalSpeedCmS). */
  holding(c) {
    const sh = midPt(c, "shoulder"), hp = midPt(c, "hip"), kn = midPt(c, "knee"), an = midPt(c, "ankle");
    const d = vsub(sh, an);
    const lying = Math.asin(G.clamp(Math.abs(d[1]) / vnorm(d), 0, 1)) * G.DEG < 50;   // body line vs the floor
    const sd = vsub(sidePt(c, "shoulder", "left"), sidePt(c, "shoulder", "right"));
    const stacked = Math.abs(sd[1]) > 0.5 * vnorm(sd);                               // shoulder line nearer the vertical
    const line = Math.abs(hipLine(c)) < 25;                                          // pelvis off the floor
    const knee = vangle(hp, kn, an) > 140;
    const s = supportSide(c);
    const arm = vsub(sidePt(c, "elbow", s), sidePt(c, "shoulder", s));
    const propped = arm[1] > 0.5 * vnorm(arm);                                       // upper arm carries the shoulder
    const still = verticalSpeedCmS(c, (k) => c.mid("hip", k)) < STILL_CM_S;
    return lying && stacked && line && knee && propped && still;
  },

  /** Straight ankle - knee - pelvis - shoulder - head line with the athlete's
   *  own segment lengths, the stacked shoulder / pelvis bars and the plumb line
   *  from the support shoulder to the floor.
   *  Built in the 3D world and projected into the picture (world x / y are the
   *  image axes), so it lies on the athlete from every camera position; without
   *  world landmarks it is built in the image (front / back views only). */
  ghostLines(c, ghost, t, progress) {
    const d3 = c.ok3d(t) && Number.isFinite(c.pxPerM);
    if (!d3 && !this.ghostViews.includes(c.view)) return null;
    const mid = (j) => (d3 ? c.W("mid_" + j, null, t) : c.mid(j, t));
    const pt = (j, side) => (d3 ? c.W(j, side, t) : c.P(j, side, t));
    const pts = {};
    for (const j of ["ankle", "knee", "hip", "shoulder", "ear"]) {
      pts[j] = mid(j);
      if (!vok(pts[j])) return null;
    }
    let u = vsub(pts.shoulder, pts.ankle);
    const n = vnorm(u);
    if (n < 1e-6) return null;
    u = vmul(u, 1 / n);
    const chain = [pts.ankle];
    for (const [a, b] of [["ankle", "knee"], ["knee", "hip"], ["hip", "shoulder"], ["shoulder", "ear"]]) {
      chain.push(vadd(chain[chain.length - 1], vmul(u, vnorm(vsub(pts[b], pts[a])))));
    }
    let lines = [];
    for (let i = 0; i < chain.length - 1; i++) lines.push([chain[i], chain[i + 1]]);
    const down = d3 ? [0, 1, 0] : [0, 1];
    let up = vadd(vmul(down, -1), vmul(u, vdot(down, u)));                            // across the body line, toward the ceiling
    const k = vnorm(up);
    if (k < 1e-6) return null;
    up = vmul(up, 1 / k);
    const half = (j) => 0.5 * vnorm(vsub(pt(j, "left"), pt(j, "right")));
    const shC = chain[3];
    for (const [ctr, joint] of [[chain[2], "hip"], [shC, "shoulder"]]) {
      const hw = half(joint);
      lines.push([vsub(ctr, vmul(up, hw)), vadd(ctr, vmul(up, hw))]);
    }
    const s = supportSide(c, t);
    const sSh = pt("shoulder", s), sEl = pt("elbow", s), sWr = pt("wrist", s);
    const straight = armDrop(c, t) > STRAIGHT_ARM_DROP;
    const drop = vnorm(vsub(sEl, sSh)) + (straight ? vnorm(vsub(sWr, sEl)) : 0);
    const foot = vsub(shC, vmul(up, half("shoulder")));
    lines.push([foot, vadd(foot, vmul(down, drop))]);
    if (d3) {                                             // world (m) -> image (px), pinned at the ankles
      const oW = pts.ankle, oPx = c.mid("ankle", t), sc = c.pxPerM;
      const proj = (p) => [oPx[0] + (p[0] - oW[0]) * sc, oPx[1] + (p[1] - oW[1]) * sc];
      lines = lines.map(([a, b]) => [proj(a), proj(b)]);
    }
    if (!lines.every(([a, b]) => G.ok(a) && G.ok(b))) return null;
    return lines;
  },
});
