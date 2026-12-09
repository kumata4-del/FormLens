"""Leg press (side view recommended): 45-degree sled or horizontal machine.

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and the ghost settings live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.

The back is hidden by the seat, so the silhouette cannot show the lumbar
spine; the pelvis rolling off the pad is measured as the travel of the hip
joint relative to the shoulder, which stays on the back rest.

Knee and hip are 3D joint angles (any camera position); the rep signal is the
3D knee flexion and the sled speed the rate of change of the 3D hip-foot
distance, so neither shrinks when the camera is not side-on. The pelvis travel
contains a fore-aft part: it is measured from the side and at an angle, not
from the front / back (camera axis).
"""
from __future__ import annotations

import numpy as np

from .. import specs
from ._common import band, padded
from .base import BaseExercise


def knee_angle(ctx):
    return ctx.angle("hip", "knee", "ankle")


def hip_lift_cm(ctx):
    """Travel of the hip joint relative to the shoulder since the start
    posture (cm): the pelvis tucking under / lifting off the seat. Fore-aft
    part from ``ctx.ahead_cm`` (image offset, corrected for the camera yaw),
    vertical part from the image height."""
    fore = ctx.relative_to_baseline(ctx.ahead_cm("shoulder", "hip"))
    up = ctx.relative_to_baseline(ctx.up_cm("shoulder", "hip"))
    return np.hypot(fore, up)


def lockout(ctx, rep):
    """Largest knee angle around the rep, including the pauses at the top."""
    return padded(ctx, "knee", rep, 0.4, np.max)


def sagittal(ctx, name: str) -> np.ndarray:
    """(T, 2) position [forward, up] of a joint within the sagittal plane: the
    3D world landmark (metres), or the image (px) without 3D."""
    if ctx.has3d:
        w = ctx.W(name)
        return np.stack([w @ ctx.fwd3, -w[:, 1]], axis=-1)
    p = ctx.P(name)
    return np.stack([p[:, 0] * ctx.facing, -p[:, 1]], axis=-1)


def leg_lengths(ctx) -> tuple:
    """(thigh, shank) length in the units of :func:`sagittal`."""
    def _f():
        if ctx.has3d:
            return tuple(float(np.nanmedian(np.linalg.norm(ctx.vec3(a, b), axis=-1)))
                         for a, b in (("hip", "knee"), ("knee", "ankle")))
        return ctx.seg_len("hip", "knee"), ctx.seg_len("knee", "ankle")
    return ctx.cached("leg_press_lengths", _f)


def knee_ik(hip, ankle, lt: float, ls: float, near):
    """Knee of a two-link leg (thigh lt from the hip, shank ls from the ankle):
    of the two solutions the one closer to ``near``."""
    d = ankle - hip
    dist = float(np.hypot(*d))
    if not np.isfinite(dist) or dist < 1e-6:
        return None
    u = d / dist
    dist = min(dist, 0.999 * (lt + ls))
    a = (lt * lt - ls * ls + dist * dist) / (2 * dist)
    h = float(np.sqrt(max(lt * lt - a * a, 0.0)))
    n = np.array([-u[1], u[0]])
    c1, c2 = hip + u * a + n * h, hip + u * a - n * h
    return c1 if np.hypot(*(c1 - near)) <= np.hypot(*(c2 - near)) else c2


def from_up(v) -> float:
    """Sagittal inclination (deg from up, + forward) of a [forward, up] vector."""
    return float(np.degrees(np.arctan2(v[0], v[1])))


class LegPress(BaseExercise):
    key = "leg_press"

    metric_fns = {
        "knee": knee_angle,
        "depth": lambda c: 180.0 - knee_angle(c),
        "hip_lift": hip_lift_cm,
        "hip": lambda c: c.angle("shoulder", "hip", "knee"),
    }
    feature_fns = {"lockout": lockout}

    def excursion(self, ctx):
        return 180.0 - knee_angle(ctx)

    def velocity_track(self, ctx):
        """Sled travel: the 3D distance from the hip (fixed on the seat) to the
        foot, as a one-dimensional track (px on the image scale). Its rate of
        change is the sled speed from any camera position - the image path of
        the foot would shrink with the camera yaw. Without 3D: the foot in
        the image (side view)."""
        if not ctx.has3d:
            return super().velocity_track(ctx)
        d = ctx.dist_cm("hip", "ankle") * ctx.calib.px_per_cm
        return np.stack([np.zeros_like(d), -d], axis=-1)

    def strobe_tracks(self, ctx):
        return [ctx.P("ankle")]          # the trail on the HUD stays on the foot

    def ghost_angles(self, ctx, t, progress):
        """Machine independent ideal: the foot travels along the athlete's own
        hip -> foot line of the start posture until the knee reaches the
        ``bottom_knee`` angle of the spec; thigh and shank follow by IK. Solved
        within the sagittal plane (3D), so the ghost is projected correctly
        for any camera position."""
        target = float((specs.exercise(self.key).get("ghost") or {}).get("bottom_knee", 90.0))
        hip, knee, ank = (ctx.cached(("leg_press_sag", n), lambda n=n: sagittal(ctx, n))
                          for n in ("hip", "knee", "ankle"))
        rail = np.array([ctx.baseline(ank[:, 0] - hip[:, 0]), ctx.baseline(ank[:, 1] - hip[:, 1])])
        d0 = float(np.hypot(*rail))
        lt, ls = leg_lengths(ctx)
        if not (np.isfinite(d0) and d0 > 1e-6 and np.isfinite(hip[t]).all() and np.isfinite(knee[t]).all()):
            return {}
        d1 = min(d0, float(np.sqrt(lt * lt + ls * ls - 2 * lt * ls * np.cos(np.radians(target)))))
        foot = hip[t] + rail / d0 * (d0 + (d1 - d0) * float(np.clip(progress, 0, 1)))
        k = knee_ik(hip[t], foot, lt, ls, knee[t])
        if k is None:
            return {}
        return {"thigh": from_up(hip[t] - k), "shank": from_up(k - foot)}

    def detect(self, f):
        return (band(f.feet_below_hip, None, 0.25, 0.25) * band(f.knee_rng, 50, None, 20)
                * band(f.hip_motion, None, 0.08, 0.08) * band(f.shoulder_motion, None, 0.08, 0.08)
                * band(f.trunk_incl, 20, 80, 15) * band(f.elbow_rng, None, 30, 30)
                * band(f.ankle_motion + f.ankle_x_motion, 0.2, None, 0.15))
