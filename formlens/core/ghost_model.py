"""Proportional "ghost" skeleton that performs the ideal movement.

Segment lengths are measured from the athlete, so the ghost has the same
proportions. Each exercise describes the ideal posture as absolute segment
inclinations (degrees from straight up, positive toward the facing
direction) at keyframes of rep progress (0 = start position, 1 = turnaround).
The ghost is rebuilt every frame by forward kinematics from a root joint that
is pinned to the athlete's real joint, and it follows the athlete's own rep
timing via the progress signal.
"""
from __future__ import annotations

from collections import deque
from typing import Callable, Optional

import numpy as np

from .geometry import incline_from_vertical, nanpercentile_safe
from .landmarks import PoseSequence, lm

# (from-node, to-node, segment). Orientation is measured from -> to.
GHOST_EDGES = [
    ("ankle", "knee", "shank"),
    ("knee", "hip", "thigh"),
    ("hip", "shoulder", "trunk"),
    ("shoulder", "head", "neck"),
    ("shoulder", "elbow", "upper_arm"),
    ("elbow", "wrist", "forearm"),
    ("ankle", "toe", "foot"),
]
NODE_LANDMARK = {"ankle": "ankle", "knee": "knee", "hip": "hip", "shoulder": "shoulder",
                 "elbow": "elbow", "wrist": "wrist", "head": "ear", "toe": "foot_index"}


def _dir(theta_deg: float, facing: float) -> np.ndarray:
    th = np.radians(theta_deg)
    return np.array([facing * np.sin(th), -np.cos(th)])


def interp_keyframes(keyframes: list, progress: float) -> dict:
    """keyframes: [(progress, {segment: angle}), ...] sorted by progress."""
    if not keyframes:
        return {}
    progress = float(np.clip(progress, 0.0, 1.0))
    if progress <= keyframes[0][0]:
        return dict(keyframes[0][1])
    for (p0, a0), (p1, a1) in zip(keyframes[:-1], keyframes[1:]):
        if p0 <= progress <= p1:
            w = (progress - p0) / max(p1 - p0, 1e-9)
            out = {}
            for k in set(a0) | set(a1):
                if k in a0 and k in a1:
                    out[k] = (1 - w) * a0[k] + w * a1[k]
                else:
                    out[k] = a0.get(k, a1.get(k))
            return out
    return dict(keyframes[-1][1])


class GhostModel:
    """Ideal-movement skeleton with the athlete's own proportions.

    With 3D world landmarks (``ctx.has3d``) the model lives in the athlete's
    sagittal plane and is *projected* into the picture for the current camera
    position: an ideal segment at angle theta points along
    ``sin(theta) * forward + cos(theta) * up`` in the world, keeps the athlete's
    own left-right splay, and is drawn through the image axes. Side-on this is
    the classic profile ghost; from the front the same movement shows as the
    joints travelling up and down (no sideways ghost over a frontal athlete).
    Without 3D it is the 2D profile model (valid from the side only).
    """

    def __init__(self, seq: PoseSequence, side: str, facing: float, root: str = "ankle", ctx=None):
        self.seq = seq
        self.side = side
        self.facing = facing
        self.root = root
        self.ctx = ctx
        self.has3d = bool(ctx is not None and getattr(ctx, "has3d", False))
        self.view = getattr(ctx, "view", "side")
        self._len = {s_: self._measure(s_) for s_ in ("left", "right")}
        self.lengths = self._len[side]
        adj: dict[str, list] = {}
        for a, b, s in GHOST_EDGES:
            adj.setdefault(a, []).append((b, s, +1))
            adj.setdefault(b, []).append((a, s, -1))
        self.adj = adj

    @property
    def both_sides(self) -> bool:
        """Draw the left and the right chain (any view but the pure side view)."""
        return self.has3d and self.view != "side"

    def _p(self, node: str, t: int, side: str | None = None) -> np.ndarray:
        return self.seq.xy[t, lm(NODE_LANDMARK[node], side or self.side)].astype(np.float64)

    def _measure(self, side: str) -> dict:
        out = {}
        for a, b, seg in GHOST_EDGES:
            ia, ib = lm(NODE_LANDMARK[a], side), lm(NODE_LANDMARK[b], side)
            if self.has3d:      # true (not foreshortened) length, on the image scale
                L = np.linalg.norm(self.ctx._w[:, ia] - self.ctx._w[:, ib], axis=1) * self.ctx.px_per_m
                out[seg] = nanpercentile_safe(L, 50, 0.0)
            else:
                L = np.linalg.norm(self.seq.xy[:, ia] - self.seq.xy[:, ib], axis=1)
                out[seg] = nanpercentile_safe(L, 90, 0.0)
        return out

    def actual_angles(self, t: int, side: str | None = None) -> dict:
        """Sagittal inclination of every segment as the athlete holds it now."""
        out = {}
        side = side or self.side
        for a, b, seg in GHOST_EDGES:
            if self.has3d:
                w = self.ctx._w[t]
                v = w[lm(NODE_LANDMARK[b], side)] - w[lm(NODE_LANDMARK[a], side)]
                out[seg] = float(np.degrees(np.arctan2(v @ self.ctx.fwd3, -v[1])))
            else:
                out[seg] = float(incline_from_vertical(self._p(a, t, side), self._p(b, t, side), self.facing))
        return out

    def seg_vec(self, seg: str, theta_deg: float, t: int, side: str | None = None) -> np.ndarray:
        """Image vector (px) of segment ``seg`` held at sagittal angle theta."""
        side = side or self.side
        th = np.radians(theta_deg)
        L = self._len[side][seg]
        if not self.has3d:
            return _dir(theta_deg, self.facing) * L
        a, b = next((a, b) for a, b, s in GHOST_EDGES if s == seg)
        w = self.ctx._w[t]
        u = w[lm(NODE_LANDMARK[b], side)] - w[lm(NODE_LANDMARK[a], side)]
        n = np.linalg.norm(u)
        lat = self.ctx.lat3
        ul = float(np.clip(u @ lat / n, -0.9, 0.9)) if np.isfinite(n) and n > 1e-6 else 0.0
        k = np.sqrt(1.0 - ul * ul)
        f = self.ctx.fwd3
        # world direction k*(sin*F + cos*UP) + ul*LAT, seen through the image axes
        # (world x = image x, world y = image y, UP = -y)
        return L * np.array([k * np.sin(th) * f[0] + ul * lat[0],
                             k * (np.sin(th) * f[1] - np.cos(th)) + ul * lat[1]])

    def pose(self, t: int, ideal: dict, side: str | None = None) -> dict:
        """Forward kinematics -> {node: (x, y)} for one side's chain. Segments
        listed in ``ideal`` take the ideal angle, the others follow the athlete."""
        side = side or self.side
        ideal = {k: v for k, v in ideal.items() if v is not None and np.isfinite(v)}
        actual = None if self.has3d else self.actual_angles(t, side)
        pos = {self.root: self._p(self.root, t, side)}
        q = deque([self.root])
        while q:
            n = q.popleft()
            for m, seg, sgn in self.adj.get(n, []):
                if m in pos:
                    continue
                if seg in ideal:
                    d = self.seg_vec(seg, ideal[seg], t, side)
                elif self.has3d:           # follow the athlete exactly as seen
                    d = self._p(m, t, side) - self._p(n, t, side)   # n -> m as seen: no edge sign
                    d = d if np.isfinite(d).all() else self.seg_vec(seg, 0.0, t, side) * 0.0
                    pos[m] = pos[n] + d
                    q.append(m)
                    continue
                else:
                    d = _dir(actual[seg], self.facing) * self._len[side][seg]
                pos[m] = pos[n] + sgn * d
                q.append(m)
        return pos

    def figure(self, t: int, ideal: dict, both: bool | None = None) -> list:
        """Ghost lines for the current camera position: the near-side chain in a
        side view, both chains joined at the shoulders and hips otherwise."""
        if both is None:
            both = self.both_sides
        if not both:
            return self.lines(self.pose(t, ideal))
        left, right = self.pose(t, ideal, "left"), self.pose(t, ideal, "right")
        out = self.lines(left) + self.lines(right)
        for n in ("shoulder", "hip"):
            if n in left and n in right:
                out.append((left[n], right[n]))
        return out

    @staticmethod
    def lines(pos: dict) -> list:
        return [(pos[a], pos[b]) for a, b, _ in GHOST_EDGES if a in pos and b in pos]


GhostFn = Callable[..., Optional[dict]]
