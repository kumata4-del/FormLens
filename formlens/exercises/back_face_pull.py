"""Face pull (cable + rope, side view).

Spec-driven exercise: names, thresholds, deductions, feedback text, variants
and ghost keyframes live in ``specs/`` (shared with the mobile PWA). This
module only supplies the measuring functions.

The hands travel from the pulley to the face while the elbows flare out to the
sides: seen from the side the upper arm is foreshortened and the elbow ends up
next to the shoulder. Everything but the fore-aft elbow offset (``elbow_pull``,
side / oblique only) is measured from the 3D world landmarks or the image
vertical, so it reads the same from any camera position:

* the rep signal is the shoulder's *horizontal abduction* (upper arm pointing
  to the pulley -> out to the side), witnessed by the elbow angle;
* the elbow height against the shoulder line is a vertical distance;
* with the shoulders externally rotated the forearm finishes upright (wrist
  above / behind the elbow); without it the forearm stays pointing at the pulley.
"""
from __future__ import annotations

import numpy as np

from ..core.ghost_model import GhostModel
from ._common import band, trunk_lean
from .base import BaseExercise


def elbow_height(ctx):
    """Elbow height relative to the shoulder line (cm, + = above the shoulder)."""
    return ctx.up_cm("shoulder", "elbow")


def ext_rot(ctx):
    """Forearm (elbow -> wrist) from straight up (deg): 0 = upright, + = wrist
    in front of the elbow, - = wrist behind it. Proxy for external rotation."""
    return ctx.incline("elbow", "wrist")


def elbow_pull(ctx):
    """Fore-aft elbow position relative to the shoulder (cm, + = in front).
    Declared ``views: ["side", "oblique"]``: from the front it is the depth axis."""
    return ctx.ahead_cm("shoulder", "elbow")


def swing(ctx):
    """Trunk lean relative to the start posture (deg, - = leaning back)."""
    return ctx.relative_to_baseline(trunk_lean(ctx))


def horizontal_abduction(ctx, side: str | None = None):
    """Direction of the upper arm in the horizontal plane (deg): 0 = pointing
    straight ahead (reaching for the pulley), 90 = straight out to the side,
    > 90 = elbow behind the shoulder line. 3D; without world landmarks the
    lateral part is recovered from the foreshortening of the upper arm in the
    side view."""
    if ctx.has3d:
        v = ctx.vec3("shoulder", "elbow", side)
        out = 1.0 if (side or ctx.side) == "left" else -1.0      # lat3 runs right -> left
        return np.degrees(np.arctan2(out * (v @ ctx.lat3), v @ ctx.fwd3))
    d = ctx.P("elbow", side) - ctx.P("shoulder", side)
    L = ctx.seg_len("shoulder", "elbow", side)
    lat = np.sqrt(np.maximum(L * L - np.sum(d * d, axis=-1), 0.0))
    return np.degrees(np.arctan2(lat, d[:, 0] * ctx.facing))


IDEAL_ABD = (9.2, 95.7)      # ideal horizontal abduction (deg) at progress 0 / 1


def ideal_arm(progress: float):
    """Ideal upper arm / forearm directions at ``progress`` as unit vectors in
    body axes (forward, up, outward). ``progress`` is the rep progress of the
    excursion, i.e. of the horizontal abduction: the arm reaches for the pulley
    at 0; at 1 the elbow sits just behind the shoulder line, flared straight out
    to the side, and the forearm is upright (the rotation comes late in the pull:
    it follows the elbow's travel toward the shoulder line, not the angle)."""
    q = float(np.clip(progress, 0.0, 1.0)) if np.isfinite(progress) else 0.0
    h = np.radians(IDEAL_ABD[0] + (IDEAL_ABD[1] - IDEAL_ABD[0]) * q)
    u = 0.12 * (1.0 - q)                         # slightly above the shoulder line while reaching
    k = np.sqrt(1.0 - u * u)
    upper = np.array([k * np.cos(h), u, k * np.sin(h)])
    travel = float(np.clip((0.98 - upper[0]) / 1.08, 0.0, 1.0))      # fore-aft elbow travel 0..1
    a = np.radians(84.0 - 80.0 * travel ** 1.5)  # forearm from vertical
    return upper, np.array([np.sin(a), np.cos(a), 0.0])


def ghost_arm(shoulder, progress: float, lu: float, lf: float, facing: float):
    """Ideal elbow / wrist in a pure side view (image px): the sagittal
    projection of :func:`ideal_arm`."""
    upper, fore = ideal_arm(progress)
    elbow = np.asarray(shoulder, float) + np.array([facing * upper[0], -upper[1]]) * lu
    wrist = elbow + np.array([facing * fore[0], -fore[1]]) * lf
    return elbow, wrist


class FacePull(BaseExercise):
    key = "face_pull"

    metric_fns = {
        "elbow_height": elbow_height,
        "ext_rot": ext_rot,
        "elbow_pull": elbow_pull,
        "torso": trunk_lean,
        "swing": swing,
    }

    def excursion(self, ctx):
        # elbows travel from in front of the shoulders out to the sides (deg)
        return horizontal_abduction(ctx)

    def ghost_lines(self, ctx, ghost, t, progress):
        """Trunk / neck from the spec keyframes; the arm is the ideal 3D arm
        (elbow flaring out to the side, which the sagittal keyframe model cannot
        express) projected into the picture for the current camera position."""
        ideal = self.ghost_angles(ctx, t, progress)
        if not ghost.has3d:
            if ctx.view not in self.ghost_views:
                return None
            pos = ghost.pose(t, ideal)
            pos["elbow"], pos["wrist"] = ghost_arm(pos["shoulder"], progress, ghost.lengths["upper_arm"],
                                                   ghost.lengths["forearm"], ghost.facing)
            return GhostModel.lines(pos)
        upper, fore = ideal_arm(progress)
        fwd, lat = ctx.fwd3, ctx.lat3
        sides = ("left", "right") if ghost.both_sides else (ctx.side,)
        lines, poses = [], {}
        for s in sides:
            pos = ghost.pose(t, ideal, s)
            out = 1.0 if s == "left" else -1.0
            # body axes -> image: forward / outward seen through the image x, y axes; up = -y
            img = lambda d: np.array([d[0] * fwd[0] + out * d[2] * lat[0],
                                      d[0] * fwd[1] - d[1] + out * d[2] * lat[1]])
            pos["elbow"] = pos["shoulder"] + img(upper) * ghost._len[s]["upper_arm"]
            pos["wrist"] = pos["elbow"] + img(fore) * ghost._len[s]["forearm"]
            poses[s] = pos
            lines += GhostModel.lines(pos)
        if len(poses) == 2:
            lines += [(poses["left"][n], poses["right"][n]) for n in ("shoulder", "hip")]
        return lines

    def detect(self, f):
        if f.view not in ("side", "oblique"):
            return 0.0
        # standing upright; the hands stay in front of the shoulders at face height and
        # travel horizontally toward the head (a press / overhead extension moves them
        # vertically above the shoulders, a straight-arm raise never bends the elbow)
        return (band(f.trunk_incl, None, 20, 15) * band(f.thigh_incl, None, 25, 20)
                * band(f.wrist_rel_x_rng, 0.6, None, 0.3) * band(f.wrist_rel_y_rng, None, 0.75, 0.3)
                * band(f.wrist_over_shoulder, 0.6, None, 0.3) * band(f.wrist_ahead, 0.3, None, 0.3)
                * band(f.elbow_rng, 45, None, 25) * band(f.hip_motion, None, 0.08, 0.08)
                * band(f.knee_rng, None, 20, 20))
