"""Lateral (side) raise (front view).

Camera position: the arm abduction is the 3D angle between the trunk axis and
the upper arm, so the raise is counted and scored the same when it is seen
edge-on from the side. Only the left / right comparisons need a view across the
body (front / back / oblique): the lateral trunk sway (the camera's depth axis
from the side) and the left-right difference of the arm angles (one arm hides
the other); they are skipped in a side view.
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ..core.classifier import plane
from ..core.context import UP3
from ._common import abduction, band, range_in_rep, shrug_cm
from .base import BaseExercise, Metric, Rule, Variant

DOWN3 = -UP3
LATERAL_VIEWS = ("front", "back", "oblique")


def out3(ctx, side: str) -> np.ndarray:
    """World unit vector pointing away from the mid-line on ``side``."""
    return ctx.lat3 if side == "left" else -ctx.lat3


def img_vec(d3) -> np.ndarray:
    """Image direction of a world vector (world x / y are the image axes)."""
    return np.array([d3[0], d3[1]], dtype=np.float64)


def arm_mean(ctx):
    return 0.5 * (abduction(ctx, "left") + abduction(ctx, "right"))


def arm_diff(ctx):
    return np.abs(abduction(ctx, "left") - abduction(ctx, "right"))


def arm_side_diff(ctx) -> float:
    """Clip median of the left / right abduction difference (deg): one-arm raise?"""
    return G.nanmedian_safe(np.abs(ctx.series["arm_l"] - ctx.series["arm_r"]), 0)


def trunk_tilt(ctx):
    """Lateral trunk tilt relative to the start posture (deg): inclination of
    the trunk axis (mid-hip -> mid-shoulder) within the frontal plane, + toward
    the athlete's left. In a front view this is the tilt seen in the image."""
    if ctx.has3d:
        v = ctx.vec3("hip", "shoulder")
        a = np.degrees(np.arctan2(v @ ctx.lat3, v @ UP3))
    else:
        d = ctx.mid("shoulder") - ctx.mid("hip")
        a = np.degrees(np.arctan2(d[:, 0], -d[:, 1]))
    return a - ctx.baseline(a)


def hip_bounce(ctx, rep):
    return range_in_rep(ctx, ctx.cm(ctx.mid("hip")[:, 1]), rep)


def elbow_mean(ctx):
    return 0.5 * (ctx.angle("shoulder", "elbow", "wrist", "left") +
                  ctx.angle("shoulder", "elbow", "wrist", "right"))


def elbow_stability(ctx, rep):
    return range_in_rep(ctx, ctx.series["elbow"], rep)


class SideRaise(BaseExercise):
    key = "side_raise"
    name = "LATERAL RAISE"
    name_ja = "サイドレイズ"
    body_part = "shoulders"
    order = 2
    camera_angle = ("front",)
    description_ja = "腕の挙上角度(肩の高さ基準)・肩のすくみ・体幹の反動・肘角度の安定性・左右対称性を評価"
    first_phase = "concentric"
    min_rom = 30.0          # degrees of abduction
    velocity_point = "wrist"
    velocity_axis = "path"
    ghost_views = ("front", "back", "oblique")

    variants = [
        Variant("one_arm", "ONE-ARM LATERAL RAISE", "ワンアームサイドレイズ",
                lambda c: arm_side_diff(c) > 35),
        Variant("standard", "LATERAL RAISE", "サイドレイズ"),
    ]
    tracked_metrics = [
        Metric("arm", "ARM", arm_mean, good=(75, 100), warn=(65, 110), phases=("PEAK",),
               segments=("upper_arm", "forearm"), label_ja="腕の挙上角度"),
        Metric("arm_l", "ARM L", lambda c: abduction(c, "left"), hud=False, label_ja="左腕挙上角"),
        Metric("arm_r", "ARM R", lambda c: abduction(c, "right"), hud=False, label_ja="右腕挙上角"),
        Metric("arm_diff", "L/R", arm_diff, good=(None, 8), warn=(None, 14), phases=("CON", "PEAK"),
               label_ja="左右差", views=LATERAL_VIEWS),
        Metric("shrug", "SHRUG", lambda c: shrug_cm(c, both=True), unit="cm", good=(None, 2),
               warn=(None, 3.5), segments=("neck", "shoulders"), fmt="{:.1f}", label_ja="肩のすくみ"),
        Metric("tilt", "SWAY", trunk_tilt, good=(-4, 4), warn=(-8, 8), segments=("trunk", "hips"),
               fmt="{:+.0f}", label_ja="体幹の傾き", views=LATERAL_VIEWS),
        Metric("elbow", "ELBOW", elbow_mean, label_ja="肘角度"),
    ]
    scoring_rules = [
        Rule("height_low", "挙上の高さ", "arm@max", (75, 105), 20, 18,
             good_msg="腕を肩の高さ（75〜105°）まで挙上",
             low_msg="挙上不足：最大 {value}°（肩の高さ未満）",
             high_msg="挙げすぎ：最大 {value}°（僧帽筋の関与が増加）",
             advice_low="重量を下げ、肘が肩の高さに来るまで挙げましょう。",
             advice_high="肩の高さで止め、それ以上は挙げないことで三角筋中部に負荷を集中させましょう。"),
        Rule("shrug", "肩のすくみ", "shrug@max", (None, 2.0), 3, 15, "cm", "{:.1f}",
             good_msg="肩をすくめずに三角筋で挙上", high_msg="トップで肩が {value}cm すくんでいます（僧帽筋代償）",
             advice_high="肩を下げたまま、小指側から外へ遠くに放るイメージで挙げましょう。"),
        Rule("bounce", "体幹の反動", hip_bounce, (None, 3.0), 4, 12, "cm", "{:.1f}",
             good_msg="膝・体幹の反動なしで挙上", high_msg="体幹が {value}cm 上下動（反動）",
             advice_high="膝を軽く曲げたまま固定し、反動なしで挙げられる重量に調整しましょう。"),
        Rule("sway", "体幹の傾き", "tilt@absmax", (-5, 5), 6, 8, "°", "{:+.0f}",
             good_msg="体幹が左右に傾かず安定", low_msg="体幹が {value}° 傾いています",
             high_msg="体幹が {value}° 傾いています",
             advice_low="骨盤を正面に向けたまま腹圧で体幹を固定しましょう。",
             advice_high="骨盤を正面に向けたまま腹圧で体幹を固定しましょう。"),
        Rule("elbow", "肘角度の安定", elbow_stability, (None, 15), 15, 8, "°",
             good_msg="肘角度を一定に保って挙上", high_msg="レップ中に肘角度が {value}° 変化",
             advice_high="肘は軽く曲げた角度で固定し、肘の曲げ伸ばしで挙げないようにしましょう。"),
        Rule("symmetry", "左右対称性", "arm_diff@turn", (None, 8), 10, 12,
             good_msg="左右の挙上角度が揃っている", high_msg="トップで左右差 {value}°",
             advice_high="鏡で左右の高さを揃えるか、弱い側を片手ずつ行い左右差を補強しましょう。",
             variants=("standard",)),
    ]

    def strobe_tracks(self, ctx):
        return [ctx.P("wrist", "left"), ctx.P("wrist", "right")]

    def velocity_track(self, ctx):
        # the faster-moving wrist (both move together in a standard raise)
        l, r = ctx.P("wrist", "left"), ctx.P("wrist", "right")
        rng = lambda p: float(np.nanpercentile(p[:, 1], 95) - np.nanpercentile(p[:, 1], 5))
        return l if rng(l) >= rng(r) else r

    def ghost_lines(self, ctx, ghost, t, progress):
        """Ideal: trunk upright, both arms rising in the frontal plane to the
        shoulder line. With 3D landmarks the arms are the projection of that
        movement for the current camera position (edge-on from the side)."""
        p = float(np.clip(progress, 0.0, 1.0)) if np.isfinite(progress) else 0.0
        a = np.radians(12 + (88 - 12) * p)
        fa = a - np.radians(10)
        hip = ctx.mid("hip")[t]
        if ghost.has3d:
            lines = [(hip, hip + np.array([0.0, -0.5 * (ghost._len["left"]["trunk"] + ghost._len["right"]["trunk"])]))]
            for side in ("left", "right"):
                sh = ctx.P("shoulder", side)[t]
                o = out3(ctx, side)
                el = sh + img_vec(np.sin(a) * o + np.cos(a) * DOWN3) * ghost._len[side]["upper_arm"]
                wr = el + img_vec(np.sin(fa) * o + np.cos(fa) * DOWN3) * ghost._len[side]["forearm"]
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
            lu = ctx.seg_len("shoulder", "elbow", side)
            lf = ctx.seg_len("elbow", "wrist", side)
            el = sh + np.array([out * np.sin(a), np.cos(a)]) * lu
            wr = el + np.array([out * np.sin(fa), np.cos(fa)]) * lf
            lines += [(sh, el), (el, wr)]
        lines.append((ctx.P("shoulder", "left")[t], ctx.P("shoulder", "right")[t]))
        return lines

    def excursion(self, ctx):
        # the higher arm (one-arm raises included); 3D angle, so also seen edge-on
        if ctx.has3d or ctx.view in ("front", "back", "oblique"):
            return np.fmax(abduction(ctx, "left"), abduction(ctx, "right"))
        return abduction(ctx, ctx.side)

    def detect(self, f):
        view = {"front": 1.0, "back": 0.9, "oblique": 0.8}.get(f.view, 0.4)
        return view * (band(f.arm_abd_rng, 45, None, 25) * band(f.elbow_min, 125, None, 25)
                       * band(f.wrist_over_head, None, 0.05, 0.1) * band(f.trunk_incl, None, 25, 15)
                       * band(f.hip_motion, None, 0.1, 0.1)
                       # the hands rise from the hips to shoulder height (a cable rear
                       # raise keeps them at shoulder height and sweeps them back)
                       * band(f.wrist_rel_y_rng, 0.5, None, 0.3)
                       * plane(f.arm_sagittal_frac, None, 0.4))  # 3D: the arms open sideways, not forward
