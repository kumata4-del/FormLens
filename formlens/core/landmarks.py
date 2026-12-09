"""MediaPipe Pose 33-landmark definitions and the PoseSequence container."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np

NAMES = [
    "nose", "left_eye_inner", "left_eye", "left_eye_outer", "right_eye_inner",
    "right_eye", "right_eye_outer", "left_ear", "right_ear", "mouth_left",
    "mouth_right", "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
    "left_wrist", "right_wrist", "left_pinky", "right_pinky", "left_index",
    "right_index", "left_thumb", "right_thumb", "left_hip", "right_hip",
    "left_knee", "right_knee", "left_ankle", "right_ankle", "left_heel",
    "right_heel", "left_foot_index", "right_foot_index",
]
IDX = {n: i for i, n in enumerate(NAMES)}
N_LANDMARKS = 33

# Joints that exist on both sides: generic name -> (left idx, right idx)
PAIRED = {
    "eye": (2, 5), "ear": (7, 8), "mouth": (9, 10), "shoulder": (11, 12),
    "elbow": (13, 14), "wrist": (15, 16), "pinky": (17, 18), "index": (19, 20),
    "thumb": (21, 22), "hip": (23, 24), "knee": (25, 26), "ankle": (27, 28),
    "heel": (29, 30), "foot_index": (31, 32),
}
# Contralateral partner for every landmark (used to fill occluded points).
MIRROR = list(range(N_LANDMARKS))
for _l, _r in PAIRED.values():
    MIRROR[_l], MIRROR[_r] = _r, _l
for _a, _b in ((1, 4), (3, 6)):
    MIRROR[_a], MIRROR[_b] = _b, _a


def lm(name: str, side: str | None = None) -> int:
    """Landmark index for a generic joint name and side ('left'/'right')."""
    if name in IDX:
        return IDX[name]
    if name not in PAIRED:
        raise KeyError(name)
    if side not in ("left", "right"):
        raise ValueError(f"side required for paired joint {name!r}")
    return PAIRED[name][0 if side == "left" else 1]


# Skeleton drawing: (a, b, segment-name, side). Segment names are side-agnostic
# so exercises can colour them from metric status.
SKELETON: list[tuple[int, int, str, str | None]] = []
for _side in ("left", "right"):
    SKELETON += [
        (lm("shoulder", _side), lm("elbow", _side), "upper_arm", _side),
        (lm("elbow", _side), lm("wrist", _side), "forearm", _side),
        (lm("shoulder", _side), lm("hip", _side), "trunk", _side),
        (lm("hip", _side), lm("knee", _side), "thigh", _side),
        (lm("knee", _side), lm("ankle", _side), "shank", _side),
        (lm("ankle", _side), lm("heel", _side), "foot", _side),
        (lm("heel", _side), lm("foot_index", _side), "foot", _side),
        (lm("ankle", _side), lm("foot_index", _side), "foot", _side),
        (lm("ear", _side), lm("shoulder", _side), "neck", _side),
    ]
SKELETON += [(11, 12, "shoulders", None), (23, 24, "hips", None)]
SEGMENTS = ("upper_arm", "forearm", "trunk", "thigh", "shank", "foot", "neck",
            "shoulders", "hips")


@dataclass
class PoseSequence:
    """Per-frame landmarks for a whole clip (image pixel coordinates).

    xy:      (T, 33, 2) float32 pixel coordinates; NaN where unknown
    vis:     (T, 33) visibility/confidence 0..1
    world:   optional (T, 33, 3) metric world landmarks (hip centred, metres)
    masks:   optional (T, h, w) uint8 person segmentation (0..255) at ``mask_scale``
    imputed: (T, 33) bool - True where the point was filled/estimated
    """

    xy: np.ndarray
    vis: np.ndarray
    fps: float
    width: int
    height: int
    world: Optional[np.ndarray] = None
    masks: Optional[np.ndarray] = None
    mask_scale: float = 1.0
    imputed: Optional[np.ndarray] = None
    meta: dict = field(default_factory=dict)
    timestamps: Optional[np.ndarray] = None

    def __post_init__(self):
        self.xy = np.asarray(self.xy, dtype=np.float32)
        self.vis = np.asarray(self.vis, dtype=np.float32)
        if self.imputed is None:
            self.imputed = np.zeros(self.vis.shape, dtype=bool)
        if self.timestamps is not None:
            self.timestamps = np.asarray(self.timestamps, dtype=np.float64).reshape(-1)

    @property
    def T(self) -> int:
        return int(self.xy.shape[0])

    @property
    def duration(self) -> float:
        return self.T / float(self.fps)

    def times(self) -> np.ndarray:
        if self.timestamps is not None and len(self.timestamps) == self.T:
            return self.timestamps
        return np.arange(self.T, dtype=np.float64) / float(self.fps)

    def point(self, name: str, side: str | None = None) -> np.ndarray:
        return self.xy[:, lm(name, side)]

    def mask_at(self, t: int) -> Optional[np.ndarray]:
        if self.masks is None or t < 0 or t >= len(self.masks):
            return None
        return self.masks[t]

    def copy(self) -> "PoseSequence":
        return PoseSequence(
            xy=self.xy.copy(), vis=self.vis.copy(), fps=self.fps, width=self.width,
            height=self.height, world=None if self.world is None else self.world.copy(),
            masks=self.masks, mask_scale=self.mask_scale,
            imputed=self.imputed.copy(), meta=dict(self.meta),
            timestamps=None if self.timestamps is None else self.timestamps.copy(),
        )

    # ---- persistence -------------------------------------------------
    def save(self, path: str | Path) -> None:
        import json

        data = dict(xy=self.xy, vis=self.vis, fps=self.fps, width=self.width,
                    height=self.height, mask_scale=self.mask_scale, imputed=self.imputed,
                    meta_json=np.array(json.dumps(self.meta or {}, ensure_ascii=False, default=str)))
        if self.world is not None:
            data["world"] = self.world
        if self.masks is not None:
            data["masks"] = self.masks
        if self.timestamps is not None:
            data["timestamps"] = self.timestamps
        np.savez_compressed(path, **data)

    @classmethod
    def load(cls, path: str | Path) -> "PoseSequence":
        import json

        d = np.load(path, allow_pickle=False)
        meta = {}
        if "meta_json" in d:
            try:
                loaded = json.loads(str(d["meta_json"].item()))
                if isinstance(loaded, dict):
                    meta = loaded
            except Exception:
                meta = {}
        return cls(
            xy=d["xy"], vis=d["vis"], fps=float(d["fps"]), width=int(d["width"]),
            height=int(d["height"]), world=d["world"] if "world" in d else None,
            masks=d["masks"] if "masks" in d else None, mask_scale=float(d["mask_scale"]),
            imputed=d["imputed"], meta=meta,
            timestamps=d["timestamps"] if "timestamps" in d else None,
        )
