"""Front raise (side view).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/parts/shoulders.json`` (shared with the
mobile PWA). This module only supplies the measuring functions.

Camera position: every quantity is a 3D joint angle, a sagittal inclination or
a vertical distance, so nothing is view-limited - the arm swings toward the
camera when filmed from the front and is still read as the same angle.
"""
from __future__ import annotations

from ..core.classifier import plane
from ._common import band, range_in_rep, trunk_lean
from .base import BaseExercise


def arm_angle(ctx, side=None):
    """Shoulder->wrist line from straight down within the sagittal plane (deg):
    0 = hanging, 90 = hand on the shoulder line, + = in front of the body."""
    return ctx.from_down("shoulder", "wrist", side)


def hand_height(ctx):
    """Hand height relative to the shoulder line (cm, + = above)."""
    return ctx.up_cm("shoulder", "wrist")


def swing(ctx):
    """Trunk lean relative to the start posture (deg, - = leaning back)."""
    return ctx.relative_to_baseline(trunk_lean(ctx))


def elbow_stability(ctx, rep):
    """Change of the elbow angle within the rep (deg)."""
    return range_in_rep(ctx, ctx.series["elbow"], rep)


def hip_bounce(ctx, rep):
    """Vertical hip travel within the rep (cm): knee / hip drive."""
    return range_in_rep(ctx, ctx.cm(ctx.P("hip")[:, 1]), rep)


class FrontRaise(BaseExercise):
    key = "front_raise"

    metric_fns = {
        "arm": arm_angle,
        "hand": hand_height,
        "swing": swing,
        "elbow": lambda c: c.angle("shoulder", "elbow", "wrist"),
    }
    feature_fns = {"elbow_stab": elbow_stability, "bounce": hip_bounce}

    def excursion(self, ctx):
        return arm_angle(ctx)

    def detect(self, f):
        # straight arm swinging forward-up in the sagittal plane, upright trunk
        view = {"side": 1.0, "oblique": 0.8}.get(f.view, 0.3)
        return view * (band(f.trunk_incl, None, 20, 15) * band(f.upper_arm_rng, 55, None, 25)
                       * band(f.elbow_rng, None, 25, 20) * band(f.elbow_min, 135, None, 25)
                       * band(f.wrist_over_head, None, 0.05, 0.1) * band(f.hip_motion, None, 0.08, 0.08)
                       * band(f.wrist_rel_y_rng, 0.5, None, 0.3) * band(f.wrist_below_hip, 0.15, None, 0.15)
                       * plane(f.arm_sagittal_frac, 0.6))       # 3D: the arms travel forward, not sideways
