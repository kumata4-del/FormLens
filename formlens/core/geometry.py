"""Vectorised 2D geometry helpers (image coordinates, y axis pointing down)."""
from __future__ import annotations

import numpy as np


def _as2(p) -> np.ndarray:
    return np.asarray(p, dtype=np.float64)


def joint_angle(a, b, c) -> np.ndarray:
    """Interior angle ABC in degrees (0..180). Inputs (...,2)."""
    a, b, c = _as2(a), _as2(b), _as2(c)
    v1, v2 = a - b, c - b
    n = np.linalg.norm(v1, axis=-1) * np.linalg.norm(v2, axis=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        cos = np.sum(v1 * v2, axis=-1) / n
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def incline_from_vertical(a, b, facing: float = 1.0) -> np.ndarray:
    """Signed angle of segment a->b relative to straight *up* (degrees).

    0 = b directly above a. Positive = b leans toward the facing direction
    (facing=+1 means the athlete faces screen-right).
    """
    a, b = _as2(a), _as2(b)
    d = b - a
    return np.degrees(np.arctan2(d[..., 0] * facing, -d[..., 1]))


def incline_from_horizontal(a, b) -> np.ndarray:
    """Unsigned angle of segment a->b to the horizontal (0..90 deg)."""
    a, b = _as2(a), _as2(b)
    d = b - a
    return np.degrees(np.arctan2(np.abs(d[..., 1]), np.abs(d[..., 0]) + 1e-9))


def dist(a, b) -> np.ndarray:
    return np.linalg.norm(_as2(a) - _as2(b), axis=-1)


def signed_line_offset(p, a, b) -> np.ndarray:
    """Signed perpendicular distance of p from line a->b (px).

    Positive when p is on the right-hand side of a->b in image coords
    (i.e. cross(b-a, p-a) > 0 with y down).
    """
    p, a, b = _as2(p), _as2(a), _as2(b)
    d = b - a
    n = np.linalg.norm(d, axis=-1)
    cross = d[..., 0] * (p - a)[..., 1] - d[..., 1] * (p - a)[..., 0]
    with np.errstate(invalid="ignore", divide="ignore"):
        return cross / n


def line_bend_angle(a, b, c, up_normal=None) -> np.ndarray:
    """Deviation of the chain a-b-c from a straight line, in degrees (signed).

    Returns 180 - angle(abc) with a sign: positive when b lies on the side of
    ``up_normal`` ... callers usually pass a vertical reference so that
    positive = b *below* the a-c line (sagging) in image space.
    """
    a, b, c = _as2(a), _as2(b), _as2(c)
    dev = 180.0 - joint_angle(a, b, c)
    # sign: is b below the straight line a-c? (y down => larger y is lower)
    t = np.clip(np.sum((b - a) * (c - a), axis=-1) /
                np.maximum(np.sum((c - a) ** 2, axis=-1), 1e-9), 0, 1)
    proj = a + (c - a) * t[..., None]
    below = (b - proj)
    if up_normal is None:
        sgn = np.sign(below[..., 1])
    else:
        sgn = -np.sign(np.sum(below * _as2(up_normal), axis=-1))
    sgn = np.where(sgn == 0, 1.0, sgn)
    return dev * sgn


def unit(v) -> np.ndarray:
    v = _as2(v)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        return v / n


def perp(v) -> np.ndarray:
    """Rotate vectors by +90 degrees (image coords)."""
    v = _as2(v)
    return np.stack([-v[..., 1], v[..., 0]], axis=-1)


def nanmedian_safe(x, default=np.nan) -> float:
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    return float(np.median(x)) if x.size else default


def nanpercentile_safe(x, q, default=np.nan) -> float:
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    return float(np.percentile(x, q)) if x.size else default


def fill_nan_1d(x: np.ndarray) -> np.ndarray:
    """Linear interpolation over NaNs, edge-hold at both ends."""
    x = np.asarray(x, dtype=np.float64).copy()
    ok = np.isfinite(x)
    if ok.all() or not ok.any():
        return np.nan_to_num(x) if not ok.any() else x
    idx = np.arange(len(x))
    x[~ok] = np.interp(idx[~ok], idx[ok], x[ok])
    return x


def smooth_1d(x: np.ndarray, fps: float, window_s: float = 0.25, poly: int = 2) -> np.ndarray:
    """Savitzky-Golay smoothing that tolerates short arrays and NaNs."""
    from scipy.signal import savgol_filter

    x = fill_nan_1d(x)
    win = int(round(window_s * fps)) | 1
    win = max(win, poly + 2 | 1)
    if len(x) < win:
        win = len(x) if len(x) % 2 == 1 else len(x) - 1
    if win <= poly:
        return x
    return savgol_filter(x, win, poly, mode="interp")
