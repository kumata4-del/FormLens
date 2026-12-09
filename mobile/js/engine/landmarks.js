// MediaPipe Pose 33-landmark topology (mirrors formlens/core/landmarks.py).

export const NAMES = [
  "nose", "left_eye_inner", "left_eye", "left_eye_outer", "right_eye_inner", "right_eye",
  "right_eye_outer", "left_ear", "right_ear", "mouth_left", "mouth_right",
  "left_shoulder", "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist",
  "left_pinky", "right_pinky", "left_index", "right_index", "left_thumb", "right_thumb",
  "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle",
  "left_heel", "right_heel", "left_foot_index", "right_foot_index",
];
export const N_LANDMARKS = 33;
export const IDX = Object.fromEntries(NAMES.map((n, i) => [n, i]));

export const PAIRED = {
  eye: [2, 5], ear: [7, 8], mouth: [9, 10], shoulder: [11, 12],
  elbow: [13, 14], wrist: [15, 16], pinky: [17, 18], index: [19, 20],
  thumb: [21, 22], hip: [23, 24], knee: [25, 26], ankle: [27, 28],
  heel: [29, 30], foot_index: [31, 32],
};

export const MIRROR = Array.from({ length: N_LANDMARKS }, (_, i) => i);
for (const [l, r] of Object.values(PAIRED)) { MIRROR[l] = r; MIRROR[r] = l; }
for (const [a, b] of [[1, 4], [3, 6]]) { MIRROR[a] = b; MIRROR[b] = a; }

/** Landmark index for a generic joint name and side ('left'/'right'). */
export function lm(name, side) {
  if (name in IDX) return IDX[name];
  const p = PAIRED[name];
  if (!p) throw new Error(`unknown landmark ${name}`);
  if (side !== "left" && side !== "right") throw new Error(`side required for ${name}`);
  return p[side === "left" ? 0 : 1];
}

// (a, b, segment, side) - segment names match Metric.segments.
export const SKELETON = [];
for (const s of ["left", "right"]) {
  SKELETON.push(
    [lm("shoulder", s), lm("elbow", s), "upper_arm", s],
    [lm("elbow", s), lm("wrist", s), "forearm", s],
    [lm("shoulder", s), lm("hip", s), "trunk", s],
    [lm("hip", s), lm("knee", s), "thigh", s],
    [lm("knee", s), lm("ankle", s), "shank", s],
    [lm("ankle", s), lm("heel", s), "foot", s],
    [lm("heel", s), lm("foot_index", s), "foot", s],
    [lm("ankle", s), lm("foot_index", s), "foot", s],
    [lm("ear", s), lm("shoulder", s), "neck", s],
  );
}
SKELETON.push([11, 12, "shoulders", null], [23, 24, "hips", null]);

export const KEY_JOINTS = ["shoulder", "elbow", "wrist", "hip", "knee", "ankle"];
