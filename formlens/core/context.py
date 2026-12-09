"""Analysis context: convenient, cached access to joints/angles for plugins."""
from __future__ import annotations

from typing import Callable, Optional

import numpy as np

from . import geometry as G
from .calibrator import Calibration
from .contour import LumbarROI, lumbar_curvature_deg
from .landmarks import PAIRED, PoseSequence, lm
from .pose_tracker import estimate_facing

KEY_JOINTS = ("shoulder", "elbow", "wrist", "hip", "knee", "ankle")
# joints on the trunk / head line: a segment between two of them is measured
# between the left-right mid-points (the trunk axis), not along one flank
AXIAL = frozenset({"ear", "eye", "mouth", "shoulder", "hip"})
UP3 = np.array([0.0, -1.0, 0.0])          # world axes: x right, y down, z away from the camera
SIDE_MAX_DEG, OBLIQUE_MAX_DEG = 25.0, 55.0


def world_ok(seq: PoseSequence) -> bool:
    """True when metric 3D world landmarks are usable for this clip."""
    w = seq.world
    if w is None or w.ndim != 3 or w.shape[-1] != 3:
        return False
    core = w[:, [11, 12, 23, 24]]
    ok = np.isfinite(core).all(axis=(1, 2))
    if ok.mean() < 0.5:
        return False
    # hip centred and not degenerate (all zeros / a flat copy of the image)
    return bool(np.nanmedian(np.linalg.norm(core[ok, 0] - core[ok, 2], axis=-1)) > 0.05)


def stable_frame_mask(seq: PoseSequence, min_vis: float = 0.5) -> np.ndarray:
    """Boolean mask (T,) of reliable non-walk-in frames.

    Excludes low-visibility / imputed core frames and close-up walk-in/walk-out
    frames (where apparent body scale jumps >1.35x above the clip's working
    distance p35). On stationary clips this keeps all valid frames.
    """
    T = seq.T
    if T == 0:
        return np.zeros(0, dtype=bool)
    core = [11, 12, 23, 24]
    vis_ok = ((seq.vis[:, core] >= min_vis) & ~seq.imputed[:, core]).sum(axis=1) >= 2
    if vis_ok.sum() < max(5, int(0.2 * T)):
        vis_ok = np.ones(T, dtype=bool)
    # Estimate per-frame apparent camera scale (px / m with 3D, or trunk px in 2D)
    scales = np.full(T, np.nan, dtype=np.float64)
    has_w = world_ok(seq)
    pairs = ((11, 23), (12, 24), (23, 25), (24, 26), (25, 27), (26, 28))
    if has_w:
        w = seq.world.astype(np.float64)
        vals = []
        for ia, ib in pairs:
            ok = (seq.vis[:, ia] >= min_vis) & (seq.vis[:, ib] >= min_vis)
            lpx = np.linalg.norm(seq.xy[:, ib] - seq.xy[:, ia], axis=1)
            d3 = w[:, ib] - w[:, ia]
            l3 = np.linalg.norm(d3, axis=1)
            lxy = np.hypot(d3[:, 0], d3[:, 1])
            good = ok & np.isfinite(lpx) & np.isfinite(l3) & (lxy > 0.6 * l3) & (lxy > 0.05)
            col = np.full(T, np.nan, dtype=np.float64)
            col[good] = lpx[good] / lxy[good]
            vals.append(col)
        mat = np.vstack(vals)
        any_fin = np.isfinite(mat).any(axis=0)
        if any_fin.any():
            scales[any_fin] = np.nanmedian(mat[:, any_fin], axis=0)
    else:
        lt = np.linalg.norm(seq.xy[:, 11] - seq.xy[:, 23], axis=1)
        rt = np.linalg.norm(seq.xy[:, 12] - seq.xy[:, 24], axis=1)
        mat = np.vstack([lt, rt])
        any_fin = np.isfinite(mat).any(axis=0)
        if any_fin.any():
            scales[any_fin] = np.nanmedian(mat[:, any_fin], axis=0)
    fin = vis_ok & np.isfinite(scales) & (scales > 0)
    if fin.sum() >= 15:
        p35, p90 = np.percentile(scales[fin], [35, 90])
        if p35 > 0 and (p90 / p35) > 1.35:
            kept = vis_ok & (~np.isfinite(scales) | (scales <= 1.25 * p35))
            if kept.sum() >= max(5, int(0.25 * vis_ok.sum())):
                return kept
    return vis_ok


def lateral_axis(seq: PoseSequence) -> np.ndarray | None:
    """Unit vector from the athlete's right to left side (median of the
    shoulder and hip lines on stable frames) in world axes, or None without 3D."""
    if not world_ok(seq):
        return None
    mask = stable_frame_mask(seq)
    w = seq.world[mask].astype(np.float64)
    v = (w[:, 11] - w[:, 12]) + (w[:, 23] - w[:, 24])
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    with np.errstate(invalid="ignore", divide="ignore"):
        v = v / n
    med = np.nanmedian(v, axis=0)
    k = np.linalg.norm(med)
    return med / k if np.isfinite(k) and k > 1e-6 else None


SIDE_LYING_MAX = 0.5    # |lateral x up| below this: the shoulder line is stacked (lying on the side)


def body_axis_horizontal(seq: PoseSequence) -> np.ndarray | None:
    """Horizontal unit vector along the body (median of mid-hip -> mid-shoulder)."""
    mask = stable_frame_mask(seq)
    w = seq.world[mask].astype(np.float64)
    t = np.nanmedian((w[:, 11] + w[:, 12]) / 2 - (w[:, 23] + w[:, 24]) / 2, axis=0)
    f = np.array([t[0], 0.0, t[2]])
    n = np.linalg.norm(f)
    return f / n if np.isfinite(n) and n > 1e-6 else None


def camera_yaw_deg(seq: PoseSequence, lat: np.ndarray | None = None) -> float:
    """Camera position around the athlete from the 3D shoulder / hip lines:
    0 = pure side view ... 90 = straight on (front or back). NaN without 3D.

    Lying on the side the shoulder line is vertical and says nothing about
    where the camera stands; the body's horizontal long axis does: across the
    picture = the camera faces the chest or the back (90), pointing at the
    camera = it stands at the head / feet end (0)."""
    if lat is None:
        lat = lateral_axis(seq)
    if lat is None:
        return float("nan")
    if np.linalg.norm(np.cross(lat, UP3)) < SIDE_LYING_MAX:
        t = body_axis_horizontal(seq)
        if t is not None:
            return float(np.degrees(np.arccos(np.clip(abs(t[2]), 0.0, 1.0))))
    return float(np.degrees(np.arccos(np.clip(abs(lat[2]), 0.0, 1.0))))


def view_from_yaw(yaw: float, frontal: str = "front") -> str:
    if yaw <= SIDE_MAX_DEG:
        return "side"
    return "oblique" if yaw <= OBLIQUE_MAX_DEG else frontal


def detect_view(seq: PoseSequence) -> str:
    """'side' | 'oblique' | 'front' | 'back'.

    With 3D world landmarks: from the camera yaw (shoulder / hip lines), front
    vs back from which side of the screen the athlete's left is on. Fallback
    (2D only): shoulder width vs trunk length - side < 0.3, oblique 0.3-0.55."""
    lat = lateral_axis(seq)
    if lat is not None:
        yaw = camera_yaw_deg(seq, lat)
        if abs(lat[0]) > 0.2:
            frontal = "front" if lat[0] > 0 else "back"
        else:                              # lying on the side: left / right stacked vertically
            frontal = "front" if np.nanmedian(seq.vis[:, 0]) >= 0.5 else "back"
        return view_from_yaw(yaw, frontal)
    mask = stable_frame_mask(seq)
    ls, rs = seq.point("shoulder", "left")[mask], seq.point("shoulder", "right")[mask]
    lh, rh = seq.point("hip", "left")[mask], seq.point("hip", "right")[mask]
    width = np.nanmedian(G.dist(ls, rs))
    trunk = np.nanmedian(np.r_[G.dist(ls, lh), G.dist(rs, rh)])
    if not np.isfinite(width) or not np.isfinite(trunk) or trunk <= 0:
        return "side"
    r = width / trunk
    if r < 0.3:
        return "side"
    if r < 0.55:
        return "oblique"
    face_vis = np.nanmedian(seq.vis[mask, 0])
    return "front" if face_vis >= 0.5 else "back"


def choose_side(seq: PoseSequence) -> str:
    """Side nearer the camera (more reliable landmarks)."""
    mask = stable_frame_mask(seq)
    li = [PAIRED[j][0] for j in KEY_JOINTS]
    ri = [PAIRED[j][1] for j in KEY_JOINTS]
    if seq.world is not None and np.isfinite(seq.world[mask][..., 2]).any():
        zl = np.nanmedian(seq.world[mask][:, li, 2])
        zr = np.nanmedian(seq.world[mask][:, ri, 2])
        if np.isfinite(zl) and np.isfinite(zr) and abs(zl - zr) > 0.02:
            return "left" if zl < zr else "right"
    vl = np.nanmean(seq.vis[mask][:, li]) - np.mean(seq.imputed[mask][:, li])
    vr = np.nanmean(seq.vis[mask][:, ri]) - np.mean(seq.imputed[mask][:, ri])
    return "left" if vl >= vr else "right"


class Context:
    """Everything an exercise plugin needs, with per-frame arrays (T, ...)."""

    def __init__(self, seq: PoseSequence, calib: Calibration, side: str | None = None,
                 view: str | None = None):
        self.seq = seq
        self.calib = calib
        self.fps = float(seq.fps)
        self.T = seq.T
        self.view = view or detect_view(seq)
        self.side = side or choose_side(seq)
        mask = stable_frame_mask(seq)
        use_meta_facing = seq.meta.get("facing") and bool(mask.all())
        self.facing = float(seq.meta["facing"] if use_meta_facing else estimate_facing(seq.xy[mask]))
        self._cache: dict = {}
        self._init_3d()
        # filled by the pipeline
        self.seg = None        # rep segmentation
        self.hold = None       # isometric segmentation
        self.series: dict = {}
        self.variant = None

    # ---- points ------------------------------------------------------
    @property
    def other_side(self) -> str:
        return "right" if self.side == "left" else "left"

    def P(self, name: str, side: str | None = None) -> np.ndarray:
        if name == "midfoot":
            return self.midfoot(side)
        if name.startswith("mid_") and name[4:] in PAIRED:
            return self.mid(name[4:])
        if name in PAIRED:
            return self.seq.xy[:, lm(name, side or self.side)].astype(np.float64)
        return self.seq.xy[:, lm(name)].astype(np.float64)

    def mid(self, name: str) -> np.ndarray:
        return 0.5 * (self.P(name, "left") + self.P(name, "right"))

    def midfoot(self, side: str | None = None) -> np.ndarray:
        return 0.5 * (self.P("heel", side) + self.P("foot_index", side))

    # ---- 3D (world landmarks) ----------------------------------------
    def _init_3d(self) -> None:
        """Body axes from the metric world landmarks (clip level)."""
        seq = self.seq
        self.lat3 = lateral_axis(seq)
        self.has3d = self.lat3 is not None
        self.yaw_deg = float("nan")
        self.fwd3 = None
        self.px_per_m = float("nan")
        if not self.has3d:
            return
        self._w = seq.world.astype(np.float64)
        lat = self.lat3
        self.yaw_deg = camera_yaw_deg(seq, lat)
        # horizontal axis of the sagittal plane ("forward"): for an upright or a
        # supine / prone body it is perpendicular to the shoulder line ...
        f0 = np.cross(lat, UP3)
        n = np.linalg.norm(f0)
        if n < SIDE_LYING_MAX:
            # ... lying on the side (shoulder line vertical) the body moves in the
            # vertical plane through its long axis instead
            t = np.nanmedian(self.vec3("hip", "shoulder"), axis=0)
            f0 = np.array([t[0], 0.0, t[2]])
            n = np.linalg.norm(f0)
            f0 = f0 / n if n > 1e-6 else np.array([1.0, 0.0, 0.0])
        else:
            f0 = f0 / n
        # when that axis shows in the image, "which way the athlete faces" is read
        # off the picture (nose vs ears) - robust even if the model swaps left / right
        if abs(f0[0]) >= 0.3 and f0[0] * self.facing < 0:
            f0 = -f0
        self.fwd3 = f0
        # image scale of the world landmarks: segments that are not foreshortened
        r = []
        for a, b in (("shoulder", "hip"), ("hip", "knee"), ("knee", "ankle"),
                     ("shoulder", "elbow"), ("elbow", "wrist")):
            for s in ("left", "right"):
                d3 = self._w[:, lm(b, s)] - self._w[:, lm(a, s)]
                l3, lxy = np.linalg.norm(d3, axis=-1), np.linalg.norm(d3[:, :2], axis=-1)
                lpx = G.dist(self.P(a, s), self.P(b, s))
                ok = (lxy > 0.7 * l3) & (lxy > 0.05) & np.isfinite(lpx)
                r.append(lpx[ok] / lxy[ok])
        r = np.concatenate(r) if r else np.array([])
        self.px_per_m = G.nanmedian_safe(r, self.calib.px_per_cm * 100.0)

    def W(self, name: str, side: str | None = None) -> np.ndarray:
        """World (3D, metres) position of a joint, (T, 3)."""
        if name == "midfoot":
            return 0.5 * (self.W("heel", side) + self.W("foot_index", side))
        if name.startswith("mid_") and name[4:] in PAIRED:
            return 0.5 * (self.W(name[4:], "left") + self.W(name[4:], "right"))
        if name in PAIRED:
            return self._w[:, lm(name, side or self.side)]
        return self._w[:, lm(name)]

    def vec3(self, a: str, b: str, side: str | None = None) -> np.ndarray:
        """3D segment a->b (T, 3). Two trunk / head joints span the trunk axis
        (left-right mid-points); limb segments stay on their own side."""
        if a in AXIAL and b in AXIAL:
            return self.W("mid_" + b) - self.W("mid_" + a)
        return self.W(b, side) - self.W(a, side)

    @staticmethod
    def _angle3(v1: np.ndarray, v2: np.ndarray) -> np.ndarray:
        n = np.linalg.norm(v1, axis=-1) * np.linalg.norm(v2, axis=-1)
        with np.errstate(invalid="ignore", divide="ignore"):
            cos = np.sum(v1 * v2, axis=-1) / n
        return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))

    def anterior3(self) -> np.ndarray:
        """Unit vector pointing out of the athlete's chest, per frame (T, 3):
        normal to the trunk axis within the sagittal plane, signed by the face."""
        def _f():
            t = self.vec3("hip", "shoulder")
            a = np.cross(np.broadcast_to(self.lat3, t.shape), t)
            n = np.linalg.norm(a, axis=-1, keepdims=True)
            with np.errstate(invalid="ignore", divide="ignore"):
                a = a / n
            face = self.W("nose") - self.W("mid_ear")
            s = G.nanmedian_safe(np.sum(face * a, axis=-1), 0.0)
            if abs(s) < 1e-4:                      # fallback: toes point forward
                toe = self.W("mid_foot_index") - self.W("mid_heel")
                s = G.nanmedian_safe(np.sum(toe * a, axis=-1), 1.0)
            return a if s >= 0 else -a
        return self.cached("anterior3", _f)

    # ---- scalar series ----------------------------------------------
    def angle(self, a: str, b: str, c: str, side: str | None = None) -> np.ndarray:
        """Joint angle ABC (deg, 0..180): dot product of the 3D segments b->a
        and b->c from the world landmarks (2D image angle without them)."""
        if self.has3d:
            return self._angle3(self.vec3(b, a, side), self.vec3(b, c, side))
        return G.joint_angle(self.P(a, side), self.P(b, side), self.P(c, side))

    def incline(self, a: str, b: str, side: str | None = None) -> np.ndarray:
        """Segment a->b from vertical-up within the sagittal plane, signed
        (+ toward where the athlete faces). 3D when available, so the value does
        not depend on where the camera stands."""
        if self.has3d:
            v = self.vec3(a, b, side)
            return np.degrees(np.arctan2(v @ self.fwd3, v @ UP3))
        return G.incline_from_vertical(self.P(a, side), self.P(b, side), self.facing)

    def from_down(self, a: str, b: str, side: str | None = None) -> np.ndarray:
        """Segment a->b from straight down within the sagittal plane, signed (+ forward)."""
        if self.has3d:
            v = self.vec3(a, b, side)
            return np.degrees(np.arctan2(v @ self.fwd3, -(v @ UP3)))
        d = self.P(b, side) - self.P(a, side)
        return np.degrees(np.arctan2(d[:, 0] * self.facing, d[:, 1]))

    def off_vertical(self, a: str, b: str, side: str | None = None) -> np.ndarray:
        """Unsigned deviation of segment a->b from the vertical (deg, 0..90)."""
        if self.has3d:
            v = self.vec3(a, b, side)
            with np.errstate(invalid="ignore", divide="ignore"):
                c = np.abs(v @ UP3) / np.linalg.norm(v, axis=-1)
            return np.degrees(np.arccos(np.clip(c, 0.0, 1.0)))
        d = self.P(b, side) - self.P(a, side)
        return np.degrees(np.arctan2(np.abs(d[:, 0]), np.abs(d[:, 1])))

    def elevation(self, a: str, b: str, side: str | None = None) -> np.ndarray:
        """Segment a->b above the horizontal (deg, -90..90; + = b higher than a),
        whatever its compass direction: thigh below parallel, forearm level, ..."""
        if self.has3d:
            v = self.vec3(a, b, side)
            up = v @ UP3
            hor = np.sqrt(np.maximum(np.sum(v * v, axis=-1) - up * up, 0.0))
            return np.degrees(np.arctan2(up, hor + 1e-9))
        d = self.P(b, side) - self.P(a, side)
        return np.degrees(np.arctan2(-d[:, 1], np.abs(d[:, 0]) + 1e-6))

    def angle_between(self, a: str, b: str, c: str, d: str, side: str | None = None) -> np.ndarray:
        """Angle between the segments a->b and c->d (deg, 0..180), 3D when available."""
        if self.has3d:
            return self._angle3(self.vec3(a, b, side), self.vec3(c, d, side))
        v1, v2 = self.P(b, side) - self.P(a, side), self.P(d, side) - self.P(c, side)
        n = np.linalg.norm(v1, axis=-1) * np.linalg.norm(v2, axis=-1)
        with np.errstate(invalid="ignore", divide="ignore"):
            cos = np.sum(v1 * v2, axis=-1) / n
        return np.degrees(np.arccos(np.clip(cos, -1.0, 1.0)))

    def up_cm(self, a: str, b: str, side: str | None = None) -> np.ndarray:
        """Height of joint b above joint a in cm (image y: the vertical is seen
        true to scale from every camera position around the athlete)."""
        return self.dy_cm(self.P(a, side), self.P(b, side))

    def dist_cm(self, a: str, b: str, side: str | None = None) -> np.ndarray:
        """Distance between two joints in cm (3D when available)."""
        if self.has3d:
            return self.m_to_cm(np.linalg.norm(self.vec3(a, b, side), axis=-1))
        return self.cm(G.dist(self.P(a, side), self.P(b, side)))

    def m_to_cm(self, metres) -> np.ndarray:
        """World-landmark metres -> cm on the same scale as the image calibration."""
        return np.asarray(metres, dtype=np.float64) * self.px_per_m / self.calib.px_per_cm

    def line_dev(self, a: str, b: str, c: str, side: str | None = None) -> np.ndarray:
        """Deviation of b from the straight a-c line (deg): + = b sags toward
        the front of the body, - = b rises toward the back."""
        if self.has3d:
            v1, v2 = self.vec3(b, a, side), self.vec3(b, c, side)
            dev = 180.0 - self._angle3(v1, v2)
            d = v2 - v1
            t = np.clip(np.sum(-v1 * d, -1) / np.maximum(np.sum(d * d, -1), 1e-12), 0, 1)
            proj = v1 + d * t[:, None]             # foot of b on the a-c line, relative to b
            s = np.sign(np.sum(-proj * -self.anterior3(), -1))
        else:
            pa, pb, pc = self.P(a, side), self.P(b, side), self.P(c, side)
            dev = 180.0 - G.joint_angle(pa, pb, pc)
            t = np.clip(np.sum((pb - pa) * (pc - pa), -1) / np.maximum(np.sum((pc - pa) ** 2, -1), 1e-9), 0, 1)
            proj = pa + (pc - pa) * t[:, None]
            s = np.sign(np.sum((pb - proj) * self.back_normal(side), -1))
        s = np.where(s == 0, 1.0, s)
        return -s * dev

    def ahead_cm(self, a: str, b: str, side: str | None = None) -> np.ndarray:
        """Fore-aft offset of joint b from joint a in cm (+ = toward where the
        athlete faces): bar over the mid-foot, elbow drift, knee over the toes.

        The image shows ``fore-aft * F.x + left-right * L.x`` (F, L = the
        athlete's forward / lateral axes): the offset is read off the image and
        the left-right part - known from the 3D landmarks - is taken out. Side-on
        (L.x = 0) this is exactly the image measurement; at an angle it removes
        the bias a plain 2D reading would have (several cm at 20-45 deg). From the
        front / back the fore-aft axis is the camera's depth axis: metrics built
        on this are declared ``views: ["side", "oblique"]`` and skipped there."""
        img = self.cm(self.P(b, side)[:, 0] - self.P(a, side)[:, 0])
        if not self.has3d:
            return img * self.facing
        d = self.W(b, side) - self.W(a, side)
        fx = self.fwd3[0]
        if abs(fx) < 0.35:                 # nearly head-on: only the depth estimate is left
            return self.m_to_cm(d @ self.fwd3)
        return (img - self.m_to_cm(d @ self.lat3) * self.lat3[0]) / fx

    def lateral_cm(self, a: str, b: str, side_a: str | None = None, side_b: str | None = None) -> np.ndarray:
        """Left-right offset of b from a in cm (+ = toward the athlete's left),
        from the 3D landmarks; image x from the front / back without them."""
        if self.has3d:
            return self.m_to_cm((self.W(b, side_b) - self.W(a, side_a)) @ self.lat3)
        sgn = -1.0 if self.view == "back" else 1.0
        return sgn * self.cm(self.P(b, side_b)[:, 0] - self.P(a, side_a)[:, 0])

    @property
    def view_mode(self) -> str:
        """Camera position class used for the HUD label: side | oblique | front | back."""
        return self.view

    def cm(self, px) -> np.ndarray:
        return self.calib.cm(px)

    def dx_cm(self, a, b) -> np.ndarray:
        """Horizontal offset b - a in cm, positive toward facing direction."""
        return self.cm((np.asarray(b)[:, 0] - np.asarray(a)[:, 0]) * self.facing)

    def dy_cm(self, a, b) -> np.ndarray:
        """Vertical offset in cm, positive when b is *above* a."""
        return self.cm(np.asarray(a)[:, 1] - np.asarray(b)[:, 1])

    def seg_len(self, a: str, b: str, side: str | None = None) -> float:
        k = ("len", a, b, side or self.side)
        if k not in self._cache:
            self._cache[k] = G.nanpercentile_safe(G.dist(self.P(a, side), self.P(b, side)), 90, 1.0)
        return self._cache[k]

    def trunk_len(self) -> float:
        return self.seg_len("hip", "shoulder")

    def smooth(self, x: np.ndarray, window_s: float = 0.2) -> np.ndarray:
        return G.smooth_1d(x, self.fps, window_s)

    def cached(self, key, fn: Callable[[], np.ndarray]) -> np.ndarray:
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    # ---- body orientation ------------------------------------------
    def back_normal(self, side: str | None = None) -> np.ndarray:
        """Unit normal to the trunk pointing to the athlete's back (T,2).
        Determined once per clip from where the face points."""
        def _f():
            hip, sh = self.P("hip", side), self.P("shoulder", side)
            u = G.unit(sh - hip)
            n = G.perp(u)
            face = self.P("nose") - self.P("ear", side)
            s = G.nanmedian_safe(np.sum(face * n, axis=-1), 0.0)
            if abs(s) < 1e-6:  # fallback: toes point forward
                toe = self.P("foot_index", side) - self.P("heel", side)
                s = G.nanmedian_safe(np.sum(toe * n, axis=-1), 1.0)
            return -n if s > 0 else n
        return self.cached(("back_normal", side or self.side), _f)

    def offset_from_trunk(self, point: str, side: str | None = None) -> np.ndarray:
        """Distance (cm) of a joint from the hip-shoulder line, + = posterior."""
        if self.has3d:
            v = self.W(point, side) - self.W("shoulder", side)
            return self.m_to_cm(np.sum(v * -self.anterior3(), axis=-1))
        sh = self.P("shoulder", side)
        n = self.back_normal(side)
        return self.cm(np.sum((self.P(point, side) - sh) * n, axis=-1))

    # ---- contour (segmentation mask) ------------------------------------
    def lumbar_curve(self, roi: LumbarROI = LumbarROI(), side: str | None = None) -> np.ndarray:
        key = ("lumbar", roi.s_range, roi.depth, roi.n_rays, side or self.side)

        def _f():
            out = np.full(self.T, np.nan)
            pts = [None] * self.T
            if self.seq.masks is None:
                self._cache[key + ("pts",)] = pts
                return out
            hip, sh, nb = self.P("hip", side), self.P("shoulder", side), self.back_normal(side)
            rad = 0.16 * self.trunk_len()   # ~ arm thickness
            arms = [(self.P(a, s_), self.P(b, s_)) for s_ in ("left", "right")
                    for a, b in (("shoulder", "elbow"), ("elbow", "wrist"))]
            for t in range(self.T):
                m = self.seq.mask_at(t)
                if m is None or m.max() < 128:
                    continue
                excl = [(a[t], b[t], rad) for a, b in arms]
                out[t], pts[t] = lumbar_curvature_deg(m, self.seq.mask_scale, hip[t], sh[t],
                                                       nb[t], roi, excl)
            self._cache[key + ("pts",)] = pts
            if np.isfinite(out).sum() > 5:
                ok = np.isfinite(out)
                sm = G.smooth_1d(out, self.fps, 0.3)
                sm[~ok] = np.nan
                out = sm
            return out
        return self.cached(key, _f)

    def lumbar_points(self, t: int, roi: LumbarROI = LumbarROI(), side: str | None = None):
        key = ("lumbar", roi.s_range, roi.depth, roi.n_rays, side or self.side)
        self.lumbar_curve(roi, side)
        pts = self._cache.get(key + ("pts",))
        return None if pts is None else pts[t]

    # ---- reps / baselines -------------------------------------------
    def baseline_frames(self) -> np.ndarray:
        """Frames representing the athlete's start posture."""
        frames = []
        if self.seg is not None and self.seg.reps:
            for r in self.seg.reps:
                frames += list(range(max(0, r.start - 3), min(self.T, r.start + 2)))
        elif self.hold is not None and self.hold.found:
            s = self.hold.hold_start
            frames = list(range(s, min(self.T, s + int(2 * self.fps))))
        if not frames:
            frames = list(range(0, max(1, self.T // 10)))
        return np.asarray(frames)

    def baseline(self, x: np.ndarray) -> float:
        return G.nanmedian_safe(np.asarray(x)[self.baseline_frames()], G.nanmedian_safe(x, 0.0))

    def relative_to_baseline(self, x: np.ndarray) -> np.ndarray:
        return np.asarray(x) - self.baseline(x)

    @property
    def reps(self) -> list:
        return [] if self.seg is None else self.seg.reps

    def phase_at(self, t: int) -> str:
        if self.seg is not None:
            return str(self.seg.phase[t])
        if self.hold is not None:
            return str(self.hold.phase[t])
        return "HOLD"
