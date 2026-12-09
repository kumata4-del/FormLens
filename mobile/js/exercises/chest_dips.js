// Parallel-bar dips (side view) - port of formlens/exercises/chest_dips.py.
// Camera-position independent: trunk lean and elbow are 3D angles, depth and
// the rep signal are vertical travel, the shrug is a 3D length. Only the
// fore-aft swing of the legs needs the side or an oblique view.
import { band, setMedian, shrugCm, trunkLean, yDownCm } from "./common.js";
import { defineExercise, Metric, Rule, Variant } from "./base.js";
import * as G from "../engine/geometry.js";

/** Fore-aft travel of the ankles relative to the hands on the bars (cm). */
function swingCm(ctx, rep) {
  const x = [];
  for (let t = rep.start; t < rep.end; t++) x.push(ctx.aheadCm("wrist", "ankle", null, t));
  const f = G.finite(x);
  return f.length ? G.percentile(f, 95) - G.percentile(f, 5) : NaN;
}

function isChest(ctx) {
  const v = setMedian(ctx, "torso", G.maxOf);
  return Number.isFinite(v) && v >= 25;
}

export default defineExercise({
  key: "dips",
  name: "DIPS",
  nameJa: "ディップス",
  bodyPart: "chest",
  order: 4,
  cameraAngle: ["side"],
  descriptionJa: "体幹前傾によるフォーム分類(胸/三頭)・ボトム深さ(肩と肘の高さ)・肩のすくみ・テンポを評価",
  firstPhase: "eccentric",
  minRom: 8.0,
  velocityPoint: "shoulder",

  variants: [
    new Variant("chest", "CHEST DIP", "チェストディップ（胸寄り）", isChest),
    new Variant("triceps", "TRICEPS DIP", "トライセプスディップ（三頭寄り）"),
  ],
  trackedMetrics: [
    new Metric({ key: "torso", label: "TORSO", fn: (c) => trunkLean(c), segments: ["trunk"], labelJa: "体幹前傾角" }),
    new Metric({ key: "sh_elbow", label: "DEPTH", fn: (c) => c.upCm("elbow", "shoulder"), unit: "cm",
      good: [-8, 3], warn: [-12, 8], phases: ["BTM"], segments: ["upper_arm"], fmt: "{:+.0f}", labelJa: "肩の高さ(肘基準)" }),
    new Metric({ key: "elbow", label: "ELBOW", fn: (c) => c.angle("shoulder", "elbow", "wrist"),
      segments: ["forearm"], labelJa: "肘角度" }),
    new Metric({ key: "shrug", label: "SHRUG", fn: (c) => shrugCm(c), unit: "cm", good: [null, 2.5], warn: [null, 4],
      segments: ["neck", "shoulders"], fmt: "{:.1f}", labelJa: "肩のすくみ" }),
  ],
  scoringRules: [
    new Rule({ key: "depth", label: "ボトム深さ", feature: "sh_elbow@turn", good: [-8, 3], tol: 8, max: 18, unit: "cm", fmt: "{:+.0f}",
      goodMsg: "肩が肘の高さまで下がる適正な深さ",
      highMsg: "ボトムが浅い：肩が肘より {value}cm 高い位置で切り返し",
      lowMsg: "深すぎ：肩が肘より {value}cm 低い（肩前面への負担大）",
      adviceHigh: "上腕が床と平行になる（肩と肘が同じ高さ）まで下ろしましょう。",
      adviceLow: "上腕が床と平行になった所で切り返し、肩関節前面のストレスを避けましょう。" }),
    new Rule({ key: "shrug", label: "肩のすくみ", feature: "shrug@max", good: [null, 2.5], tol: 3, max: 12, unit: "cm", fmt: "{:.1f}",
      goodMsg: "肩甲骨を下制したまま動作（すくみなし）",
      highMsg: "ボトムで肩が {value}cm すくんでいます",
      adviceHigh: "肩を耳から遠ざけ、胸を張ったまま下ろしましょう。" }),
    new Rule({ key: "lockout", label: "トップの伸展", feature: "elbow@max", good: [155, null], tol: 20, max: 8,
      goodMsg: "トップで肘を伸展", lowMsg: "トップで肘が伸び切っていません（{value}°）",
      adviceLow: "毎レップ肘を伸ばし切ってから次のレップへ。" }),
    new Rule({ key: "swing", label: "脚の振り", feature: swingCm, good: [null, 10], tol: 10, max: 8, unit: "cm", fmt: "{:.0f}",
      goodMsg: "下半身の振りを抑えて安定", highMsg: "脚が {value}cm 前後に振れています",
      adviceHigh: "膝を軽く曲げて足首を組み、体幹を固めて反動を使わないようにしましょう。", views: ["side", "oblique"] }),
    new Rule({ key: "ecc_tempo", label: "下降テンポ", feature: "ecc_time", good: [1.0, null], tol: 0.6, max: 10, unit: "s", fmt: "{:.1f}",
      goodMsg: "下降を 1 秒以上かけて制御", lowMsg: "下降が速すぎます（{value}s）",
      adviceLow: "2 秒かけて下ろし、ボトムで反動を使わずに切り返しましょう。" }),
  ],
  ghostRoot: "wrist",

  ghostAngles(c, t, progress) {
    const chest = c.variant != null && c.variant.key === "chest";
    const [top, bottom] = chest ? [15, 35] : [3, 12];
    return { forearm: 180.0, upper_arm: 180.0 + 75.0 * progress, trunk: top + (bottom - top) * progress };
  },

  excursion(c) { return yDownCm(c, "shoulder"); },

  detect(f) {
    return band(f.trunk_incl, 0, 45, 20) * band(f.wrist_over_shoulder, null, 0.1, 0.2)
      * band(f.elbow_rng, 40, null, 25) * band(f.shoulder_motion, 0.2, null, 0.15)
      * band(f.ankle_motion, 0.15, null, 0.12) * band(f.wrist_rel_y_rng, 0.2, null, 0.15);
  },
});
