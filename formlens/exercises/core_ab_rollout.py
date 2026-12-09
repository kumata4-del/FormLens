"""Ab wheel roll-out, kneeling (side view recommended; measured in 3D from any view).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ._common import band, body_line_dev
from .base import BaseExercise


def hip_line(ctx):
    """Pelvis deviation from the straight shoulder - knee line (deg):
    + = the pelvis sags toward the floor (lumbar hyper-extension),
    - = the pelvis is above the line (hips flexed / piked)."""
    return body_line_dev(ctx, "shoulder", "hip", "knee")


REACH_CHAIN = (("hip", "knee"), ("hip", "shoulder"), ("shoulder", "elbow"), ("elbow", "wrist"))


def reach_pct(ctx):
    """Knee -> hand distance as a percentage of the athlete's maximum reach
    (thigh + trunk + arm length): ~45 % kneeling over the wheel, ~95 % when
    the body is stretched out parallel to the floor. A ratio of 3D lengths
    (world landmarks), so it reads the same from every camera position."""
    if ctx.has3d:
        full = sum(G.nanmedian_safe(np.linalg.norm(ctx.W(b) - ctx.W(a), axis=-1), 0.0) for a, b in REACH_CHAIN)
        return 100.0 * np.linalg.norm(ctx.W("wrist") - ctx.W("knee"), axis=-1) / max(full, 1e-6)
    full = sum(ctx.seg_len(a, b) for a, b in REACH_CHAIN)
    return 100.0 * G.dist(ctx.P("knee"), ctx.P("wrist")) / max(full, 1.0)


def reach_cm(ctx):
    """Knee -> hand distance (cm, 3D): how far the wheel has rolled out."""
    return ctx.dist_cm("knee", "wrist")


class AbRollout(BaseExercise):
    key = "ab_rollout"

    metric_fns = {
        "hip_line": hip_line,
        "reach": reach_pct,
        "hip": lambda c: c.angle("shoulder", "hip", "knee"),
        "elbow": lambda c: c.angle("shoulder", "elbow", "wrist"),
    }

    def excursion(self, ctx):
        # the wheel travels along the floor, away from the knees: the 3D knee - hand
        # distance grows with it whichever way the athlete faces the camera
        return reach_cm(ctx)

    def detect(self, f):
        return (band(f.trunk_incl, 55, None, 15) * band(f.wrist_x_motion, 0.9, None, 0.4)
                * band(f.knee_x_motion, None, 0.15, 0.15) * band(f.elbow_rng, None, 30, 25)
                * band(f.face_up, None, 0.05, 0.1) * band(f.hip_rng, 25, None, 20)
                * band(f.knee_med, None, 150, 25))
