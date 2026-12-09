"""Romanian deadlift (side view recommended, any view measured).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.

Hip, trunk and knee are 3D angles. The bar-to-leg distance is a fore-aft
offset: measured from the side and at an angle (image offset corrected with
the 3D left-right part), not from the front / back, where it lies along the
camera axis.
"""
from __future__ import annotations

import numpy as np

from ._common import band, trunk_lean, y_down_cm
from .base import BaseExercise
from .legs_deadlift import hip_angle, knee_angle


def leg_gap_cm(ctx):
    """Fore-aft distance (cm) from the leg line (hip - knee - ankle) to the
    bar (wrist) at the height of the bar; + = bar in front of the leg.
    Heights are image heights (true to scale from any side), the fore-aft
    offsets come from ``ctx.ahead_cm``."""
    w, hip, knee, ank = ctx.P("wrist"), ctx.P("hip"), ctx.P("knee"), ctx.P("ankle")
    y = w[:, 1]
    with np.errstate(invalid="ignore", divide="ignore"):
        t1 = np.clip((y - hip[:, 1]) / np.maximum(knee[:, 1] - hip[:, 1], 1e-6), 0, 1)
        t2 = np.clip((y - knee[:, 1]) / np.maximum(ank[:, 1] - knee[:, 1], 1e-6), 0, 1)
    x_knee = ctx.ahead_cm("hip", "knee")
    x_thigh = x_knee * t1                                   # leg line relative to the hip
    x_shank = x_knee + ctx.ahead_cm("knee", "ankle") * t2
    x_leg = np.where(y <= knee[:, 1], x_thigh, x_shank)
    return ctx.ahead_cm("hip", "wrist") - x_leg


def bar_gap(ctx):
    """Bar-to-leg distance relative to the start posture (bar resting on the
    thighs): + = the bar drifts away from the legs."""
    return ctx.relative_to_baseline(leg_gap_cm(ctx))


class RomanianDeadlift(BaseExercise):
    key = "romanian_deadlift"

    metric_fns = {
        "hip_flex": lambda c: 180.0 - hip_angle(c),
        "torso": trunk_lean,
        "knee": knee_angle,
        "bar_gap": bar_gap,
    }

    def excursion(self, ctx):
        return y_down_cm(ctx, "wrist")

    def detect(self, f):
        return (band(f.wrist_below_hip, 0.8, None, 0.3) * band(f.elbow_rng, None, 25, 20)
                * band(f.wrist_over_shoulder, None, 0.05, 0.1) * band(f.ankle_motion, None, 0.1, 0.1)
                * band(f.trunk_incl_rng, 40, None, 15) * band(f.trunk_incl_min, None, 20, 15)
                * band(f.knee_rng, None, 30, 15) * band(f.knee_min, 135, None, 15)
                * band(f.hip_motion, None, 0.2, 0.15) * band(f.wrist_y_motion, 0.4, None, 0.2)
                * band(f.feet_below_hip, 1.0, None, 0.4))
