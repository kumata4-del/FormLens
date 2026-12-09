// Barbell back squat (side view) - port of formlens/exercises/legs_squat.py.
import { band, barAheadCm, riseCm, trunkLean, yDownCm } from "./common.js";
import { ContourCheck, defineExercise, Metric, RepTag, Rule, Variant } from "./base.js";
import * as G from "../engine/geometry.js";

/** Hip below knee (deg): + when the hip is lower than the knee (below parallel).
 *  Elevation of the 3D thigh, so the depth reads the same from any camera position. */
function thighAngle(c) { return -c.elevation("knee", "hip"); }

function depthTag(ctx, rep) {
  const m = G.maxOf((ctx.series.thigh || []).slice(rep.start, rep.end));
  if (m >= 15) return "full";
  if (m >= -10) return "parallel";
  return "half";
}

/** Most common depth tag over the scored reps == value (Python: max(set(tags), key=tags.count)). */
function majority(ctx, value) {
  const tags = Object.values(ctx.repTags || {}).map((t) => t && t.depth);
  if (!tags.length) return false;
  const counts = new Map();
  for (const t of tags) counts.set(t, (counts.get(t) || 0) + 1);
  let best = null, bestN = -1;
  for (const [t, n] of counts) if (n > bestN) { best = t; bestN = n; }
  return best === value;
}

export default defineExercise({
  key: "squat",
  name: "SQUAT",
  nameJa: "スクワット",
  bodyPart: "legs",
  order: 1,
  cameraAngle: ["side"],
  descriptionJa: "深さ・バー軌道・体幹前傾・バットウィンク・エキセントリック速度を評価",
  firstPhase: "eccentric",
  minRom: 10.0,
  velocityPoint: "shoulder",   // bar rests on the upper back ~ shoulder landmark

  variants: [
    new Variant("full", "BACK SQUAT / FULL", "バックスクワット（フル）", (c) => majority(c, "full")),
    new Variant("half", "BACK SQUAT / HALF", "バックスクワット（ハーフ）", (c) => majority(c, "half")),
    new Variant("parallel", "BACK SQUAT / PARALLEL", "バックスクワット（パラレル）"),
  ],
  repTags: [new RepTag("depth", "深さ", depthTag)],

  trackedMetrics: [
    new Metric({ key: "knee", label: "KNEE", fn: (c) => c.angle("hip", "knee", "ankle"),
      segments: ["thigh", "shank"], labelJa: "膝角度" }),
    new Metric({ key: "hip", label: "HIP", fn: (c) => c.angle("shoulder", "hip", "knee"), labelJa: "股関節角度" }),
    new Metric({ key: "torso", label: "TORSO", fn: trunkLean, good: [null, 45], warn: [null, 55],
      segments: ["trunk", "neck"], labelJa: "体幹前傾角" }),
    new Metric({ key: "bar", label: "BAR", fn: (c) => barAheadCm(c, "shoulder"), unit: "cm",
      good: [-5, 5], warn: [-9, 9], segments: ["upper_arm", "forearm", "shoulders"],
      fmt: "{:+.1f}", labelJa: "バー位置(ミッドフット基準)" }),
    new Metric({ key: "thigh", label: "DEPTH", fn: thighAngle, good: [-5, null], warn: [-15, null], phases: ["BTM"],
      segments: ["thigh"], fmt: "{:+.0f}", labelJa: "大腿角(+で平行以下)" }),
    new Metric({ key: "heel", label: "HEEL", fn: (c) => riseCm(c, "heel"), unit: "cm", good: [null, 1.5], warn: [null, 3],
      segments: ["foot"], hud: false, fmt: "{:.1f}", labelJa: "踵の浮き" }),
  ],
  contourChecks: [
    new ContourCheck({ good: [-12, 8], warn: [-18, 15], labelJa: "腰部の丸まり(バットウィンク)" }),
  ],
  scoringRules: [
    new Rule({ key: "depth", label: "深さ", feature: "thigh@max", good: [-5, null], tol: 25, max: 20, unit: "°",
      goodMsg: "ボトムで大腿が床と平行以下まで到達",
      lowMsg: "深さ不足：ボトムの大腿角 {value}°（水平より上）",
      adviceLow: "股関節を先に引き、膝を前に出しながら大腿が床と平行になるまでしゃがみましょう。"
        + "ボックスに軽く触れる練習が有効です。",
      variants: ["parallel", "full"] }),
    new Rule({ key: "bar_path", label: "バー軌道", feature: "bar@absmax", good: [-5, 5], tol: 8, max: 15, unit: "cm", fmt: "{:+.1f}",
      goodMsg: "バーがミッドフット直上（±5cm以内）を通過",
      lowMsg: "バーがミッドフットより後方に {value}cm ずれています",
      highMsg: "バーがミッドフットより前方に {value}cm ずれています",
      adviceLow: "体重が踵に乗りすぎています。足裏全体で床を押し、バーを土踏まずの真上に保ちましょう。",
      adviceHigh: "つま先側に重心が流れています。切り返しで胸を起こし、バーを土踏まず上に戻しましょう。" }),
    new Rule({ key: "torso", label: "体幹前傾", feature: "torso@max", good: [null, 50], tol: 15, max: 12,
      goodMsg: "体幹前傾を 50° 以内に制御",
      highMsg: "体幹前傾 {value}° が大きすぎます（目安 ≤ {hi}°）",
      adviceHigh: "胸を張って上体を起こし、膝をもう少し前に出しましょう。足首の可動性ドリルも有効です。" }),
    new Rule({ key: "butt_wink", label: "腰の丸まり", feature: "low_back@max", good: [null, 8], tol: 12, max: 15, unit: "°", fmt: "{:+.0f}",
      goodMsg: "ボトムでも腰部ニュートラルを維持（バットウィンクなし）",
      highMsg: "ボトムで腰部が {value}° 丸まっています（バットウィンク）",
      adviceHigh: "骨盤が後傾し始める手前の深さで止めるか、ハムストリング・股関節の柔軟性を高めましょう。" }),
    new Rule({ key: "ecc_tempo", label: "下降テンポ", feature: "ecc_time", good: [1.0, null], tol: 0.6, max: 10, unit: "s", fmt: "{:.1f}",
      goodMsg: "エキセントリックを 1 秒以上かけてコントロール",
      lowMsg: "下降が速すぎます（{value}s）",
      adviceLow: "下降は 2 秒程度かけ、ボトムで反動を使わずに切り返しましょう。" }),
    new Rule({ key: "heel", label: "踵の浮き", feature: "heel@max", good: [null, 1.5], tol: 3, max: 8, unit: "cm", fmt: "{:.1f}",
      goodMsg: "踵を床に接地したまま挙上", highMsg: "踵が {value}cm 浮いています",
      adviceHigh: "足首の背屈可動域を改善するか、ヒールアップシューズの使用を検討しましょう。" }),
  ],

  ghostRoot: "ankle",
  ghostKeyframes: [
    [0.0, { shank: 2, thigh: -2, trunk: 5, neck: 10 }],
    [0.5, { shank: 20, thigh: -40, trunk: 25, neck: 30 }],
    [1.0, { shank: 32, thigh: -82, trunk: 42, neck: 45 }],
  ],

  excursion(c) { return yDownCm(c, "hip"); },

  detect(f) {
    return band(f.trunk_incl, 0, 55, 20) * band(f.knee_rng, 45, null, 25)
      * band(f.hip_motion, 0.3, null, 0.2) * band(f.ankle_height_diff, null, 0.25, 0.3)
      * band(f.ankle_motion, null, 0.1, 0.15) * band(f.wrist_below_hip, null, 0.2, 0.3)
      * band(f.wrist_over_head, null, 0.3, 0.4) * band(f.elbow_rng, null, 40, 40);
  },

  advice(ctx, summary) {
    if (ctx.variant && ctx.variant.key === "half") {
      return ["ハーフスクワットとして評価しました（深さは減点対象外）。フルレンジの筋肥大効果を狙う場合は"
        + "パラレル以下を目指しましょう。"];
    }
    return [];
  },
});
