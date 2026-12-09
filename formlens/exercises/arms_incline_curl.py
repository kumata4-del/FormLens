"""Incline dumbbell curl (side view).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in the shared spec (``specs/``); this module only
supplies the measuring functions.

The athlete sits reclined on an incline bench with the arms hanging straight
down, i.e. *behind* the trunk line. Everything about the elbow is therefore
measured against the trunk line (hip-shoulder), not against vertical.
"""
from __future__ import annotations

import numpy as np

from ._common import band, trunk_lean
from .arms_curl import ArmMixin
from .base import BaseExercise


def arm_vs_trunk(ctx, side=None):
    """Upper arm relative to the trunk line (deg): 0 = along the trunk toward
    the hip, - = elbow behind the trunk line, + = elbow in front of it."""
    mag = ctx.angle("hip", "shoulder", "elbow", side)
    post = ctx.offset_from_trunk("elbow", side)          # + = posterior
    return np.where(post > 0, -mag, mag)


def elbow_fwd(ctx):
    """Forward travel of the upper arm against the trunk line since the
    bottom (start) position (deg, + = elbow coming forward)."""
    return ctx.relative_to_baseline(arm_vs_trunk(ctx))


def torso(ctx):
    """Trunk angle relative to the start posture (deg, + = sitting up off the pad)."""
    return ctx.relative_to_baseline(trunk_lean(ctx))


def extension(ctx, rep, pad_s: float = 0.4):
    """Elbow extension at the bottom this rep was started from: largest elbow
    angle from ``pad_s`` before the rep start up to the top of the curl."""
    pad = int(pad_s * ctx.fps)
    v = ctx.series["elbow"][max(0, rep.start - pad):rep.turn + 1]
    v = v[np.isfinite(v)]
    return float(v.max()) if v.size else np.nan


class InclineCurl(ArmMixin, BaseExercise):
    key = "incline_curl"

    metric_fns = {
        "elbow": lambda c: c.angle("shoulder", "elbow", "wrist"),
        "arm_trunk": arm_vs_trunk,
        "elbow_fwd": elbow_fwd,
        "torso": torso,
    }
    feature_fns = {"extension": extension}

    def excursion(self, ctx):
        return 180.0 - ctx.angle("shoulder", "elbow", "wrist")

    def detect(self, f):
        # seated and reclined (face pointing up-forward), hands never above the
        # shoulder, large elbow range while the upper arm moves little
        return (band(f.trunk_incl, 28, 68, 12) * band(f.face_up, 0.05, None, 0.05)
                * band(f.thigh_incl, 50, None, 25) * band(f.elbow_rng, 70, None, 25)
                * band(f.elbow_min, None, 70, 20) * band(f.shoulder_rng, None, 45, 25)
                * band(f.wrist_over_shoulder, None, 0.05, 0.15)
                * band(f.hip_motion, None, 0.08, 0.08))
