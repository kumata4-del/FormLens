"""Lunge - back (reverse) / front (forward), from any camera position.

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.

The front and the rear leg are identified on every frame (alternating legs
work) from the 3D fore-aft position of the two feet, and every angle is a 3D
joint / segment angle of that leg, so no measurement depends on which side
faces the camera or on where the camera stands. View-limited are only the
knee-in offset (a left-right distance: not from the pure side view) and the
back / front classification (which foot travels over the floor is not visible
along the camera axis: a frontal clip is always called a back lunge).
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ._common import band, range_in_rep
from .base import BaseExercise
from .legs_bulgarian import knee_in_cm as leg_knee_in_cm

FRONTAL = ("front", "back")
SPLIT_CM = 15.0          # feet farther apart than this (fore-aft): a split stance


def lead_cm(ctx):
    """How far the left foot is ahead of the right one (cm, per frame).

    3D: the two ankles along the athlete's forward axis (world landmarks) - the
    same from every camera position. Without 3D: image x along the facing
    direction in a sagittal view; in a frontal view the front foot is the
    lower one in the image."""
    def _f():
        if ctx.has3d:
            return ctx.m_to_cm((ctx.W("ankle", "left") - ctx.W("ankle", "right")) @ ctx.fwd3)
        la, ra = ctx.P("ankle", "left"), ctx.P("ankle", "right")
        if ctx.view in FRONTAL:
            return ctx.cm(la[:, 1] - ra[:, 1])
        return ctx.cm((la[:, 0] - ra[:, 0]) * ctx.facing)
    return ctx.cached("lunge_lead_cm", _f)


def split_cm(ctx) -> float:
    """Minimum fore-aft foot distance that counts as a split stance (the 2D
    frontal cue - one foot lower in the image - is a much smaller number)."""
    return 4.0 if (not ctx.has3d and ctx.view in FRONTAL) else SPLIT_CM


def _pick(ctx, fn, front: bool = True):
    """fn(side) evaluated on the front (or rear) leg of every frame."""
    left_front = lead_cm(ctx) >= 0
    return np.where(left_front == front, fn("left"), fn("right"))


def front_knee(ctx):
    return _pick(ctx, lambda s: ctx.angle("hip", "knee", "ankle", s))


def rear_knee(ctx):
    return _pick(ctx, lambda s: ctx.angle("hip", "knee", "ankle", s), front=False)


def front_shin(ctx):
    """Forward inclination of the front shank (deg from vertical)."""
    return _pick(ctx, lambda s: ctx.incline("ankle", "knee", s))


def torso(ctx):
    """Forward lean of the trunk (mid hip -> mid shoulder), deg from vertical."""
    return ctx.incline("hip", "shoulder")


def hip_y_cm(ctx):
    return ctx.cm(ctx.mid("hip")[:, 1])


def hip_drop(ctx):
    return ctx.relative_to_baseline(hip_y_cm(ctx))


def knee_in_cm(ctx):
    """Valgus of the front knee: left-right offset toward the mid-line from
    the hip-ankle line (cm)."""
    return _pick(ctx, lambda s: leg_knee_in_cm(ctx, s))


def torso_sway(ctx, rep):
    return range_in_rep(ctx, ctx.series["torso"], rep)


def is_front_lunge(ctx) -> bool:
    """Forward lunge when the front foot is the one that travels (the rear
    foot stays planted); a reverse lunge steps the rear foot back. Looked at
    from up to 1 s before each rep (the step precedes the descent).

    Travel over the floor is an image measurement (the world landmarks are
    hip-centred and cannot tell which foot moved): both feet are scaled alike
    at any oblique angle, so the comparison holds from the side and obliquely;
    from the front / back the feet travel along the camera axis."""
    if ctx.view in FRONTAL:
        return False
    xl, xr, ld = ctx.P("ankle", "left")[:, 0], ctx.P("ankle", "right")[:, 0], lead_cm(ctx)
    votes, prev_end = [], 0
    for r in ctx.reps:
        lo = min(max(prev_end, r.start - int(round(1.0 * ctx.fps)), 0), r.start)
        prev_end = r.end
        tl, tr = (G.nanpercentile_safe(x[lo:r.turn + 1], 97, 0.0) - G.nanpercentile_safe(x[lo:r.turn + 1], 3, 0.0)
                  for x in (xl, xr))
        left_front = G.nanmedian_safe(ld[max(lo, r.turn - 2):r.turn + 3], 0.0) >= 0
        votes.append((tl > tr) == left_front)
    return bool(votes) and sum(votes) * 2 > len(votes)


class Lunge(BaseExercise):
    key = "lunge"

    metric_fns = {
        "front_knee": front_knee,
        "rear_knee": rear_knee,
        "torso": torso,
        "shin": front_shin,
        "hip_drop": hip_drop,
        "knee_in": knee_in_cm,
    }
    feature_fns = {"sway": torso_sway}
    variant_fns = {"front": is_front_lunge}

    def select_side(self, ctx):
        """Front leg in the deepest part of the clip (only used by the ghost)."""
        y, ld = ctx.mid("hip")[:, 1], lead_cm(ctx)
        ok = np.isfinite(y) & np.isfinite(ld)
        if ok.sum() < 5:
            return None
        deep = ok & (y >= np.percentile(y[ok], 80))
        d = float(np.median(ld[deep]))
        if abs(d) < split_cm(ctx):
            return None
        return "left" if d >= 0 else "right"

    def excursion(self, ctx):
        return hip_y_cm(ctx)

    def ghost_lines(self, ctx, ghost, t, progress):
        """The keyframes model the front leg: the ghost stands on whichever
        leg is in front at this frame (alternating legs), one chain only."""
        if not ghost.has3d and ctx.view not in self.ghost_views:
            return None
        ideal = self.ghost_angles(ctx, t, progress)
        if not ideal:
            return None
        ld = lead_cm(ctx)[t]
        side = ctx.side
        if np.isfinite(ld) and abs(ld) > split_cm(ctx):
            side = "left" if ld >= 0 else "right"
        return ghost.lines(ghost.pose(t, ideal, side))

    def detect(self, f):
        base = (band(f.hip_motion, 0.3, None, 0.2) * band(f.trunk_incl, None, 30, 20)
                * band(f.elbow_rng, None, 40, 40) * band(f.wrist_over_head, None, 0.2, 0.3)
                * band(f.ankle_height_diff, None, 0.25, 0.2) * band(f.face_up, None, 0.02, 0.08))
        if f.view in FRONTAL:    # pelvis and shoulders drop together, one foot behind (higher in the image)
            return 0.8 * base * (band(abs(f.shoulder_motion - f.hip_motion), None, 0.1, 0.1)
                                 * band(f.ankle_height_diff, 0.05, None, 0.05) * band(f.stance_width, None, 0.9, 0.4))
        split = band(f.stance_width, 4.0, None, 3.0) if f.view == "side" else band(f.stance_width, 1.2, None, 0.6)
        return base * split
