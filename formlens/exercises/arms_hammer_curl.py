"""Hammer curl (side view).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/exercises.json`` (shared with the mobile
PWA). This module only supplies the measuring functions.
"""
from __future__ import annotations

import numpy as np

from ._common import elbow_drift_cm, upper_arm_from_down
from .arms_curl import ArmMixin, _lr_corr, elbow_fix, extension, swing
from .base import BaseExercise


class HammerCurl(ArmMixin, BaseExercise):
    key = "hammer_curl"

    metric_fns = {
        "elbow": lambda c: c.angle("shoulder", "elbow", "wrist"),
        "elbow_drift": elbow_drift_cm,
        "upper_arm": upper_arm_from_down,
        "swing": swing,
    }
    feature_fns = {"elbow_fix": elbow_fix, "extension": extension}
    variant_fns = {"alternating": lambda c: _lr_corr(c) < -0.2}

    def excursion(self, ctx):
        flex = 180.0 - ctx.angle("shoulder", "elbow", "wrist")
        if _lr_corr(ctx) < -0.2:
            other = 180.0 - ctx.angle("shoulder", "elbow", "wrist", ctx.other_side)
            flex = np.fmax(flex, other)
        return flex

    # detect(): the neutral grip is not observable from pose landmarks, so a
    # hammer curl is indistinguishable from a curl -> manual selection only.
