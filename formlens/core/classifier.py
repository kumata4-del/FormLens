"""Automatic exercise recognition.

A generic feature vector (posture + motion statistics) is computed and every
registered exercise rates its plausibility via ``detect(features)``.

Camera position: the features describe the picture, and every ``detect`` was
written for the picture of its own recommended camera position. With 3D world
landmarks the clip is therefore re-projected for a *virtual camera* at that
position (``virtual_context``) whenever it was filmed from somewhere else, so
a squat filmed from the front is still judged as the side-view squat it is.
Without 3D the features of the actual picture are used for every exercise.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from . import geometry as G
from .context import SIDE_LYING_MAX, UP3, Context
from .landmarks import PoseSequence, lm


def band(x: float, lo: float | None = None, hi: float | None = None, soft: float = 10.0) -> float:
    """1 inside [lo, hi], linearly falling to 0 at ``soft`` outside."""
    if x is None or not np.isfinite(x):
        return 0.5
    d = 0.0
    if lo is not None and x < lo:
        d = lo - x
    elif hi is not None and x > hi:
        d = x - hi
    return float(max(0.0, 1.0 - d / soft))


def _rng(x) -> float:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    return float(np.percentile(x, 92) - np.percentile(x, 8)) if x.size else np.nan


def _med(x) -> float:
    return G.nanmedian_safe(x)


def _frac(b) -> float:
    b = np.asarray(b)
    return float(np.mean(b)) if b.size else 0.0


@dataclass
class Features:
    view: str
    trunk_incl: float          # 0 upright .. 90 horizontal
    trunk_incl_rng: float
    face_up: float             # >0 face points up (supine)
    knee_min: float
    knee_med: float
    knee_rng: float
    hip_min: float
    hip_med: float
    hip_rng: float
    thigh_incl: float          # 0 vertical .. 90 horizontal
    elbow_min: float
    elbow_max: float
    elbow_rng: float
    shoulder_max: float        # hip-shoulder-elbow angle
    shoulder_rng: float
    upper_arm_rng: float       # upper-arm inclination range
    wrist_over_head: float     # fraction of frames
    wrist_over_shoulder: float
    wrist_below_hip: float
    wrist_rel_rng: float       # wrist-shoulder distance range / trunk
    wrist_rel_x_rng: float     # horizontal wrist motion rel. shoulder / trunk
    wrist_rel_y_rng: float
    hip_motion: float          # vertical range / trunk
    shoulder_motion: float
    ankle_motion: float
    ankle_height_diff: float   # |L-R ankle height| / shank
    feet_below_hip: float      # (ankle_y - hip_y) / trunk
    arm_abd_rng: float         # frontal arm abduction range (deg)
    arm_abd_max: float
    lr_wrist_corr: float       # correlation of L/R wrist heights
    wrist_down_up: float       # fast-downward / fast-upward wrist speed (>1: pulling down)
    # --- absolute motion ranges (image space, / trunk length) and posture extremes
    trunk_incl_min: float = float("nan")
    trunk_incl_max: float = float("nan")
    elbow_med: float = float("nan")
    hip_x_motion: float = float("nan")       # horizontal ranges
    shoulder_x_motion: float = float("nan")
    knee_x_motion: float = float("nan")
    ankle_x_motion: float = float("nan")
    wrist_x_motion: float = float("nan")
    wrist_y_motion: float = float("nan")     # vertical ranges
    knee_motion: float = float("nan")
    stance_width: float = float("nan")       # |L-R ankle x| / |L-R shoulder x| (frontal views)
    shoulder_below_hip: float = float("nan")  # fraction of frames with the shoulder lower than the hip
    wrist_ahead: float = float("nan")        # median forward offset of the wrist from the shoulder / trunk
    arm_sagittal_frac: float = float("nan")  # 3D: share of the upper-arm travel that is fore-aft
    #   (1 = swings forward / back, 0 = opens sideways); NaN without 3D world landmarks
    shoulder_stack: float = float("nan")     # 3D: 0 = shoulders level, 1 = one above the other (lying on the side)

    def to_dict(self) -> dict:
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def core_window(T: int, fps: float, trim: float = 0.12, min_s: float = 4.0) -> slice:
    """Frames used for classification: drops ``trim`` of the clip at each end
    (set-up / re-racking), only for clips longer than ``min_s`` seconds."""
    if T < min_s * fps:
        return slice(0, T)
    k = int(trim * T)
    return slice(k, T - k)


PLANTED = ("ankle", "knee", "wrist")     # joints that may carry the body, in order of preference
PLANTED_MAX = 0.08                       # image travel (of the trunk length) below which a joint counts as planted


def _true_len_px(ctx: Context, a: str, b: str) -> float:
    """Segment length on the image scale: the 3D length when available (a trunk
    pointing at the camera is not measured short), else the 2D near-max."""
    if ctx.has3d and np.isfinite(ctx.px_per_m):
        v = [G.nanmedian_safe(np.linalg.norm(ctx.W(a, s) - ctx.W(b, s), axis=-1), np.nan) for s in ("left", "right")]
        if np.isfinite(v).any():
            return float(np.nanmax(v) * ctx.px_per_m)
    return float(ctx.seg_len(a, b))


EXACT_VIEW_DEG = 10.0     # camera within this of a recommended position: the picture is used as it is


def canonical_views(camera_angle, view: str, yaw_deg: float = float("nan")) -> list:
    """Camera positions an exercise is classified from: None (= the actual
    picture) when the camera stands at one of the recommended positions, else
    every recommended position as a virtual camera (the best match counts).
    An oblique picture is never canonical."""
    rec = [v for v in camera_angle if v != "oblique"] or ["side"]
    if view in rec:
        off = yaw_deg if view == "side" else 90.0 - yaw_deg
        if not np.isfinite(off) or off <= EXACT_VIEW_DEG:
            return [None]
    return rec


def virtual_context(ctx: Context, target: str) -> Context:
    """The same clip as a camera at the ``target`` position ("side" | "front" |
    "back") would film it, built from the 3D world landmarks.

    The world landmarks are hip centred: the travel of the body through the
    room is taken from the picture (sideways / vertical) and, along the camera
    axis, from the joint that carries the body (feet, knees or hands that stay
    put in the picture are taken not to move in depth either)."""
    seq, lat, fwd = ctx.seq, ctx.lat3, ctx.fwd3
    if np.linalg.norm(np.cross(lat, UP3)) < SIDE_LYING_MAX:      # lying on the side
        across = np.cross(fwd, UP3)
        ex = fwd if target in ("front", "back") else across / np.linalg.norm(across)
        if ex[0] < 0:
            ex = -ex                    # keep the left-right sense of the actual picture
    else:
        h = np.array([lat[0], 0.0, lat[2]])
        h /= np.linalg.norm(h)
        ex = {"side": fwd, "front": h, "back": -h}[target]
    ey = np.array([0.0, 1.0, 0.0])
    R = np.stack([ex, ey, np.cross(ex, ey)])
    k = ctx.px_per_m
    w = ctx._w
    root = ctx.mid("hip").astype(np.float64)                     # image track of the world origin
    # depth travel of the origin: the planted joint keeps its depth
    L = max(_true_len_px(ctx, "hip", "shoulder"), 1.0)
    tz, best = np.zeros(ctx.T), None
    for name in PLANTED:
        for side in ("left", "right"):
            p = ctx.P(name, side)
            rng = max(_rng(p[:, 0]), _rng(p[:, 1])) / L
            if np.isfinite(rng) and rng <= PLANTED_MAX and (best is None or rng < best[0]):
                best = (rng, lm(name, side))
        if best is not None:
            break
    if best is not None:
        z = w[:, best[1], 2]
        tz = -(z - np.nanmedian(z))
        tz = np.where(np.isfinite(tz), tz, 0.0)
    x0 = np.nanmedian(root[:, 0])
    t = np.stack([(root[:, 0] - x0) / k, np.zeros(ctx.T), tz], axis=1)      # origin travel, camera axes (m)
    p3 = (w + t[:, None, :]) @ R.T
    xy = np.empty(seq.xy.shape, np.float64)
    xy[..., 0] = x0 + p3[..., 0] * k
    xy[..., 1] = root[:, 1:2] + p3[..., 1] * k
    seq2 = PoseSequence(xy=xy, vis=seq.vis, fps=seq.fps, width=seq.width, height=seq.height,
                        world=(w @ R.T).astype(np.float32), imputed=seq.imputed,
                        meta={"source": f"virtual:{target}"})
    return Context(seq2, ctx.calib, view=target)


def _arm_sagittal_frac(ctx: Context, c: slice) -> float:
    if not ctx.has3d:
        return float("nan")
    out = []
    for s in ("left", "right"):
        v = ctx.W("elbow", s)[c] - ctx.W("shoulder", s)[c]
        with np.errstate(invalid="ignore", divide="ignore"):
            u = v / np.linalg.norm(v, axis=-1, keepdims=True)
        rf, rl = _rng(u @ ctx.fwd3), _rng(u @ ctx.lat3)
        if np.isfinite(rf) and np.isfinite(rl) and rf + rl > 0.15:
            out.append(rf / (rf + rl))
    return float(np.mean(out)) if out else float("nan")


def plane(x: float, lo: float | None = None, hi: float | None = None, soft: float = 0.25) -> float:
    """``band`` for the 3D plane-of-motion features: no opinion (1) without 3D."""
    return 1.0 if x is None or not np.isfinite(x) else band(x, lo, hi, soft)


def compute_features(ctx: Context) -> Features:
    # normalised by the trunk as the picture shows it: the detectors were written
    # for the picture of their own camera position, which the virtual camera recreates
    L = max(ctx.trunk_len(), 1.0)
    P = ctx.P
    trunk = np.abs(ctx.incline("hip", "shoulder"))
    thigh = np.abs(ctx.incline("hip", "knee"))
    thigh = np.where(thigh > 90, 180 - thigh, thigh)
    knee = ctx.angle("hip", "knee", "ankle")
    hip = ctx.angle("shoulder", "hip", "knee")
    elbow = ctx.angle("shoulder", "elbow", "wrist")
    shoulder = ctx.angle("hip", "shoulder", "elbow")
    d_ua = P("elbow") - P("shoulder")
    ua = np.degrees(np.arctan2(d_ua[:, 0] * ctx.facing, d_ua[:, 1]))  # from straight down
    wrist, sh, nose, hp = P("wrist"), P("shoulder"), P("nose"), P("hip")
    rel = wrist - sh
    face = (P("ear")[:, 1] - nose[:, 1]) / L
    shank = max(ctx.seg_len("knee", "ankle"), 1.0)
    la, ra = P("ankle", "left"), P("ankle", "right")
    # frontal abduction: angle between "down along trunk" and upper arm, both sides
    abd = []
    for s in ("left", "right"):
        down = P("hip", s) - P("shoulder", s)
        arm = P("elbow", s) - P("shoulder", s)
        cos = np.sum(down * arm, -1) / (np.linalg.norm(down, axis=-1) * np.linalg.norm(arm, axis=-1) + 1e-9)
        abd.append(np.degrees(np.arccos(np.clip(cos, -1, 1))))
    abd = np.nanmean(np.stack(abd), axis=0)
    ank = P("ankle")
    # classify on the core of the clip: getting into position / re-racking at
    # either end must not inflate the motion ranges (e.g. a short plank clip)
    c = core_window(ctx.T, ctx.fps)
    trunk, thigh, knee, hip, elbow, shoulder, ua = (a[c] for a in (trunk, thigh, knee, hip, elbow, shoulder, ua))
    wrist, sh, nose, hp, rel, face, la, ra, abd, ank = (
        a[c] for a in (wrist, sh, nose, hp, rel, face, la, ra, abd, ank))
    ear = P("ear")[c]
    head_y = np.where(np.isfinite(nose[:, 1]), nose[:, 1], ear[:, 1])
    kn = P("knee")[c]
    sw = np.abs(P("shoulder", "left")[c, 0] - P("shoulder", "right")[c, 0])
    stance = _med(np.abs(la[:, 0] - ra[:, 0]) / np.maximum(sw, 1.0))
    lw, rw = P("wrist", "left")[c, 1], P("wrist", "right")[c, 1]
    with np.errstate(invalid="ignore", divide="ignore"):
        corr = float(np.corrcoef(lw, rw)[0, 1]) if np.std(lw) > 1 and np.std(rw) > 1 else 1.0
    wy = G.smooth_1d(wrist[:, 1], ctx.fps, 0.2)
    vy = np.gradient(wy)
    down = np.percentile(vy[vy > 0], 90) if (vy > 0).sum() > 5 else 0.0
    up = np.percentile(-vy[vy < 0], 90) if (vy < 0).sum() > 5 else 0.0
    return Features(
        view=ctx.view,
        trunk_incl=_med(trunk), trunk_incl_rng=_rng(trunk), face_up=_med(face),
        knee_min=float(np.nanpercentile(knee, 3)), knee_med=_med(knee), knee_rng=_rng(knee),
        hip_min=float(np.nanpercentile(hip, 3)), hip_med=_med(hip), hip_rng=_rng(hip),
        thigh_incl=_med(thigh),
        elbow_min=float(np.nanpercentile(elbow, 3)), elbow_max=float(np.nanpercentile(elbow, 97)),
        elbow_rng=_rng(elbow),
        shoulder_max=float(np.nanpercentile(shoulder, 97)), shoulder_rng=_rng(shoulder),
        upper_arm_rng=_rng(ua),
        wrist_over_head=_frac(wrist[:, 1] < head_y),
        wrist_over_shoulder=_frac(wrist[:, 1] < sh[:, 1]),
        wrist_below_hip=_frac(wrist[:, 1] > hp[:, 1]),
        wrist_rel_rng=_rng(np.linalg.norm(rel, axis=-1)) / L,
        wrist_rel_x_rng=_rng(rel[:, 0]) / L, wrist_rel_y_rng=_rng(rel[:, 1]) / L,
        hip_motion=_rng(hp[:, 1]) / L, shoulder_motion=_rng(sh[:, 1]) / L,
        ankle_motion=_rng(ank[:, 1]) / L,
        ankle_height_diff=abs(_med(la[:, 1] - ra[:, 1])) / shank,
        feet_below_hip=_med(ank[:, 1] - hp[:, 1]) / L,
        arm_abd_rng=_rng(abd), arm_abd_max=float(np.nanpercentile(abd, 97)),
        lr_wrist_corr=corr if np.isfinite(corr) else 1.0,
        wrist_down_up=float(down / up) if up > 1e-6 else 1.0,
        trunk_incl_min=float(np.nanpercentile(trunk, 3)), trunk_incl_max=float(np.nanpercentile(trunk, 97)),
        elbow_med=_med(elbow),
        hip_x_motion=_rng(hp[:, 0]) / L, shoulder_x_motion=_rng(sh[:, 0]) / L,
        knee_x_motion=_rng(kn[:, 0]) / L, ankle_x_motion=_rng(ank[:, 0]) / L,
        wrist_x_motion=_rng(wrist[:, 0]) / L, wrist_y_motion=_rng(wrist[:, 1]) / L,
        knee_motion=_rng(kn[:, 1]) / L, stance_width=stance,
        shoulder_below_hip=_frac(sh[:, 1] > hp[:, 1]),
        wrist_ahead=_med(rel[:, 0] * ctx.facing) / L,
        arm_sagittal_frac=_arm_sagittal_frac(ctx, c),
        shoulder_stack=float(abs(ctx.lat3 @ UP3)) if ctx.has3d else float("nan"),
    )


def detect_exercise(ctx: Context, registry=None) -> tuple[str, list, Features]:
    from ..exercises import REGISTRY
    registry = registry or REGISTRY
    f = compute_features(ctx)
    feats = {None: f}
    scores = []
    for key, cls in registry.items():
        try:
            ex = cls()
            s = 0.0
            for view in (canonical_views(ex.camera_angle, ctx.view, ctx.yaw_deg) if ctx.has3d else [None]):
                if view not in feats:       # filmed from elsewhere: judge from the exercise's own camera position
                    feats[view] = compute_features(virtual_context(ctx, view))
                s = max(s, float(ex.detect(feats[view])))
        except Exception:
            s = 0.0
        scores.append((key, s))
    scores.sort(key=lambda kv: -kv[1])
    return scores[0][0], scores, f
