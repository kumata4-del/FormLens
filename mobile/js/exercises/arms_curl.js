// Barbell / dumbbell curl (side view) - port of formlens/exercises/arms_curl.py.
import { band, elbowDriftCm, padded, rangeInRep, trunkLean, upperArmFromDown } from "./common.js";
import { defineExercise, Metric, Rule, Variant } from "./base.js";
import * as G from "../engine/geometry.js";

const IMPUTED_VIS = 0.3;     // pipeline holds the last confident position below this visibility
const LR_REFRESH = 15;       // frames between live re-estimates of the L/R correlation

/** Correlation of left vs right elbow angle over frames [0, n) of the history.
 *  Python excludes imputed wrists (seq.imputed[:, 15/16]); live, the pipeline
 *  holds low-visibility points, so visibility < 0.3 is the equivalent mask. */
function lrCorrRaw(ctx, n = ctx.T) {
  const a = [], b = [];
  for (let t = 0; t < n; t++) {
    const x = ctx.angle("shoulder", "elbow", "wrist", "left", t);
    const y = ctx.angle("shoulder", "elbow", "wrist", "right", t);
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
    if (ctx.vis[t][15] < IMPUTED_VIS || ctx.vis[t][16] < IMPUTED_VIS) continue;
    a.push(x); b.push(y);
  }
  if (a.length < 10 || G.std(a) < 5 || G.std(b) < 5) return 1.0;
  const ma = G.mean(a), mb = G.mean(b);
  let sab = 0, saa = 0, sbb = 0;
  for (let i = 0; i < a.length; i++) {
    const da = a[i] - ma, db = b[i] - mb;
    sab += da * db; saa += da * da; sbb += db * db;
  }
  return sab / Math.sqrt(saa * sbb);
}

/** Per-frame (live) estimate: recomputed on the history every LR_REFRESH frames. */
function lrCorrLive(c) {
  const k = c._curlLr;
  if (!k || c.t - k.t >= LR_REFRESH || c.t < k.t) c._curlLr = { t: c.t, v: lrCorrRaw(c, c.T) };
  return c._curlLr.v;
}

/** Image point of the joint as the HUD draws it (strobe trail). */
function imageTrack(c, joint = "wrist") {
  return (c.view === "front" || c.view === "back") ? c.mid(joint) : c.P(joint);
}

/** Point of a joint inside the athlete's sagittal plane, [x, y] in image px:
 *  x = fore-aft position, y = image y (height). The speed along this track is
 *  the speed of the hand on its arc, wherever the camera stands.
 *
 *  A plain image track loses the fore-aft part of the arc as the camera moves
 *  to the front (x shrinks with cos(yaw)). Here the image x is corrected like
 *  c.aheadCm: the left-right part - known from the 3D landmarks - is taken out
 *  and the rest is divided by the visible share of the forward axis. Side-on
 *  this is exactly the image track. Nearly head-on the fore-aft axis is the
 *  camera's depth axis and only the 3D depth estimate is left.
 *  Without 3D landmarks: the image track. */
function sagittalTrack(c, joint = "wrist", side = null) {
  if (!c.ok3d()) return imageTrack(c, joint);
  const p = c.P(joint, side), w = c.W(joint, side);
  const fx = c.fwd3[0];
  const x = Math.abs(fx) < 0.35 ? G.dot3(w, c.fwd3) * c.pxPerM           // world metres -> image px
    : (p[0] - G.dot3(w, c.lat3) * c.pxPerM * c.lat3[0]) / fx;
  return [x, p[1]];
}

/** Mixed into the arm exercises: the velocity point (spec velocity_point
 *  "wrist_track") is the wrist on its arc in the sagittal plane; the strobe
 *  trail on the HUD stays the wrist as seen in the picture. */
const armTrack = {
  wrist_track(c) { return sagittalTrack(c, "wrist"); },
  strobeTracks(c) { return [imageTrack(c, "wrist")]; },
};

/** Trunk lean relative to the start posture (deg, - = leaning back). */
const swing = (c) => c.relativeToBaseline("curl:swing", trunkLean(c));

const elbowFix = (ctx, rep) => rangeInRep(ctx, ctx.series.elbow_drift, rep);
const extension = (ctx, rep) => padded(ctx, "elbow", rep, 0.4, G.maxOf);

// shared with the other arm exercise ports
export { lrCorrRaw, lrCorrLive, swing, elbowFix, extension, imageTrack, sagittalTrack, armTrack };

export default defineExercise({
  ...armTrack,
  key: "curl",
  name: "CURL",
  nameJa: "バーベル/ダンベルカール",
  bodyPart: "arms",
  order: 1,
  cameraAngle: ["side"],
  descriptionJa: "肘の固定性(前後ブレ)・上体のスイング・フルROM(伸展〜収縮)・エキセントリック速度を評価",
  firstPhase: "concentric",
  minRom: 40.0,            // degrees of elbow flexion
  excursionUnit: "deg",
  velocityPoint: "wrist_track",
  velocityAxis: "path",

  variants: [
    new Variant("alternating", "ALTERNATING DB CURL", "オルタネイトダンベルカール", (c) => lrCorrRaw(c) < -0.2),
    new Variant("standard", "BARBELL / DB CURL", "バーベル/ダンベルカール"),
  ],
  trackedMetrics: [
    new Metric({ key: "elbow", label: "ELBOW", fn: (c) => c.angle("shoulder", "elbow", "wrist"),
      segments: ["forearm"], labelJa: "肘角度" }),
    new Metric({ key: "elbow_drift", label: "ELB DRIFT", fn: (c) => elbowDriftCm(c), unit: "cm", good: [-4, 4], warn: [-7, 7],
      segments: ["upper_arm"], fmt: "{:+.1f}", labelJa: "肘の前後ブレ", views: ["side", "oblique"] }),
    new Metric({ key: "upper_arm", label: "U-ARM", fn: (c) => upperArmFromDown(c), good: [-12, 18], warn: [-20, 28],
      segments: ["upper_arm"], fmt: "{:+.0f}", labelJa: "上腕の角度(鉛直下基準)" }),
    new Metric({ key: "swing", label: "SWING", fn: swing, good: [-5, 5], warn: [-10, 10], segments: ["trunk"],
      fmt: "{:+.0f}", labelJa: "上体のスイング" }),
  ],
  scoringRules: [
    new Rule({ key: "elbow_fix", label: "肘の固定", feature: elbowFix, good: [null, 5], tol: 6, max: 15, unit: "cm", fmt: "{:.1f}",
      goodMsg: "肘を体側に固定したまま挙上", highMsg: "肘が前後に {value}cm ブレています",
      adviceHigh: "肘を脇腹に軽く当てて固定し、前腕だけを動かすイメージで。", views: ["side", "oblique"] }),
    new Rule({ key: "upper_arm", label: "上腕の振り上げ", feature: "upper_arm@max", good: [null, 20], tol: 15, max: 10, unit: "°", fmt: "{:+.0f}",
      goodMsg: "上腕を垂直に保ち三角筋の関与を抑制", highMsg: "トップで上腕が {value}° 前に出ています",
      adviceHigh: "トップで肘を前に出さず、上腕二頭筋の収縮で止めましょう。" }),
    new Rule({ key: "swing_back", label: "上体のスイング", feature: "swing@min", good: [-5, null], tol: 8, max: 15, unit: "°", fmt: "{:+.0f}",
      goodMsg: "上体の反動なしで挙上", lowMsg: "上体が {value}° 後ろへ反っています（反動）",
      adviceLow: "壁に背中をつける・プリーチャーカールで反動なしの感覚を覚えましょう。" }),
    new Rule({ key: "extension", label: "ボトムの伸展", feature: extension, good: [150, null], tol: 25, max: 12,
      goodMsg: "ボトムで肘をしっかり伸ばすフルレンジ",
      lowMsg: "ボトムで肘が伸び切っていません（{value}°）",
      adviceLow: "毎レップ肘を伸ばし切り、二頭筋のストレッチを使いましょう。" }),
    new Rule({ key: "contraction", label: "トップの収縮", feature: "elbow@min", good: [null, 60], tol: 30, max: 12,
      goodMsg: "トップまでしっかり巻き上げ", highMsg: "トップの巻き上げ不足（肘角度 {value}°）",
      adviceHigh: "前腕が垂直を越えるまで巻き上げ、トップで一瞬絞りましょう。" }),
    new Rule({ key: "ecc", label: "下降テンポ", feature: "ecc_time", good: [1.2, null], tol: 0.7, max: 10, unit: "s", fmt: "{:.1f}",
      goodMsg: "下降を 1.2 秒以上かけて制御", lowMsg: "下降が速すぎます（{value}s）",
      adviceLow: "下ろす局面は 2〜3 秒かけて、ネガティブで効かせましょう。" }),
  ],
  ghostRoot: "hip",
  ghostKeyframes: [
    [0.0, { trunk: 0, neck: 0, upper_arm: 180, forearm: 178 }],
    [1.0, { trunk: 0, neck: 0, upper_arm: 178, forearm: 25 }],
  ],

  excursion(c) {
    let flex = 180.0 - c.angle("shoulder", "elbow", "wrist");
    if (lrCorrLive(c) < -0.2) {
      const other = 180.0 - c.angle("shoulder", "elbow", "wrist", c.otherSide);
      // np.fmax: NaN-ignoring maximum
      flex = !Number.isFinite(flex) ? other : !Number.isFinite(other) ? flex : Math.max(flex, other);
    }
    return flex;
  },

  detect(f) {
    return band(f.trunk_incl, null, 25, 15) * band(f.elbow_rng, 70, null, 25)
      * band(f.elbow_min, null, 65, 20) * band(f.upper_arm_rng, null, 30, 20)
      * band(f.wrist_over_head, null, 0.02, 0.05) * band(f.hip_motion, null, 0.08, 0.08)
      * band(f.wrist_rel_y_rng, 0.3, null, 0.2);
  },
});
