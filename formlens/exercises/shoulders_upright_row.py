"""Upright row (front view, both arms).

Spec-driven exercise: names, thresholds, deductions, feedback text and
variants live in ``specs/parts/shoulders.json`` (shared with the mobile PWA).
This module only supplies the measuring functions and the ghost.

Camera position: the elbow elevation is the inclination of the 3D upper arm
within the frontal plane (what a front view shows directly), the grip width is
the 3D left-right distance of the hands, the bar height / elbow-over-wrist
checks are vertical distances - all read the same from the side. Only the left /
right comparisons (elbow height difference, lateral trunk sway) need a view
across the body and are skipped in a side view.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.context import UP3
from ._common import band, shrug_cm, y_up_cm
from .base import BaseExercise
from .shoulders_side_raise import DOWN3, hip_bounce, img_vec, out3, trunk_tilt


def elbow_elevation(ctx, side):
    """Upper arm from straight down within the frontal plane (deg): 0 = hanging,
    90 = elbow on the shoulder line, > 90 = elbow above the shoulder. The 3D
    upper arm is projected onto the athlete's frontal plane (lateral / vertical
    axes) - exactly the angle a camera in front sees, whatever the elbows flare
    forward - so it does not change with the camera position."""
    if ctx.has3d:
        v = ctx.vec3("shoulder", "elbow", side)
        return np.degrees(np.arctan2(np.abs(v @ ctx.lat3), -(v @ UP3)))
    d = ctx.P("elbow", side) - ctx.P("shoulder", side)
    return np.degrees(np.arctan2(np.abs(d[:, 0]), d[:, 1]))


def arm_mean(ctx):
    return 0.5 * (elbow_elevation(ctx, "left") + elbow_elevation(ctx, "right"))


def arm_diff(ctx):
    return np.abs(elbow_elevation(ctx, "left") - elbow_elevation(ctx, "right"))


def elbow_over_wrist(ctx):
    """Elbow height above the wrist (cm), the lower of the two sides."""
    return np.fmin(ctx.up_cm("wrist", "elbow", "left"), ctx.up_cm("wrist", "elbow", "right"))


def grip_ratio(ctx) -> float:
    """Grip width / shoulder width (clip medians): left-right distance of the
    hands over that of the shoulders (3D lateral axis; image x without 3D)."""
    gw = G.nanmedian_safe(np.abs(ctx.lateral_cm("wrist", "wrist", "right", "left")))
    sw = G.nanmedian_safe(np.abs(ctx.lateral_cm("shoulder", "shoulder", "right", "left")))
    return gw / sw if np.isfinite(gw) and np.isfinite(sw) and sw > 1.0 else np.nan


def is_wide_grip(ctx) -> bool:
    r = grip_ratio(ctx)
    return bool(np.isfinite(r) and r > 1.3)


class UprightRow(BaseExercise):
    key = "upright_row"

    metric_fns = {
        "arm": arm_mean,
        "elbow_wrist": elbow_over_wrist,
        "shrug": lambda c: shrug_cm(c, both=True),
        "arm_diff": arm_diff,
        "tilt": trunk_tilt,
    }
    feature_fns = {"bounce": hip_bounce}
    variant_fns = {"wide_grip": is_wide_grip}

    def excursion(self, ctx):
        return y_up_cm(ctx, "wrist")          # bar height (mid-wrist in frontal views)

    def strobe_tracks(self, ctx):
        if ctx.view in ("front", "back"):
            return [ctx.P("wrist", "left"), ctx.P("wrist", "right")]
        return [ctx.P("wrist")]

    def ghost_lines(self, ctx, ghost, t, progress):
        """Ideal: elbows travel up and out to the shoulder line, hands stay on
        the athlete's bar path below the elbows. The upper arm keeps the
        athlete's own forward flare; with 3D landmarks the frontal-plane
        movement is projected for the current camera position."""
        p = float(np.clip(progress, 0.0, 1.0)) if np.isfinite(progress) else 0.0
        a = np.radians(10 + (85 - 10) * p)
        hip = ctx.mid("hip")[t]
        if ghost.has3d:
            lines = [(hip, hip + np.array([0.0, -0.5 * (ghost._len["left"]["trunk"] + ghost._len["right"]["trunk"])]))]
            for side in ("left", "right"):
                sh = ctx.P("shoulder", side)[t]
                u = ctx.vec3("shoulder", "elbow", side)[t]
                n = np.linalg.norm(u)
                uf = float(np.clip(u @ ctx.fwd3 / n, -0.9, 0.9)) if np.isfinite(n) and n > 1e-6 else 0.0
                d = np.sqrt(1.0 - uf * uf) * (np.sin(a) * out3(ctx, side) + np.cos(a) * DOWN3) + uf * ctx.fwd3
                el = sh + img_vec(d) * ghost._len[side]["upper_arm"]
                wr = np.array([ctx.P("wrist", side)[t][0], el[1] + ghost._len[side]["forearm"] * (0.9 - 0.65 * p)])
                lines += [(sh, el), (el, wr)]
            lines.append((ctx.P("shoulder", "left")[t], ctx.P("shoulder", "right")[t]))
            return lines
        if ctx.view not in self.ghost_views:
            return None
        mid_sh = ctx.mid("shoulder")[t]
        lines = [(hip, hip + np.array([0.0, -ctx.seg_len("hip", "shoulder")]))]
        for side in ("left", "right"):
            sh = ctx.P("shoulder", side)[t]
            out = np.sign(sh[0] - mid_sh[0]) or (1.0 if side == "left" else -1.0)
            r = float(np.linalg.norm(ctx.P("elbow", side)[t] - sh))
            el = sh + np.array([out * np.sin(a), np.cos(a)]) * r
            lf = ctx.seg_len("elbow", "wrist", side)
            wr = np.array([ctx.P("wrist", side)[t][0], el[1] + lf * (0.9 - 0.65 * p)])
            lines += [(sh, el), (el, wr)]
        lines.append((ctx.P("shoulder", "left")[t], ctx.P("shoulder", "right")[t]))
        return lines

    def detect(self, f):
        # both elbows rise and flex, hands stay below the shoulder line
        view = {"front": 1.0, "back": 0.85, "oblique": 0.7}.get(f.view, 0.3)
        return view * (band(f.arm_abd_rng, 45, None, 25) * band(f.elbow_rng, 55, None, 25)
                       * band(f.elbow_min, None, 100, 25) * band(f.wrist_over_shoulder, None, 0.05, 0.15)
                       * band(f.wrist_rel_y_rng, 0.5, None, 0.3) * band(f.trunk_incl, None, 25, 15)
                       * band(f.hip_motion, None, 0.1, 0.1) * band(f.lr_wrist_corr, 0.5, None, 0.5))
