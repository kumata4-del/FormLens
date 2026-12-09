"""Hanging leg raise / knee raise (side view).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.
"""
from __future__ import annotations

import numpy as np

from ..core.ghost_model import interp_keyframes
from ._common import band, padded
from .base import BaseExercise

KNEE_RAISE_BELOW = 130.0   # knee angle at the top below this = knee raise


def hip_flex(ctx):
    """Leg elevation relative to the trunk (deg): 0 = hanging straight,
    90 = thigh perpendicular to the trunk. Beyond the active hip-flexion range
    the extra degrees come from the pelvis curling up (posterior tilt)."""
    return 180.0 - ctx.angle("shoulder", "hip", "knee")


def pendulum(ctx):
    """Pendulum angle of the body under the bar: hands -> hip line from the
    plumb line within the sagittal plane (3D), relative to the dead hang
    (deg, + = hips ahead of the hands)."""
    a = ctx.from_down("wrist", "hip")
    return a - ctx.baseline(a)


def _robust_range(v):
    return float(np.percentile(v, 97) - np.percentile(v, 3))


def swing_range(ctx, rep):
    """Pendulum travel during the rep and 0.3 s either side (back-swing before
    the raise, swing-through after the drop)."""
    return padded(ctx, "swing", rep, 0.3, _robust_range)


def is_knee_raise(ctx) -> bool:
    tops = [ctx.series["knee"][r.turn] for r in ctx.reps]
    return bool(tops) and float(np.nanmedian(tops)) < KNEE_RAISE_BELOW


class HangingLegRaise(BaseExercise):
    key = "hanging_leg_raise"

    metric_fns = {
        "hip_flex": hip_flex,
        "swing": pendulum,
        "knee": lambda c: c.angle("hip", "knee", "ankle"),
        "elbow": lambda c: c.angle("shoulder", "elbow", "wrist"),
    }
    feature_fns = {"swing": swing_range}
    variant_fns = {"knee_raise": is_knee_raise}

    def excursion(self, ctx):
        return hip_flex(ctx)

    def ghost_angles(self, ctx, t, progress):
        a = interp_keyframes(self.ghost_keyframes, progress)
        if ctx.variant is not None and ctx.variant.key == "knee_raise":
            a.pop("shank", None)      # knee raise: the lower leg hangs from the knee (follows the athlete)
        return a

    def detect(self, f):
        return (band(f.wrist_over_head, 0.8, None, 0.3) * band(f.hip_rng, 50, None, 25)
                * band(f.shoulder_motion, None, 0.12, 0.12) * band(f.elbow_rng, None, 25, 25)
                * band(f.trunk_incl, None, 30, 20) * band(f.knee_motion, 0.3, None, 0.2))
