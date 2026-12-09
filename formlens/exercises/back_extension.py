"""Back extension on a 45-degree / horizontal hyperextension bench (side view).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.

The legs are fixed on the bench and the torso hinges at the hip, so every
angle is measured *relative to the leg line* (bench angle cancels out). The
athlete is face-down: the sign of flexion is taken from the trunk's own
anterior side (``ctx.anterior3`` in 3D, ``ctx.back_normal`` in the 2D
fallback), not from the facing direction, which is ill-defined for a prone
body. All angles come from the 3D world landmarks, so they read the same from
any camera position; only the lumbar silhouette needs the side view.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.context import UP3
from ..core.ghost_model import interp_keyframes
from ._common import band, theta
from .base import BaseExercise

TOP_PAD_S = 0.4      # the lockout of a rep extends a little past its end frame
TOP_ZONE_DEG = 20.0  # "at the top": hip within this many degrees of the leg line
HORIZONTAL_DEG = 67.5


def _dot(a, b):
    return np.sum(a * b, axis=-1)


def _unit3(v):
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        return v / n


def hip_flexion(ctx):
    """Signed hip angle between the leg line (knee -> hip) and the trunk
    (hip -> shoulder), deg: 0 = body in one line, + = hinged forward,
    - = extended past the leg line (hyperextension)."""
    def _f():
        if ctx.has3d:
            leg = ctx.vec3("knee", "hip")
            tr = _unit3(ctx.vec3("hip", "shoulder"))
            return np.degrees(np.arctan2(_dot(leg, -ctx.anterior3()), _dot(leg, tr)))
        u_leg = G.unit(ctx.P("hip") - ctx.P("knee"))
        u_tr = G.unit(ctx.P("shoulder") - ctx.P("hip"))
        return np.degrees(np.arctan2(_dot(u_leg, ctx.back_normal()), _dot(u_leg, u_tr)))
    return ctx.cached(("back_extension", "hip", ctx.side), _f)


def hyper(ctx):
    """Extension past the leg line (deg, + = hyperextended)."""
    return -hip_flexion(ctx)


def spine_line(ctx):
    """Head-to-hip line: angle of the neck (shoulder -> ear) against the trunk,
    relative to the start posture (deg, + = curling forward, - = craning back)."""
    if ctx.has3d:
        nk = ctx.vec3("shoulder", "ear")
        tr = _unit3(ctx.vec3("hip", "shoulder"))
        a = np.degrees(np.arctan2(_dot(nk, ctx.anterior3()), _dot(nk, tr)))
    else:
        u_tr = G.unit(ctx.P("shoulder") - ctx.P("hip"))
        u_nk = G.unit(ctx.P("ear") - ctx.P("shoulder"))
        a = np.degrees(np.arctan2(-_dot(u_nk, ctx.back_normal()), _dot(u_nk, u_tr)))
    return ctx.relative_to_baseline(a)


def _top(ctx, key: str, rep, agg):
    """Aggregate a metric over the lockout that belongs to *this* rep: frames
    from the bottom of the rep to just past its end in which the body is back
    within ``TOP_ZONE_DEG`` of the leg line (the whole way up if it never is)."""
    a, b = rep.turn, min(ctx.T, rep.end + int(TOP_PAD_S * ctx.fps))
    v, hip = ctx.series[key][a:b], ctx.series["hip"][a:b]
    ok = np.isfinite(v)
    top = ok & (hip < TOP_ZONE_DEG)
    v = v[top] if top.any() else v[ok]
    return float(agg(v)) if v.size else np.nan


def over_ext(ctx, rep):
    return _top(ctx, "hyper", rep, np.max)


def arch(ctx, rep):
    # lumbar silhouette: the rule is declared ``views: ["side"]`` in the spec
    return _top(ctx, "low_back", rep, np.min)


def leg_incline(ctx):
    """Leg line (knee -> hip) from vertical, folded to 0..90 (90 = horizontal bench)."""
    a = np.abs(ctx.incline("knee", "hip"))
    return np.where(a > 90, 180 - a, a)


def is_horizontal(ctx) -> bool:
    return bool(G.nanmedian_safe(leg_incline(ctx), 45.0) > HORIZONTAL_DEG)


class BackExtension(BaseExercise):
    key = "back_extension"

    metric_fns = {"hip": hip_flexion, "hyper": hyper, "spine_line": spine_line}
    feature_fns = {"over_ext": over_ext, "arch": arch}
    variant_fns = {"horizontal": is_horizontal}

    def excursion(self, ctx):
        return hip_flexion(ctx)

    def ghost_angles(self, ctx, t, progress):
        """The spec keyframes describe the hinge on a nominal bench (trunk at
        progress 0 = leg line). Here the same hip flexion is applied to the
        athlete's real leg line, toward the athlete's anterior side. With 3D
        landmarks the result is a sagittal angle the ghost projects for the
        current camera position."""
        a = interp_keyframes(self.ghost_keyframes, progress)
        if "trunk" not in a or not self.ghost_keyframes:
            return a
        flex = a["trunk"] - self.ghost_keyframes[0][1]["trunk"]
        if ctx.has3d:
            leg = float(ctx.cached(("back_extension", "leg_incl", ctx.side),
                                   lambda: ctx.incline("knee", "hip"))[t])
            tr = np.radians(float(ctx.cached(("back_extension", "trunk_incl"),
                                             lambda: ctx.incline("hip", "shoulder"))[t]))
            # direction in which the sagittal angle grows, at the trunk: is it the anterior side?
            grow = np.cos(tr) * ctx.fwd3 + -np.sin(tr) * UP3
            k = 1.0 if float(ctx.anterior3()[t] @ grow) >= 0 else -1.0
            trunk = leg + k * flex
        else:
            hip, knee, sh = ctx.P("hip")[t], ctx.P("knee")[t], ctx.P("shoulder")[t]
            u_leg, u_tr = G.unit(hip - knee), G.unit(sh - hip)
            k = 1.0 if float(_dot(ctx.back_normal()[t], G.perp(u_tr))) >= 0 else -1.0
            r = np.radians(-k * flex)                      # rotate away from the back
            d = u_leg * np.cos(r) + G.perp(u_leg) * np.sin(r)
            trunk = float(theta(ctx, d))
        if not np.isfinite(trunk):
            return {}
        out = {**a, "trunk": trunk}
        if "neck" in a:
            out["neck"] = trunk + (a["neck"] - a["trunk"])
        return out

    def detect(self, f):
        if f.view not in ("side", "oblique"):
            return 0.0
        # body inclined / horizontal with straight, motionless legs; only the torso swings about the hip
        return (band(f.thigh_incl, 35, None, 12) * band(f.knee_min, 145, None, 20)
                * band(f.knee_rng, None, 20, 15) * band(f.hip_rng, 40, None, 20)
                * band(f.trunk_incl_rng, 35, None, 15) * band(f.hip_motion, None, 0.12, 0.1)
                * band(f.ankle_motion, None, 0.08, 0.1) * band(f.shoulder_motion, 0.3, None, 0.2))
