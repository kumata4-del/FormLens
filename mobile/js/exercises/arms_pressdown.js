// Triceps pressdown (cable, side view) - port of formlens/exercises/arms_pressdown.py.
import { band, elbowDriftCm, padded, rangeInRep, trunkLean, upperArmFromDown } from "./common.js";
import { armTrack } from "./arms_curl.js";
import { defineExercise, Metric, Rule, Variant } from "./base.js";
import * as G from "../engine/geometry.js";

const upperArmMove = (ctx, rep) => rangeInRep(ctx, ctx.series.upper_arm, rep);
const elbowFix = (ctx, rep) => rangeInRep(ctx, ctx.series.elbow_drift, rep);
const torsoChange = (ctx, rep) => rangeInRep(ctx, ctx.series.torso, rep);
const lockout = (ctx, rep) => padded(ctx, "elbow", rep, 0.3, G.maxOf);

export default defineExercise({
  ...armTrack,
  key: "triceps_pressdown",
  name: "TRICEPS PRESSDOWN",
  nameJa: "トライセプスプレスダウン",
  bodyPart: "arms",
  order: 2,
  cameraAngle: ["side"],
  descriptionJa: "肘の固定性(前後ブレ)・ボトムの完全伸展・上体の被せすぎ(体重乗せ)・テンポを評価",
  firstPhase: "concentric",
  minRom: 35.0,             // degrees of elbow extension
  excursionUnit: "deg",
  velocityPoint: "wrist_track",
  velocityAxis: "path",

  variants: [new Variant("cable", "TRICEPS PRESSDOWN", "トライセプスプレスダウン")],
  trackedMetrics: [
    new Metric({ key: "elbow", label: "ELBOW", fn: (c) => c.angle("shoulder", "elbow", "wrist"),
      good: [165, null], warn: [155, null], phases: ["PEAK"], segments: ["forearm"], labelJa: "肘角度" }),
    new Metric({ key: "upper_arm", label: "U-ARM", fn: upperArmFromDown, good: [-15, 20], warn: [-25, 30],
      segments: ["upper_arm"], fmt: "{:+.0f}", labelJa: "上腕の角度" }),
    new Metric({ key: "elbow_drift", label: "ELB DRIFT", fn: elbowDriftCm, unit: "cm", good: [-4, 4], warn: [-7, 7],
      segments: ["upper_arm"], fmt: "{:+.1f}", labelJa: "肘の前後ブレ", views: ["side", "oblique"] }),
    new Metric({ key: "torso", label: "TORSO", fn: trunkLean, good: [-5, 25], warn: [-10, 35], segments: ["trunk"],
      fmt: "{:+.0f}", labelJa: "上体の前傾" }),
  ],
  scoringRules: [
    new Rule({ key: "elbow_fix", label: "肘の固定", feature: elbowFix, good: [null, 5], tol: 6, max: 15, unit: "cm", fmt: "{:.1f}",
      goodMsg: "肘を体側に固定したまま動作", highMsg: "肘が前後に {value}cm ブレています",
      adviceHigh: "脇を軽く締めて肘の位置を固定し、肘から先だけを動かしましょう。", views: ["side", "oblique"] }),
    new Rule({ key: "upper_arm", label: "上腕の動き", feature: upperArmMove, good: [null, 12], tol: 12, max: 12, unit: "°",
      goodMsg: "上腕の角度を一定に保持", highMsg: "レップ中に上腕が {value}° 動いています",
      adviceHigh: "上腕を動かすと広背筋・胸に負荷が逃げます。肩を固定しましょう。" }),
    new Rule({ key: "lockout", label: "ボトムの完全伸展", feature: lockout, good: [165, null], tol: 20, max: 15,
      goodMsg: "ボトムで肘を完全伸展", lowMsg: "ボトムで肘が伸び切っていません（{value}°）",
      adviceLow: "ボトムで肘を伸ばし切り、上腕三頭筋を 1 秒絞りましょう。" }),
    new Rule({ key: "lean", label: "上体の被せすぎ", feature: "torso@max", good: [null, 25], tol: 15, max: 10, unit: "°", fmt: "{:+.0f}",
      goodMsg: "上体の前傾を適度に保持", highMsg: "上体が {value}° 前傾し被さっています",
      adviceHigh: "上体はやや前傾程度に留め、体重でケーブルを押し下げないようにしましょう。" }),
    new Rule({ key: "weight_shift", label: "体重乗せ", feature: torsoChange, good: [null, 8], tol: 10, max: 12, unit: "°",
      goodMsg: "体重を乗せずに腕の力で押し切り", highMsg: "押し込み時に上体が {value}° 動いています（体重乗せ）",
      adviceHigh: "重量を下げ、上体を固定したまま三頭筋だけで押し下げましょう。" }),
    new Rule({ key: "ecc", label: "戻しのテンポ", feature: "ecc_time", good: [1.0, null], tol: 0.6, max: 10, unit: "s", fmt: "{:.1f}",
      goodMsg: "戻しを 1 秒以上かけて制御", lowMsg: "戻しが速すぎます（{value}s）",
      adviceLow: "ケーブルに引っ張られず、2 秒かけて肘を曲げ戻しましょう。" }),
  ],
  ghostRoot: "hip",
  ghostKeyframes: [
    [0.0, { trunk: 12, neck: 15, upper_arm: 175, forearm: 70 }],
    [1.0, { trunk: 12, neck: 15, upper_arm: 175, forearm: 178 }],
  ],

  excursion(c) { return c.angle("shoulder", "elbow", "wrist"); },

  detect(f) {
    return band(f.trunk_incl, null, 35, 15) * band(f.elbow_rng, 45, null, 25)
      * band(f.elbow_min, 60, 115, 20) * band(f.upper_arm_rng, null, 25, 20)
      * band(f.wrist_over_shoulder, null, 0.05, 0.1) * band(f.hip_motion, null, 0.08, 0.08);
  },
});
