"""Reusable metric building blocks for exercise plugins."""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.classifier import band  # noqa: F401  (re-export for plugins)
from ..core.context import Context


def theta(ctx: Context, vec) -> np.ndarray:
    """Absolute direction of a vector in ghost convention (deg from up, + facing)."""
    v = np.asarray(vec, float)
    return np.degrees(np.arctan2(v[..., 0] * ctx.facing, -v[..., 1]))


def y_down_cm(ctx: Context, joint: str, side: str | None = None) -> np.ndarray:
    """Vertical position in cm (larger = lower). Good eccentric-down excursion."""
    if ctx.view in ("front", "back") and side is None and not joint.startswith("mid_"):
        return ctx.cm(ctx.mid(joint)[:, 1])
    return ctx.cm(ctx.P(joint, side)[:, 1])


def y_up_cm(ctx: Context, joint: str, side: str | None = None) -> np.ndarray:
    return -y_down_cm(ctx, joint, side)


def rise_cm(ctx: Context, joint: str, side: str | None = None) -> np.ndarray:
    """Upward displacement (cm) of a joint relative to the start posture."""
    y = y_down_cm(ctx, joint, side)
    return ctx.baseline(y) - y


def trunk_lean(ctx: Context, side: str | None = None) -> np.ndarray:
    """Forward lean of hip->shoulder from vertical (deg, + = forward)."""
    return ctx.incline("hip", "shoulder", side)


def trunk_from_vertical_abs(ctx: Context) -> np.ndarray:
    a = np.abs(ctx.incline("hip", "shoulder"))
    return a


def bar_vs_midfoot_cm(ctx: Context, bar: np.ndarray) -> np.ndarray:
    """Horizontal bar offset from midfoot (cm, + = toward toes)."""
    return ctx.dx_cm(ctx.midfoot(), bar)


def bar_ahead_cm(ctx: Context, joint: str = "wrist", side: str | None = None) -> np.ndarray:
    """Fore-aft offset of the bar (a joint, default the wrist) from the mid-foot
    (cm, + = toward the toes): image in a side view, 3D projection when oblique."""
    return ctx.ahead_cm("midfoot", joint, side)


def body_line_dev(ctx: Context, a: str = "shoulder", b: str = "hip", c: str = "ankle",
                  side: str | None = None) -> np.ndarray:
    """Deviation of b from the straight a-c line in degrees.
    + = b sags toward the front of the body (hips drop in a plank),
    - = b rises toward the back (piking / butt up)."""
    return ctx.line_dev(a, b, c, side)


def shrug_cm(ctx: Context, both: bool = False) -> np.ndarray:
    """Shoulder elevation (cm) relative to the start posture: ear-shoulder
    distance shrinking => positive shrug."""
    if ctx.has3d:                       # neck length: mid-ear to mid-shoulder in 3D
        d = ctx.dist_cm("shoulder", "ear")
    elif both or ctx.view in ("front", "back"):
        d = ctx.cm(0.5 * (G.dist(ctx.P("ear", "left"), ctx.P("shoulder", "left")) +
                          G.dist(ctx.P("ear", "right"), ctx.P("shoulder", "right"))))
    else:
        d = ctx.cm(G.dist(ctx.P("ear"), ctx.P("shoulder")))
    return ctx.baseline(d) - d


def upper_arm_from_down(ctx: Context, side: str | None = None) -> np.ndarray:
    """Upper arm vs straight down (deg), + = elbow forward of the shoulder."""
    return ctx.from_down("shoulder", "elbow", side)


def forearm_from_vertical(ctx: Context, side: str | None = None) -> np.ndarray:
    """Forearm deviation from vertical (deg, 0 = perfectly vertical either way)."""
    return ctx.off_vertical("elbow", "wrist", side)


def elbow_drift_cm(ctx: Context, side: str | None = None) -> np.ndarray:
    """Horizontal elbow travel relative to the shoulder vs start (cm)."""
    x = ctx.ahead_cm("shoulder", "elbow", side)
    return x - ctx.baseline(x)


def lr_height_diff_cm(ctx: Context, joint: str) -> np.ndarray:
    return ctx.cm(np.abs(ctx.P(joint, "left")[:, 1] - ctx.P(joint, "right")[:, 1]))


def abduction(ctx: Context, side: str) -> np.ndarray:
    """Frontal-plane arm abduction (deg): angle between trunk-down and upper arm."""
    if ctx.has3d:
        return ctx.angle("hip", "shoulder", "elbow", side)
    down = ctx.P("hip", side) - ctx.P("shoulder", side)
    arm = ctx.P("elbow", side) - ctx.P("shoulder", side)
    cos = np.sum(down * arm, -1) / (np.linalg.norm(down, axis=-1) * np.linalg.norm(arm, axis=-1) + 1e-9)
    return np.degrees(np.arccos(np.clip(cos, -1, 1)))


def rep_values(ctx: Context, key: str, rep) -> np.ndarray:
    v = ctx.series[key][rep.start:rep.end]
    return v[np.isfinite(v)]


def set_median(ctx: Context, key: str, agg=np.min) -> float:
    """Median over reps of an aggregation of a metric (for variant decisions)."""
    vals = []
    for r in ctx.reps:
        v = rep_values(ctx, key, r)
        if v.size:
            vals.append(float(agg(v)))
    return float(np.median(vals)) if vals else np.nan


def padded(ctx: Context, key: str, rep, pad_s: float = 0.4, agg=np.max) -> float:
    """Aggregate a metric over the rep plus ``pad_s`` seconds either side
    (captures the dead-hang / lockout pause just outside the rep bounds)."""
    pad = int(pad_s * ctx.fps)
    v = ctx.series[key][max(0, rep.start - pad):min(ctx.T, rep.end + pad)]
    v = v[np.isfinite(v)]
    return float(agg(v)) if v.size else np.nan


def range_in_rep(ctx: Context, values: np.ndarray, rep) -> float:
    v = np.asarray(values)[rep.start:rep.end]
    v = v[np.isfinite(v)]
    return float(np.percentile(v, 97) - np.percentile(v, 3)) if v.size else np.nan
