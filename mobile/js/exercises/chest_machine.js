// Seated chest machines: pec fly / chest press (side or front-oblique view) -
// counterpart of formlens/exercises/chest_machine.py.
// Spec-driven: thresholds, deductions, messages and variants come from the
// shared spec (specs.generated.js); this file only supplies the measuring
// functions, keyed like the spec.
//
// Both machines start with the weight stack at rest and the hands back, so the
// rep is concentric-first:
//   chest press - the hands travel straight forward; the forearm translates,
//                 the elbow extends;
//   pec fly     - the whole arm swings about the shoulder as one rigid lever
//                 (handle type), or the forearm stays upright on a pad.
// Camera position:
//   * elbow angle, forearm uprightness, shoulder shrug (3D neck length) and the
//     press-vs-fly classification (3D travel of wrist and elbow) are 3D;
//   * heights (elbow vs shoulder) are vertical image travel - true from anywhere;
//   * the forward reach of the hand is a fore-aft offset: read off the image
//     with the left-right part taken out (c.aheadCm), so it is right from the
//     side and at an angle; straight from the front it lies on the camera's
//     depth axis. The reach-based ROM rules and the end-of-return speed (the
//     fore-aft speed of the reach) are therefore scored from the side and
//     oblique views only. The rep signal itself is that reach (cm) - from the
//     front it falls back on the 3D depth estimate, enough to count reps.
// No rep-angle witness is declared (see chest_machine.py).
import * as G from "../engine/geometry.js";
import { UP3 } from "../engine/context.js";
import { shrugCm } from "./common.js";
import { histLen } from "./chest_fly.js";
import { armGhostLines, smooth1d } from "./press.js";
import { defineExercise } from "./base.js";

const RIGID_RATIO = 1.25;   // wrist travel / elbow travel above this = the arm swings as one lever (fly)
const UPRIGHT_DEG = 35.0;   // forearm within this of vertical at the end of the push = pec-deck pads

const use3d = (c) => c.has3d && !!c.fwd3 && Number.isFinite(c.pxPerM);

/** Elbow height relative to the shoulder joint (cm, - = below). */
const elbowHeight = (c) => c.upCm("shoulder", "elbow");

/** Elbow drop relative to the start posture (cm, + = lower than at the start). */
function elbowSag(c) {
  const h = elbowHeight(c);
  return c.baseline("chest_machine:elbow_h", h) - h;
}

/** Forward position of the wrist from the shoulder (cm). Fore-aft offset:
 *  image-based from the side / at an angle, 3D depth straight from the front. */
const reachCm = (c, t = c.t) => c.aheadCm("shoulder", "wrist", null, t);

// Arm length (px on the image scale): true 3D lengths; in 2D the p90 image
// lengths over the whole history (Python: p90 over the clip - at rest one of
// the two segments points at the camera, so LiveContext.segLen, frozen when
// the first rep starts, would be too short).
function armLenPx(c, fresh = false) {
  const L = use3d(c)
    ? c.segLen3("shoulder", "elbow") + c.segLen3("elbow", "wrist")
    : histLen(c, "shoulder", "elbow", null, fresh) + histLen(c, "elbow", "wrist", null, fresh);
  return L > 1e-6 ? L : NaN;
}

/** Forward position of the wrist from the shoulder, % of the arm length. */
const reachAt = (c, t, fresh) => 100.0 * reachCm(c, t) / c.cm(armLenPx(c, fresh));
const reachPct = (c) => reachAt(c, c.t, false);

function repReach(ctx, rep) {
  const v = [];
  for (let t = rep.start; t < Math.min(rep.end, ctx.T); t++) v.push(reachAt(ctx, t, true));
  return G.finite(v);
}
const reachMin = (ctx, rep) => { const v = repReach(ctx, rep); return v.length ? Math.min(...v) : NaN; };
const reachMax = (ctx, rep) => { const v = repReach(ctx, rep); return v.length ? Math.max(...v) : NaN; };

/** Linear interpolation over non-finite samples, edge-hold at both ends (geometry.fill_nan_1d). */
function fillNan(x) {
  const idx = [];
  x.forEach((v, i) => { if (Number.isFinite(v)) idx.push(i); });
  if (!idx.length) return x.map(() => 0);
  if (idx.length === x.length) return x;
  const out = x.slice();
  let k = 0;
  for (let i = 0; i < x.length; i++) {
    if (Number.isFinite(x[i])) continue;
    while (k < idx.length - 1 && idx[k + 1] < i) k++;
    const a = idx[k], b = idx[Math.min(k + 1, idx.length - 1)];
    if (i < idx[0]) out[i] = x[idx[0]];
    else if (i > idx[idx.length - 1]) out[i] = x[idx[idx.length - 1]];
    else out[i] = x[a] + (x[b] - x[a]) * (i - a) / Math.max(b - a, 1);
  }
  return out;
}

/** Fore-aft speed of the hand relative to the shoulder (cm / frame, unsigned)
 *  over the whole history: |gradient| of the smoothed reach. */
const speedCache = new WeakMap();
function reachSpeed(ctx) {
  const e = speedCache.get(ctx);
  if (e && e.T === ctx.T) return e.v;
  const x = [];
  for (let t = 0; t < ctx.T; t++) x.push(reachCm(ctx, t));
  const s = smooth1d(fillNan(x), ctx.fps, 0.15), n = s.length;
  const v = s.map((_, i) => (n < 2 ? 0 : Math.abs(i === 0 ? s[1] - s[0] : i === n - 1 ? s[n - 1] - s[n - 2] : 0.5 * (s[i + 1] - s[i - 1]))));
  speedCache.set(ctx, { T: ctx.T, v });
  return v;
}

/** Hand speed over the last 0.12 s of the return relative to the mean speed of
 *  the whole return (fore-aft speed of the reach): a braked return ends well
 *  below its average (< 1), a dropped weight stack is still accelerating when
 *  it lands (1.5-2). */
function endSpeedRatio(ctx, rep) {
  const [s, e] = rep.phases.ECC || [rep.start, rep.start];
  const v = reachSpeed(ctx).slice(s, e);
  const k = Math.max(1, Math.trunc(0.12 * ctx.fps));
  if (v.length < 2 * k) return NaN;
  const mean = G.mean(v);
  return mean > 1e-6 ? G.mean(v.slice(-k)) / mean : NaN;
}

/** Mean over frames t-1..t+1 of fn(t) -> vector | number. */
function at(ctx, t, fn) {
  const rows = [];
  for (let i = Math.max(0, t - 1); i < Math.min(ctx.T, t + 2); i++) rows.push(fn(i));
  if (!Array.isArray(rows[0])) return G.mean(rows);
  return rows[0].map((_, k) => G.mean(rows.map((r) => r[k])));
}
const distN = (a, b) => Math.sqrt(a.reduce((s, v, i) => s + (v - b[i]) * (v - b[i]), 0));

/** Position of a joint relative to the shoulder: 3D (metres) when available, else image px. */
const relTo = (ctx, name) => (t) => {
  if (!use3d(ctx)) return G.sub(ctx.P(name, null, t), ctx.P("shoulder", null, t));
  return ctx.w[t] ? G.sub3(ctx.W(name, null, t), ctx.W("shoulder", null, t)) : [NaN, NaN, NaN];
};

/** Median over the reps of (wrist travel) / (elbow travel), both relative to
 *  the shoulder, between the start and the end of the push (3D distances;
 *  image distances in 2D): a press translates the forearm (~1.0), a fly swings
 *  the rigid arm about the shoulder (~ arm length / upper-arm length, 1.5-1.8). */
function travelRatio(ctx) {
  const w = relTo(ctx, "wrist"), e = relTo(ctx, "elbow"), out = [];
  for (const r of ctx.reps) {
    const dw = distN(at(ctx, r.turn, w), at(ctx, r.start, w));
    const de = distN(at(ctx, r.turn, e), at(ctx, r.start, e));
    if (Number.isFinite(dw) && Number.isFinite(de) && de > 1e-6) out.push(dw / de);
  }
  return out.length ? G.median(out) : NaN;
}

/** Median over the reps of the forearm's deviation from vertical at the end of the push (deg). */
function forearmUpright(ctx) {
  const dev = (t) => ctx.offVertical("elbow", "wrist", null, t);
  const out = G.finite(ctx.reps.map((r) => at(ctx, r.turn, dev)));
  return out.length ? G.median(out) : NaN;
}

function isPecFly(ctx) {
  const ratio = travelRatio(ctx), up = forearmUpright(ctx);
  return (Number.isFinite(ratio) && ratio > RIGID_RATIO) || (Number.isFinite(up) && up < UPRIGHT_DEG);
}

// Python draws the ghost with the final, whole-clip variant. Live, the variant
// is only known once the first rep has been scored; during the first rep it
// is judged from the movement so far (wrist vs elbow travel since the rep
// started), decided once the hand has moved a fifth of the arm length.
const provisional = new WeakMap();
function flyNow(c) {
  if (c.variant) return c.variant.key === "pec_fly";
  const known = provisional.get(c);
  if (known != null) return known;
  const starts = c.repStarts || [];
  const s = starts.length ? starts[starts.length - 1] : null;
  if (s == null || c.t <= s) return false;
  const w = relTo(c, "wrist"), e = relTo(c, "elbow");
  const dw = distN(w(c.t), w(s)), de = distN(e(c.t), e(s));
  const arm = use3d(c) ? armLenPx(c) / c.pxPerM : armLenPx(c);     // same unit as relTo
  if (!(dw > 0.2 * arm) || !(de > 1e-6)) return false;
  const fly = dw / de > RIGID_RATIO;
  provisional.set(c, fly);
  return fly;
}

/** Side to which the forearm of the ideal arm leaves the sagittal plane of the
 *  elbow (+1 outward, -1 inward): the fly arm points out to the side at the
 *  start and folds in past straight ahead; the press ends with the hands a
 *  little wider than the elbows (handles outside the shoulders). */
const idealForeOut = (fly, p) => (fly ? Math.sign(Math.cos((-8.0 + 83.0 * p + 20.0) / G.DEG)) : 1.0);

/** [elbow, wrist] offsets from the shoulder (px; x toward `facing`, y down) of
 *  the ideal arm at rep progress p (0 = hands back, 1 = end of the push), in
 *  the sagittal picture. */
function idealArm(fly, p, Lu, Lf, facing) {
  if (fly) {
    // rigid, slightly bent arm swinging from beside the body to straight ahead
    const a = (-8.0 + 83.0 * p) / G.DEG;
    const elbow = [facing * Lu * Math.sin(a), 0.18 * Lu];
    return [elbow, G.add(elbow, [facing * Lf * Math.sin(a + 20.0 / G.DEG), -0.08 * Lf])];
  }
  // press: hands move straight ahead at chest height, forearm level behind
  // the handle, arm almost straight at the end
  const drop = 0.45 * Lu;
  const w0 = [facing * 0.2 * (Lu + Lf), drop];
  const e0 = G.sub(w0, [facing * Lf, 0.0]);
  const reach = 0.985 * (Lu + Lf);
  const w1 = [facing * Math.sqrt(Math.max(reach * reach - drop * drop, 0.0)), drop];
  const e1 = G.add(G.mul(w1, Lu / Math.max(reach, 1e-9)), [0.0, 0.05 * Lu]);
  return [G.add(e0, G.mul(G.sub(e1, e0), p)), G.add(w0, G.mul(G.sub(w1, w0), p))];
}

export default defineExercise({
  key: "chest_machine",

  metricFns: {
    shrug: (c) => shrugCm(c),
    elbow_h: elbowHeight,
    elbow_sag: elbowSag,
    reach: reachPct,
    elbow: (c) => c.angle("shoulder", "elbow", "wrist"),
  },
  featureFns: { stretch_fly: reachMin, stretch_press: reachMin, squeeze: reachMax, ecc_slam: endSpeedRatio },
  variantFns: { pec_fly: isPecFly },

  excursion(c) { return reachCm(c); },

  /** Ideal arm. Its sagittal picture (the upper arm is foreshortened while the
   *  elbows point outward, so it is not a sagittal 2-link chain) is given the
   *  elbows' flare in 3D and drawn for the current camera position. */
  ghostLines(c, ghost, t, progress) {
    const p = G.clamp(Number.isFinite(progress) ? progress : 0, 0, 1);
    const fly = flyNow(c);
    if (ghost.has3d) {
      const f3 = c.fwd3;
      // sagittal (forward, down) offsets -> world axes
      const arm = (Lu, Lf) => {
        const [e, w] = idealArm(fly, p, Lu, Lf, 1.0);
        return [G.add3(G.mul3(f3, e[0]), G.mul3(UP3, -e[1])), G.add3(G.mul3(f3, w[0] - e[0]), G.mul3(UP3, -(w[1] - e[1])))];
      };
      return armGhostLines(c, ghost, t, arm, idealForeOut(fly, p));
    }
    if (c.view !== "side" && c.view !== "oblique") return null;
    const sh = c.P("shoulder", null, t), hip = c.P("hip", null, t);
    if (!G.ok(sh) || !G.ok(hip)) return null;
    const Lu = histLen(c, "shoulder", "elbow"), Lf = histLen(c, "elbow", "wrist");
    const [elbow, wrist] = idealArm(fly, p, Lu, Lf, c.facing);
    return [[hip, sh], [sh, G.add(sh, elbow)], [G.add(sh, elbow), G.add(sh, wrist)]];
  },
});
