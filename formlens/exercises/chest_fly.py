"""Chest fly: dumbbell fly (lying) / cable fly (standing), front or front-oblique view.

Spec-driven: names, thresholds, deductions, feedback text and variants live in
``specs`` (shared with the mobile PWA); this module supplies the measuring
functions.

Everything is measured on the 3D body (world landmarks), in the frame of the
shoulder girdle, so the camera may stand anywhere:

  girdle axis   the line through both shoulders (right -> left), per frame
  closed dir    the vertical, made perpendicular to that line: straight *up*
                when lying (the dumbbells meet above the chest), straight *down*
                when standing (arms hanging) - robust to a slight lean and to a
                tilt of the shoulders
  arm opening   upper arm vs the closed direction within the vertical plane
                through the shoulder line (0 = closed, 90 = level with the
                shoulders, > 90 = beyond: elbows below the shoulder line when
                lying / above it when standing). Counted only while the upper
                arm lies near that plane (>= 60 % of its length).
  elbow angle   the 3D joint angle
  shoulder tilt elevation of the shoulder line vs the start posture - a left /
                right height difference, which needs both shoulders in view
                (front / back / oblique; from the side one hides the other)
Lying vs standing is the inclination of the 3D trunk axis.
Rep = open (eccentric, stretch) then close (concentric), for both variants.

Native camera positions (where the 3D formulas equal the image ones):
  * dumbbell fly, camera at the foot end of the bench: the body is seen along
    its long axis and the arms move in the image plane;
  * cable fly, camera in front of the standing athlete: the stretched position
    lies in the image plane; the hands then come together toward the camera.
Without 3D landmarks the image formulas are used (2D fallback: frontal views only;
there the elbow angle falls back on the projected reach when a segment points at
the camera).
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.context import UP3
from ._common import band, range_in_rep
from .base import BaseExercise

PIVOT_K = 1.0        # excursion pivot: this many shoulder widths behind the closed direction
GATE_OPEN = 0.6      # upper arm must show >= 60 % of its length for the opening angle to count
LYING_DEG = 40.0     # trunk axis further than this from the vertical = lying on a bench


def _dot(a, b):
    return np.sum(a * b, axis=-1)


# ---- shoulder girdle frame ---------------------------------------------------------

def _girdle(ctx):
    """2D: (mid shoulder, axis right->left shoulder, perpendicular pointing image-down, width px)."""
    def f():
        sl, sr = ctx.P("shoulder", "left"), ctx.P("shoulder", "right")
        d = sl - sr
        w = np.linalg.norm(d, axis=-1)
        ax = d / np.maximum(w, 1e-9)[:, None]
        perp = np.stack([-ax[:, 1], ax[:, 0]], axis=-1)
        perp = np.where(perp[:, 1:2] < 0, -perp, perp)
        return 0.5 * (sl + sr), ax, perp, w
    return ctx.cached(("chest_fly", "girdle"), f)


def _girdle3(ctx):
    """3D: (mid shoulder (T,3) m, unit axis right->left shoulder, unit vertical
    perpendicular to it pointing up, shoulder width m)."""
    def f():
        sl, sr = ctx.W("shoulder", "left"), ctx.W("shoulder", "right")
        d = sl - sr
        w = np.linalg.norm(d, axis=-1)
        with np.errstate(invalid="ignore", divide="ignore"):
            ax = d / w[:, None]
            up = UP3[None, :] - (ax @ UP3)[:, None] * ax
            up = up / np.linalg.norm(up, axis=-1, keepdims=True)
        return 0.5 * (sl + sr), ax, up, w
    return ctx.cached(("chest_fly", "girdle3"), f)


def is_lying(ctx) -> bool:
    """Lying on a bench (dumbbell fly) vs standing (cable fly): the 3D trunk axis
    is far from the vertical. 2D: seen from the foot end the trunk is
    foreshortened to less than 0.8 shoulder widths; from an oblique position it
    is far from vertical in the image."""
    def f():
        if ctx.has3d:
            return bool(G.nanmedian_safe(ctx.off_vertical("hip", "shoulder"), 90.0) > LYING_DEG)
        ms, mh = ctx.mid("shoulder"), ctx.mid("hip")
        sw = G.nanmedian_safe(_girdle(ctx)[3], np.nan)
        trunk = G.nanmedian_safe(G.dist(ms, mh), np.nan)
        d = ms - mh
        tilt = G.nanmedian_safe(np.abs(np.degrees(np.arctan2(d[:, 0], -d[:, 1]))), 0.0)
        if not (np.isfinite(sw) and np.isfinite(trunk) and sw > 0):
            return True
        return bool(trunk / sw < 0.8 or tilt > 50.0)
    return ctx.cached(("chest_fly", "lying"), f)


def _closed_dir(ctx):
    """Unit vectors of the closed direction (arms together): (T,3) in 3D, (T,2) in the image."""
    if ctx.has3d:
        up = _girdle3(ctx)[2]
        return up if is_lying(ctx) else -up
    perp = _girdle(ctx)[2]
    return -perp if is_lying(ctx) else perp


def _out(ctx, side):
    ax = _girdle3(ctx)[1] if ctx.has3d else _girdle(ctx)[1]
    return ax if side == "left" else -ax


def _seg(ctx, a, b, side):
    """Segment a -> b: 3D (metres) when available, else in the image (px)."""
    return ctx.vec3(a, b, side) if ctx.has3d else ctx.P(b, side) - ctx.P(a, side)


def arm_open(ctx, side):
    """Upper arm vs the closed direction within the vertical plane through the
    shoulder line (deg)."""
    ua = _seg(ctx, "shoulder", "elbow", side)
    return np.degrees(np.arctan2(_dot(ua, _out(ctx, side)), _dot(ua, _closed_dir(ctx))))


def arm_open_mean(ctx):
    return 0.5 * (arm_open(ctx, "left") + arm_open(ctx, "right"))


def arm_diff(ctx):
    return np.abs(arm_open(ctx, "left") - arm_open(ctx, "right"))


def elbow_mean(ctx):
    return 0.5 * (ctx.angle("shoulder", "elbow", "wrist", "left") +
                  ctx.angle("shoulder", "elbow", "wrist", "right"))


def shoulder_tilt(ctx):
    """Tilt of the shoulder line relative to the start posture (deg, + = the
    athlete's left shoulder lower). Left / right height difference: front /
    back / oblique views."""
    if ctx.has3d:
        d = ctx.W("shoulder", "left") - ctx.W("shoulder", "right")
        up = d @ UP3
        a = np.degrees(np.arctan2(-up, np.sqrt(np.maximum(_dot(d, d) - up * up, 0.0)) + 1e-9))
    else:
        ax = _girdle(ctx)[1]
        ax = np.where(ax[:, 0:1] < 0, -ax, ax)
        a = np.degrees(np.arctan2(ax[:, 1], ax[:, 0]))
    return a - ctx.baseline(a)


def hand_spread(ctx, side):
    """Opening of the whole arm as an angle about a pivot placed PIVOT_K
    shoulder widths behind the closed direction (deg), within the vertical plane
    through the shoulder line. Monotonic from hands together to arms wide and
    beyond, and well conditioned wherever the hands are (the shoulder itself is
    not: the wrist passes in front of it)."""
    ref = _closed_dir(ctx)
    if ctx.has3d:
        ms, _, _, w = _girdle3(ctx)
        v = ctx.W("wrist", side) - (ms - ref * (PIVOT_K * w)[:, None])
    else:
        ms, _, _, w = _girdle(ctx)
        v = ctx.P("wrist", side) - (ms - ref * (PIVOT_K * w)[:, None])
    return np.degrees(np.arctan2(_dot(v, _out(ctx, side)), _dot(v, ref)))


def arm_vs_girdle(ctx, side):
    """Angle at the shoulder between the upper arm and the line to the other
    shoulder (deg): ~90 with the arms together in front of the chest, ~180 with
    the arms wide. The joint movement of a fly (rep witness)."""
    other = "right" if side == "left" else "left"
    if ctx.has3d:
        v1, v2 = ctx.vec3("shoulder", "elbow", side), ctx.W("shoulder", other) - ctx.W("shoulder", side)
        n = np.linalg.norm(v1, axis=-1) * np.linalg.norm(v2, axis=-1)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.degrees(np.arccos(np.clip(_dot(v1, v2) / n, -1.0, 1.0)))
    return G.joint_angle(ctx.P("elbow", side), ctx.P("shoulder", side), ctx.P("shoulder", other))


# ---- rule features ---------------------------------------------------------------

def _shown(ctx, side):
    """Share of the upper arm that lies in the plane the opening is measured in:
    the vertical plane through the shoulder line (3D) / the image (2D, projected
    length relative to its in-plane p90 length)."""
    if ctx.has3d:
        ua = ctx.vec3("shoulder", "elbow", side)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.hypot(_dot(ua, _out(ctx, side)), _dot(ua, _closed_dir(ctx))) / np.linalg.norm(ua, axis=-1)
    return (G.dist(ctx.P("shoulder", side), ctx.P("elbow", side))
            / max(ctx.seg_len("shoulder", "elbow", side), 1.0))


def _peak_open(ctx, rep, side):
    """Largest opening of one arm in the rep, counted only while the upper arm
    lies near the plane of the measurement."""
    a = arm_open(ctx, side)[rep.start:rep.end]
    ok = np.isfinite(a) & (_shown(ctx, side)[rep.start:rep.end] >= GATE_OPEN)
    return float(np.max(a[ok])) if ok.any() else np.nan


def open_peak(ctx, rep):
    return 0.5 * (_peak_open(ctx, rep, "left") + _peak_open(ctx, rep, "right"))


def symmetry(ctx, rep):
    return abs(_peak_open(ctx, rep, "left") - _peak_open(ctx, rep, "right"))


def elbow_true(ctx, side):
    """Elbow angle (deg): the 3D joint angle. 2D: the projected joint angle while
    both segments show >= 85 % of their length, the angle implied by the
    projected shoulder-wrist reach when one of them shows <= 60 %, a linear
    blend in between."""
    def f():
        if ctx.has3d:
            return ctx.angle("shoulder", "elbow", "wrist", side)
        s, e, w = ctx.P("shoulder", side), ctx.P("elbow", side), ctx.P("wrist", side)
        lu = max(ctx.seg_len("shoulder", "elbow", side), 1.0)
        lf = max(ctx.seg_len("elbow", "wrist", side), 1.0)
        flat = G.joint_angle(s, e, w)
        reach = G.dist(s, w)
        by_reach = np.degrees(np.arccos(np.clip((lu * lu + lf * lf - reach * reach) / (2 * lu * lf), -1, 1)))
        shown = np.minimum(G.dist(s, e) / lu, G.dist(e, w) / lf)
        k = np.clip((shown - 0.6) / 0.25, 0.0, 1.0)
        return k * flat + (1 - k) * by_reach
    return ctx.cached(("chest_fly", "elbow_true", side), f)


def elbow_bend(ctx, rep):
    """Elbow angle at the stretched position (mean of both arms)."""
    a, b = max(0, rep.turn - 1), min(ctx.T, rep.turn + 2)
    v = 0.5 * (elbow_true(ctx, "left")[a:b] + elbow_true(ctx, "right")[a:b])
    v = v[np.isfinite(v)]
    return float(np.mean(v)) if v.size else np.nan


def elbow_keep(ctx, rep):
    return range_in_rep(ctx, ctx.series["elbow"], rep)


class ChestFly(BaseExercise):
    key = "chest_fly"

    metric_fns = {
        "arm_open": arm_open_mean,
        "arm_l": lambda c: arm_open(c, "left"),
        "arm_r": lambda c: arm_open(c, "right"),
        "arm_diff": arm_diff,
        "elbow": elbow_mean,
        "tilt": shoulder_tilt,
    }
    feature_fns = {"elbow_keep": elbow_keep, "elbow_bend": elbow_bend,
                   "shoulder_open": open_peak, "symmetry": symmetry}
    variant_fns = {"cable": lambda c: not is_lying(c)}

    def excursion(self, ctx):
        return np.nanmean(np.stack([hand_spread(ctx, "left"), hand_spread(ctx, "right")]), axis=0)

    def rep_angle_series(self, ctx):
        """Rep witness (spec ``rep_angle``: elbow - shoulder - other shoulder, both
        arms): the upper arm swings from in front of the chest out to the side. No
        angle between three joints of one side changes in a fly (the elbow is held,
        the arm stays square to the trunk)."""
        return 0.5 * (arm_vs_girdle(ctx, "left") + arm_vs_girdle(ctx, "right"))

    def strobe_tracks(self, ctx):
        return [ctx.P("wrist", "left"), ctx.P("wrist", "right")]

    def velocity_track(self, ctx):
        return ctx.P("wrist")

    def ghost_lines(self, ctx, ghost, t, progress):
        """Ideal fly in the vertical plane through the shoulder line: the arms open
        in an arc to the height of the shoulders with a fixed slight elbow bend.
        The 3D arc is drawn through the image axes, so it fits every camera
        position; in 2D it is the frontal picture."""
        p = float(np.clip(progress, 0, 1))
        a = np.radians(8.0 + (90.0 - 8.0) * p)
        fa = a - np.radians(22.0)
        if ghost.has3d:
            ax, ref = _girdle3(ctx)[1][t], _closed_dir(ctx)[t]
            lens = ghost._len
        else:
            if ctx.view not in ("front", "back", "oblique"):
                return None
            ax, ref = _girdle(ctx)[1][t], _closed_dir(ctx)[t]
            lens = {s_: {"upper_arm": ctx.seg_len("shoulder", "elbow", s_),
                         "forearm": ctx.seg_len("elbow", "wrist", s_)} for s_ in ("left", "right")}
        ms, mh = ctx.mid("shoulder")[t], ctx.mid("hip")[t]
        if not (np.isfinite(ms).all() and np.isfinite(ax).all() and np.isfinite(ref).all()):
            return None
        lines = []
        for side in ("left", "right"):
            out = ax if side == "left" else -ax
            sh = ctx.P("shoulder", side)[t]
            el = sh + (out * np.sin(a) + ref * np.cos(a))[:2] * lens[side]["upper_arm"]
            wr = el + (out * np.sin(fa) + ref * np.cos(fa))[:2] * lens[side]["forearm"]
            lines += [(sh, el), (el, wr)]
        lines.append((ctx.P("shoulder", "left")[t], ctx.P("shoulder", "right")[t]))
        lines.append((ms, mh))
        return lines

    def detect(self, f):
        # frontal views only: both hands sweep from the midline to far outside
        # the shoulders (a lateral raise never brings the hands inside them)
        view = {"front": 1.0, "back": 0.9, "oblique": 0.8}.get(f.view, 0.0)
        return view * (band(f.arm_abd_rng, 50, None, 25) * band(f.wrist_rel_x_rng, 1.15, None, 0.2)
                       * band(f.elbow_min, 95, None, 25) * band(f.lr_wrist_corr, 0.5, None, 0.5)
                       * band(f.hip_motion, None, 0.15, 0.15) * band(f.shoulder_motion, None, 0.15, 0.15))
