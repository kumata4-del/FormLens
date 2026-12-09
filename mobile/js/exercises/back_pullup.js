// Pull-up / chin-up (back or side view) - port of formlens/exercises/back_pullup.py.
//
// Camera-position independent: the rep signal and the chin height are vertical
// distances, elbow / hip are 3D joint angles, the grip width and the forward
// drive of the elbows (pull-up vs chin-up) come from the 3D world landmarks. The
// fore-aft leg swing (kipping) is the camera's depth axis from the front / back
// and is only measured from the side / at an angle; the hip angle still catches
// a kip from behind.
import { band, padded, rangeInRep, upperArmFromDown, yUpCm } from "./common.js";
import { defineExercise, Metric, Rule, Variant } from "./base.js";
import * as G from "../engine/geometry.js";

/** Median over the recorded history of fn(t) (Python: nanmedian over the whole clip). */
function histMedian(ctx, fn) {
  const v = [];
  for (let t = 0; t < ctx.T; t++) v.push(fn(t));
  return G.median(v);
}

/** Grip width / shoulder width (clip medians of the left-right distances). 3D,
 *  so the same from any camera position; without world landmarks it is the image
 *  width, which only a front / back view shows (see gripKnown). Used by
 *  lat_pulldown and upright_row too. */
export function gripRatio(ctx) {
  const gw = histMedian(ctx, (t) => Math.abs(ctx.lateralCm("wrist", "wrist", "right", "left", t)));
  const sw = histMedian(ctx, (t) => Math.abs(ctx.lateralCm("shoulder", "shoulder", "right", "left", t)));
  return Number.isFinite(gw) && Number.isFinite(sw) && sw > 1 ? gw / sw : NaN;
}

/** The grip width is measurable: always in 3D, in 2D only from the front / back. */
export function gripKnown(ctx) { return ctx.has3d || ctx.view === "front" || ctx.view === "back"; }

/** Elbow of a two-link arm from shoulder s to wrist w, bulging to the side `out`. */
function twoLink(s, w, l1, l2, out) {
  const v = G.sub(w, s), len = G.norm(v) || 1;
  const d = G.clamp(G.norm(v), Math.abs(l1 - l2) + 1e-6, l1 + l2 - 1e-6);
  const u = [v[0] / len, v[1] / len];
  const a = (l1 * l1 - l2 * l2 + d * d) / (2 * d);
  const h = Math.sqrt(Math.max(l1 * l1 - a * a, 0));
  let n = [-u[1], u[0]];
  if (n[0] * out < 0) n = [-n[0], -n[1]];
  return [s[0] + a * u[0] + h * n[0], s[1] + a * u[1] + h * n[1]];
}

/** Front / back view ghost: the body hangs from the athlete's own grip and rises
 *  from a full dead hang (p=0) until the chin clears the bar (p=1). Python: frontal_hang_ghost. */
export function frontalHangGhost(c, t, progress) {
  const p = Number.isFinite(progress) ? G.clamp(progress, 0, 1) : 0;
  const sides = ["left", "right"];
  const wr = {}, sh = {}, hp = {}, lu = {}, lf = {};
  for (const s of sides) {
    wr[s] = c.P("wrist", s, t); sh[s] = c.P("shoulder", s, t); hp[s] = c.P("hip", s, t);
    if (!G.ok(wr[s]) || !G.ok(sh[s]) || !G.ok(hp[s])) return null;
    lu[s] = c.segLen("shoulder", "elbow", s); lf[s] = c.segLen("elbow", "wrist", s);
  }
  const barY = (wr.left[1] + wr.right[1]) / 2;
  const hang = G.mean(sides.map((s) => Math.sqrt(Math.max((0.97 * (lu[s] + lf[s])) ** 2 - (wr[s][0] - sh[s][0]) ** 2,
    (0.3 * (lu[s] + lf[s])) ** 2))));
  const top = 0.7 * G.mean(sides.map((s) => c.segLen("shoulder", "ear", s)));
  const sy = barY + hang + (top - hang) * p;
  const midX = (sh.left[0] + sh.right[0]) / 2;
  const S = { left: [sh.left[0], sy], right: [sh.right[0], sy] };
  const lines = [[S.left, S.right]];
  for (const s of sides) {
    const out = Math.sign(sh[s][0] - midX) || (s === "left" ? 1 : -1);
    const el = twoLink(S[s], wr[s], lu[s], lf[s], out);
    lines.push([S[s], el], [el, wr[s]]);
  }
  const hipY = sy + c.trunkLen(), hipMid = (hp.left[0] + hp.right[0]) / 2;
  const H = { left: [midX + hp.left[0] - hipMid, hipY], right: [midX + hp.right[0] - hipMid, hipY] };
  lines.push([[midX, sy], [midX, hipY]], [H.left, H.right]);
  for (const s of sides) {
    const kn = [H[s][0], H[s][1] + c.segLen("hip", "knee", s)];
    lines.push([H[s], kn], [kn, [kn[0], kn[1] + c.segLen("knee", "ankle", s)]]);
  }
  return lines;
}

/** The hang ghost for every camera position (3D landmarks): the same body as
 *  frontalHangGhost - hanging from the athlete's own grip, rising from a full
 *  dead hang (p=0) until the chin clears the bar (p=1), trunk and legs straight
 *  down - built in the world and drawn through the image axes. The segments have
 *  their true lengths, the wrist-shoulder offset counts in all three axes and the
 *  elbow hangs below the shoulder-wrist line, turned the way the athlete's own arm
 *  bends (out to the sides with a wide overhand grip, forward in a chin-up).
 *  Python: hang_ghost. */
export function hangGhost(c, ghost, t, progress) {
  const p = Number.isFinite(progress) ? G.clamp(progress, 0, 1) : 0;
  const sides = ghost.bothSides ? ["left", "right"] : [c.side];
  const L = ghost._len, k = c.pxPerM;
  const P = (n, s) => c.P(n, s, t);
  // a -> b on the image scale: image x / y, depth from the world landmarks
  const rel = (a, b, s) => {
    const d = G.sub(P(b, s), P(a, s));
    return [d[0], d[1], (c.W(b, s, t)[2] - c.W(a, s, t)[2]) * k];
  };
  const arm = {}, upper = {}, reach = {}, S = {};
  for (const s of sides) {
    arm[s] = rel("shoulder", "wrist", s); upper[s] = rel("shoulder", "elbow", s);
    if (!G.ok3(arm[s]) || !G.ok3(upper[s]) || !G.ok(P("hip", s))) return null;
    reach[s] = L[s].upper_arm + L[s].forearm;
  }
  const hang = G.mean(sides.map((s) => Math.sqrt(Math.max((0.97 * reach[s]) ** 2 - arm[s][0] ** 2 - arm[s][2] ** 2,
    (0.3 * reach[s]) ** 2))));
  const top = 0.7 * G.mean(sides.map((s) => L[s].neck));
  const sy = G.mean(sides.map((s) => P("wrist", s)[1])) + hang + (top - hang) * p;
  for (const s of sides) S[s] = [P("shoulder", s)[0], sy];
  const lines = sides.length === 2 ? [[S.left, S.right]] : [];
  for (const s of sides) {
    const wr = P("wrist", s), l1 = L[s].upper_arm, l2 = L[s].forearm;
    const v = [wr[0] - S[s][0], wr[1] - sy, arm[s][2]];
    const d = G.clamp(G.norm3(v), Math.abs(l1 - l2) + 1e-6, l1 + l2 - 1e-6);
    const u = G.mul3(v, 1 / (G.norm3(v) || 1));
    const a = (l1 * l1 - l2 * l2 + d * d) / (2 * d);
    const h = Math.sqrt(Math.max(l1 * l1 - a * a, 0));
    // elbow direction (pole): down, a little outward, and where the athlete's own
    // elbow sits off the shoulder-wrist line (in upper-arm lengths)
    const ua = G.mul3(arm[s], 1 / (G.norm3(arm[s]) || 1));
    const b = G.add3(G.add3([0, 1, 0], G.mul3(c.lat3, 0.35 * (s === "left" ? 1 : -1))),
      G.mul3(G.sub3(upper[s], G.mul3(ua, G.dot3(upper[s], ua))), 1 / (l1 || 1)));
    let n = G.sub3(b, G.mul3(u, G.dot3(b, u)));
    n = G.mul3(n, 1 / (G.norm3(n) || 1));
    const el = [S[s][0] + a * u[0] + h * n[0], S[s][1] + a * u[1] + h * n[1]];
    lines.push([S[s], el], [el, wr]);
  }
  const midX = G.mean(sides.map((s) => S[s][0])), hipMid = G.mean(sides.map((s) => P("hip", s)[0]));
  const hipY = sy + G.mean(sides.map((s) => L[s].trunk));
  const H = {};
  for (const s of sides) H[s] = [midX + P("hip", s)[0] - hipMid, hipY];
  lines.push([[midX, sy], [midX, hipY]]);
  if (sides.length === 2) lines.push([H.left, H.right]);
  for (const s of sides) {
    const kn = [H[s][0], H[s][1] + L[s].thigh];
    lines.push([H[s], kn], [kn, [kn[0], kn[1] + L[s].shank]]);
  }
  return lines;
}

/** How far the elbow points to the front (deg, + = in front of the shoulder):
 *  the angle of the upper arm out of the frontal plane. ~0 in the dead hang and
 *  when the elbows travel out to the sides (pull-up), clearly + at the top of a
 *  chin-up. Without 3D: the side-view angle from straight down. */
function elbowForward(c, side = null) {
  if (c.ok3d()) {
    const v = c.vec3("shoulder", "elbow", side);
    return Math.asin(G.clamp(G.dot3(v, c.fwd3) / G.norm3(v), -1, 1)) * G.DEG;
  }
  return upperArmFromDown(c, side);
}

/** Narrow (supinated) grip, or the elbows driven forward at the top. Both are 3D
 *  quantities, so the answer does not depend on where the camera stands; in the
 *  2D fallback only the one the view shows is used. */
function isChinup(ctx) {
  const r = gripRatio(ctx);
  const narrow = gripKnown(ctx) && Number.isFinite(r) && r < 1.2;
  const ua = ctx.series.upper_arm || [];
  const tops = ctx.reps.map((rep) => ua[rep.turn]);
  const forward = tops.length > 0 && G.median(tops) > 18;
  if (ctx.has3d) return narrow || forward;
  return ctx.view === "front" || ctx.view === "back" ? narrow : forward;
}

/** Chin (approx. nose - 3% trunk) above the bar/hands (cm): a vertical distance,
 *  true to scale from every camera position. */
function chinOverBar(c) {
  const chin = c.view !== "back" ? c.P("nose") : c.mid("ear");
  return c.dyCm(c.view === "front" || c.view === "back" ? c.mid("wrist") : c.P("wrist"), chin);
}

/** Fore-aft ankle travel relative to the shoulders (cm, kipping). Declared
 *  views ["side", "oblique"]: from the front / back it is the depth axis. */
function swing(c) {
  const x = c.aheadCm("shoulder", "ankle");
  return x - c.baseline("pullup:swing", x);
}

const kipSwing = (ctx, rep) => rangeInRep(ctx, ctx.series.swing, rep);
const hipFlexChange = (ctx, rep) => rangeInRep(ctx, ctx.series.hip, rep);
const hangExtension = (ctx, rep) => padded(ctx, "elbow", rep, 0.5, G.maxOf);

export default defineExercise({
  key: "pull_up",
  name: "PULL-UP",
  nameJa: "懸垂（プルアップ/チンアップ）",
  bodyPart: "back",
  order: 1,
  cameraAngle: ["back", "side"],
  descriptionJa: "プルアップ/チンアップの分類・ボトム伸展〜トップ引き切り(ROM)・キッピング検知・エキセントリック制御を評価",
  firstPhase: "concentric",
  minRom: 10.0,
  velocityPoint: "shoulder",

  variants: [
    new Variant("chin_up", "CHIN-UP", "チンアップ（逆手・狭め）", isChinup),
    new Variant("pull_up", "PULL-UP", "プルアップ（順手・広め）"),
  ],
  trackedMetrics: [
    new Metric({ key: "chin", label: "CHIN/BAR", fn: chinOverBar, unit: "cm", good: [0, null], warn: [-6, null],
      phases: ["PEAK"], segments: ["neck"], fmt: "{:+.0f}", labelJa: "顎の高さ(バー基準)" }),
    new Metric({ key: "elbow", label: "ELBOW", fn: (c) => c.angle("shoulder", "elbow", "wrist"),
      segments: ["upper_arm", "forearm"], labelJa: "肘角度" }),
    new Metric({ key: "swing", label: "SWING", fn: swing, unit: "cm", good: [-6, 6], warn: [-12, 12],
      segments: ["thigh", "shank"], fmt: "{:+.0f}", labelJa: "脚の振り", views: ["side", "oblique"] }),
    new Metric({ key: "hip", label: "HIP", fn: (c) => c.angle("shoulder", "hip", "knee"), hud: false,
      labelJa: "股関節角度" }),
    new Metric({ key: "upper_arm", label: "U-ARM", fn: (c) => elbowForward(c), hud: false, labelJa: "上腕の向き" }),
  ],
  scoringRules: [
    new Rule({ key: "top", label: "トップの引き切り", feature: "chin@max", good: [0, null], tol: 10, max: 20, unit: "cm", fmt: "{:+.0f}",
      goodMsg: "毎レップ顎がバーを越えるまで引き切り",
      lowMsg: "引き切り不足：顎がバーより {value}cm（マイナス=下）",
      adviceLow: "胸をバーに近づける意識で肩甲骨を下げ切りましょう。届かない場合はバンド補助で可動域を優先。" }),
    new Rule({ key: "hang", label: "ボトムの伸展", feature: hangExtension, good: [155, null], tol: 25, max: 15,
      goodMsg: "ボトムで肘を伸ばし切るフルレンジ",
      lowMsg: "ボトムで肘が伸び切っていません（{value}°）",
      adviceLow: "毎レップ腕を伸ばし切ってから引き始め、広背筋のストレッチを使いましょう。" }),
    new Rule({ key: "kip", label: "キッピング(脚振り)", feature: kipSwing, good: [null, 10], tol: 15, max: 15, unit: "cm", fmt: "{:.0f}",
      goodMsg: "反動・脚振りなしのストリクトな動作",
      highMsg: "脚が {value}cm 振れています（キッピング）",
      adviceHigh: "脚を揃えて軽く前に出し、体幹を固めて反動なしで引きましょう。", views: ["side", "oblique"] }),
    new Rule({ key: "hip_kip", label: "股関節の反動", feature: hipFlexChange, good: [null, 25], tol: 20, max: 10, unit: "°",
      goodMsg: "股関節の曲げ伸ばしによる反動なし",
      highMsg: "股関節が {value}° 屈伸しています（反動）",
      adviceHigh: "腹圧を入れて骨盤を固定し、腕と背中だけで引き上げましょう。" }),
    new Rule({ key: "ecc", label: "エキセントリック制御", feature: "ecc_time", good: [1.0, null], tol: 0.6, max: 12, unit: "s", fmt: "{:.1f}",
      goodMsg: "下降を 1 秒以上かけて制御", lowMsg: "下降が速すぎます（{value}s、落下気味）",
      adviceLow: "2 秒かけて下りると、ネガティブ局面の刺激で回数も伸びやすくなります。" }),
  ],
  ghostRoot: "wrist",
  ghostKeyframes: [
    [0.0, { forearm: 0, upper_arm: 0, trunk: 0, neck: 0, thigh: -3, shank: 3 }],
    [1.0, { forearm: 8, upper_arm: 165, trunk: -8, neck: -5, thigh: -3, shank: 3 }],
  ],

  excursion(c) { return yUpCm(c, "shoulder"); },

  // With 3D landmarks the hang ghost is built in the world and projected for the
  // camera position (one figure for every view). Without: the frontal figure from
  // the front / back, the sagittal keyframe ghost from the side.
  ghostLines(c, ghost, t, progress) {
    if (ghost.has3d && c.ok3d(t)) return hangGhost(c, ghost, t, progress);
    if (c.view === "front" || c.view === "back") return frontalHangGhost(c, t, progress);
    return this.fkGhostLines(c, ghost, t, progress);
  },

  detect(f) {
    return band(f.wrist_over_head, 0.75, null, 0.3) * band(f.shoulder_motion, 0.25, null, 0.15)
      * band(f.ankle_motion, 0.2, null, 0.15) * band(f.hip_med, 130, null, 30)
      * band(f.trunk_incl, null, 35, 20);
  },
});
