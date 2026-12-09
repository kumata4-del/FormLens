"""Lat pulldown (back or side view).

Camera-position independent: the bar height and the rep signal are vertical
distances, trunk lean / elbow are 3D angles, the shoulder shrug is a 3D
distance and the grip width (wide / close variant) a 3D left-right distance.
Only the left-right hand height difference needs both arms in view (front /
back / oblique)."""
from __future__ import annotations

import numpy as np

from ._common import band, lr_height_diff_cm, range_in_rep, shrug_cm, trunk_lean, y_down_cm
from .back_pullup import grip_known, grip_ratio
from .base import BaseExercise, Metric, Rule, Variant


def bar_vs_shoulder(ctx):
    """Hands (bar) height above the shoulders (cm): a vertical distance, true to
    scale from every camera position (both arms averaged when both are in view)."""
    w = ctx.mid("wrist") if ctx.view in ("front", "back") else ctx.P("wrist")
    s = ctx.mid("shoulder") if ctx.view in ("front", "back") else ctx.P("shoulder")
    return ctx.dy_cm(s, w)


def torso_swing(ctx, rep):
    return range_in_rep(ctx, ctx.series["torso"], rep)


class LatPulldown(BaseExercise):
    key = "lat_pulldown"
    name = "LAT PULLDOWN"
    name_ja = "ラットプルダウン"
    body_part = "back"
    order = 2
    camera_angle = ("back", "side")
    description_ja = "引き切り位置(ROM)・過度な体幹後傾(チーティング)・肩のすくみ・左右対称性・テンポを評価"
    first_phase = "concentric"
    min_rom = 12.0
    velocity_point = "wrist"

    variants = [
        Variant("wide", "LAT PULLDOWN / WIDE", "ラットプルダウン（ワイドグリップ）",
                lambda c: grip_known(c) and grip_ratio(c) > 1.7),
        Variant("close", "LAT PULLDOWN / CLOSE", "ラットプルダウン（ナローグリップ）",
                lambda c: grip_known(c) and grip_ratio(c) < 1.1),
        Variant("standard", "LAT PULLDOWN", "ラットプルダウン"),
    ]
    tracked_metrics = [
        Metric("bar", "BAR", bar_vs_shoulder, unit="cm", good=(None, 15), warn=(None, 25),
               phases=("PEAK",), segments=("forearm", "upper_arm"), fmt="{:+.0f}",
               label_ja="バー高さ(肩基準)"),
        Metric("torso", "TORSO", trunk_lean, good=(-25, 10), warn=(-35, 15), segments=("trunk",),
               fmt="{:+.0f}", label_ja="体幹角度(-で後傾)"),
        Metric("shrug", "SHRUG", lambda c: shrug_cm(c), unit="cm", good=(None, 0.5),
               warn=(None, 2), phases=("PEAK", "CON"), segments=("neck", "shoulders"),
               fmt="{:+.1f}", label_ja="肩のすくみ"),
        Metric("elbow", "ELBOW", lambda c: c.angle("shoulder", "elbow", "wrist"), label_ja="肘角度"),
        Metric("lr_diff", "L/R", lambda c: lr_height_diff_cm(c, "wrist"), unit="cm",
               good=(None, 4), warn=(None, 7), fmt="{:.1f}", views=("front", "back", "oblique"),
               segments=("forearm", "upper_arm"), label_ja="左右差(手首高さ)"),
    ]
    scoring_rules = [
        Rule("rom", "引き切り位置", "bar@min", (None, 15), 15, 20, "cm", "{:+.0f}",
             good_msg="バーを上胸（顎下）まで引き切り",
             high_msg="引き切り不足：バーが肩より {value}cm 上で切り返し",
             advice_high="胸を張ってバーを鎖骨〜上胸まで引き、肘を体側へ下ろし切りましょう。"),
        Rule("lean_back", "過度な後傾", "torso@min", (-25, None), 15, 12, "°", "{:+.0f}",
             good_msg="体幹後傾を 25° 以内に保持", low_msg="体幹が {value}° 後傾しすぎています",
             advice_low="上体を倒しすぎると広背筋より僧帽筋・腕の関与が増えます。やや後傾で固定しましょう。"),
        Rule("cheat", "反動(チーティング)", torso_swing, (None, 12), 12, 15, "°",
             good_msg="上体の反動を使わずに引けている",
             high_msg="1 レップ中に上体が {value}° 揺れています（反動）",
             advice_high="上体の角度を固定し、重量を 1 段階下げて背中で引く感覚を優先しましょう。"),
        Rule("shrug", "肩のすくみ", "shrug@turn", (None, 0.5), 3, 10, "cm", "{:+.1f}",
             good_msg="引き切りで肩を下制できている",
             high_msg="引き切りで肩が {value}cm すくんでいます",
             advice_high="引き始めに肩甲骨を下げる（肩を耳から遠ざける）動作を先行させましょう。"),
        Rule("symmetry", "左右対称性", "lr_diff@max", (None, 4.0), 6, 12, "cm", "{:.1f}",
             good_msg="左右均等に引けている", high_msg="左右の手の高さに最大 {value}cm の差",
             advice_high="弱い側を意識し、片手ずつのケーブルプルダウンで左右差を補強しましょう。",
             views=("front", "back", "oblique")),
        Rule("ecc", "戻しのテンポ", "ecc_time", (1.2, None), 0.7, 10, "s", "{:.1f}",
             good_msg="戻しを 1.2 秒以上かけて制御", low_msg="戻しが速すぎます（{value}s）",
             advice_low="ウエイトに引っ張られず、2 秒かけて腕を伸ばしましょう。"),
    ]
    ghost_root = "hip"
    ghost_keyframes = [
        (0.0, {"trunk": -8, "neck": -2}),
        (1.0, {"trunk": -15, "neck": -8}),
    ]

    def excursion(self, ctx):
        return y_down_cm(ctx, "wrist")

    def detect(self, f):
        return (band(f.wrist_over_head, 0.25, 0.95, 0.2) * band(f.hip_motion, None, 0.08, 0.1)
                * band(f.thigh_incl, 55, None, 25) * band(f.wrist_rel_y_rng, 0.35, None, 0.2)
                * band(f.trunk_incl, None, 35, 15) * band(f.wrist_down_up, 1.05, None, 0.4))
