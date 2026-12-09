"""Straight-arm pulldown (cable, standing, side view).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.

The arm moves as one lever about the shoulder: the elbow angle stays fixed
(bending and re-extending it turns the lift into a triceps pressdown), the
trunk keeps its forward lean, and the bar travels from overhead to the thighs.
"""
from __future__ import annotations

import numpy as np

from ..core.ghost_model import interp_keyframes
from ._common import band, padded, range_in_rep, trunk_lean
from .base import BaseExercise


def shoulder_angle(ctx):
    """Hip-shoulder-elbow angle (deg): ~150 arms overhead, ~10 arms at the thighs."""
    return ctx.angle("hip", "shoulder", "elbow")


def swing(ctx):
    """Trunk lean relative to the start posture (deg, + = folding further forward)."""
    return ctx.relative_to_baseline(trunk_lean(ctx))


def elbow_fix(ctx, rep):
    return range_in_rep(ctx, ctx.series["elbow"], rep)


def sway(ctx, rep):
    return range_in_rep(ctx, ctx.series["torso"], rep)


def rom_top(ctx, rep):
    # the stretched position sits at the rep boundaries -> look a little beyond them
    return padded(ctx, "shoulder", rep, 0.3, np.max)


class StraightArmPulldown(BaseExercise):
    key = "straight_arm_pulldown"

    metric_fns = {
        "elbow": lambda c: c.angle("shoulder", "elbow", "wrist"),
        "shoulder": shoulder_angle,
        "torso": trunk_lean,
        "swing": swing,
    }
    feature_fns = {"elbow_fix": elbow_fix, "sway": sway, "rom_top": rom_top}

    def excursion(self, ctx):
        return 180.0 - shoulder_angle(ctx)

    def ghost_angles(self, ctx, t, progress):
        """Spec keyframes are written for the nominal trunk lean they list; the
        ghost keeps the athlete's own start lean (any lean inside the good band
        is fine) and the finish follows it, arms along the body."""
        a = interp_keyframes(self.ghost_keyframes, progress)
        frames = ctx.baseline_frames()
        lean = ctx.cached(("straight_arm_pulldown", "ghost", "trunk"), lambda: trunk_lean(ctx))
        own = float(np.nanmedian(lean[frames]))
        if not np.isfinite(own) or "trunk" not in a:
            return a
        shift = own - a["trunk"]
        q = float(np.clip(progress, 0.0, 1.0))
        out = dict(a, trunk=own)
        for seg in ("upper_arm", "forearm"):
            if seg in out:
                out[seg] = out[seg] + shift * q
        if "neck" in out:
            out["neck"] = out["neck"] + shift
        return out

    def detect(self, f):
        if f.view not in ("side", "oblique"):
            return 0.0
        # standing with a slight hip hinge, arms (nearly) straight, sweeping from overhead
        # to the thighs with the pull directed downward (a front raise lifts upward from
        # an upright trunk and stops at shoulder height)
        return (band(f.elbow_med, 140, None, 20) * band(f.elbow_rng, None, 45, 25)
                * band(f.shoulder_rng, 70, None, 25) * band(f.shoulder_max, 115, None, 25)
                * band(f.trunk_incl, 8, 50, 10) * band(f.trunk_incl_rng, None, 20, 15)
                * band(f.thigh_incl, None, 30, 20) * band(f.hip_motion, None, 0.08, 0.08)
                * band(f.wrist_y_motion, 0.9, None, 0.4) * band(f.wrist_down_up, 1.0, None, 0.4))
