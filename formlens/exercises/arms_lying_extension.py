"""Lying triceps extension / skull crusher (side view, supine on a flat bench).

Spec-driven exercise: names, thresholds, deductions and feedback text live in
the shared spec (``specs/``); this module only supplies the measuring
functions and the ideal arm path (ghost).

"Forward" is ill-defined for a supine athlete: the engine's forward axis
(``ctx.fwd3``, the horizontal axis of the sagittal plane) runs along the body,
toward the head *or* the feet - it is signed by the nose-vs-ears offset when
that shows in the picture and by the left / right landmarks when the camera
looks along the body. Nothing here depends on that sign: the upper arm is
measured against the trunk line (shoulder joint angle, 3D) and the ghost takes
"toward the head" from the trunk itself.
"""
from __future__ import annotations

import numpy as np

from ._common import band, range_in_rep
from .arms_curl import ArmMixin
from .arms_overhead_extension import lockout_end
from .base import BaseExercise

IDEAL_TILT = 10.0        # ideal upper-arm tilt toward the head (deg)
IDEAL_TOP = 175.0        # ideal elbow angle at lockout
IDEAL_BOTTOM = 55.0      # ideal elbow angle at the bottom


def upper_arm_tilt(ctx, side=None):
    """Upper arm vs the perpendicular of the trunk (deg): 0 = straight up from
    the shoulder, + = elbow toward the head, - = toward the feet."""
    return ctx.angle("hip", "shoulder", "elbow", side) - 90.0


def arm_drift(ctx):
    """Upper-arm angle relative to the start (lockout) position (deg)."""
    return ctx.relative_to_baseline(upper_arm_tilt(ctx))


def arm_fix(ctx, rep):
    return range_in_rep(ctx, ctx.series["upper_arm"], rep)


class LyingTricepsExtension(ArmMixin, BaseExercise):
    key = "lying_triceps_extension"

    metric_fns = {
        "elbow": lambda c: c.angle("shoulder", "elbow", "wrist"),
        "upper_arm": upper_arm_tilt,
        "arm_drift": arm_drift,
    }
    feature_fns = {"arm_fix": arm_fix, "lockout": lockout_end}

    def excursion(self, ctx):
        return 180.0 - ctx.angle("shoulder", "elbow", "wrist")

    def ghost_angles(self, ctx, t, progress):
        """Ideal arm: upper arm fixed slightly toward the head, the forearm
        folding toward the head around a still elbow.

        Built in the trunk's own frame and handed to the keyframe ghost as
        sagittal segment angles (deg from straight up, + along the engine's
        forward axis), which projects them for the current camera position.
        ``s`` says whether that axis points to the head (+1) or the feet (-1)."""
        incl = ctx.cached("lying_ext:trunk_incline", lambda: ctx.incline("hip", "shoulder"))[t]
        if not np.isfinite(incl):
            return {}
        s = 1.0 if incl >= 0 else -1.0
        base = incl - s * 90.0                 # perpendicular of the trunk on the ceiling side
        p = float(np.clip(progress, 0, 1)) if np.isfinite(progress) else 0.0
        fold = 180.0 - (IDEAL_TOP + (IDEAL_BOTTOM - IDEAL_TOP) * p)
        ideal = {"upper_arm": base + s * IDEAL_TILT, "forearm": base + s * (IDEAL_TILT + fold)}
        return ideal

    def detect(self, f):
        # supine, hands above the shoulder; unlike a press the upper arm stays
        # put (small shoulder range) and the hands travel toward the head
        return (band(f.trunk_incl, 65, None, 20) * band(f.face_up, 0.02, None, 0.08)
                * band(f.wrist_over_shoulder, 0.7, None, 0.3) * band(f.elbow_rng, 60, None, 25)
                * band(f.elbow_min, None, 100, 20) * band(f.shoulder_rng, None, 28, 15)
                * band(f.wrist_rel_x_rng, 0.25, None, 0.1)
                * band(f.knee_med, None, 150, 30) * band(f.hip_motion, None, 0.15, 0.15))
