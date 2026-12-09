"""Bulgarian split squat (any camera position). Front leg auto-detected.

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.

Every metric is read from the 3D world landmarks of the *front* leg (the one
whose foot is on the floor: ``select_side``), so the set scores the same from
the side, at an angle and from the front. Only two things depend on the camera
position: the lumbar silhouette (side view) and the knee-in offset (a
left-right distance: not from the pure side view, where it is the depth axis).
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ._common import band, trunk_lean, y_down_cm
from .base import BaseExercise


def knee_in_cm(ctx, side: str | None = None):
    """Knee valgus (cm, + = toward the mid-line): left-right offset of the knee
    from the hip-ankle line at the height of the knee.

    3D: measured along the athlete's left-right axis (world landmarks), so it
    is the same from the front, the back and at an angle. Without 3D: image x
    (front / back view only)."""
    s = side or ctx.side
    if ctx.has3d:
        hip, knee, ankle = ctx.W("hip", s), ctx.W("knee", s), ctx.W("ankle", s)
        t = np.clip((knee[:, 1] - hip[:, 1]) / np.maximum(ankle[:, 1] - hip[:, 1], 1e-6), 0, 1)
        lat = ctx.lat3                                   # athlete's right -> left
        h, k, a = hip @ lat, knee @ lat, ankle @ lat
        toward_mid = 1.0 if s == "right" else -1.0
        return ctx.m_to_cm((k - (h + (a - h) * t)) * toward_mid)
    hip, knee, ankle = ctx.P("hip", s), ctx.P("knee", s), ctx.P("ankle", s)
    t = np.clip((knee[:, 1] - hip[:, 1]) / np.maximum(ankle[:, 1] - hip[:, 1], 1e-6), 0, 1)
    line_x = hip[:, 0] + (ankle[:, 0] - hip[:, 0]) * t
    toward_mid = np.sign(ctx.mid("hip")[:, 0] - hip[:, 0])
    toward_mid = np.where(toward_mid == 0, 1, toward_mid)
    return ctx.cm((knee[:, 0] - line_x) * toward_mid)


class BulgarianSquat(BaseExercise):
    key = "bulgarian_squat"

    metric_fns = {
        "knee": lambda c: c.angle("hip", "knee", "ankle"),
        "torso": trunk_lean,
        "hip_drop": lambda c: c.relative_to_baseline(y_down_cm(c, "hip")),
        "knee_in": knee_in_cm,
    }
    variant_fns = {"upright": lambda c: G.nanmedian_safe(c.series["torso"], 0.0) < 15}

    def select_side(self, ctx):
        """The front leg: its foot is on the floor, the rear one on the bench
        (image height - true to scale from every camera position)."""
        l = G.nanmedian_safe(ctx.P("ankle", "left")[:, 1])
        r = G.nanmedian_safe(ctx.P("ankle", "right")[:, 1])
        return "left" if l >= r else "right"   # front foot is the lower one

    def excursion(self, ctx):
        return y_down_cm(ctx, "hip")

    def detect(self, f):
        return (band(f.ankle_height_diff, 0.35, None, 0.3) * band(f.trunk_incl, 0, 45, 20)
                * band(f.hip_motion, 0.2, None, 0.2) * band(f.wrist_over_head, None, 0.2, 0.3)
                * band(f.elbow_rng, None, 40, 40))
