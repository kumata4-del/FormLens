// Synthetic demo streams (mobile/demo/<exercise>.json, written by
// tools/make_mobile_demos.py): quantised, delta-encoded landmark frames.

/** Decode a demo file into [{ t, lm: [[x, y, visibility]...], w: [[x, y, z]...] | null }].
 *  lm = image landmarks (normalised), w = 3D world landmarks in metres (v3 files;
 *  null for scenarios without 3D, which exercise the 2D fallback). */
export function decodeDemo(data) {
  if (data.frames) return data.frames;            // v1: plain frames
  const [sxy, sv, sz] = data.scale;
  const n = data.stride || 4;                     // values per landmark: x, y, v (+ world x, y, z in v3)
  const cur = data.first.slice();
  const frames = [];
  const emit = (i) => {
    const lm = [], w = n >= 6 && data.world !== false ? [] : null;
    for (let k = 0; k < cur.length; k += n) {
      lm.push([cur[k] / sxy, cur[k + 1] / sxy, cur[k + 2] / sv]);
      if (w) w.push([cur[k + 3] / sz, cur[k + 4] / sz, cur[k + 5] / sz]);
    }
    frames.push({ t: i / data.fps, lm, w });
  };
  emit(0);
  data.d.forEach((row, i) => {
    for (let k = 0; k < row.length; k++) cur[k] += row[k];
    emit(i + 1);
  });
  return frames;
}

/** view: "" (the exercise's recommended angle) | "oblique" | "front" - the same
 *  set filmed from another camera position (mobile/demo/views/<key>@<view>.json). */
export async function loadDemo(key, view = "") {
  const url = view ? `demo/views/${key}@${view}.json` : `demo/${key}.json`;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  const data = await res.json();
  return { ...data, frames: decodeDemo(data) };
}
