// Lat pulldown (back or side view) - port of formlens/exercises/back_lat_pulldown.py.
//
// Camera-position independent: the bar height and the rep signal are vertical
// distances, trunk lean / elbow are 3D angles, the shoulder shrug is a 3D
// distance and the grip width (wide / close variant) a 3D left-right distance.
// Only the left-right hand height difference needs both arms in view (front /
// back / oblique).
import { band, lrHeightDiffCm, rangeInRep, shrugCm, trunkLean, yDownCm } from "./common.js";
import { gripKnown, gripRatio } from "./back_pullup.js";
import { defineExercise, Metric, Rule, Variant } from "./base.js";

const frontal = (c) => c.view === "front" || c.view === "back";

/** Hands (bar) height above the shoulders (cm): a vertical distance, true to
 *  scale from every camera position (both arms averaged when both are in view). */
function barVsShoulder(c) {
  const w = frontal(c) ? c.mid("wrist") : c.P("wrist");
  const s = frontal(c) ? c.mid("shoulder") : c.P("shoulder");
  return c.dyCm(s, w);
}

const torsoSwing = (ctx, rep) => rangeInRep(ctx, ctx.series.torso, rep);

export default defineExercise({
  key: "lat_pulldown",
  name: "LAT PULLDOWN",
  nameJa: "ラットプルダウン",
  bodyPart: "back",
  order: 2,
  cameraAngle: ["back", "side"],
  descriptionJa: "引き切り位置(ROM)・過度な体幹後傾(チーティング)・肩のすくみ・左右対称性・テンポを評価",
  firstPhase: "concentric",
  minRom: 12.0,
  velocityPoint: "wrist",

  variants: [
    new Variant("wide", "LAT PULLDOWN / WIDE", "ラットプルダウン（ワイドグリップ）",
      (c) => gripKnown(c) && gripRatio(c) > 1.7),
    new Variant("close", "LAT PULLDOWN / CLOSE", "ラットプルダウン（ナローグリップ）",
      (c) => gripKnown(c) && gripRatio(c) < 1.1),
    new Variant("standard", "LAT PULLDOWN", "ラットプルダウン"),
  ],
  trackedMetrics: [
    new Metric({ key: "bar", label: "BAR", fn: barVsShoulder, unit: "cm", good: [null, 15], warn: [null, 25],
      phases: ["PEAK"], segments: ["forearm", "upper_arm"], fmt: "{:+.0f}", labelJa: "バー高さ(肩基準)" }),
    new Metric({ key: "torso", label: "TORSO", fn: (c) => trunkLean(c), good: [-25, 10], warn: [-35, 15], segments: ["trunk"],
      fmt: "{:+.0f}", labelJa: "体幹角度(-で後傾)" }),
    new Metric({ key: "shrug", label: "SHRUG", fn: (c) => shrugCm(c), unit: "cm", good: [null, 0.5],
      warn: [null, 2], phases: ["PEAK", "CON"], segments: ["neck", "shoulders"],
      fmt: "{:+.1f}", labelJa: "肩のすくみ" }),
    new Metric({ key: "elbow", label: "ELBOW", fn: (c) => c.angle("shoulder", "elbow", "wrist"), labelJa: "肘角度" }),
    new Metric({ key: "lr_diff", label: "L/R", fn: (c) => lrHeightDiffCm(c, "wrist"), unit: "cm",
      good: [null, 4], warn: [null, 7], fmt: "{:.1f}", views: ["front", "back", "oblique"],
      segments: ["forearm", "upper_arm"], labelJa: "左右差(手首高さ)" }),
  ],
  scoringRules: [
    new Rule({ key: "rom", label: "引き切り位置", feature: "bar@min", good: [null, 15], tol: 15, max: 20, unit: "cm", fmt: "{:+.0f}",
      goodMsg: "バーを上胸（顎下）まで引き切り",
      highMsg: "引き切り不足：バーが肩より {value}cm 上で切り返し",
      adviceHigh: "胸を張ってバーを鎖骨〜上胸まで引き、肘を体側へ下ろし切りましょう。" }),
    new Rule({ key: "lean_back", label: "過度な後傾", feature: "torso@min", good: [-25, null], tol: 15, max: 12, unit: "°", fmt: "{:+.0f}",
      goodMsg: "体幹後傾を 25° 以内に保持", lowMsg: "体幹が {value}° 後傾しすぎています",
      adviceLow: "上体を倒しすぎると広背筋より僧帽筋・腕の関与が増えます。やや後傾で固定しましょう。" }),
    new Rule({ key: "cheat", label: "反動(チーティング)", feature: torsoSwing, good: [null, 12], tol: 12, max: 15, unit: "°",
      goodMsg: "上体の反動を使わずに引けている",
      highMsg: "1 レップ中に上体が {value}° 揺れています（反動）",
      adviceHigh: "上体の角度を固定し、重量を 1 段階下げて背中で引く感覚を優先しましょう。" }),
    new Rule({ key: "shrug", label: "肩のすくみ", feature: "shrug@turn", good: [null, 0.5], tol: 3, max: 10, unit: "cm", fmt: "{:+.1f}",
      goodMsg: "引き切りで肩を下制できている",
      highMsg: "引き切りで肩が {value}cm すくんでいます",
      adviceHigh: "引き始めに肩甲骨を下げる（肩を耳から遠ざける）動作を先行させましょう。" }),
    new Rule({ key: "symmetry", label: "左右対称性", feature: "lr_diff@max", good: [null, 4.0], tol: 6, max: 12, unit: "cm", fmt: "{:.1f}",
      goodMsg: "左右均等に引けている", highMsg: "左右の手の高さに最大 {value}cm の差",
      adviceHigh: "弱い側を意識し、片手ずつのケーブルプルダウンで左右差を補強しましょう。",
      views: ["front", "back", "oblique"] }),
    new Rule({ key: "ecc", label: "戻しのテンポ", feature: "ecc_time", good: [1.2, null], tol: 0.7, max: 10, unit: "s", fmt: "{:.1f}",
      goodMsg: "戻しを 1.2 秒以上かけて制御", lowMsg: "戻しが速すぎます（{value}s）",
      adviceLow: "ウエイトに引っ張られず、2 秒かけて腕を伸ばしましょう。" }),
  ],
  ghostRoot: "hip",
  ghostKeyframes: [
    [0.0, { trunk: -8, neck: -2 }],
    [1.0, { trunk: -15, neck: -8 }],
  ],

  excursion(c) { return yDownCm(c, "wrist"); },

  detect(f) {
    return band(f.wrist_over_head, 0.25, 0.95, 0.2) * band(f.hip_motion, null, 0.08, 0.1)
      * band(f.thigh_incl, 55, null, 25) * band(f.wrist_rel_y_rng, 0.35, null, 0.2)
      * band(f.trunk_incl, null, 35, 15) * band(f.wrist_down_up, 1.05, null, 0.4);
  },
});
