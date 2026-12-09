// Lateral (side) raise (front view) - port of formlens/exercises/shoulders_side_raise.py.
//
// Camera position: the arm abduction is the 3D angle between the trunk axis and
// the upper arm, so the raise is counted and scored the same when it is seen
// edge-on from the side. Only the left / right comparisons need a view across the
// body (front / back / oblique): the lateral trunk sway (the camera's depth axis
// from the side) and the left-right difference of the arm angles (one arm hides
// the other); they are skipped in a side view.
import { abduction, band, rangeInRep, shrugCm } from "./common.js";
import { defineExercise, Metric, Rule, Variant } from "./base.js";
import { UP3 } from "../engine/context.js";
import * as G from "../engine/geometry.js";

export const DOWN3 = [0, 1, 0];
const LATERAL_VIEWS = ["front", "back", "oblique"];

/** World unit vector pointing away from the mid-line on `side`. */
export const out3 = (c, side) => (side === "left" ? c.lat3 : G.mul3(c.lat3, -1));
/** Image direction of a world vector (world x / y are the image axes). */
export const imgVec = (d3) => [d3[0], d3[1]];
/** a * u + b * v for 3D vectors. */
export const lin3 = (a, u, b, v) => G.add3(G.mul3(u, a), G.mul3(v, b));

const armMean = (c) => 0.5 * (abduction(c, "left") + abduction(c, "right"));
const armDiff = (c) => Math.abs(abduction(c, "left") - abduction(c, "right"));

/** Clip median of the left / right abduction difference (deg): one-arm raise? */
function armSideDiff(ctx) {
  const l = ctx.series.arm_l || [], r = ctx.series.arm_r || [];
  return G.median(l.map((v, i) => Math.abs(v - r[i])), 0);
}

/** Lateral trunk tilt relative to the start posture (deg): inclination of the
 *  trunk axis (mid-hip -> mid-shoulder) within the frontal plane, + toward the
 *  athlete's left. In a front view this is the tilt seen in the image. */
export function trunkTilt(c, key = "side_raise:tilt") {
  let a;
  if (c.ok3d()) {
    const v = c.vec3("hip", "shoulder");
    a = Math.atan2(G.dot3(v, c.lat3), G.dot3(v, UP3)) * G.DEG;
  } else {
    const d = G.sub(c.mid("shoulder"), c.mid("hip"));
    a = Math.atan2(d[0], -d[1]) * G.DEG;
  }
  return a - c.baseline(key, a);
}

export function hipBounce(ctx, rep) {
  const y = [];
  for (let t = rep.start; t < rep.end; t++) y[t] = ctx.cm(ctx.mid("hip", t)[1]);
  return rangeInRep(ctx, y, rep);
}

const elbowMean = (c) => 0.5 * (c.angle("shoulder", "elbow", "wrist", "left")
  + c.angle("shoulder", "elbow", "wrist", "right"));

const elbowStability = (ctx, rep) => rangeInRep(ctx, ctx.series.elbow, rep);

// ---- velocity track ---------------------------------------------------------
// Python picks, over the whole clip, the wrist with the larger vertical range
// (p95 - p5). Live: the same statistic over the history so far, re-estimated
// every 15 frames but only between reps (phase HOLD) so a rep is always timed
// on one wrist. When the choice flips, the track is offset so that it stays
// continuous (no fake speed spike); speeds then follow the newly chosen wrist.
const VEL_STATE = new WeakMap();
const REESTIMATE_EVERY = 15;

function wristRangeY(c, side) {
  const y = [];
  for (let t = Math.max(0, c.T - 900); t < c.T; t++) y.push(c.P("wrist", side, t)[1]);
  return G.percentile(y, 95) - G.percentile(y, 5);
}

function fasterWrist(c) {
  let s = VEL_STATE.get(c);
  if (!s) { s = { side: "left", at: -Infinity, off: [0, 0], last: null }; VEL_STATE.set(c, s); }
  if (c.t - s.at >= REESTIMATE_EVERY && (s.last == null || c.phase[c.t] === "HOLD")) {
    s.at = c.t;
    const l = wristRangeY(c, "left"), r = wristRangeY(c, "right");
    let want = s.side;
    if (Number.isFinite(l) && Number.isFinite(r)) want = l >= r ? "left" : "right";
    if (want !== s.side && s.last && G.ok(s.last)) {
      // keep the track continuous across the switch
      const prev = c.P("wrist", want, c.t - 1);
      if (G.ok(prev)) s.off = G.sub(s.last, prev);
    }
    s.side = want;
  }
  const p = G.add(c.P("wrist", s.side), s.off);
  if (G.ok(p)) s.last = p;
  return p;
}

export default defineExercise({
  key: "side_raise",
  name: "LATERAL RAISE",
  nameJa: "サイドレイズ",
  bodyPart: "shoulders",
  order: 2,
  cameraAngle: ["front"],
  descriptionJa: "腕の挙上角度(肩の高さ基準)・肩のすくみ・体幹の反動・肘角度の安定性・左右対称性を評価",
  firstPhase: "concentric",
  minRom: 30.0,          // degrees of abduction
  excursionUnit: "deg",
  velocityPoint: "wrist",
  velocityAxis: "path",
  ghostViews: ["front", "back", "oblique"],

  variants: [
    new Variant("one_arm", "ONE-ARM LATERAL RAISE", "ワンアームサイドレイズ",
      (c) => armSideDiff(c) > 35),
    new Variant("standard", "LATERAL RAISE", "サイドレイズ"),
  ],
  trackedMetrics: [
    new Metric({ key: "arm", label: "ARM", fn: armMean, good: [75, 100], warn: [65, 110], phases: ["PEAK"],
      segments: ["upper_arm", "forearm"], labelJa: "腕の挙上角度" }),
    new Metric({ key: "arm_l", label: "ARM L", fn: (c) => abduction(c, "left"), hud: false, labelJa: "左腕挙上角" }),
    new Metric({ key: "arm_r", label: "ARM R", fn: (c) => abduction(c, "right"), hud: false, labelJa: "右腕挙上角" }),
    new Metric({ key: "arm_diff", label: "L/R", fn: armDiff, good: [null, 8], warn: [null, 14], phases: ["CON", "PEAK"],
      labelJa: "左右差", views: LATERAL_VIEWS }),
    new Metric({ key: "shrug", label: "SHRUG", fn: (c) => shrugCm(c, true), unit: "cm", good: [null, 2],
      warn: [null, 3.5], segments: ["neck", "shoulders"], fmt: "{:.1f}", labelJa: "肩のすくみ" }),
    new Metric({ key: "tilt", label: "SWAY", fn: (c) => trunkTilt(c), good: [-4, 4], warn: [-8, 8], segments: ["trunk", "hips"],
      fmt: "{:+.0f}", labelJa: "体幹の傾き", views: LATERAL_VIEWS }),
    new Metric({ key: "elbow", label: "ELBOW", fn: elbowMean, labelJa: "肘角度" }),
  ],
  scoringRules: [
    new Rule({ key: "height_low", label: "挙上の高さ", feature: "arm@max", good: [75, 105], tol: 20, max: 18,
      goodMsg: "腕を肩の高さ（75〜105°）まで挙上",
      lowMsg: "挙上不足：最大 {value}°（肩の高さ未満）",
      highMsg: "挙げすぎ：最大 {value}°（僧帽筋の関与が増加）",
      adviceLow: "重量を下げ、肘が肩の高さに来るまで挙げましょう。",
      adviceHigh: "肩の高さで止め、それ以上は挙げないことで三角筋中部に負荷を集中させましょう。" }),
    new Rule({ key: "shrug", label: "肩のすくみ", feature: "shrug@max", good: [null, 2.0], tol: 3, max: 15, unit: "cm", fmt: "{:.1f}",
      goodMsg: "肩をすくめずに三角筋で挙上", highMsg: "トップで肩が {value}cm すくんでいます（僧帽筋代償）",
      adviceHigh: "肩を下げたまま、小指側から外へ遠くに放るイメージで挙げましょう。" }),
    new Rule({ key: "bounce", label: "体幹の反動", feature: hipBounce, good: [null, 3.0], tol: 4, max: 12, unit: "cm", fmt: "{:.1f}",
      goodMsg: "膝・体幹の反動なしで挙上", highMsg: "体幹が {value}cm 上下動（反動）",
      adviceHigh: "膝を軽く曲げたまま固定し、反動なしで挙げられる重量に調整しましょう。" }),
    new Rule({ key: "sway", label: "体幹の傾き", feature: "tilt@absmax", good: [-5, 5], tol: 6, max: 8, unit: "°", fmt: "{:+.0f}",
      goodMsg: "体幹が左右に傾かず安定", lowMsg: "体幹が {value}° 傾いています",
      highMsg: "体幹が {value}° 傾いています",
      adviceLow: "骨盤を正面に向けたまま腹圧で体幹を固定しましょう。",
      adviceHigh: "骨盤を正面に向けたまま腹圧で体幹を固定しましょう。" }),
    new Rule({ key: "elbow", label: "肘角度の安定", feature: elbowStability, good: [null, 15], tol: 15, max: 8, unit: "°",
      goodMsg: "肘角度を一定に保って挙上", highMsg: "レップ中に肘角度が {value}° 変化",
      adviceHigh: "肘は軽く曲げた角度で固定し、肘の曲げ伸ばしで挙げないようにしましょう。" }),
    new Rule({ key: "symmetry", label: "左右対称性", feature: "arm_diff@turn", good: [null, 8], tol: 10, max: 12,
      goodMsg: "左右の挙上角度が揃っている", highMsg: "トップで左右差 {value}°",
      adviceHigh: "鏡で左右の高さを揃えるか、弱い側を片手ずつ行い左右差を補強しましょう。",
      variants: ["standard"] }),
  ],

  strobeTracks(c) { return [c.P("wrist", "left"), c.P("wrist", "right")]; },

  /** The faster-moving wrist (both move together in a standard raise). */
  velocityTrack(c) { return fasterWrist(c); },

  /** Ideal: trunk upright, both arms rising in the frontal plane to the shoulder
   *  line. With 3D landmarks the arms are the projection of that movement for
   *  the current camera position (edge-on from the side). */
  ghostLines(c, ghost, t, progress) {
    const p = Number.isFinite(progress) ? G.clamp(progress, 0, 1) : 0;
    const a = (12 + (88 - 12) * p) / G.DEG;
    const fa = a - 10 / G.DEG;
    const hip = c.mid("hip", t);
    if (ghost.has3d) {
      const lines = [[hip, G.add(hip, [0, -0.5 * (ghost._len.left.trunk + ghost._len.right.trunk)])]];
      for (const side of ["left", "right"]) {
        const sh = c.P("shoulder", side, t);
        const o = out3(c, side);
        const el = G.add(sh, G.mul(imgVec(lin3(Math.sin(a), o, Math.cos(a), DOWN3)), ghost._len[side].upper_arm));
        const wr = G.add(el, G.mul(imgVec(lin3(Math.sin(fa), o, Math.cos(fa), DOWN3)), ghost._len[side].forearm));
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
      const lu = c.segLen("shoulder", "elbow", side);
      const lf = c.segLen("elbow", "wrist", side);
      const el = G.add(sh, G.mul([out * Math.sin(a), Math.cos(a)], lu));
      const wr = G.add(el, G.mul([out * Math.sin(fa), Math.cos(fa)], lf));
      lines.push([sh, el], [el, wr]);
    }
    lines.push([c.P("shoulder", "left", t), c.P("shoulder", "right", t)]);
    return lines;
  },

  /** The higher arm (one-arm raises included); a 3D angle, so also seen edge-on. */
  excursion(c) {
    if (c.ok3d() || c.view === "front" || c.view === "back" || c.view === "oblique") {
      const l = abduction(c, "left"), r = abduction(c, "right");
      // np.fmax: ignore a NaN side
      if (!Number.isFinite(l)) return r;
      if (!Number.isFinite(r)) return l;
      return Math.max(l, r);
    }
    return abduction(c, c.side);
  },

  detect(f) {
    const view = { front: 1.0, back: 0.9, oblique: 0.8 }[f.view] ?? 0.4;
    return view * (band(f.arm_abd_rng, 45, null, 25) * band(f.elbow_min, 125, null, 25)
      * band(f.wrist_over_head, null, 0.05, 0.1) * band(f.trunk_incl, null, 25, 15)
      * band(f.hip_motion, null, 0.1, 0.1));
  },
});
