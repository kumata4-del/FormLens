"""Shared helpers for the chest group: lying presses (bench / dumbbell / incline),
push-up, and the arm ghost of pressing movements.

A lying athlete has no stable "forward": ``ctx.fwd3`` is the horizontal axis
perpendicular to the shoulder line, i.e. the body's long axis on the floor, and
its sign comes from the nose-vs-ears offset in the picture - noise for a face
that points at the ceiling. The directions that mean something for a lying lift
are "toward the head" (horizontal part of the trunk axis hip -> shoulder) and
"up" (``UP3``); ``toward_head`` gives the sign that turns the fore-aft
primitives (``ctx.ahead_cm`` / ``ctx.incline``) into head-ward ones.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.context import UP3
from ..core.rep_segmenter import ECC
from ._common import band


# ---- body axes of a lying athlete -------------------------------------------------

def head_dir(ctx) -> float:
    """+1 if the head is toward screen-right when lying, else -1 (2D fallback)."""
    s = G.nanmedian_safe(ctx.P("shoulder")[:, 0] - ctx.P("hip")[:, 0], 1.0)
    return 1.0 if s >= 0 else -1.0


def trunk3(ctx) -> np.ndarray:
    """Clip median of the 3D trunk axis hip -> shoulder (metres)."""
    return ctx.cached(("press", "trunk3"), lambda: np.nanmedian(ctx.vec3("hip", "shoulder"), axis=0))


def head3(ctx) -> np.ndarray:
    """Unit horizontal vector toward the head (the floor projection of the trunk axis)."""
    def f():
        t = trunk3(ctx)
        h = np.array([t[0], 0.0, t[2]])
        n = np.linalg.norm(h)
        if not np.isfinite(n) or n < 1e-6:          # trunk exactly vertical: not a lying lift
            return np.asarray(ctx.fwd3, float)
        return h / n
    return ctx.cached(("press", "head3"), f)


def toward_head(ctx) -> float:
    """+1 / -1: sign that makes a fore-aft value (``ctx.ahead_cm``, ``ctx.incline``;
    + = along ``ctx.fwd3``) positive toward the head."""
    if ctx.has3d:
        return 1.0 if float(trunk3(ctx) @ ctx.fwd3) >= 0 else -1.0
    return head_dir(ctx) * ctx.facing


# ---- metrics ---------------------------------------------------------------------------

def bar_x_rel_cm(ctx, side=None):
    """Bar (wrist) offset from the shoulder along the body, + toward the head (cm).
    Fore-aft quantity: side / oblique views (from the head or foot end it is the
    camera's depth axis)."""
    return ctx.ahead_cm("shoulder", "wrist", side) * toward_head(ctx)


def bar_height_cm(ctx, side=None):
    """Bar (wrist) height above the shoulder joint (cm)."""
    return ctx.up_cm("shoulder", "wrist", side)


def elbow_below_cm(ctx, side=None):
    """Elbow below the shoulder joint (cm, + = lower / deeper)."""
    return -ctx.up_cm("shoulder", "elbow", side)


def forearm_tilt(ctx, side=None):
    """Forearm from the floor vertical within the sagittal plane (deg): + = wrist
    toward the head side of the elbow, - = toward the feet."""
    if ctx.has3d:
        return ctx.incline("elbow", "wrist", side) * toward_head(ctx)
    d = ctx.P("wrist", side) - ctx.P("elbow", side)
    return np.degrees(np.arctan2(d[:, 0] * head_dir(ctx), -d[:, 1]))


# ---- rule features -------------------------------------------------------------------

def j_curve(ctx, rep):
    """Bar shift along the body from lockout to the chest (cm, + = toward the feet)."""
    x = ctx.series["bar_x"]
    return float(np.nanmean(x[max(0, rep.start - 1):rep.start + 2]) - x[rep.turn])


def bounce(ctx, rep):
    """Mean bar speed during the last 0.12 s of the eccentric (m/s, vertical)."""
    s, e = rep.phases.get(ECC, (rep.start, rep.start))
    k = max(1, int(0.12 * ctx.fps))
    seg = ctx.series["_speed"][max(s, e - k):e]
    return float(np.mean(seg)) if seg.size else np.nan


def top_sway(ctx, rep):
    """Wrist wander along the body during the lockout pauses around the rep (cm):
    the horizontal shake a side camera sees. Fore-aft quantity (side / oblique
    views); the left-right part is taken out with the 3D landmarks, because the
    dumbbells legitimately arc outward as soon as the descent starts."""
    pad = int(0.5 * ctx.fps)
    idx = np.r_[np.arange(max(0, rep.start - pad), rep.start + 1),
                np.arange(rep.end - 1, min(ctx.T, rep.end + pad))]
    idx = idx[ctx.seg.phase[idx] == "HOLD"] if idx.size else idx
    x = ctx.cached(("press", "wrist_x"), lambda: ctx.ahead_cm("shoulder", "wrist"))[idx]
    x = x[np.isfinite(x)]
    if x.size < 3:
        return np.nan
    return float(np.percentile(x, 95) - np.percentile(x, 5))


# ---- ghost -------------------------------------------------------------------------------

def arm_ghost_lines(ctx, ghost, t, arm, fore_out: float = 0.0):
    """Ghost lines of an ideal arm given in the athlete's sagittal plane, drawn for
    the current camera position (3D ghost only).

    arm(Lu, Lf) -> (upper, fore): 3D vectors (world axes, px on the image scale)
    shoulder -> elbow and elbow -> wrist *without* their left-right part, for an
    arm with upper-arm / forearm lengths Lu / Lf. The upper arm of a press is not
    a sagittal link (the elbows point outward): what is missing to its true
    length is put on the lateral axis, outward on each side - invisible from the
    side, the flare of the elbows from every other position.
    fore_out: sign of the forearm's own lateral part (0 = forearm in the sagittal
    plane of the elbow, +1 hands wider than the elbows, -1 narrower)."""
    lat = np.asarray(ctx.lat3, float)
    lines, sh_pts, hip_pts = [], [], []
    for side in (("left", "right") if ghost.both_sides else (ctx.side,)):
        sh, hip = ctx.P("shoulder", side)[t], ctx.P("hip", side)[t]
        if not (np.isfinite(sh).all() and np.isfinite(hip).all()):
            return None
        out = lat if side == "left" else -lat
        Lu, Lf = ghost._len[side].get("upper_arm", 0.0), ghost._len[side].get("forearm", 0.0)
        e, w = arm(Lu, Lf)
        e = e + out * np.sqrt(max(Lu * Lu - float(e @ e), 0.0))
        w = w + out * (fore_out * np.sqrt(max(Lf * Lf - float(w @ w), 0.0)))
        elbow = sh + e[:2]
        wrist = elbow + w[:2]
        lines += [(hip, sh), (sh, elbow), (elbow, wrist)]
        sh_pts.append(sh)
        hip_pts.append(hip)
    if len(sh_pts) == 2:
        lines += [(sh_pts[0], sh_pts[1]), (hip_pts[0], hip_pts[1])]
    return lines


def press_ghost_lines(ctx, ghost, t, progress, drop=0.35, shift=0.3):
    """Ideal lying-press arm path: lockout straight above the shoulder; at the
    bottom the elbow sits ``shift`` upper-arm lengths toward the feet and ``drop``
    below the shoulder, the rest of the upper arm pointing out to the side
    (elbows 45-70 deg from the torso), the forearm vertical under the bar."""
    p = float(np.clip(progress, 0, 1))
    if ghost.has3d:
        upper = -shift * p * head3(ctx) + ((1 - p) - drop * p) * UP3
        return arm_ghost_lines(ctx, ghost, t, lambda Lu, Lf: (upper * Lu, UP3 * Lf))
    # 2D: the sagittal picture (the upper arm is foreshortened)
    sh, hip = ctx.P("shoulder")[t], ctx.P("hip")[t]
    if not (np.isfinite(sh).all() and np.isfinite(hip).all()):
        return None
    head = head_dir(ctx)
    Lu, Lf = ghost.lengths.get("upper_arm", 0), ghost.lengths.get("forearm", 0)
    elbow = sh + np.array([-head * shift * Lu * p, -Lu * (1 - p) + drop * Lu * p])
    wrist = elbow + np.array([0.0, -Lf])
    return [(hip, sh), (sh, elbow), (elbow, wrist)]


def lying_detect(f) -> float:
    return (band(f.trunk_incl, 65, None, 20) * band(f.face_up, 0.02, None, 0.08)
            * band(f.wrist_over_shoulder, 0.7, None, 0.3) * band(f.elbow_rng, 35, None, 25)
            * band(f.knee_med, None, 150, 30) * band(f.hip_motion, None, 0.15, 0.15)
            # a press moves the shoulder joint (a lying triceps extension keeps the upper arm parked)
            * band(f.shoulder_rng, 18, None, 12))
