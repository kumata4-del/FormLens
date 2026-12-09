"""Overhead triceps extension (side view, standing or seated).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in the shared spec (``specs/``); this module only
supplies the measuring functions.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ._common import band, elbow_drift_cm, range_in_rep, trunk_lean
from .arms_curl import ArmMixin
from .base import BaseExercise


def upper_arm_from_up(ctx, side=None):
    """Upper arm vs straight up (deg): 0 = elbow directly above the shoulder,
    + = elbow tipped forward."""
    return ctx.incline("shoulder", "elbow", side)


def torso(ctx):
    """Trunk lean relative to the start posture (deg, - = leaning back)."""
    return ctx.relative_to_baseline(trunk_lean(ctx))


def elbow_fix(ctx, rep):
    return range_in_rep(ctx, ctx.series["elbow_drift"], rep)


def lockout_end(ctx, rep, pad_s: float = 0.3):
    """Elbow extension reached when the rep is finished: largest elbow angle
    from the turnaround until ``pad_s`` after the rep end."""
    pad = int(pad_s * ctx.fps)
    v = ctx.series["elbow"][rep.turn:min(ctx.T, rep.end + pad)]
    v = v[np.isfinite(v)]
    return float(v.max()) if v.size else np.nan


def seated(ctx) -> bool:
    """Thighs nearer horizontal than vertical (3D: whatever way they point)."""
    return bool(G.nanmedian_safe(ctx.off_vertical("hip", "knee"), 0) > 55)


class OverheadTricepsExtension(ArmMixin, BaseExercise):
    key = "overhead_triceps_extension"

    metric_fns = {
        "elbow": lambda c: c.angle("shoulder", "elbow", "wrist"),
        "upper_arm": upper_arm_from_up,
        "elbow_drift": elbow_drift_cm,
        "torso": torso,
    }
    feature_fns = {"elbow_fix": elbow_fix, "lockout": lockout_end}
    variant_fns = {"seated": seated}

    def excursion(self, ctx):
        return 180.0 - ctx.angle("shoulder", "elbow", "wrist")

    def detect(self, f):
        # upright trunk, hands always above the shoulder, upper arm parked
        # overhead (small shoulder range) while the elbow does all the work
        return (band(f.trunk_incl, None, 25, 15) * band(f.elbow_rng, 60, None, 25)
                * band(f.elbow_min, None, 95, 20) * band(f.wrist_over_shoulder, 0.9, None, 0.2)
                * band(f.shoulder_max, 150, None, 20) * band(f.shoulder_rng, None, 30, 20)
                * band(f.hip_motion, None, 0.08, 0.08) * band(f.ankle_motion, None, 0.1, 0.1))
