"""Plank (side view, isometric mode).

Spec-driven exercise: names, thresholds, deductions, feedback text and variants
live in ``specs/`` (shared with the mobile PWA). This module only supplies the
measuring functions.

The athlete is horizontal, so the camera positions around them are: beside the
body (``side``, recommended), at the head / feet end (``front`` / ``back``) and
in between (``oblique``). Joint angles and the straightness of the body line
come from the 3D world landmarks, heights from the image (the vertical is true
to scale from every position). Only the offset of the shoulder from its support
point *along the body* is lost from the head / feet end, where it is the
camera's depth axis.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.classifier import plane
from ._common import band, body_line_dev
from .base import BaseExercise

STILL_CM_S = 8.0           # vertical pelvis speed below which the athlete is "holding"
HIGH_PLANK_ELBOW = 150.0   # median elbow angle above this = arms straight (high plank)


def vertical_speed_cm_s(ctx, pts) -> np.ndarray:
    """Vertical speed (cm/s, unsigned) of an image point track: the same from
    every camera position around the athlete."""
    return np.abs(np.gradient(ctx.cm(np.asarray(pts)[:, 1]))) * ctx.fps


def head_drop(ctx):
    """Head relative to the trunk line (deg): + = head drops toward the floor."""
    return -ctx.line_dev("hip", "shoulder", "ear")


def shoulder_sink(ctx):
    """Shoulder dropping toward the elbows vs the start of the hold (cm)."""
    h = ctx.up_cm("elbow", "shoulder")
    return ctx.baseline(h) - h


def _elbow_med(ctx):
    return G.nanmedian_safe(ctx.angle("shoulder", "elbow", "wrist"), 90)


def shoulder_over_support(ctx):
    """Offset of the shoulder from its support point along the body (cm).
    Forearm plank: elbow; high plank: wrist. A fore-aft offset: read off the
    image, so it is declared for the side / oblique views only."""
    support = "wrist" if _elbow_med(ctx) > HIGH_PLANK_ELBOW else "elbow"
    return np.abs(ctx.ahead_cm(support, "shoulder"))


def hip_shake(ctx, w):
    """Pelvis height: tremor around its 1 s trend plus the drift of the trend (cm)."""
    y = ctx.cm(ctx.P("hip")[w.start:w.end, 1])
    y = y[np.isfinite(y)]
    if y.size < 5:
        return np.nan
    return float(np.std(y - G.smooth_1d(y, ctx.fps, 1.0)) + np.std(G.smooth_1d(y, ctx.fps, 1.0)))


class Plank(BaseExercise):
    key = "plank"

    metric_fns = {
        "hip_line": body_line_dev,
        "shoulder_sink": shoulder_sink,
        "head": head_drop,
        "sh_elbow_x": shoulder_over_support,
    }
    feature_fns = {"shake": hip_shake}
    variant_fns = {"high": lambda c: _elbow_med(c) > HIGH_PLANK_ELBOW}

    def ghost_angles(self, ctx, t, progress):
        # one straight line from the ankles to the head, at the inclination the
        # athlete's ankle - shoulder line has (sagittal plane, any camera position)
        line = float(ctx.cached("plank:ghost_line", lambda: ctx.incline("ankle", "shoulder"))[t])
        return {"shank": line, "thigh": line, "trunk": line, "neck": line}

    def holding(self, ctx):
        trunk = np.abs(ctx.incline("hip", "shoulder"))
        horizontal = (trunk > 55) & (trunk < 125)
        knee = ctx.angle("hip", "knee", "ankle")
        hip = ctx.angle("shoulder", "hip", "ankle")
        support = ctx.up_cm("elbow", "shoulder") > 0          # the arm is under the shoulder
        still = G.smooth_1d(vertical_speed_cm_s(ctx, ctx.P("hip")), ctx.fps, 0.5) < STILL_CM_S
        return horizontal & (knee > 140) & (hip > 130) & support & still

    def detect(self, f):
        return (band(f.trunk_incl, 62, None, 15) * band(f.face_up, None, 0.02, 0.08)
                * band(f.feet_below_hip, None, 0.45, 0.3)
                * band(f.knee_med, 145, None, 25) * band(f.elbow_rng, None, 20, 20)
                * band(f.shoulder_motion, None, 0.08, 0.08)
                # a plank is filmed from the side; a frontal horizontal hold is a side plank
                * {"side": 1.0, "oblique": 0.9}.get(f.view, 0.5)
                * plane(f.shoulder_stack, None, 0.4))      # 3D: prone, shoulders level
