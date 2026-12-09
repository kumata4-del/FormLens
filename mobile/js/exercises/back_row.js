// Rowing: bent-over / seated / one-arm (side view) - port of formlens/exercises/back_row.py.
// Variant auto-classified.
//
// Camera-position independent: the rep signal is the 3D shoulder-wrist distance,
// trunk lean / elbow are 3D angles and the variants are decided from 3D angles
// and distances. The elbow's offset behind the back plane is a fore-aft quantity
// (side / oblique only), the lumbar contour a silhouette (side only).
import { band, rangeInRep, trunkLean } from "./common.js";
import { ContourCheck, defineExercise, Metric, Rule, Variant } from "./base.js";
import * as G from "../engine/geometry.js";
import { lm } from "../engine/landmarks.js";

/** p95 - p5 of the shoulder-wrist distance of one arm over the history (cm, 3D). */
function wristMotion(ctx, side) {
  const d = [];
  for (let t = 0; t < ctx.T; t++) d.push(ctx.distCm("shoulder", "wrist", side, t));
  const f = G.finite(d);
  return f.length ? G.percentile(f, 95) - G.percentile(f, 5) : 0;
}

/** Python seq.imputed (refine(): vis < 0.5, non-finite or off-frame) for landmark idx at t. */
function imputed(ctx, t, idx) {
  const p = ctx.xy[t][idx], W = ctx.width, H = ctx.height, mg = 0.02;
  if (!(ctx.vis[t][idx] >= 0.5) || !G.ok(p)) return true;
  if (W > 0 && (p[0] < -mg * W || p[0] > W * (1 + mg))) return true;
  if (H > 0 && (p[1] < -mg * H || p[1] > H * (1 + mg))) return true;
  return false;
}

export function isSeated(ctx) {
  const thigh = [], trunk = [];
  for (let t = 0; t < ctx.T; t++) {
    let th = Math.abs(ctx.incline("hip", "knee", null, t));
    if (th > 90) th = 180 - th;
    thigh.push(th);
    trunk.push(Math.abs(ctx.incline("hip", "shoulder", null, t)));   // |trunk_lean|
  }
  return G.median(thigh, 0) > 55 && G.median(trunk, 90) < 40;
}

export function isOneArm(ctx) {
  const ml = wristMotion(ctx, "left"), mr = wristMotion(ctx, "right");
  const lo = Math.min(ml, mr), hi = Math.max(ml, mr);
  const il = lm("wrist", "left"), ir = lm("wrist", "right");
  let good = 0;
  for (let t = 0; t < ctx.T; t++) good += !imputed(ctx, t, il) + !imputed(ctx, t, ir);
  const rawOk = ctx.T > 0 && good / (2 * ctx.T) > 0.6;
  return rawOk && hi > 0 && lo / hi < 0.35;
}

/** Elbow position relative to the hip-shoulder line (cm, + = behind the back plane).
 *  A fore-aft offset: declared views ["side", "oblique"]. */
const elbowBack = (c) => c.offsetFromTrunk("elbow");

const torsoRise = (ctx, rep) => rangeInRep(ctx, ctx.series.torso, rep);

// Python reads ctx.variant (the final, whole-clip variant). Live, the variant is
// only known once the first rep has been scored; until then use a provisional
// classification on the history, refreshed every 15 frames.
const provisional = new WeakMap();
function variantKey(ex, c) {
  if (c.variant) return c.variant.key;
  const p = provisional.get(c);
  if (p && c.t - p.t < 15) return p.key;
  let key = null;
  try { key = ex.classifyVariant(c).key; } catch (e) { key = null; }
  provisional.set(c, { t: c.t, key });
  return key;
}

const GHOST_BASE = { trunk: ["hip", "shoulder"], thigh: ["knee", "hip"], shank: ["ankle", "knee"] };

export default defineExercise({
  key: "row",
  name: "ROW",
  nameJa: "ローイング",
  bodyPart: "back",
  order: 3,
  cameraAngle: ["side"],
  descriptionJa: "ベントオーバー/シーテッド/ワンハンドの自動分類・上体起こし(チーティング)・腰の丸まり(輪郭)・肘の引き切り・テンポを評価",
  firstPhase: "concentric",
  minRom: 10.0,
  velocityPoint: "wrist",
  velocityAxis: "path",

  variants: [
    new Variant("seated", "SEATED ROW", "シーテッドロウ", isSeated),
    new Variant("one_arm", "ONE-ARM ROW", "ワンハンドロウ", isOneArm),
    new Variant("bent_over", "BENT-OVER ROW", "ベントオーバーロウ"),
  ],
  trackedMetrics: [
    new Metric({ key: "torso", label: "TORSO", fn: (c) => Math.abs(trunkLean(c)), segments: ["trunk"],
      labelJa: "体幹角度(鉛直から)" }),
    new Metric({ key: "elbow_back", label: "ELBOW", fn: elbowBack, unit: "cm", good: [0, null], warn: [-6, null],
      phases: ["PEAK"], segments: ["upper_arm"], fmt: "{:+.0f}",
      labelJa: "肘の引き切り(背面ライン基準)", views: ["side", "oblique"] }),
    new Metric({ key: "elbow", label: "ELBOW ANG", fn: (c) => c.angle("shoulder", "elbow", "wrist"),
      segments: ["forearm"], labelJa: "肘角度" }),
  ],
  contourChecks: [new ContourCheck({ good: [-10, 8], warn: [-16, 14], labelJa: "腰部の丸まり" })],
  scoringRules: [
    new Rule({ key: "rom", label: "肘の引き切り", feature: "elbow_back@max", good: [0, null], tol: 10, max: 18, unit: "cm", fmt: "{:+.0f}",
      goodMsg: "肘を背面ラインまで引き切れている",
      lowMsg: "引き切り不足：肘が背面ラインより {value}cm 手前",
      adviceLow: "肘を天井（後方）へ引き、肩甲骨を寄せ切ってから戻しましょう。" }),
    new Rule({ key: "cheat", label: "上体起こし(チーティング)", feature: torsoRise, good: [null, 10], tol: 12, max: 18, unit: "°",
      goodMsg: "上体の角度を固定したまま引けている",
      highMsg: "1 レップ中に上体が {value}° 起き上がっています（反動）",
      adviceHigh: "上体の角度を固定し、重量を下げて背中で引く感覚を優先しましょう。" }),
    new Rule({ key: "round", label: "腰の丸まり", feature: "low_back@max", good: [null, 8], tol: 10, max: 15, unit: "°", fmt: "{:+.0f}",
      goodMsg: "腰部ニュートラルを維持", highMsg: "引き動作中に腰部が {value}° 丸まっています",
      adviceHigh: "胸を張って骨盤を前傾させ、腹圧で腰を固めてから引きましょう。" }),
    new Rule({ key: "ecc", label: "戻しのテンポ", feature: "ecc_time", good: [1.0, null], tol: 0.6, max: 10, unit: "s", fmt: "{:.1f}",
      goodMsg: "戻しを 1 秒以上かけて制御", lowMsg: "戻しが速すぎます（{value}s）",
      adviceLow: "ウエイトを下ろす局面も 2 秒かけ、広背筋のストレッチを感じましょう。" }),
  ],

  ghostRootFor(c) {
    return variantKey(this, c) === "seated" ? "hip" : "ankle";
  },

  ghostAngles(c, t, progress) {
    // the athlete's own start posture (sagittal inclinations, 3D; Python: nanmedian
    // over ctx.baseline_frames()): the ghost keeps it and only the arms perform the ideal pull
    const base = {};
    for (const [seg, [a, b]] of Object.entries(GHOST_BASE)) {
      base[seg] = c.baseline(`row:ghost:${seg}`, c.incline(a, b, null, t));
    }
    if (variantKey(this, c) === "seated") {
      base.trunk = 0.0;
      return { ...base, upper_arm: 95 + (205 - 95) * progress, forearm: 90 + 10 * progress, neck: 0.0 };
    }
    const topArm = base.trunk + 180 + 20;
    return { ...base, upper_arm: 180 + (topArm - 180) * progress, forearm: 180.0, neck: base.trunk };
  },

  selectSide(c) {
    // Python decides on the whole clip. Live this runs on every frame until the
    // first rep starts, and the engine keeps a returned side for the rest of the
    // set, so wait until an arm has really moved: with both arms still, the
    // L/R motion ratio is noise (would pick a side at random).
    const ml = wristMotion(c, "left"), mr = wristMotion(c, "right");
    if (Math.max(ml, mr) < 3) return null;
    if (isOneArm(c)) return ml > mr ? "left" : "right";
    return null;
  },

  excursion(c) { return -c.distCm("shoulder", "wrist"); },

  detect(f) {
    const bent = band(f.trunk_incl, 25, 85, 15) * band(f.elbow_rng, 35, null, 25)
      * band(f.hip_motion, null, 0.12, 0.12) * band(f.wrist_over_shoulder, null, 0.1, 0.2)
      * band(f.face_up, null, 0.05, 0.1) * band(f.shoulder_motion, null, 0.15, 0.15)
      * band(f.feet_below_hip, 0.4, null, 0.3);
    const seated = band(f.thigh_incl, 55, null, 25) * band(f.trunk_incl, null, 40, 15)
      * band(f.wrist_rel_x_rng, 0.35, null, 0.2) * band(f.wrist_over_head, null, 0.05, 0.1)
      * band(f.elbow_rng, 35, null, 25)
      // a row dwells with the arms long; a seated chest machine dwells with the hands at the chest
      * band(f.wrist_ahead, 0.75, null, 0.3);
    return Math.max(bent, seated);
  },
});
