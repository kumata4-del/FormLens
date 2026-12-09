"""Deadlift - conventional / sumo (side view recommended, any view measured).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.

Trunk, hip and knee are 3D angles (world landmarks), the same from every
camera position. View-limited by physics: the bar over the mid-foot (fore-aft:
side / oblique), the stance width (left-right: not from the pure side view),
the bar tilt (left vs right hand height: one arm hides the other side-on) and
the lumbar silhouette (side only).

The rep starts with the bar on the floor (concentric first), so the "start
posture" is the loaded hinge position. The lumbar contour is therefore scored
as an absolute curvature (spec: ``relative: false``): relative to the start
posture, a back that is already rounded in the set-up would cancel out.
"""
from __future__ import annotations

import numpy as np

from .. import specs
from ..core import geometry as G
from ..core.ghost_model import interp_keyframes
from ._common import band, bar_ahead_cm, lr_height_diff_cm, trunk_lean, y_up_cm
from .base import BaseExercise


# ---- shared hinge helpers (also used by the Romanian deadlift) ---------------

def hip_angle(ctx):
    """Hip extension angle (deg, 180 = trunk and thigh in line) within the
    sagittal plane: the 3D trunk and thigh inclinations against each other.
    Unlike the plain 3D joint angle it does not count the abduction of a wide
    (sumo) stance as missing extension, and it is what a side view shows."""
    return 180.0 - np.abs(ctx.incline("hip", "shoulder") - ctx.incline("knee", "hip"))


def knee_angle(ctx):
    return ctx.angle("hip", "knee", "ankle")


def torso_rise(ctx):
    """Forward tipping of the trunk beyond the start posture (deg, 0 = not tipping)."""
    return np.maximum(ctx.relative_to_baseline(trunk_lean(ctx)), 0.0)


def rep_median(ctx, values, attr: str, before: int, after: int) -> list:
    """Median of ``values`` around frame ``rep.<attr>`` of every rep."""
    out = []
    for r in ctx.reps:
        t = getattr(r, attr)
        v = np.asarray(values)[max(0, t - before):min(ctx.T, t + after)]
        v = v[np.isfinite(v)]
        out.append(float(np.median(v)) if v.size else np.nan)
    return out


# ---- variant: conventional / sumo -------------------------------------------

def stance_ratio(ctx):
    """Ankle spread / shoulder width along the athlete's left-right axis (3D;
    image x from the front without it). Not from the pure side view, where
    that axis is the camera's depth axis."""
    if ctx.has3d:
        sw = np.abs(ctx.lateral_cm("shoulder", "shoulder", "right", "left"))
        aw = np.abs(ctx.lateral_cm("ankle", "ankle", "right", "left"))
    else:
        sw = np.abs(ctx.P("shoulder", "left")[:, 0] - ctx.P("shoulder", "right")[:, 0])
        aw = np.abs(ctx.P("ankle", "left")[:, 0] - ctx.P("ankle", "right")[:, 0])
    return aw / np.maximum(sw, 1.0)


def thigh_foreshortening(ctx) -> float:
    """Apparent (image) thigh / shank length with the bar on the floor, relative
    to the same ratio at lockout. ~1 for a sagittal (conventional) pull; clearly
    below 1 when the thighs are abducted toward the camera axis (sumo). An
    image-plane cue for the side view only (see ``is_sumo``)."""
    r = G.dist(ctx.P("hip"), ctx.P("knee")) / np.maximum(G.dist(ctx.P("knee"), ctx.P("ankle")), 1.0)
    a, b = rep_median(ctx, r, "start", 3, 2), rep_median(ctx, r, "turn", 2, 3)
    q = [x / y for x, y in zip(a, b) if np.isfinite(x) and np.isfinite(y) and y > 0]
    return float(np.median(q)) if q else np.nan


def start_torso(ctx) -> float:
    """Trunk inclination with the bar on the floor (deg from vertical)."""
    v = [x for x in rep_median(ctx, np.abs(trunk_lean(ctx)), "start", 3, 2) if np.isfinite(x)]
    return float(np.median(v)) if v else np.nan


def is_sumo(ctx) -> bool:
    """Wide stance. The stance width is a left-right distance: measured (3D)
    whenever the camera sees that axis; side-on it lies along the camera axis,
    and the picture shows the abduction as foreshortened thighs instead."""
    if ctx.view != "side":          # both feet visible: stance width decides
        return bool(G.nanmedian_safe(stance_ratio(ctx), 0.0) > 1.4)
    # side view: abducted thighs look foreshortened and the torso is more upright
    f, torso = thigh_foreshortening(ctx), start_torso(ctx)
    return bool(np.isfinite(f) and np.isfinite(torso) and f < 0.88 and torso < 60)


# ---- hips shooting up -----------------------------------------------------------

def hip_shoot(ctx, rep):
    """Forward tipping of the torso (deg) while the hips rise at the start of
    the pull: from the lowest hip position of the set-up (looked for up to
    0.8 s before the bar leaves the floor, not earlier than the previous rep)
    to the most inclined torso before lockout. The hips move before the bar
    does, so the rep boundaries alone would miss it."""
    torso = np.asarray(ctx.series["torso"], float)
    lo = max(0, rep.start - int(round(0.8 * ctx.fps)))
    prev = [r.end for r in ctx.reps if r.end <= rep.start]
    if prev:
        lo = max(lo, prev[-1])
    lo = min(lo, rep.start)
    hip_y = ctx.P("hip")[lo:rep.start + 1, 1]
    if not np.isfinite(hip_y).any():
        return np.nan
    i0 = lo + int(np.nanargmax(hip_y))
    end = rep.phases.get("CON", (rep.start, rep.turn))[1]
    ref = torso[max(0, i0 - 1):i0 + 2]
    ref = ref[np.isfinite(ref)]
    seg = torso[i0:max(end, i0 + 1)]
    seg = seg[np.isfinite(seg)]
    return float(seg.max() - ref.mean()) if seg.size and ref.size else np.nan


class Deadlift(BaseExercise):
    key = "deadlift"

    metric_fns = {
        "bar": lambda c: bar_ahead_cm(c, "wrist"),
        "torso": trunk_lean,
        "torso_rise": torso_rise,
        "hip": hip_angle,
        "knee": knee_angle,
        "stance": stance_ratio,
        "bar_tilt": lambda c: lr_height_diff_cm(c, "wrist"),
    }
    feature_fns = {"hip_shoot": hip_shoot}
    variant_fns = {"sumo": is_sumo}

    def excursion(self, ctx):
        return y_up_cm(ctx, "wrist")

    def ghost_angles(self, ctx, t, progress):
        if ctx.variant is not None and ctx.variant.key == "sumo":
            # abducted legs are foreshortened in the sagittal ghost model: the
            # legs follow the athlete, only the torso and arms are idealised
            kf = (specs.exercise(self.key).get("ghost") or {}).get("keyframes_sumo") or []
            return interp_keyframes([(float(p), dict(a)) for p, a in kf], progress)
        return interp_keyframes(self.ghost_keyframes, progress)

    def detect(self, f):
        hang = (band(f.wrist_below_hip, 0.8, None, 0.3) * band(f.elbow_rng, None, 25, 20)
                * band(f.wrist_over_shoulder, None, 0.05, 0.1) * band(f.ankle_motion, None, 0.1, 0.1))
        if f.view in ("front", "back"):   # the hinge is foreshortened: the shoulders rise farther than the hips
            return 0.9 * hang * (band(f.hip_motion, 0.3, None, 0.15) * band(f.wrist_y_motion, 0.6, None, 0.3)
                                 * band(f.shoulder_motion, 0.5, None, 0.25) * band(f.arm_abd_rng, None, 25, 20)
                                 * band(f.shoulder_motion - f.hip_motion, 0.15, None, 0.1))
        return hang * (band(f.trunk_incl_max, 38, None, 15) * band(f.trunk_incl_rng, 30, None, 15)
                       * band(f.knee_rng, 38, None, 15) * band(f.wrist_y_motion, 0.6, None, 0.3))
