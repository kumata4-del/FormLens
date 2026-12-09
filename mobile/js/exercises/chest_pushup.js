// Push-up (side view) - port of formlens/exercises/chest_pushup.py.
// Camera-position independent: body line, head position and elbow are 3D
// angles, heights are vertical image travel.
import { band, bodyLineDev, yDownCm } from "./common.js";
import { defineExercise, Metric, Rule, Variant } from "./base.js";
import * as G from "../engine/geometry.js";

/** Head relative to the trunk line (deg): + = head drops toward the floor (the
 *  ear in front of the hip-shoulder line), - = head lifted. 3D bend of the
 *  hip - shoulder - ear line (left-right mid-points). */
function headDrop(c) { return -c.lineDev("hip", "shoulder", "ear"); }

/** Shoulder height above the wrist (cm). */
function chestHeightCm(c) { return c.upCm("wrist", "shoulder"); }

/** Hands higher than feet (cm): + incline push-up, - decline push-up.
 *  Median over the recorded clip (variant decisions run on history). */
function handsVsFeetCm(ctx) {
  const v = [];
  for (let t = 0; t < ctx.T; t++) v.push(ctx.upCm("ankle", "wrist", null, t));
  return G.median(v, 0);
}

export default defineExercise({
  key: "push_up",
  name: "PUSH-UP",
  nameJa: "プッシュアップ",
  bodyPart: "chest",
  order: 3,
  cameraAngle: ["side"],
  descriptionJa: "頭〜肩〜腰〜足首の一直線(腰落ち/尻上がり)・胸の深さ・肘角度・テンポを評価",
  firstPhase: "eccentric",
  minRom: 6.0,
  velocityPoint: "shoulder",

  variants: [
    new Variant("incline", "INCLINE PUSH-UP", "インクラインプッシュアップ", (c) => handsVsFeetCm(c) > 20),
    new Variant("decline", "DECLINE PUSH-UP", "デクラインプッシュアップ", (c) => handsVsFeetCm(c) < -20),
    new Variant("standard", "PUSH-UP", "プッシュアップ"),
  ],
  trackedMetrics: [
    new Metric({ key: "hip_line", label: "BODY LINE", fn: (c) => bodyLineDev(c), good: [-8, 8], warn: [-15, 15],
      segments: ["trunk", "thigh", "shank"], fmt: "{:+.0f}", labelJa: "体幹ライン(+腰落ち/-尻上がり)" }),
    new Metric({ key: "head", label: "HEAD", fn: headDrop, good: [-15, 20], warn: [-25, 30], segments: ["neck"],
      fmt: "{:+.0f}", labelJa: "頭の位置(+下がり)" }),
    new Metric({ key: "elbow", label: "ELBOW", fn: (c) => c.angle("shoulder", "elbow", "wrist"),
      good: [null, 95], warn: [null, 110], phases: ["BTM"], segments: ["upper_arm", "forearm"], labelJa: "肘角度" }),
    new Metric({ key: "chest_h", label: "CHEST", fn: chestHeightCm, unit: "cm",
      labelJa: "肩の高さ(手首基準)" }),
  ],
  scoringRules: [
    new Rule({ key: "sag", label: "腰落ち", feature: "hip_line@max", good: [null, 8], tol: 10, max: 20, unit: "°", fmt: "{:+.0f}",
      goodMsg: "腰が落ちず体幹が一直線", highMsg: "腰が {value}° 落ちています",
      adviceHigh: "お腹を引き締め、お尻を軽く締めて骨盤を後傾ぎみに保ちましょう。" }),
    new Rule({ key: "pike", label: "尻上がり", feature: "hip_line@min", good: [-10, null], tol: 10, max: 12, unit: "°", fmt: "{:+.0f}",
      goodMsg: "お尻が上がらず体幹が一直線", lowMsg: "お尻が {value}° 上がっています",
      adviceLow: "頭からかかとまで一本の板のように。お尻を下げ、肩の真下に手を置きましょう。" }),
    new Rule({ key: "depth", label: "胸の深さ", feature: "elbow@min", good: [null, 90], tol: 30, max: 20,
      goodMsg: "肘 90° 以下まで胸を下ろすフルレンジ",
      highMsg: "ボトムが浅い：肘角度 {value}°",
      adviceHigh: "胸が床から拳一つの高さになるまで下ろしましょう。難しければ膝つきで深さを優先。" }),
    new Rule({ key: "lockout", label: "トップの伸展", feature: "elbow@max", good: [155, null], tol: 20, max: 8,
      goodMsg: "トップで肘をしっかり伸展", lowMsg: "トップで肘が伸び切っていません（{value}°）",
      adviceLow: "毎レップ肘を伸ばし切り、肩甲骨を開いてから次のレップへ。" }),
    new Rule({ key: "head", label: "頭の位置", feature: "head@max", good: [null, 20], tol: 15, max: 8, unit: "°", fmt: "{:+.0f}",
      goodMsg: "頭が体幹の延長線上に保たれている", highMsg: "頭が {value}° 下がっています",
      adviceHigh: "視線を手の少し前に置き、首を体幹の延長線上に保ちましょう。" }),
    new Rule({ key: "ecc_tempo", label: "下降テンポ", feature: "ecc_time", good: [0.8, null], tol: 0.5, max: 10, unit: "s", fmt: "{:.1f}",
      goodMsg: "下降を 0.8 秒以上かけて制御", lowMsg: "下降が速すぎます（{value}s）",
      adviceLow: "2 秒で下ろし 1 秒で押す、のテンポで筋への刺激を高めましょう。" }),
  ],
  ghostRoot: "ankle",

  ghostAngles(c, t, progress) {
    // the athlete's own ankle -> shoulder line (sagittal inclination, 3D), made straight
    const line = c.incline("ankle", "shoulder", null, t);
    return { shank: line, thigh: line, trunk: line, neck: line };
  },

  excursion(c) { return yDownCm(c, "shoulder"); },

  detect(f) {
    return band(f.trunk_incl, 62, null, 15) * band(f.face_up, null, 0.02, 0.08)
      * band(f.feet_below_hip, null, 0.45, 0.3)
      * band(f.knee_med, 145, null, 25) * band(f.elbow_rng, 35, null, 25)
      * band(f.wrist_over_shoulder, null, 0.2, 0.3) * band(f.shoulder_motion, 0.12, null, 0.1);
  },
});
