// Plank (side view, isometric mode) - counterpart of
// formlens/exercises/core_plank.py.
// Spec-driven: thresholds, deductions, messages and variants come from specs/
// (specs.generated.js); this file only supplies the measuring functions.
//
// The athlete is horizontal, so the camera positions around them are: beside
// the body ("side", recommended), at the head / feet end ("front" / "back") and
// in between ("oblique"). Joint angles and the straightness of the body line
// come from the 3D world landmarks, heights from the image (the vertical is
// true to scale from every position). Only the offset of the shoulder from its
// support point along the body is lost from the head / feet end, where it is
// the camera's depth axis.
import { band, bodyLineDev } from "./common.js";
import { defineExercise } from "./base.js";
import * as G from "../engine/geometry.js";

const STILL_CM_S = 8.0;           // vertical pelvis speed below which the athlete is "holding"
const HIGH_PLANK_ELBOW = 150.0;   // median elbow angle above this = arms straight (high plank)

/** Median vertical speed (cm/s, unsigned) of an image point over the last
 *  0.5 s: the same from every camera position around the athlete. `pointAt(k)`
 *  returns the point at frame k. (Python smooths the speed with a centred 0.5 s
 *  window; the causal median likewise ignores isolated jumps.) */
export function verticalSpeedCmS(c, pointAt) {
  const n = Math.max(3, Math.round(0.5 * c.fps));
  const sp = [];
  for (let k = Math.max(1, c.t - n + 1); k <= c.t; k++) {
    const dt = c.times[k] - c.times[k - 1];
    if (dt > 0) sp.push(c.cm(Math.abs(pointAt(k)[1] - pointAt(k - 1)[1])) / dt);
  }
  return G.median(sp);
}

/** Head relative to the trunk line (deg): + = head drops toward the floor. */
function headDrop(c) { return -c.lineDev("hip", "shoulder", "ear"); }

/** Shoulder dropping toward the elbows vs the start of the hold (cm). */
function shoulderSink(c) {
  const h = c.upCm("elbow", "shoulder");
  return c.baseline("plank:shoulder_sink", h) - h;
}

/** Clip median of the elbow angle (live: frozen with the clip statistics). */
function elbowMed(c) {
  const v = c.clipMedian("plank:elbow_med", c.angle("shoulder", "elbow", "wrist"));
  return Number.isFinite(v) ? v : 90;
}

/** Whole-history median of the elbow angle (variant decision, like Python). */
function elbowMedHistory(ctx) {
  const v = [];
  for (let t = 0; t < ctx.T; t++) v.push(ctx.angle("shoulder", "elbow", "wrist", null, t));
  return G.median(v, 90);
}

/** Offset of the shoulder from its support point along the body (cm). Forearm
 *  plank: elbow; high plank: wrist. A fore-aft offset: read off the image, so
 *  it is declared for the side / oblique views only. */
function shoulderOverSupport(c) {
  const support = elbowMed(c) > HIGH_PLANK_ELBOW ? "wrist" : "elbow";
  return Math.abs(c.aheadCm(support, "shoulder"));
}

/** Quadratic Savitzky-Golay filter with scipy's mode="interp" edges
 *  (formlens geometry.smooth_1d on a finite array). */
function smooth1d(x, fps, windowS) {
  const n = x.length;
  let win = Math.round(windowS * fps) | 1;
  win = Math.max(win, 5);
  if (n < win) win = n % 2 === 1 ? n : n - 1;
  if (win <= 2) return x.slice();
  const m = (win - 1) / 2;
  const den = (2 * m - 1) * (2 * m + 1) * (2 * m + 3);
  const c0 = 3 * (3 * m * m + 3 * m - 1);
  const out = new Array(n);
  for (let i = m; i < n - m; i++) {
    let acc = 0;
    for (let k = -m; k <= m; k++) acc += (c0 - 15 * k * k) / den * x[i + k];
    out[i] = acc;
  }
  // edges: least-squares quadratic through the first / last `win` samples
  const fitEdge = (a, idx) => {
    let s0 = 0, s1 = 0, s2 = 0, s3 = 0, s4 = 0, b0 = 0, b1 = 0, b2 = 0;
    for (let k = 0; k < win; k++) {
      const u = k, y = x[a + k];
      s0 += 1; s1 += u; s2 += u * u; s3 += u * u * u; s4 += u * u * u * u;
      b0 += y; b1 += u * y; b2 += u * u * y;
    }
    const M = [[s0, s1, s2, b0], [s1, s2, s3, b1], [s2, s3, s4, b2]];
    for (let col = 0; col < 3; col++) {
      let p = col;
      for (let r = col + 1; r < 3; r++) if (Math.abs(M[r][col]) > Math.abs(M[p][col])) p = r;
      [M[col], M[p]] = [M[p], M[col]];
      for (let r = 0; r < 3; r++) {
        if (r === col) continue;
        const f = M[r][col] / M[col][col];
        for (let k = col; k < 4; k++) M[r][k] -= f * M[col][k];
      }
    }
    const c = [M[0][3] / M[0][0], M[1][3] / M[1][1], M[2][3] / M[2][2]];
    for (const i of idx) { const u = i - a; out[i] = c[0] + c[1] * u + c[2] * u * u; }
  };
  const head = [], tail = [];
  for (let i = 0; i < m; i++) { head.push(i); tail.push(n - m + i); }
  fitEdge(0, head);
  fitEdge(n - win, tail);
  return out;
}

/** Pelvis height: tremor around its 1 s trend plus the drift of the trend (cm). */
function hipShake(ctx, w) {
  const y = [];
  for (let t = w.start; t < w.end; t++) {
    const v = ctx.cm(ctx.P("hip", null, t)[1]);
    if (Number.isFinite(v)) y.push(v);
  }
  if (y.length < 5) return NaN;
  const sm = smooth1d(y, ctx.fps, 1.0);
  return G.std(y.map((v, i) => v - sm[i])) + G.std(sm);
}

export default defineExercise({
  key: "plank",

  metricFns: {
    hip_line: (c) => bodyLineDev(c),
    shoulder_sink: shoulderSink,
    head: headDrop,
    sh_elbow_x: shoulderOverSupport,
  },
  featureFns: { shake: hipShake },
  variantFns: { high: (c) => elbowMedHistory(c) > HIGH_PLANK_ELBOW },

  // one straight line from the ankles to the head, at the inclination the
  // athlete's ankle - shoulder line has (sagittal plane, any camera position)
  ghostAngles(c, t, progress) {
    const line = c.incline("ankle", "shoulder", null, t);
    return { shank: line, thigh: line, trunk: line, neck: line };
  },

  /** Per-frame hold test (see verticalSpeedCmS for the stillness part). */
  holding(c) {
    const trunk = Math.abs(c.incline("hip", "shoulder"));
    const horizontal = trunk > 55 && trunk < 125;
    const knee = c.angle("hip", "knee", "ankle");
    const hip = c.angle("shoulder", "hip", "ankle");
    const support = c.upCm("elbow", "shoulder") > 0;          // the arm is under the shoulder
    const still = verticalSpeedCmS(c, (k) => c.P("hip", null, k)) < STILL_CM_S;
    return horizontal && knee > 140 && hip > 130 && support && still;
  },

  detect(f) {
    return band(f.trunk_incl, 62, null, 15) * band(f.face_up, null, 0.02, 0.08)
      * band(f.feet_below_hip, null, 0.45, 0.3)
      * band(f.knee_med, 145, null, 25) * band(f.elbow_rng, null, 20, 20)
      * band(f.shoulder_motion, null, 0.08, 0.08)
      // a plank is filmed from the side; a frontal horizontal hold is a side plank
      * ({ side: 1.0, oblique: 0.9 }[f.view] ?? 0.5);
  },
});
