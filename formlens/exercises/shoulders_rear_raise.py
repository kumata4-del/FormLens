"""Rear (rear-delt) raise: bent-over dumbbell / standing cable (side or back view).

Spec-driven exercise: names, thresholds, deductions, feedback text and
variants live in ``specs/parts/shoulders.json`` (shared with the mobile PWA).
This module only supplies the measuring functions and the ghost.

The arms open sideways - out of the image plane in a side view, within it in a
back view. With the 3D world landmarks everything is measured on the body, not
in the picture, so the same set reads the same from any camera position:

* trunk inclination / its change, the sideways opening of the arms (angle
  between the upper arm and the sagittal plane), the elbow angle and the elbow
  height relative to the shoulders (vertical) are measured from every view;
* the elbow against the back plane (``elbow_back``) and its drift along the
  trunk toward the hips (``drift``) are fore-aft offsets of the bent-over body:
  from the front / back they lie on the camera's depth axis -> side / oblique only;
* a shrug of the bent-over athlete moves the shoulders along that same axis, so
  the bent-over shrug rule is side / oblique only as well (the standing cable
  raise shrugs vertically and is scored from every view).

Without 3D landmarks the former 2D estimates are used (trunk inclination and
arm opening from foreshortening), valid in the side and the back view only.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.ghost_model import GhostModel
from ._common import band, range_in_rep, shrug_cm, theta, trunk_lean
from .base import BaseExercise
from .shoulders_side_raise import DOWN3, img_vec, out3

ANTHRO_TRUNK, ANTHRO_UPPER_ARM, ANTHRO_FOREARM = 0.288, 0.186, 0.146
CABLE_MAX_TORSO = 35.0      # median trunk inclination below this = standing (cable) variant
GHOST_BASE = {"trunk": ("hip", "shoulder"), "thigh": ("knee", "hip"), "shank": ("ankle", "knee")}
SIDES = ("left", "right")


def _frontal(ctx) -> bool:
    return ctx.view in ("front", "back")


def _body_px(ctx) -> float:
    """Body height in pixels according to the calibration."""
    return float(ctx.calib.height_cm * ctx.calib.px_per_cm)


def _outward(ctx, side):
    """+1 / -1 per frame: image direction pointing away from the midline."""
    s = np.sign(ctx.P("shoulder", side)[:, 0] - ctx.mid("shoulder")[:, 0])
    return np.where(s == 0, 1.0 if side == "left" else -1.0, s)


def seg_ref_px(ctx, a: str, b: str, side: str, ratio: float) -> float:
    """2D fallback - true (unforeshortened) length of an arm segment in px: the
    longest projection seen (p95), but never less than 85 % of the
    anthropometric length, because in some views the arm never lies in the
    image plane before the first rep."""
    obs = G.nanpercentile_safe(G.dist(ctx.P(a, side), ctx.P(b, side)), 95, 0.0)
    return max(obs, 0.85 * ratio * _body_px(ctx))


def torso(ctx):
    """Trunk inclination from vertical (deg, 0 = upright, 90 = horizontal)."""
    if not ctx.has3d and _frontal(ctx):     # 2D: from the foreshortening of the trunk
        v = ctx.mid("hip")[:, 1] - ctx.mid("shoulder")[:, 1]       # projected trunk height
        return np.degrees(np.arccos(np.clip(v / (ANTHRO_TRUNK * _body_px(ctx)), -1.0, 1.0)))
    return np.abs(trunk_lean(ctx))


def rise(ctx):
    """Trunk rotation toward upright / backward relative to the start posture (deg).
    (2D, from the front / back: only observable while the trunk is clearly
    foreshortened, i.e. bent over; for an upright trunk it reads 0 there.)"""
    if not ctx.has3d and _frontal(ctx):
        x = torso(ctx)
        b = ctx.baseline(x)
        return b - x if b >= CABLE_MAX_TORSO else np.zeros(ctx.T)
    x = trunk_lean(ctx)
    return ctx.baseline(x) - x


def _open(ctx, side):
    """Sideways opening of one upper arm (deg): the angle between the arm and
    the sagittal plane, + = away from the mid-line."""
    if ctx.has3d:
        u = ctx.vec3("shoulder", "elbow", side)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.degrees(np.arcsin(np.clip((u @ out3(ctx, side)) / np.linalg.norm(u, axis=-1), -1.0, 1.0)))
    d = ctx.P("elbow", side) - ctx.P("shoulder", side)
    L = seg_ref_px(ctx, "shoulder", "elbow", side, ANTHRO_UPPER_ARM)
    if _frontal(ctx):                       # 2D: lateral reach seen from the front / back
        return np.degrees(np.arcsin(np.clip(_outward(ctx, side) * d[:, 0] / L, -1.0, 1.0)))
    return np.degrees(np.arccos(np.clip(np.linalg.norm(d, axis=1) / L, 0.0, 1.0)))   # 2D: foreshortening


def arm_open(ctx):
    """Sideways opening of the upper arms (deg): 0 = in the sagittal plane
    (hanging / pointing forward), 90 = pointing straight out to the side.
    Mean of both arms (3D). Without 3D: estimated from the lateral reach
    (frontal views, both arms) or the foreshortening of the near arm (side views)."""
    if ctx.has3d or _frontal(ctx):
        return 0.5 * (_open(ctx, "left") + _open(ctx, "right"))
    return _open(ctx, ctx.side)


def elbow_back(ctx):
    """Elbow relative to the hip-shoulder line (cm, + = behind the back plane)."""
    return ctx.offset_from_trunk("elbow")


def drift(ctx):
    """Elbow travel along the trunk toward the hips, relative to the start (cm)."""
    if ctx.has3d:
        with np.errstate(invalid="ignore", divide="ignore"):
            axis = ctx.vec3("shoulder", "hip")
            axis = axis / np.linalg.norm(axis, axis=-1, keepdims=True)
        s = ctx.m_to_cm(np.sum(ctx.vec3("shoulder", "elbow") * axis, axis=-1))
    else:
        hip, sh, el = ctx.P("hip"), ctx.P("shoulder"), ctx.P("elbow")
        s = ctx.cm(np.sum((el - sh) * G.unit(hip - sh), axis=-1))
    return s - ctx.baseline(s)


def elbow_level(ctx):
    """Elbow height relative to the shoulder line (cm, + = above), both arms."""
    return 0.5 * (ctx.up_cm("shoulder", "elbow", "left") + ctx.up_cm("shoulder", "elbow", "right"))


def elbow_angle(ctx):
    """Elbow angle (deg), mean of both arms. (2D, side view: the arm points
    out of the picture, its image angle means nothing -> not measured.)"""
    if ctx.has3d or _frontal(ctx):
        return 0.5 * (ctx.angle("shoulder", "elbow", "wrist", "left") +
                      ctx.angle("shoulder", "elbow", "wrist", "right"))
    return np.full(ctx.T, np.nan)


def hip_bounce(ctx, rep):
    """Vertical hip travel within the rep (cm): knee / hip drive."""
    hip = ctx.mid("hip") if _frontal(ctx) else ctx.P("hip")
    return range_in_rep(ctx, ctx.cm(hip[:, 1]), rep)


def rest_ref(ctx):
    """2D fallback - wrist position relative to the shoulder (px) with the arm
    in the image plane, i.e. in the start posture: median over the frames in
    which the projected arm is longest."""
    rel = ctx.P("wrist") - ctx.P("shoulder")
    d = np.linalg.norm(rel, axis=1)
    ok = d >= G.nanpercentile_safe(d, 85, 0.0)
    return np.nanmedian(rel[ok], axis=0) if ok.any() else np.zeros(2)


def _rest_dir(ctx, side):
    """Direction of the upper arm in the start posture (world unit vector):
    median over the frames in which the arm is least opened (hanging in the
    bent-over raise, reaching forward in the cable raise)."""
    def _f():
        u = ctx.vec3("shoulder", "elbow", side)
        with np.errstate(invalid="ignore", divide="ignore"):
            u = u / np.linalg.norm(u, axis=-1, keepdims=True)
        op = _open(ctx, side)
        ok = op <= G.nanpercentile_safe(op, 15, np.inf)
        r = np.nanmedian(u[ok], axis=0) if ok.any() else np.array([0.0, 1.0, 0.0])
        n = np.linalg.norm(r)
        return r / n if np.isfinite(n) and n > 1e-6 else np.array([0.0, 1.0, 0.0])
    return ctx.cached(("rear_raise:rest_dir", side), _f)


def arm_travel(ctx):
    """How far the upper arms have swung away from their start direction (deg,
    3D, mean of both arms): the rep signal. It also follows a rep in which the
    elbows are dragged back instead of opened (rowing), which the opening
    angle alone would miss."""
    if ctx.has3d:
        return 0.5 * sum(ctx._angle3(ctx.vec3("shoulder", "elbow", s_), _rest_dir(ctx, s_)[None, :])
                         for s_ in SIDES)
    if _frontal(ctx):           # 2D: lateral reach of the upper arms
        return arm_open(ctx)
    # 2D side view: travel of the hand away from where it is in the start posture,
    # relative to the shoulder, as the angle it subtends at the shoulder
    rel = ctx.P("wrist") - ctx.P("shoulder")
    ref = rest_ref(ctx)
    chord = np.linalg.norm(rel - ref, axis=1) / max(float(np.linalg.norm(ref)), 1e-6)
    return np.degrees(2.0 * np.arcsin(np.clip(0.5 * chord, 0.0, 1.0)))


def is_cable(ctx) -> bool:
    return bool(G.nanmedian_safe(ctx.series["torso"], 90.0) < CABLE_MAX_TORSO)


def horizontal_abduction(ctx, side):
    """Angle at the shoulder between the upper arm and the line to the other
    shoulder (deg): ~90 with the arm hanging / reaching forward, -> 180 with the
    arm opened straight out to the side. The joint angle of the rear raise."""
    other = "right" if side == "left" else "left"
    return ctx._angle3(ctx.vec3("shoulder", "elbow", side), ctx.W("shoulder", other) - ctx.W("shoulder", side))


class RearRaise(BaseExercise):
    key = "rear_raise"

    metric_fns = {
        "torso": torso,
        "rise": rise,
        "shrug": shrug_cm,
        "arm": arm_open,
        "elbow_back": elbow_back,
        "drift": drift,
        "elbow_level": elbow_level,
        "elbow": elbow_angle,
    }
    feature_fns = {"bounce": hip_bounce}
    variant_fns = {"cable": is_cable}

    def excursion(self, ctx):
        """Swing of the upper arms away from the start posture (deg): a 3D angle,
        so the rep is seen whether the arms open across the picture or toward
        the camera."""
        return arm_travel(ctx)

    def rep_angle_series(self, ctx):
        # spec rep_angle.joints = [elbow, shoulder, (other) shoulder]: the third
        # joint is on the opposite side, which the generic helper cannot address.
        # 2D: the shoulder line is a point in a side view -> no witness there.
        if not ctx.has3d:
            return None
        return 0.5 * (horizontal_abduction(ctx, "left") + horizontal_abduction(ctx, "right"))

    def velocity_track(self, ctx):
        return ctx.P("wrist")       # one hand (the mid-point of both stands still from behind)

    def strobe_tracks(self, ctx):
        if _frontal(ctx):
            return [ctx.P("wrist", "left"), ctx.P("wrist", "right")]
        return [ctx.P("wrist")]

    def ghost_lines(self, ctx, ghost, t, progress):
        """Ideal: trunk frozen in the start posture, arms opening straight out
        to the side up to the shoulder line (drawn as the projection of that
        3D movement for the camera position and the variant)."""
        p = float(np.clip(progress, 0.0, 1.0)) if np.isfinite(progress) else 0.0
        phi = np.radians(6 + (88 - 6) * p)          # sideways opening of the arm
        lag = phi - np.radians(8) * np.sin(phi)     # forearm: soft elbow
        cable = ctx.variant is not None and ctx.variant.key == "cable"
        frames = ctx.baseline_frames()
        if ghost.has3d:
            base = ctx.cached("rear_raise:ghost_base", lambda: {
                seg: float(np.nanmedian(ctx.incline(a, b)[frames])) for seg, (a, b) in GHOST_BASE.items()})
            sides = SIDES if ghost.both_sides else (ghost.side,)
            poses = {}
            for side in sides:
                pos = ghost.pose(t, base, side)
                o = out3(ctx, side)
                if cable:       # arms on the shoulder line, reaching forward -> sideways
                    du = np.cos(phi) * ctx.fwd3 + np.sin(phi) * o + 0.10 * DOWN3
                    df = np.cos(lag) * ctx.fwd3 + np.sin(lag) * o + 0.06 * DOWN3
                else:           # arms hang -> swing up sideways to the shoulder line
                    du = np.cos(phi) * DOWN3 + np.sin(phi) * o
                    df = np.cos(lag) * DOWN3 + np.sin(lag) * o
                pos["elbow"] = pos["shoulder"] + img_vec(du) * ghost._len[side]["upper_arm"]
                pos["wrist"] = pos["elbow"] + img_vec(df) * ghost._len[side]["forearm"]
                poses[side] = pos
            lines = [ln for side in sides for ln in GhostModel.lines(poses[side])]
            if len(sides) == 2:
                lines += [(poses["left"][n], poses["right"][n]) for n in ("shoulder", "hip")]
            return lines
        if ctx.view not in self.ghost_views:
            return None
        if _frontal(ctx):
            hip = ctx.mid("hip")[t]
            sh = {}
            for side in SIDES:
                off = ctx.cached(("rear_raise:ghost_sh", side), lambda s=side: np.nanmedian(
                    (ctx.P("shoulder", s) - ctx.mid("hip"))[frames], axis=0))
                sh[side] = hip + off
            lines = [(hip, 0.5 * (sh["left"] + sh["right"])), (sh["left"], sh["right"])]
            for side in SIDES:
                out = float(_outward(ctx, side)[t])
                lu = seg_ref_px(ctx, "shoulder", "elbow", side, ANTHRO_UPPER_ARM)
                lf = seg_ref_px(ctx, "elbow", "wrist", side, ANTHRO_FOREARM)
                if cable:       # arms stay on the shoulder line, reaching forward -> sideways
                    el = sh[side] + np.array([out * np.sin(phi), 0.10]) * lu
                    wr = el + np.array([out * np.sin(lag), 0.06]) * lf
                else:           # arms hang -> swing up to the shoulder line
                    el = sh[side] + np.array([out * np.sin(phi), np.cos(phi)]) * lu
                    wr = el + np.array([out * np.sin(lag), np.cos(lag)]) * lf
                lines += [(sh[side], el), (el, wr)]
            return lines
        base = {seg: float(np.nanmedian(theta(ctx, ctx.P(b)[frames] - ctx.P(a)[frames])))
                for seg, (a, b) in GHOST_BASE.items()}
        pos = ghost.pose(t, base)
        lu, lf = ghost.lengths["upper_arm"], ghost.lengths["forearm"]
        if cable:
            el = pos["shoulder"] + np.array([ctx.facing * np.cos(phi), 0.10]) * lu
            wr = el + np.array([ctx.facing * np.cos(lag), 0.06]) * lf
        else:
            el = pos["shoulder"] + np.array([0.0, np.cos(phi)]) * lu
            wr = el + np.array([0.0, np.cos(lag)]) * lf
        pos["elbow"], pos["wrist"] = el, wr
        return GhostModel.lines(pos)

    def detect(self, f):
        frontal = f.view in ("front", "back")
        # bent-over, seen from the side: straight arms shorten toward the shoulder
        bent_side = (0.0 if frontal else 1.0) * (
            band(f.trunk_incl, 40, 90, 15) * band(f.elbow_rng, None, 30, 25)
            * band(f.wrist_rel_rng, 0.6, None, 0.3) * band(f.hip_motion, None, 0.12, 0.12)
            * band(f.wrist_over_shoulder, None, 0.1, 0.2) * band(f.face_up, None, 0.05, 0.1)
            * band(f.feet_below_hip, 0.4, None, 0.3))
        # bent-over, seen from behind: foreshortened trunk, hands swing out and up
        bent_back = (1.0 if frontal else 0.0) * (
            band(f.feet_below_hip, 2.2, None, 0.5) * band(f.arm_abd_rng, 40, None, 25)
            * band(f.wrist_over_head, None, 0.05, 0.1) * band(f.lr_wrist_corr, 0.5, None, 0.5))
        # standing (cable), seen from behind: hands travel sideways on the shoulder line
        cable_back = (1.0 if frontal else 0.0) * (
            band(f.feet_below_hip, None, 2.0, 0.4) * band(f.wrist_rel_y_rng, None, 0.5, 0.3)
            * band(f.wrist_x_motion, 0.5, None, 0.3) * band(f.wrist_below_hip, None, 0.05, 0.15)
            * band(f.wrist_over_head, None, 0.05, 0.1) * band(f.hip_motion, None, 0.1, 0.1))
        # standing (cable), seen from the side: the hand comes back from far in front
        cable_side = (0.0 if frontal else 1.0) * (
            band(f.trunk_incl, None, 25, 15) * band(f.thigh_incl, None, 35, 20)
            * band(f.wrist_rel_y_rng, None, 0.25, 0.2) * band(f.wrist_rel_x_rng, 0.6, None, 0.3)
            * band(f.wrist_ahead, 0.5, None, 0.3) * band(f.elbow_rng, None, 30, 25)
            * band(f.hip_motion, None, 0.1, 0.1))
        return max(bent_side, bent_back, cable_back, cable_side)
