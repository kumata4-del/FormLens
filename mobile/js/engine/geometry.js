// 2D geometry and robust statistics (mirrors formlens/core/geometry.py).
// Points are [x, y] in image pixels, y pointing down. Missing = NaN.

export const DEG = 180 / Math.PI;
export const isFiniteNum = (v) => typeof v === "number" && Number.isFinite(v);
export const ok = (p) => !!p && Number.isFinite(p[0]) && Number.isFinite(p[1]);

export const add = (a, b) => [a[0] + b[0], a[1] + b[1]];
export const sub = (a, b) => [a[0] - b[0], a[1] - b[1]];
export const mul = (a, k) => [a[0] * k, a[1] * k];
export const dot = (a, b) => a[0] * b[0] + a[1] * b[1];
export const norm = (a) => Math.hypot(a[0], a[1]);
export const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
export const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
export const unit = (v) => { const n = norm(v); return n > 0 ? [v[0] / n, v[1] / n] : [NaN, NaN]; };
/** Rotate by +90 degrees (image coords). */
export const perp = (v) => [-v[1], v[0]];

/** Interior angle ABC in degrees (0..180). */
export function jointAngle(a, b, c) {
  const v1 = sub(a, b), v2 = sub(c, b);
  const n = norm(v1) * norm(v2);
  if (!(n > 0)) return NaN;
  return Math.acos(Math.max(-1, Math.min(1, dot(v1, v2) / n))) * DEG;
}

/** Signed angle of a->b from straight up (deg); + toward the facing direction. */
export function inclineFromVertical(a, b, facing = 1) {
  const d = sub(b, a);
  return Math.atan2(d[0] * facing, -d[1]) * DEG;
}

/** Unsigned angle of a->b to the horizontal (0..90). */
export function inclineFromHorizontal(a, b) {
  const d = sub(b, a);
  return Math.atan2(Math.abs(d[1]), Math.abs(d[0]) + 1e-9) * DEG;
}

export const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));

// ---- 3D vectors [x, y, z] (world landmarks: x right, y down, z away from the camera)
export const ok3 = (p) => !!p && Number.isFinite(p[0]) && Number.isFinite(p[1]) && Number.isFinite(p[2]);
export const add3 = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
export const sub3 = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
export const mul3 = (a, k) => [a[0] * k, a[1] * k, a[2] * k];
export const dot3 = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
export const norm3 = (a) => Math.hypot(a[0], a[1], a[2]);
export const mid3 = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2];
export const cross3 = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
export const unit3 = (v) => { const n = norm3(v); return n > 0 ? [v[0] / n, v[1] / n, v[2] / n] : [NaN, NaN, NaN]; };
/** Angle between two 3D vectors in degrees (0..180). */
export function angle3(v1, v2) {
  const n = norm3(v1) * norm3(v2);
  if (!(n > 0)) return NaN;
  return Math.acos(Math.max(-1, Math.min(1, dot3(v1, v2) / n))) * DEG;
}

export function finite(arr) {
  const out = [];
  for (const v of arr) if (Number.isFinite(v)) out.push(v);
  return out;
}

/** numpy-style linear-interpolated percentile of finite values. */
export function percentile(arr, q, dflt = NaN) {
  const f = finite(arr).sort((a, b) => a - b);
  if (!f.length) return dflt;
  const pos = (f.length - 1) * (q / 100);
  const lo = Math.floor(pos), hi = Math.ceil(pos);
  return f[lo] + (f[hi] - f[lo]) * (pos - lo);
}
export const median = (arr, dflt = NaN) => percentile(arr, 50, dflt);
export function mean(arr, dflt = NaN) {
  const f = finite(arr);
  return f.length ? f.reduce((s, v) => s + v, 0) / f.length : dflt;
}
export function std(arr) {
  const f = finite(arr);
  if (!f.length) return NaN;
  const m = f.reduce((s, v) => s + v, 0) / f.length;
  return Math.sqrt(f.reduce((s, v) => s + (v - m) ** 2, 0) / f.length);
}
export const maxOf = (arr) => { const f = finite(arr); return f.length ? Math.max(...f) : NaN; };
export const minOf = (arr) => { const f = finite(arr); return f.length ? Math.min(...f) : NaN; };
/** p97 - p3 within a slice (formlens _common.range_in_rep). */
export const robustRange = (arr) => percentile(arr, 97) - percentile(arr, 3);

/** Soft band membership used by detect(): 1 inside [lo, hi], fades to 0 over `soft`. */
export function band(x, lo = null, hi = null, soft = 10) {
  if (!Number.isFinite(x)) return 0.5;
  let d = 0;
  if (lo != null && x < lo) d = lo - x;
  else if (hi != null && x > hi) d = x - hi;
  return Math.max(0, 1 - d / soft);
}
