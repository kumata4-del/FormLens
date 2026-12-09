"""Hip thrust (side view recommended, any view measured): shoulders on a
bench, feet on the floor.

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.

The athlete is supine, so "which way they face" is ambiguous; every angle
here is a 3D angle defined from the vertical and from where the head is
(the trunk axis), never from the facing sign.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.ghost_model import interp_keyframes
from ._common import band, rise_cm, y_up_cm
from .base import BaseExercise


def head_sign(ctx):
    """+1 where the head lies toward the body's "forward" axis (``ctx.fwd3`` /
    the facing sign), -1 where it lies behind, per frame."""
    if ctx.has3d:
        s = np.sign(ctx.vec3("hip", "shoulder") @ ctx.fwd3)
    else:
        s = np.sign(ctx.P("shoulder")[:, 0] - ctx.P("hip")[:, 0]) * ctx.facing
    return np.where(s == 0, 1.0, s)


def _sagittal(ctx, name: str, side: str | None = None) -> np.ndarray:
    """(T, 2) position [along the body's fore-aft axis, up] of a joint: the 3D
    world landmark projected onto the sagittal plane; without 3D the image
    (camera-side joint for ``mid_<joint>``: the far side is hidden side-on)."""
    if ctx.has3d:
        w = ctx.W(name, side)
        return np.stack([w @ ctx.fwd3, -w[:, 1]], axis=-1)
    p = ctx.P(name[4:] if name.startswith("mid_") else name, side)
    return np.stack([p[:, 0], -p[:, 1]], axis=-1)


def hip_ext(ctx):
    """Shoulder-hip-knee angle (deg) within the sagittal plane, unfolded by the
    vertical: < 180 while the hip is below the shoulder-knee line, > 180 once
    it is pushed above the line (lumbar hyperextension). Knees pushed out to
    the sides do not count as missing extension."""
    sh, hip, knee = _sagittal(ctx, "mid_shoulder"), _sagittal(ctx, "mid_hip"), _sagittal(ctx, "knee")
    ang = G.joint_angle(sh, hip, knee)
    dx = knee[:, 0] - sh[:, 0]
    with np.errstate(invalid="ignore", divide="ignore"):
        t = np.clip((hip[:, 0] - sh[:, 0]) / np.where(np.abs(dx) < 1e-6, 1e-6, dx), 0, 1)
    line_up = sh[:, 1] + (knee[:, 1] - sh[:, 1]) * t
    return np.where(hip[:, 1] > line_up, 360.0 - ang, ang)


def torso_from_horizontal(ctx):
    """Trunk angle to the horizontal (deg); + = hips lower than the shoulders."""
    return ctx.elevation("hip", "shoulder")


def shin_angle(ctx):
    """Shank from the vertical (deg); + = the knee leans toward the head (feet
    too far away), - = the knee travels past the ankle (feet too close)."""
    return ctx.incline("ankle", "knee") * head_sign(ctx)


class HipThrust(BaseExercise):
    key = "hip_thrust"

    metric_fns = {
        "hip_ext": hip_ext,
        "torso_h": torso_from_horizontal,
        "shin": shin_angle,
        "knee": lambda c: c.angle("hip", "knee", "ankle"),
        "hip_rise": lambda c: rise_cm(c, "hip"),
    }

    def excursion(self, ctx):
        return y_up_cm(ctx, "hip")

    def ghost_angles(self, ctx, t, progress):
        """The keyframes are written for an athlete whose "forward" axis points
        to the feet (chin tucked, the usual estimate); mirrored when the head
        is on the forward side."""
        a = interp_keyframes(self.ghost_keyframes, progress)
        head = ctx.cached("hip_thrust_head", lambda: G.nanmedian_safe(head_sign(ctx), -1.0))
        return a if head < 0 else {k: -v for k, v in a.items()}

    def detect(self, f):
        return (band(f.face_up, 0.02, None, 0.08) * band(f.trunk_incl, 45, None, 15)
                * band(f.hip_motion, 0.25, None, 0.15) * band(f.hip_rng, 40, None, 20)
                * band(f.shoulder_motion, None, 0.15, 0.15) * band(f.ankle_motion, None, 0.08, 0.1)
                * band(f.knee_med, None, 125, 25) * band(f.elbow_rng, None, 40, 30)
                * band(f.feet_below_hip, 0.1, None, 0.3))
