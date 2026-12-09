"""Seated chest machines: pec fly / chest press (side or front-oblique view).

Spec-driven: names, thresholds, deductions, feedback text and variants live in
``specs`` (shared with the mobile PWA); this module supplies the measuring
functions.

Both machines start with the weight stack at rest and the hands back, so the rep
is concentric-first:
  * chest press - the hands travel straight forward; the forearm translates,
    the elbow extends;
  * pec fly     - the whole arm swings about the shoulder as one rigid lever
    (handle type), or the forearm stays upright on a pad (pec deck).

Camera position:
  * elbow angle, forearm uprightness, shoulder shrug (3D neck length) and the
    press-vs-fly classification (3D travel of wrist and elbow) are 3D;
  * heights (elbow vs shoulder) are vertical image travel - true from anywhere;
  * the forward reach of the hand is a fore-aft offset: read off the image with
    the left-right part taken out (``ctx.ahead_cm``), so it is right from the
    side and at an angle; straight from the front it lies on the camera's depth
    axis. The reach-based ROM rules and the end-of-return speed (the hand's
    image speed, which is fore-aft too) are therefore scored from the side and
    oblique views only. The rep signal itself is that reach (cm) - from the front
    it falls back on the 3D depth estimate, enough to count reps.
No rep-angle witness is declared: no angle between three joints changes on both
machines (the elbow only extends on the press; the upper arm keeps its angle to
the trunk and sweeps *horizontally*), and the horizontal sweep seen from the
recommended side view would rest on the depth estimate alone. The reach is
measured between two joints of the same arm, so a shift of the whole body cannot
fake a rep.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.context import UP3
from ..core.rep_segmenter import ECC
from ._common import band, shrug_cm
from ._press import arm_ghost_lines
from .base import BaseExercise

RIGID_RATIO = 1.25     # wrist travel / elbow travel above this = the arm swings as one lever (fly)
UPRIGHT_DEG = 35.0     # forearm within this of vertical at the end of the push = pec-deck pads


def elbow_height(ctx):
    """Elbow height relative to the shoulder joint (cm, - = below)."""
    return ctx.up_cm("shoulder", "elbow")


def elbow_sag(ctx):
    """Elbow drop relative to the start posture (cm, + = lower than at the start)."""
    h = elbow_height(ctx)
    return ctx.baseline(h) - h


def reach_cm(ctx):
    """Forward position of the wrist from the shoulder (cm). Fore-aft offset:
    image-based from the side / at an angle, 3D depth straight from the front."""
    return ctx.ahead_cm("shoulder", "wrist")


def _arm_len_cm(ctx) -> float:
    """Upper arm + forearm (cm): true 3D lengths, p90 image lengths in 2D."""
    def f():
        if ctx.has3d:
            L = (G.nanmedian_safe(ctx.dist_cm("shoulder", "elbow"), np.nan)
                 + G.nanmedian_safe(ctx.dist_cm("elbow", "wrist"), np.nan))
        else:
            L = float(ctx.cm(ctx.seg_len("shoulder", "elbow") + ctx.seg_len("elbow", "wrist")))
        return L if np.isfinite(L) and L > 1e-6 else np.nan
    return ctx.cached(("chest_machine", "arm_len"), f)


def reach_pct(ctx):
    """Forward position of the wrist from the shoulder, % of the arm length."""
    return 100.0 * reach_cm(ctx) / _arm_len_cm(ctx)


def reach_min(ctx, rep):
    v = ctx.series["reach"][rep.start:rep.end]
    v = v[np.isfinite(v)]
    return float(v.min()) if v.size else np.nan


def reach_max(ctx, rep):
    v = ctx.series["reach"][rep.start:rep.end]
    v = v[np.isfinite(v)]
    return float(v.max()) if v.size else np.nan


def reach_speed(ctx):
    """Fore-aft speed of the hand relative to the shoulder (cm / frame, unsigned)."""
    return ctx.cached(("chest_machine", "reach_speed"),
                      lambda: np.abs(np.gradient(G.smooth_1d(reach_cm(ctx), ctx.fps, 0.15))))


def end_speed_ratio(ctx, rep):
    """Hand speed over the last 0.12 s of the return relative to the mean speed
    of the whole return (fore-aft speed of the reach). A braked return ends well
    below its average (< 1); a dropped weight stack is still accelerating when
    it lands (1.5-2)."""
    s, e = rep.phases.get(ECC, (rep.start, rep.start))
    v = reach_speed(ctx)[s:e]
    k = max(1, int(0.12 * ctx.fps))
    if v.size < 2 * k:
        return np.nan
    mean = float(np.nanmean(v))
    return float(np.nanmean(v[-k:]) / mean) if mean > 1e-6 else np.nan


def _at(x, t):
    """Mean of x over frames t-1..t+1 (rows of a (T,2) track or a (T,) series)."""
    a = np.asarray(x)[max(0, t - 1):t + 2]
    return np.nanmean(a, axis=0)


def travel_ratio(ctx) -> float:
    """Median over the reps of (wrist travel) / (elbow travel), both relative
    to the shoulder, between the start and the end of the push (3D distances;
    image distances in 2D). A press translates the forearm (~1.0); a fly swings
    the rigid arm about the shoulder (~ arm length / upper-arm length, 1.5-1.8)."""
    if ctx.has3d:
        sh = ctx.W("shoulder")
        w, e = ctx.W("wrist") - sh, ctx.W("elbow") - sh
    else:
        sh = ctx.P("shoulder")
        w, e = ctx.P("wrist") - sh, ctx.P("elbow") - sh
    out = []
    for r in ctx.reps:
        dw = float(np.linalg.norm(_at(w, r.turn) - _at(w, r.start)))
        de = float(np.linalg.norm(_at(e, r.turn) - _at(e, r.start)))
        if np.isfinite(dw) and np.isfinite(de) and de > 1e-6:
            out.append(dw / de)
    return float(np.median(out)) if out else np.nan


def forearm_upright(ctx) -> float:
    """Median over the reps of the forearm's deviation from vertical at the end of the push (deg)."""
    a = ctx.off_vertical("elbow", "wrist")
    out = [float(_at(a, r.turn)) for r in ctx.reps]
    out = [v for v in out if np.isfinite(v)]
    return float(np.median(out)) if out else np.nan


def is_pec_fly(ctx) -> bool:
    ratio, up = travel_ratio(ctx), forearm_upright(ctx)
    return bool((np.isfinite(ratio) and ratio > RIGID_RATIO) or (np.isfinite(up) and up < UPRIGHT_DEG))


class ChestMachine(BaseExercise):
    key = "chest_machine"

    metric_fns = {
        "shrug": shrug_cm,
        "elbow_h": elbow_height,
        "elbow_sag": elbow_sag,
        "reach": reach_pct,
        "elbow": lambda c: c.angle("shoulder", "elbow", "wrist"),
    }
    feature_fns = {"stretch_fly": reach_min, "stretch_press": reach_min, "squeeze": reach_max,
                   "ecc_slam": end_speed_ratio}
    variant_fns = {"pec_fly": is_pec_fly}

    def excursion(self, ctx):
        return reach_cm(ctx)

    def ghost_lines(self, ctx, ghost, t, progress):
        """Ideal arm. Its sagittal picture (the upper arm is foreshortened while the
        elbows point outward, so it is not a sagittal 2-link chain) is given the
        elbows' flare in 3D and drawn for the current camera position."""
        fly = ctx.variant is not None and ctx.variant.key == "pec_fly"
        p = float(np.clip(progress, 0, 1))
        if ghost.has3d:
            f3 = np.asarray(ctx.fwd3, float)

            def arm(Lu, Lf):      # sagittal (forward, down) offsets -> world axes
                e, w = ideal_arm(fly, p, Lu, Lf, 1.0)
                return e[0] * f3 - e[1] * UP3, (w[0] - e[0]) * f3 - (w[1] - e[1]) * UP3
            return arm_ghost_lines(ctx, ghost, t, arm, ideal_fore_out(fly, p))
        if ctx.view not in ("side", "oblique"):
            return None
        sh, hip = ctx.P("shoulder")[t], ctx.P("hip")[t]
        if not (np.isfinite(sh).all() and np.isfinite(hip).all()):
            return None
        Lu, Lf = ctx.seg_len("shoulder", "elbow"), ctx.seg_len("elbow", "wrist")
        elbow, wrist = ideal_arm(fly, p, Lu, Lf, ctx.facing)
        return [(hip, sh), (sh, sh + elbow), (sh + elbow, sh + wrist)]

    def detect(self, f):
        # seated upright, hands travel fore-aft at chest height and dwell close
        # to the body (a seated row dwells with the arms long)
        return (band(f.thigh_incl, 55, None, 25) * band(f.trunk_incl, None, 30, 15)
                * band(f.wrist_rel_x_rng, 0.5, None, 0.2) * band(f.wrist_rel_y_rng, None, 0.3, 0.2)
                * band(f.wrist_over_shoulder, None, 0.1, 0.2) * band(f.wrist_below_hip, None, 0.05, 0.1)
                * band(f.wrist_ahead, None, 0.75, 0.3) * band(f.hip_motion, None, 0.1, 0.1)
                * band(f.shoulder_motion, None, 0.15, 0.15))


def ideal_fore_out(fly: bool, p: float) -> float:
    """Side to which the forearm of the ideal arm leaves the sagittal plane of the
    elbow (+1 outward, -1 inward): the fly arm points out to the side at the start
    and folds in past straight ahead; the press ends with the hands a little
    wider than the elbows (handles outside the shoulders)."""
    if fly:
        return float(np.sign(np.cos(np.radians(-8.0 + 83.0 * p + 20.0))))
    return 1.0


def ideal_arm(fly: bool, p: float, Lu: float, Lf: float, facing: float):
    """(elbow, wrist) offsets from the shoulder (px; x toward ``facing``, y down)
    of the ideal arm at rep progress p (0 = hands back, 1 = end of the push), in
    the sagittal picture."""
    if fly:
        # rigid, slightly bent arm swinging from beside the body to straight ahead
        a = np.radians(-8.0 + 83.0 * p)
        elbow = np.array([facing * Lu * np.sin(a), 0.18 * Lu])
        wrist = elbow + np.array([facing * Lf * np.sin(a + np.radians(20.0)), -0.08 * Lf])
        return elbow, wrist
    # press: hands move straight ahead at chest height, forearm level behind
    # the handle, arm almost straight at the end
    drop = 0.45 * Lu
    w0 = np.array([facing * 0.2 * (Lu + Lf), drop])
    e0 = w0 - np.array([facing * Lf, 0.0])
    reach = 0.985 * (Lu + Lf)
    w1 = np.array([facing * np.sqrt(max(reach * reach - drop * drop, 0.0)), drop])
    e1 = w1 * (Lu / max(reach, 1e-9)) + np.array([0.0, 0.05 * Lu])
    return e0 + (e1 - e0) * p, w0 + (w1 - w0) * p
