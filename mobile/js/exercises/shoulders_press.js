// Overhead / shoulder press (side view) - port of formlens/exercises/shoulders_press.py.
// Strict vs push press by knee angle.
//
// Camera position: the joint angles (elbow, knee), the trunk lean and the seated /
// push-press classification come from the 3D landmarks and read the same from
// every side. The fore-aft bar position over the mid-foot / shoulder (the camera's
// depth axis from the front / back) and the lumbar silhouette (side only) are
// skipped where they cannot be seen.
import { band, barAheadCm, padded, trunkLean, yUpCm } from "./common.js";
import { ContourCheck, defineExercise, Metric, Rule, Variant } from "./base.js";
import * as G from "../engine/geometry.js";

function seated(ctx) {
  const thigh = [];
  for (let t = 0; t < ctx.T; t++) {
    let th = Math.abs(ctx.incline("hip", "knee", null, t));
    if (th > 90) th = 180 - th;
    thigh.push(th);
  }
  return G.median(thigh, 0) > 55;
}

function minKneeInReps(ctx) {
  const vals = G.finite(ctx.reps.map((r) => padded(ctx, "knee", r, 0.3, G.minOf)));
  return vals.length ? G.median(vals) : 180.0;
}

/** Fore-aft offset of the bar (wrist) from the shoulder joint (cm, + = in front). */
const barOverShoulderCm = (c) => c.aheadCm("shoulder", "wrist");

const lockout = (ctx, rep) => padded(ctx, "elbow", rep, 0.2, G.maxOf);

export default defineExercise({
  key: "shoulder_press",
  name: "SHOULDER PRESS",
  nameJa: "ショルダープレス",
  bodyPart: "shoulders",
  order: 1,
  cameraAngle: ["side"],
  descriptionJa: "膝角度によるストリクト/プッシュプレス分類・腰の反り(輪郭)・肘ロックアウト・ミッドフット直上フィニッシュ・エキセントリック速度を評価",
  firstPhase: "concentric",
  minRom: 12.0,
  velocityPoint: "wrist",

  variants: [
    new Variant("seated", "SEATED SHOULDER PRESS", "シーテッドショルダープレス", seated),
    new Variant("push_press", "PUSH PRESS", "プッシュプレス", (c) => minKneeInReps(c) < 170),
    new Variant("strict", "STRICT PRESS", "ストリクトプレス"),
  ],
  trackedMetrics: [
    new Metric({ key: "elbow", label: "ELBOW", fn: (c) => c.angle("shoulder", "elbow", "wrist"),
      good: [170, null], warn: [160, null], phases: ["PEAK"],
      segments: ["upper_arm", "forearm"], labelJa: "肘角度" }),
    new Metric({ key: "bar_mf", label: "BAR", fn: (c) => barAheadCm(c, "wrist"), unit: "cm",
      good: [-5, 5], warn: [-9, 9], phases: ["PEAK"], segments: ["forearm"],
      fmt: "{:+.1f}", labelJa: "バー位置(ミッドフット基準)", views: ["side", "oblique"] }),
    new Metric({ key: "bar_sh", label: "BAR/SH", fn: barOverShoulderCm, unit: "cm", fmt: "{:+.1f}", hud: false,
      labelJa: "バー位置(肩基準)", views: ["side", "oblique"] }),
    new Metric({ key: "torso", label: "TORSO", fn: (c) => trunkLean(c), good: [-8, 10], warn: [-15, 15], segments: ["trunk"],
      fmt: "{:+.0f}", labelJa: "体幹角度(-で後傾)" }),
    new Metric({ key: "knee", label: "KNEE", fn: (c) => c.angle("hip", "knee", "ankle"), segments: ["thigh", "shank"],
      labelJa: "膝角度" }),
  ],
  contourChecks: [
    new ContourCheck({ good: [-10, 10], warn: [-18, 15], labelJa: "腰部の反り", label: "LOW BACK" }),
  ],
  scoringRules: [
    new Rule({ key: "arch", label: "腰の反り", feature: "low_back@min", good: [-10, null], tol: 10, max: 20, unit: "°", fmt: "{:+.0f}",
      goodMsg: "腰を反らさずに体幹を固定", lowMsg: "挙上時に腰部が {value}° 反っています",
      adviceLow: "お尻と腹筋を締めて肋骨を下げ、腰を反らずに真上へ押しましょう。重量を下げるのも有効です。" }),
    new Rule({ key: "lean_back", label: "上体の後傾", feature: "torso@min", good: [-8, null], tol: 10, max: 10, unit: "°", fmt: "{:+.0f}",
      goodMsg: "上体が後ろへ倒れず垂直を維持", lowMsg: "上体が {value}° 後傾しています",
      adviceLow: "バーが顔の前を通過したら頭を前に入れ、体幹を垂直に戻しましょう。" }),
    new Rule({ key: "lockout", label: "肘のロックアウト", feature: lockout, good: [170, null], tol: 15, max: 12,
      goodMsg: "トップで肘を完全にロックアウト", lowMsg: "トップで肘が伸び切っていません（{value}°）",
      adviceLow: "トップで肘を伸ばし切り、肩をすくめるように押し切りましょう。" }),
    new Rule({ key: "bar_top", label: "フィニッシュ位置", feature: "bar_mf@turn", good: [-5, 5], tol: 8, max: 12, unit: "cm", fmt: "{:+.1f}",
      goodMsg: "フィニッシュでバーがミッドフット直上",
      lowMsg: "フィニッシュでバーがミッドフットより後方 {value}cm",
      highMsg: "フィニッシュでバーがミッドフットより前方 {value}cm",
      adviceLow: "バーが頭上を越えすぎています。肩の真上〜ミッドフット上で止めましょう。",
      adviceHigh: "バーが前に残っています。頭を前に入れ、バーを肩・ミッドフットの真上に収めましょう。",
      variants: ["strict", "push_press"] }),
    new Rule({ key: "bar_top_seated", label: "フィニッシュ位置", feature: "bar_sh@turn", good: [-6, 6], tol: 8, max: 12, unit: "cm", fmt: "{:+.1f}",
      goodMsg: "フィニッシュでバーが肩の真上",
      lowMsg: "フィニッシュでバーが肩より後方 {value}cm",
      highMsg: "フィニッシュでバーが肩より前方 {value}cm",
      adviceHigh: "バーを肩関節の真上で止めると肩への負担が減ります。",
      variants: ["seated"] }),
    new Rule({ key: "ecc", label: "下降テンポ", feature: "ecc_time", good: [1.0, null], tol: 0.6, max: 10, unit: "s", fmt: "{:.1f}",
      goodMsg: "下降を 1 秒以上かけて制御", lowMsg: "下降が速すぎます（{value}s）",
      adviceLow: "バーを鎖骨の高さまで 1.5〜2 秒かけて下ろしましょう。" }),
  ],
  ghostRoot: "ankle",      // legs follow the athlete, so the trunk still starts at the real hip
  ghostKeyframes: [
    [0.0, { trunk: 0, neck: 0, upper_arm: 155, forearm: 0 }],
    [1.0, { trunk: 0, neck: 3, upper_arm: 0, forearm: 0 }],
  ],

  excursion(c) { return yUpCm(c, "wrist"); },

  detect(f) {
    return band(f.trunk_incl, null, 25, 15) * band(f.wrist_over_head, 0.2, 0.9, 0.2)
      * band(f.elbow_rng, 45, null, 25) * band(f.shoulder_max, 140, null, 25)
      * band(f.hip_motion, null, 0.12, 0.12) * band(f.ankle_motion, null, 0.1, 0.1)
      * band(f.wrist_down_up, null, 0.95, 0.4)
      // the upper arm travels (an overhead triceps extension keeps it parked)
      * band(f.shoulder_rng, 40, null, 25);
  },
});
