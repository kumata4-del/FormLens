"""Side plank (front / back view recommended, isometric mode).

Spec-driven exercise: names, thresholds, deductions, feedback text and variants
live in ``specs/`` (shared with the mobile PWA). This module only supplies the
measuring functions.

The athlete lies on one side: the left / right joints of every pair are
stacked on top of each other and the head - shoulder - pelvis - ankle line runs
through the pair mid-points (sternum, pelvis centre, ankles). Everything is
measured there, in the 3D world landmarks, so it reads the same whether the
camera faces the chest / back (recommended), stands at the head / feet end or
in between:

    straightness (pelvis, head)   angle at the mid-point, signed by the vertical
    rotation                      shoulder line turned out of the vertical plane
                                  through the trunk axis (3D roll about the body)
    heights                       image y (true to scale from every position)

Only the offset of the support shoulder from its elbow / hand *along the body*
is lost from the head / feet end, where it is the camera's depth axis.

The support side is the lower shoulder of the current frame, so no metric
depends on which side the pipeline picked as "near". Without world landmarks
the same formulas run on the image points (valid from the front / back).
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.context import UP3
from ..core.classifier import plane
from ._common import band
from .base import BaseExercise
from .core_plank import vertical_speed_cm_s

STRAIGHT_ARM_DROP = 0.55   # wrist below the elbow by this fraction of the shoulder-elbow drop
STILL_CM_S = 20.0          # vertical pelvis speed below which the athlete is "holding"


# ---- camera position of a side-lying body ---------------------------------------

def _body_axis(ctx):
    """Horizontal unit vector along the body (clip median of hip -> shoulder), or None."""
    def _f():
        t = np.nanmedian(ctx.vec3("hip", "shoulder"), axis=0)
        f = np.array([t[0], 0.0, t[2]])
        n = np.linalg.norm(f)
        return f / n if np.isfinite(n) and n > 1e-6 else None
    return ctx.cached("side_plank:body_axis", _f)


# ---- points: 3D world (metres) when available, else the image (px) -----------------

def _mid(ctx, joint):
    """Pair mid-point track (T, 3) metres / (T, 2) px; y points down in both."""
    return ctx.W("mid_" + joint) if ctx.has3d else ctx.mid(joint)


def _pt(ctx, joint, side):
    return ctx.W(joint, side) if ctx.has3d else ctx.P(joint, side)


def _norm(v):
    return np.linalg.norm(v, axis=-1)


def _angle(a, b, c):
    """Interior angle ABC (deg) of point tracks in 2D or 3D."""
    v1, v2 = a - b, c - b
    with np.errstate(invalid="ignore", divide="ignore"):
        cos = np.sum(v1 * v2, -1) / (_norm(v1) * _norm(v2))
    return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))


def _below(p, a, b):
    """+1 where p lies below (toward the floor of) the infinite line a-b, else -1."""
    ab = b - a
    t = np.sum((p - a) * ab, -1) / np.maximum(np.sum(ab * ab, -1), 1e-12)
    s = np.sign(p[:, 1] - (a + ab * t[:, None])[:, 1])
    return np.where(s == 0, 1.0, s)


def _support_left(ctx):
    """True where the left shoulder is the lower (support) one: image height."""
    return ctx.P("shoulder", "left")[:, 1] >= ctx.P("shoulder", "right")[:, 1]


def _support(ctx, joint, image: bool = False):
    """Joint of the support (lower-shoulder) side, per frame."""
    def _f():
        left = _support_left(ctx)[:, None]
        if image:
            return np.where(left, ctx.P(joint, "left"), ctx.P(joint, "right"))
        return np.where(left, _pt(ctx, joint, "left"), _pt(ctx, joint, "right"))
    return ctx.cached(("side_plank:support", joint, image), _f)


# ---- metrics ----------------------------------------------------------------------

def hip_line(ctx):
    """Pelvis deviation from the straight shoulder - ankle line (deg):
    + = pelvis sags toward the floor, - = pelvis hiked up."""
    sh, hp, an = _mid(ctx, "shoulder"), _mid(ctx, "hip"), _mid(ctx, "ankle")
    return _below(hp, sh, an) * (180.0 - _angle(sh, hp, an))


def head_line(ctx):
    """Head relative to the pelvis - shoulder line (deg): + = head hangs toward the floor."""
    hp, sh, ear = _mid(ctx, "hip"), _mid(ctx, "shoulder"), _mid(ctx, "ear")
    return _below(ear, hp, sh) * (180.0 - _angle(hp, sh, ear))


def rotation(ctx):
    """Trunk roll about the body axis (deg, unsigned): how far the shoulder line
    is turned out of the vertical plane through the trunk axis - 0 = shoulders
    stacked, + = chest turned toward the floor or the ceiling.

    2D fallback: the stacked shoulders look narrower than at the start of the
    hold (projected width = width * cos(roll))."""
    if not ctx.has3d:
        w = G.dist(ctx.P("shoulder", "left"), ctx.P("shoulder", "right"))
        with np.errstate(invalid="ignore", divide="ignore"):
            r = w / ctx.baseline(w)
        return np.degrees(np.arccos(np.clip(r, 0.0, 1.0)))
    u = ctx.vec3("hip", "shoulder")
    s = ctx.W("shoulder", "left") - ctx.W("shoulder", "right")
    with np.errstate(invalid="ignore", divide="ignore"):
        u = u / _norm(u)[:, None]
        s = s - np.sum(s * u, -1)[:, None] * u          # shoulder line across the trunk axis
        n = np.cross(u, UP3)                            # horizontal, across the trunk: where the chest faces
        n = n / _norm(n)[:, None]
        r = np.abs(np.sum(s * n, -1)) / _norm(s)
    return np.degrees(np.arcsin(np.clip(r, 0.0, 1.0)))


def _arm_drop(ctx):
    """Forearm drop / upper-arm drop of the support arm (heights in the image):
    ~0.8 when the arm is straight (hand on the floor), ~0.2 on the forearm
    (it lies on the floor)."""
    def _f():
        sh, el, wr = (_support(ctx, j, image=True) for j in ("shoulder", "elbow", "wrist"))
        with np.errstate(invalid="ignore", divide="ignore"):
            return (wr[:, 1] - el[:, 1]) / np.maximum(el[:, 1] - sh[:, 1], 1.0)
    return ctx.cached("side_plank:arm_drop", _f)


def support_x(ctx):
    """Offset of the support shoulder from its support point along the body (cm):
    the elbow on the forearm, the wrist with a straight arm.

    Read off the image; the part of the image offset that comes from the
    shoulder standing in front of / behind the support point (known from the 3D
    landmarks) is taken out, so it is exact facing the chest / back and still
    right at an angle. From the head / feet end the body axis is the camera's
    depth axis: declared ``views: front / back / oblique`` and skipped there."""
    straight = (_arm_drop(ctx) > STRAIGHT_ARM_DROP)[:, None]
    sh = _support(ctx, "shoulder", image=True)
    pt = np.where(straight, _support(ctx, "wrist", image=True), _support(ctx, "elbow", image=True))
    img = ctx.cm(sh[:, 0] - pt[:, 0])
    f = _body_axis(ctx) if ctx.has3d else None
    if f is None:
        return np.abs(img)
    d = _support(ctx, "shoulder") - np.where(straight, _support(ctx, "wrist"), _support(ctx, "elbow"))
    if abs(f[0]) < 0.35:                    # head / feet end: only the depth estimate is left
        along = ctx.m_to_cm(d @ f)
    else:
        across = np.cross(UP3, f)           # horizontal, across the body
        along = (img - ctx.m_to_cm(d @ across) * across[0]) / f[0]
    return np.abs(along)


def _hold_slice(ctx):
    h = ctx.hold
    return slice(h.hold_start, h.hold_end) if h is not None and h.found else slice(0, ctx.T)


def is_straight_arm(ctx) -> bool:
    return G.nanmedian_safe(_arm_drop(ctx)[_hold_slice(ctx)], 0.0) > STRAIGHT_ARM_DROP


def moving_median(y, half: int):
    """Centred moving median whose window shrinks symmetrically at the ends.
    Unlike a mean it follows a ramp (the sag) and a single step (the athlete
    re-setting the pelvis once) exactly, so neither is mistaken for tremor."""
    n = len(y)
    out = np.empty(n)
    for i in range(n):
        m = min(half, i, n - 1 - i)
        out[i] = np.median(y[i - m:i + m + 1])
    return out


def hip_shake(ctx, w):
    """Pelvis tremor (cm): spread of the pelvis height around its 1 s moving
    median. A slow drift (the sag itself) is not counted here."""
    y = ctx.cm(ctx.mid("hip")[w.start:w.end, 1])
    y = y[np.isfinite(y)]
    if y.size < 5:
        return np.nan
    return float(np.std(y - moving_median(y, int(round(0.5 * ctx.fps)))))


class SidePlank(BaseExercise):
    key = "side_plank"

    metric_fns = {"hip_line": hip_line, "head": head_line, "rotation": rotation, "support_x": support_x}
    feature_fns = {"shake": hip_shake}
    variant_fns = {"straight_arm": is_straight_arm}

    def select_side(self, ctx):
        """The support side (lower shoulder) is the one the HUD treats as "near"."""
        d = ctx.P("shoulder", "left")[:, 1] - ctx.P("shoulder", "right")[:, 1]
        return "left" if G.nanmedian_safe(d, 0.0) >= 0 else "right"

    def holding(self, ctx):
        sh, hp, kn, an = (_mid(ctx, j) for j in ("shoulder", "hip", "knee", "ankle"))
        d = sh - an
        with np.errstate(invalid="ignore", divide="ignore"):
            lying = np.degrees(np.arcsin(np.clip(np.abs(d[:, 1]) / _norm(d), 0, 1))) < 50   # body line vs the floor
            sd = _pt(ctx, "shoulder", "left") - _pt(ctx, "shoulder", "right")
            stacked = np.abs(sd[:, 1]) > 0.5 * _norm(sd)        # shoulder line nearer the vertical
            line = np.abs(hip_line(ctx)) < 25                  # pelvis off the floor
            knee = _angle(hp, kn, an) > 140
            arm = _support(ctx, "elbow") - _support(ctx, "shoulder")
            propped = arm[:, 1] > 0.5 * _norm(arm)             # upper arm carries the shoulder
        still = G.smooth_1d(vertical_speed_cm_s(ctx, ctx.mid("hip")), ctx.fps, 0.5) < STILL_CM_S
        return lying & stacked & line & knee & propped & still

    def ghost_lines(self, ctx, ghost, t, progress):
        """Straight ankle - knee - pelvis - shoulder - head line with the athlete's
        own segment lengths, the stacked shoulder / pelvis bars and the plumb line
        from the support shoulder to the floor.

        Built in the 3D world and projected into the picture (world x / y are the
        image axes), so it lies on the athlete from every camera position; without
        world landmarks it is built in the image (front / back views only)."""
        d3 = ctx.has3d
        if not d3 and ctx.view not in self.ghost_views:
            return None
        pts = {j: _mid(ctx, j)[t] for j in ("ankle", "knee", "hip", "shoulder", "ear")}
        if not all(np.isfinite(p).all() for p in pts.values()):
            return None
        u = pts["shoulder"] - pts["ankle"]
        n = float(np.linalg.norm(u))
        if n < 1e-6:
            return None
        u = u / n
        chain = [pts["ankle"]]
        for a, b in (("ankle", "knee"), ("knee", "hip"), ("hip", "shoulder"), ("shoulder", "ear")):
            chain.append(chain[-1] + u * float(np.linalg.norm(pts[b] - pts[a])))
        lines = list(zip(chain[:-1], chain[1:]))
        down = np.array([0.0, 1.0, 0.0]) if d3 else np.array([0.0, 1.0])
        up = -down + np.dot(down, u) * u                    # across the body line, toward the ceiling
        k = float(np.linalg.norm(up))
        if k < 1e-6:
            return None
        up = up / k
        half = lambda j: 0.5 * float(np.linalg.norm(_pt(ctx, j, "left")[t] - _pt(ctx, j, "right")[t]))
        sh_c = chain[3]
        for c, joint in ((chain[2], "hip"), (sh_c, "shoulder")):
            hw = half(joint)
            lines.append((c - up * hw, c + up * hw))
        s_sh, s_el, s_wr = (_support(ctx, j)[t] for j in ("shoulder", "elbow", "wrist"))
        straight = _arm_drop(ctx)[t] > STRAIGHT_ARM_DROP
        drop = float(np.linalg.norm(s_el - s_sh)) + (float(np.linalg.norm(s_wr - s_el)) if straight else 0.0)
        foot = sh_c - up * half("shoulder")
        lines.append((foot, foot + down * drop))
        if d3:                                              # world (m) -> image (px), pinned at the ankles
            o_w, o_px, s = pts["ankle"], ctx.mid("ankle")[t], ctx.px_per_m
            lines = [(o_px + (a - o_w)[:2] * s, o_px + (b - o_w)[:2] * s) for a, b in lines]
        if not all(np.isfinite(p).all() for ln in lines for p in ln):
            return None
        return lines

    def detect(self, f):
        # a body lying across the frame seen from the front / back: no standing
        # exercise has the trunk far from vertical in a frontal view
        view = {"front": 1.0, "back": 1.0, "oblique": 0.5}.get(f.view, 0.0)
        return view * (band(f.trunk_incl, 45, None, 15) * band(f.knee_med, 140, None, 25)
                       * band(f.feet_below_hip, None, 1.0, 0.3)
                       * band(f.shoulder_motion, None, 0.12, 0.12) * band(f.hip_motion, None, 0.3, 0.2)
                       * plane(f.shoulder_stack, 0.6))     # 3D: on the side, one shoulder above the other
