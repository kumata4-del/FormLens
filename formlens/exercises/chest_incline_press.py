"""Incline press, barbell or dumbbell (side view).

Spec-driven: names, thresholds, deductions, feedback text and variants live in
``specs`` (shared with the mobile PWA); this module supplies the measuring
functions.

Everything is measured on the 3D body, so the camera may stand anywhere:
  * the trunk line (hip -> shoulder) is parallel to the back pad, so its angle
    to the horizontal is the bench angle;
  * the forearm must stay vertical *to the floor* whatever the bench angle
    (pressing perpendicular to the torso tips it toward the feet): its
    inclination within the sagittal plane, signed toward the head;
  * elbow flare = the 3D angle between the upper arm and the trunk axis
    (45-70 = tucked, 90 = elbows level with the shoulders);
  * depth is the elbow's distance behind the trunk line (bench frame);
  * heights (hips, rep signal) are vertical image travel.
Only the elbow's position under the wrist *along the body* (elbow_x, a wobble of
a few centimetres) needs the side or an oblique view: from the head or foot end
it lies on the camera's depth axis. Without 3D landmarks the side-view image
formulas are used (2D fallback).
A bar and dumbbells cannot be told apart from the side, so the variants are
classified by the measured bench angle instead.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.context import UP3
from ._common import band, rise_cm, y_down_cm
from ._press import arm_ghost_lines, forearm_tilt, toward_head
from .base import BaseExercise

LOW_INCLINE_DEG = 24.0


def bench_angle(ctx):
    """Trunk (= back pad) angle above the horizontal (deg)."""
    return ctx.elevation("hip", "shoulder")


def elbow_depth(ctx):
    """Elbow behind the hip-shoulder line (cm, + = deeper than the trunk line)."""
    return ctx.offset_from_trunk("elbow")


def elbow_flare(ctx):
    """Angle between the upper arm and the trunk axis (deg): 45-70 = tucked,
    90 = elbows level with the shoulders."""
    if ctx.has3d:
        return ctx.angle_between("shoulder", "hip", "shoulder", "elbow")
    # 2D (side view): the along-trunk component of the foreshortened upper arm
    # and its true length (seen at lockout, where the arm is vertical)
    sh = ctx.P("shoulder")
    u = G.unit(ctx.P("hip") - sh)
    along = np.sum((ctx.P("elbow") - sh) * u, axis=-1)
    L = max(ctx.seg_len("shoulder", "elbow"), 1.0)
    return np.degrees(np.arccos(np.clip(along / L, -1.0, 1.0)))


def elbow_x(ctx):
    """Elbow position under the wrist along the body (cm, + = toward the head).
    Fore-aft quantity: side / oblique views."""
    return ctx.ahead_cm("wrist", "elbow") * toward_head(ctx)


def wobble_range(x, fps: float) -> float:
    """Peak-to-peak (p97 - p3) of the 1.5-5 Hz band of a signal: fast smoothing
    (0.2 s) minus slow smoothing (0.8 s). A smooth out-and-back movement or a
    constant offset leaves nothing; shaking does."""
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    if x.size < 7:
        return np.nan
    r = G.smooth_1d(x, fps, 0.2) - G.smooth_1d(x, fps, 0.8)
    return float(np.percentile(r, 97) - np.percentile(r, 3))


def elbow_wobble(ctx, rep):
    return wobble_range(ctx.series["elbow_x"][rep.start:rep.end], ctx.fps)


def is_low_incline(ctx) -> bool:
    return bool(G.nanmedian_safe(bench_angle(ctx), 90.0) < LOW_INCLINE_DEG)


class InclinePress(BaseExercise):
    key = "incline_press"

    metric_fns = {
        "bench": bench_angle,
        "forearm": forearm_tilt,
        "elbow_depth": elbow_depth,
        "elbow_flare": elbow_flare,
        "elbow_x": elbow_x,
        "hip_lift": lambda c: rise_cm(c, "hip"),
    }
    feature_fns = {"elbow_wobble": elbow_wobble}
    variant_fns = {"low_incline": is_low_incline}

    def excursion(self, ctx):
        return y_down_cm(ctx, "wrist")

    def ghost_lines(self, ctx, ghost, t, progress):
        """Ideal arm path: lockout straight above the shoulder -> elbow tucked
        (60 deg to the trunk) a little behind the trunk line, forearm vertical."""
        p = float(np.clip(progress, 0, 1))
        if ghost.has3d:
            tr = ctx.vec3("hip", "shoulder")[t]
            n = float(np.linalg.norm(tr))
            back = -ctx.anterior3()[t]
            if not (np.isfinite(n) and n > 1e-6 and np.isfinite(back).all()):
                return None
            feet = -tr / n
            upper = UP3 * (1 - p) + (feet * 0.5 + back * 0.2) * p
            return arm_ghost_lines(ctx, ghost, t, lambda Lu, Lf: (upper * Lu, UP3 * Lf))
        sh, hip = ctx.P("shoulder")[t], ctx.P("hip")[t]
        nb = ctx.back_normal()[t]
        if not (np.isfinite(sh).all() and np.isfinite(hip).all() and np.isfinite(nb).all()):
            return None
        u = (hip - sh) / max(float(np.linalg.norm(hip - sh)), 1e-9)
        Lu, Lf = ghost.lengths.get("upper_arm", 0), ghost.lengths.get("forearm", 0)
        elbow = sh + np.array([0.0, -Lu]) * (1 - p) + (u * 0.5 + nb * 0.2) * Lu * p
        wrist = elbow + np.array([0.0, -Lf])
        return [(hip, sh), (sh, elbow), (elbow, wrist)]

    def detect(self, f):
        # reclined 18-55 deg (trunk 35-72 deg from vertical), face up, hands
        # above the shoulders. A bench under ~20 deg reads as a flat bench.
        # The bench angle is only visible from the side.
        view = {"side": 1.0, "oblique": 0.85}.get(f.view, 0.4)
        return view * (band(f.trunk_incl, 35, 72, 12) * band(f.face_up, 0.02, None, 0.08)
                       * band(f.wrist_over_shoulder, 0.7, None, 0.3) * band(f.elbow_rng, 35, None, 25)
                       * band(f.knee_med, None, 150, 30) * band(f.hip_motion, None, 0.15, 0.15))
