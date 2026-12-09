// Barbell bench press (side view) - port of formlens/exercises/chest_bench_press.py.
// Camera-position independent: joint / forearm angles are 3D, heights are
// vertical image travel. Only
// the bar's position *along the body* (bar_x, the J curve) needs the side or an
// oblique view - from the head or foot end that axis points at the camera.
import { forearmFromVertical, riseCm, yDownCm } from "./common.js";
import { barHeightCm, barXRelCm, bounce, jCurve, lyingDetect, pressGhostLines } from "./press.js";
import { defineExercise, Metric, Rule, Variant } from "./base.js";

export default defineExercise({
  key: "bench_press",
  name: "BENCH PRESS",
  nameJa: "バーベルベンチプレス",
  bodyPart: "chest",
  order: 1,
  cameraAngle: ["side"],
  descriptionJa: "バー軌道(Jカーブ)・ボトム深さ/バウンス・前腕の垂直性・臀部浮き・エキセントリック速度を評価",
  firstPhase: "eccentric",
  minRom: 8.0,
  velocityPoint: "wrist",

  variants: [new Variant("flat", "BENCH PRESS", "バーベルベンチプレス")],
  trackedMetrics: [
    new Metric({ key: "bar_h", label: "BAR", fn: (c) => barHeightCm(c), unit: "cm", fmt: "{:.0f}", labelJa: "バー高さ(肩基準)" }),
    new Metric({ key: "bar_x", label: "BAR X", fn: (c) => barXRelCm(c), unit: "cm", fmt: "{:+.1f}", hud: false,
      views: ["side", "oblique"], labelJa: "バー水平位置(肩基準)" }),
    new Metric({ key: "elbow", label: "ELBOW", fn: (c) => c.angle("shoulder", "elbow", "wrist"),
      segments: ["upper_arm"], labelJa: "肘角度" }),
    new Metric({ key: "forearm", label: "FOREARM", fn: forearmFromVertical, good: [null, 12], warn: [null, 20],
      phases: ["ECC", "BTM", "CON"], segments: ["forearm"], labelJa: "前腕の傾き" }),
    new Metric({ key: "hip_lift", label: "HIPS", fn: (c) => riseCm(c, "hip"), unit: "cm", good: [null, 2],
      warn: [null, 4], segments: ["hips", "thigh"], fmt: "{:.1f}", labelJa: "臀部の浮き" }),
  ],
  scoringRules: [
    new Rule({ key: "depth", label: "ボトム深さ", feature: "bar_h@turn", good: [null, 14], tol: 10, max: 15, unit: "cm",
      goodMsg: "バーを胸まで下ろしてフルレンジを確保",
      highMsg: "ボトムが浅い：バーが肩から {value}cm 上で切り返し",
      adviceHigh: "バーをみぞおち〜乳首の高さで胸に軽く触れるまで下ろしましょう。" }),
    new Rule({ key: "j_curve", label: "バー軌道(Jカーブ)", feature: jCurve, good: [2, 18], tol: 6, max: 10, unit: "cm", fmt: "{:+.1f}",
      goodMsg: "トップは肩の上・ボトムは胸の下部という自然な J カーブ",
      lowMsg: "J カーブが不足：ボトムでのバー位置が {value}cm（肩寄り/頭側）",
      highMsg: "バーが足側へ {value}cm 流れています",
      adviceLow: "下ろす位置はみぞおち寄りに。肘を軽く畳み (45〜70°)、肩への負担を減らしましょう。",
      adviceHigh: "ボトム位置が低すぎます。乳首〜みぞおちの間に下ろし、押し上げで肩の上へ戻しましょう。", views: ["side", "oblique"] }),
    new Rule({ key: "forearm", label: "前腕の垂直性", feature: "forearm@turn", good: [null, 12], tol: 12, max: 15,
      goodMsg: "ボトムで前腕がほぼ垂直（力が真っ直ぐバーに伝達）",
      highMsg: "ボトムで前腕が {value}° 傾いています",
      adviceHigh: "グリップ幅を調整し、ボトムで手首が肘の真上に来る位置を探しましょう。" }),
    new Rule({ key: "bounce", label: "バウンス", feature: bounce, good: [null, 0.30], tol: 0.3, max: 12, unit: "m/s", fmt: "{:.2f}",
      goodMsg: "胸でのバウンスなしで切り返し",
      highMsg: "ボトム直前の速度 {value}m/s：胸でバウンスさせています",
      adviceHigh: "ボトム手前で減速し、胸に触れたら一瞬静止してから押し上げましょう。" }),
    new Rule({ key: "hip_lift", label: "臀部の浮き", feature: "hip_lift@max", good: [null, 2.0], tol: 4, max: 15, unit: "cm", fmt: "{:.1f}",
      goodMsg: "臀部をベンチに接地したまま挙上", highMsg: "臀部が {value}cm 浮いています",
      adviceHigh: "脚の踏ん張りは床を前後に押す方向へ。重量を少し下げて臀部接地を優先しましょう。" }),
    new Rule({ key: "ecc_tempo", label: "下降テンポ", feature: "ecc_time", good: [1.0, null], tol: 0.6, max: 10, unit: "s", fmt: "{:.1f}",
      goodMsg: "エキセントリックを 1 秒以上かけて制御", lowMsg: "下降が速すぎます（{value}s）",
      adviceLow: "2 秒かけてバーを下ろし、肩甲骨の寄せを保ちましょう。" }),
  ],
  ghostRoot: "shoulder",

  ghostLines(c, ghost, t, progress) { return pressGhostLines(c, ghost, t, progress, 0.35, 0.3); },

  excursion(c) { return yDownCm(c, "wrist"); },

  detect(f) {
    // side view cannot tell a bar from dumbbells -> bench is the default
    return lyingDetect(f) * (f.view === "side" ? 1.0 : 0.85);
  },
});
