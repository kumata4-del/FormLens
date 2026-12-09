"""Kneeling cable crunch (side view recommended; angles and lengths in 3D from any view).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.

Pose landmarks have no spine points, so spinal flexion is separated from hip
flexion by comparing two lines that a rigid trunk would rotate together:

    chord  hip -> shoulder          (rotates by hinge + ~half of the spinal flexion)
    neck   shoulder -> ear          (follows the top of the spine: hinge + all of it)

``curl``  = how much further the neck line has rotated than the chord. A hip
hinge with a flat back leaves it at 0; rounding the back opens it up. It weighs
flexion high in the spine (thoracic) more than flexion at its base.
``hinge`` = closing of the hip (chord vs thigh) that the curl does not explain.
``shorten`` = shortening of the 3D hip - shoulder distance (ribs toward pelvis).
"""
from __future__ import annotations

import numpy as np

from ..core.ghost_model import interp_keyframes
from ._common import band, range_in_rep
from .base import BaseExercise


def _wrap(a):
    return (np.asarray(a) + 180.0) % 360.0 - 180.0


def _chord(ctx):
    return ctx.incline("hip", "shoulder")


def _curl_raw(ctx):
    return _wrap(ctx.incline("shoulder", "ear") - _chord(ctx))


def curl(ctx):
    """Rounding of the back vs the start posture (deg, + = curled forward)."""
    return ctx.relative_to_baseline(_curl_raw(ctx))


def hinge(ctx):
    """Hip flexion vs the start posture that is not explained by the curl (deg)."""
    rel = _wrap(_chord(ctx) - ctx.incline("knee", "hip"))
    return ctx.relative_to_baseline(rel) - curl(ctx)


def shorten(ctx):
    """Shortening of the hip - shoulder distance (3D) vs the start posture (%)."""
    d = ctx.dist_cm("hip", "shoulder")
    return 100.0 * (1.0 - d / max(ctx.baseline(d), 1e-6))


def hip_shift(ctx):
    """Fore-aft travel of the hip over the knee vs the start posture (cm, + = forward).
    A fore-aft offset: measurable from the side / oblique views only."""
    return ctx.relative_to_baseline(ctx.ahead_cm("knee", "hip"))


def hip_shift_range(ctx, rep):
    return range_in_rep(ctx, ctx.series["hip_shift"], rep)


class CableCrunch(BaseExercise):
    key = "cable_crunch"

    metric_fns = {"curl": curl, "hinge": hinge, "shorten": shorten, "hip_shift": hip_shift}
    feature_fns = {"hip_shift": hip_shift_range}

    def excursion(self, ctx):
        # forward rotation of the trunk chord: grows with a curl and with a hinge alike
        return _chord(ctx)

    def ghost_angles(self, ctx, t, progress):
        a = interp_keyframes(self.ghost_keyframes, progress)
        # the hips stay where they were at the start: thigh pinned to the start posture
        a["thigh"] = ctx.cached("cable_crunch:ghost_thigh", lambda: float(
            ctx.baseline(ctx.incline("knee", "hip"))))
        return a

    def detect(self, f):
        return (band(f.knee_med, None, 115, 25) * band(f.knee_rng, None, 20, 20)
                * band(f.thigh_incl, None, 30, 20) * band(f.trunk_incl_rng, 20, None, 15)
                * band(f.wrist_rel_rng, None, 0.2, 0.15) * band(f.shoulder_motion, 0.2, None, 0.15)
                * band(f.ankle_motion, None, 0.08, 0.1) * band(f.hip_motion, None, 0.15, 0.15))
