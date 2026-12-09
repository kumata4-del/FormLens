// Dumbbell press (side / front-oblique view) - port of formlens/exercises/chest_dumbbell_press.py.
// Camera-position independent (3D angles, vertical image travel). The left / right height difference of the dumbbells needs both arms in
// view: front / back / oblique; the lockout sway along the body side / oblique.
import { forearmFromVertical, lrHeightDiffCm, yDownCm } from "./common.js";
import { elbowBelowCm, lyingDetect, pressGhostLines, topSway } from "./press.js";
import { defineExercise, Metric, Rule, Variant } from "./base.js";

export default defineExercise({
  key: "dumbbell_press",
  name: "DUMBBELL PRESS",
  nameJa: "ダンベルプレス",
  bodyPart: "chest",
  order: 2,
  cameraAngle: ["side", "oblique", "front"],
  descriptionJa: "ボトムのROM・前腕の垂直性・トップの安定性・エキセントリック速度・左右対称性を評価",
  firstPhase: "eccentric",
  minRom: 8.0,
  velocityPoint: "wrist",

  variants: [new Variant("flat", "DUMBBELL PRESS", "ダンベルプレス")],
  trackedMetrics: [
    new Metric({ key: "elbow_depth", label: "DEPTH", fn: (c) => elbowBelowCm(c), unit: "cm", good: [0, null], warn: [-5, null],
      phases: ["BTM"], segments: ["upper_arm"], fmt: "{:+.0f}", labelJa: "肘の深さ(肩基準)" }),
    new Metric({ key: "elbow", label: "ELBOW", fn: (c) => c.angle("shoulder", "elbow", "wrist"), labelJa: "肘角度" }),
    new Metric({ key: "forearm", label: "FOREARM", fn: forearmFromVertical, good: [null, 12], warn: [null, 20],
      phases: ["ECC", "BTM", "CON"], segments: ["forearm"], labelJa: "前腕の傾き" }),
    new Metric({ key: "lr_diff", label: "L/R", fn: (c) => lrHeightDiffCm(c, "wrist"), unit: "cm",
      good: [null, 4], warn: [null, 7], segments: ["forearm", "upper_arm"], fmt: "{:.1f}",
      views: ["front", "back", "oblique"], labelJa: "左右差(手首高さ)" }),
  ],
  scoringRules: [
    new Rule({ key: "rom", label: "ボトムROM", feature: "elbow_depth@max", good: [0, null], tol: 8, max: 20, unit: "cm", fmt: "{:+.0f}",
      goodMsg: "肘が肩の高さ以下まで下がるフルレンジ",
      lowMsg: "可動域不足：肘が肩より {value}cm（マイナス=高い位置）で切り返し",
      adviceLow: "ダンベルの重量を下げ、胸のストレッチを感じる位置（肘が体幹より少し下）まで下ろしましょう。" }),
    new Rule({ key: "forearm", label: "前腕の垂直性", feature: "forearm@turn", good: [null, 12], tol: 12, max: 15,
      goodMsg: "ボトムで前腕がほぼ垂直", highMsg: "ボトムで前腕が {value}° 傾いています",
      adviceHigh: "ダンベルを手首の真上に置いたまま、肘の真上で上下させましょう。" }),
    new Rule({ key: "top_sway", label: "トップの安定性", feature: topSway, good: [null, 3.0], tol: 4, max: 10, unit: "cm", fmt: "{:.1f}",
      goodMsg: "トップでダンベルが安定（横ブレ小）",
      highMsg: "トップでダンベルが {value}cm 揺れています",
      adviceHigh: "トップで肘を軽くロックし、ダンベル同士をぶつけずに静止させましょう。", views: ["side", "oblique"] }),
    new Rule({ key: "ecc_tempo", label: "下降テンポ", feature: "ecc_time", good: [1.0, null], tol: 0.6, max: 10, unit: "s", fmt: "{:.1f}",
      goodMsg: "エキセントリックを 1 秒以上かけて制御", lowMsg: "下降が速すぎます（{value}s）",
      adviceLow: "2 秒かけて弧を描くように下ろし、胸のストレッチを感じましょう。" }),
    new Rule({ key: "symmetry", label: "左右対称性", feature: "lr_diff@max", good: [null, 4.0], tol: 6, max: 15, unit: "cm", fmt: "{:.1f}",
      goodMsg: "左右のダンベル高さが揃っている", highMsg: "左右の高さに最大 {value}cm の差",
      adviceHigh: "弱い側に合わせた重量でテンポを揃え、片側ずつのプレスで左右差を補強しましょう。",
      views: ["front", "back", "oblique"] }),
  ],
  ghostRoot: "shoulder",

  ghostLines(c, ghost, t, progress) { return pressGhostLines(c, ghost, t, progress, 0.6, 0.1); },

  excursion(c) { return yDownCm(c, "wrist"); },

  detect(f) {
    return lyingDetect(f) * (f.view === "front" || f.view === "oblique" ? 1.0 : 0.9);
  },
});
