"""Pixel -> centimetre calibration and velocity-based training metrics."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np

from .geometry import nanpercentile_safe, smooth_1d
from .landmarks import PoseSequence, lm

# Segment length as a fraction of body height (Drillis & Contini / Winter).
ANTHRO = {
    "shank": 0.246,      # knee -> ankle
    "thigh": 0.245,      # hip -> knee
    "trunk": 0.288,      # hip -> shoulder
    "upper_arm": 0.186,  # shoulder -> elbow
    "forearm": 0.146,    # elbow -> wrist
}
SEGMENT_JOINTS = {
    "shank": ("knee", "ankle"),
    "thigh": ("hip", "knee"),
    "trunk": ("shoulder", "hip"),
    "upper_arm": ("shoulder", "elbow"),
    "forearm": ("elbow", "wrist"),
}
SEGMENT_LABELS_JA = {"shank": "下腿", "thigh": "大腿", "trunk": "体幹",
                     "upper_arm": "上腕", "forearm": "前腕"}
DEFAULT_HEIGHT_CM = 170.0


@dataclass
class ReferenceLength:
    """Known real-world length. Either a pixel length or a body segment."""
    cm: float
    px: Optional[float] = None
    segment: Optional[str] = None  # one of SEGMENT_JOINTS

    @classmethod
    def parse(cls, text: str) -> "ReferenceLength":
        """'shank:42' / 'px:310:45' (px length then cm) / '45@310'."""
        text = text.strip()
        if text.startswith("px:"):
            _, px, cm = text.split(":")
            return cls(cm=float(cm), px=float(px))
        seg, cm = text.split(":")
        if seg not in SEGMENT_JOINTS:
            raise ValueError(f"unknown segment {seg!r}; choose from {list(SEGMENT_JOINTS)}")
        return cls(cm=float(cm), segment=seg)


@dataclass
class Calibration:
    px_per_cm: float
    method: str
    height_cm: float
    note: str
    segment_px: dict = field(default_factory=dict)

    def cm(self, px):
        return np.asarray(px, dtype=np.float64) / self.px_per_cm

    def to_dict(self) -> dict:
        return {"px_per_cm": round(self.px_per_cm, 4), "method": self.method,
                "height_cm": self.height_cm, "note": self.note,
                "segment_px": {k: round(v, 1) for k, v in self.segment_px.items()}}


MAX_UNSHORTEN = 2.5     # largest foreshortening correction applied to a 2D segment length


def world_scale_px_per_m(seq: PoseSequence, min_vis: float = 0.5) -> float:
    """Image scale of the 3D world landmarks (px per metre): 2D length over the
    image-plane part of the 3D length, from the segments that are hardly
    foreshortened. NaN when there is no such segment."""
    r = []
    for a, b in SEGMENT_JOINTS.values():
        for side in ("left", "right"):
            ia, ib = lm(a, side), lm(b, side)
            ok = ((seq.vis[:, ia] >= min_vis) & (seq.vis[:, ib] >= min_vis)
                  & ~seq.imputed[:, ia] & ~seq.imputed[:, ib])
            d3 = seq.world[ok, ib].astype(np.float64) - seq.world[ok, ia]
            l3, lxy = np.linalg.norm(d3, axis=1), np.linalg.norm(d3[:, :2], axis=1)
            lpx = np.linalg.norm(seq.xy[ok, ia] - seq.xy[ok, ib], axis=1)
            with np.errstate(invalid="ignore"):
                use = (lxy > 0.7 * l3) & (lxy > 0.05) & np.isfinite(lpx)
            r.append(lpx[use] / lxy[use])
    r = np.concatenate(r) if r else np.array([])
    return float(np.median(r)) if r.size >= 3 else float("nan")


def segment_lengths_px(seq: PoseSequence, min_vis: float = 0.5) -> dict:
    """Robust (near-max) segment lengths on the image scale (px).

    With 3D world landmarks every frame's 2D length is un-foreshortened by the
    part of the segment that points at the camera (3D length / its image-plane
    part), so a horizontal or kneeling body filmed at an angle is not measured
    too short (a plank at 45 deg would otherwise calibrate every cm 1.4x too
    large). A segment lying in the image plane is unchanged; one that points
    at the camera throughout (trunk and legs of a push-up seen from the head
    end) takes its 3D length on the image scale of the segments that do show.
    Without 3D the 90th percentile of the plain 2D length limits foreshortening."""
    out = {}
    world = seq.world if getattr(seq, "world", None) is not None else None
    from .context import stable_frame_mask

    fmask = stable_frame_mask(seq, min_vis)
    scale = world_scale_px_per_m(seq, min_vis) if world is not None else np.nan
    for seg, (a, b) in SEGMENT_JOINTS.items():
        best = np.nan
        for side in ("left", "right"):
            ia, ib = lm(a, side), lm(b, side)
            ok = (fmask & (seq.vis[:, ia] >= min_vis) & (seq.vis[:, ib] >= min_vis)
                  & ~seq.imputed[:, ia] & ~seq.imputed[:, ib])
            if ok.sum() < 3:
                continue
            L = np.linalg.norm(seq.xy[ok, ia] - seq.xy[ok, ib], axis=1)
            if world is not None:
                d3 = world[ok, ib].astype(np.float64) - world[ok, ia]
                l3, lxy = np.linalg.norm(d3, axis=1), np.linalg.norm(d3[:, :2], axis=1)
                with np.errstate(invalid="ignore", divide="ignore"):
                    k = l3 / lxy
                good = np.isfinite(k) & (k <= MAX_UNSHORTEN)      # nearly end-on frames are too uncertain
                if good.sum() >= 3:
                    L = L[good] * k[good]
                elif np.isfinite(l3).sum() >= 3 and np.isfinite(scale):   # end-on throughout
                    L = l3[np.isfinite(l3)] * scale
                elif np.isfinite(k).sum() >= 3:
                    L = L * np.clip(np.where(np.isfinite(k), k, 1.0), 1.0, MAX_UNSHORTEN)
            v = nanpercentile_safe(L, 90)
            if np.isfinite(v) and (not np.isfinite(best) or v > best):
                best = v
        if np.isfinite(best):
            out[seg] = float(best)
    return out


def calibrate(seq: PoseSequence, height_cm: float | None = None,
              reference: ReferenceLength | None = None) -> Calibration:
    seg_px = segment_lengths_px(seq)
    if reference is not None and reference.px:
        return Calibration(reference.px / reference.cm, "reference_px",
                           height_cm or DEFAULT_HEIGHT_CM,
                           f"基準長 {reference.cm:g}cm = {reference.px:g}px", seg_px)
    if reference is not None and reference.segment:
        if reference.segment not in seg_px:
            raise ValueError(f"基準セグメント {reference.segment} が検出できません")
        ppc = seg_px[reference.segment] / reference.cm
        return Calibration(ppc, "reference_segment", height_cm or DEFAULT_HEIGHT_CM,
                           f"{SEGMENT_LABELS_JA[reference.segment]} {reference.cm:g}cm 基準",
                           seg_px)
    h = float(height_cm) if height_cm else DEFAULT_HEIGHT_CM
    ests = [seg_px[s] / ANTHRO[s] for s in ("shank", "thigh", "trunk") if s in seg_px]
    if len(ests) < 2:
        ests += [seg_px[s] / ANTHRO[s] for s in ("upper_arm", "forearm") if s in seg_px]
    if not ests:
        ppc = seq.height * 0.8 / h  # last resort: person spans ~80% of frame height
        note = "体節が検出できないため画面高さから概算"
    else:
        ppc = float(np.median(ests)) / h
        note = (f"身長 {h:g}cm 基準" if height_cm else
                f"身長未入力: 標準体格 {h:g}cm を仮定") + "・体節比から推定"
    return Calibration(ppc, "height" if height_cm else "default_height", h, note, seg_px)


# ---------------------------------------------------------------------------
# Velocity metrics
# ---------------------------------------------------------------------------

def track_velocity(track_px: np.ndarray, fps: float, calib: Calibration,
                   smooth_s: float = 0.15,
                   timestamps: Optional[np.ndarray] = None) -> dict:
    """Velocity of a 2D point track. Returns dict of per-frame arrays (m/s):
    vx, vy (positive = up), speed (magnitude).

    When ``timestamps`` (1D seconds, strictly increasing) is provided for VFR
    video, derivatives are computed against actual frame timestamps instead of
    assuming uniform ``1 / fps`` spacing.
    """
    x = smooth_1d(track_px[:, 0], fps, smooth_s)
    y = smooth_1d(track_px[:, 1], fps, smooth_s)
    scale = 1.0 / (calib.px_per_cm * 100.0)
    if (timestamps is not None and len(timestamps) == len(x) and len(x) >= 2
            and np.isfinite(timestamps).all() and np.all(np.diff(timestamps) > 0)):
        vx = np.gradient(x, timestamps) * scale
        vy = -np.gradient(y, timestamps) * scale
    else:
        k = fps * scale
        vx = np.gradient(x) * k
        vy = -np.gradient(y) * k
    return {"vx": vx, "vy": vy, "speed": np.hypot(vx, vy)}


def velocity_loss_pct(values: Sequence[float]) -> float:
    """Velocity loss within a set: (best - last) / best * 100."""
    v = [x for x in values if x is not None and np.isfinite(x) and x > 0]
    if len(v) < 2:
        return 0.0
    best = max(v)
    return float(max(0.0, (best - v[-1]) / best * 100.0))
