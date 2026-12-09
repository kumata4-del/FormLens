"""Barbell back squat (side view)."""
from __future__ import annotations

import numpy as np

from ._common import band, bar_ahead_cm, rise_cm, trunk_lean, y_down_cm
from .base import BaseExercise, ContourCheck, Metric, RepTag, Rule, Variant


def thigh_angle(ctx):
    """Hip below knee (deg): + when the hip is lower than the knee (below parallel).
    Elevation of the 3D thigh, so the depth reads the same from any camera position."""
    return -ctx.elevation("knee", "hip")


def depth_tag(ctx, rep):
    v = ctx.series["thigh"][rep.start:rep.end]
    m = np.nanmax(v) if np.isfinite(v).any() else np.nan
    if m >= 15:
        return "full"
    if m >= -10:
        return "parallel"
    return "half"


def _majority(ctx, value):
    tags = [t.get("depth") for t in ctx.rep_tags.values() if t.get("depth") is not None]
    return bool(tags) and max(sorted(set(tags)), key=tags.count) == value


class Squat(BaseExercise):
    key = "squat"
    name = "SQUAT"
    name_ja = "スクワット"
    body_part = "legs"
    order = 1
    camera_angle = ("side",)
    description_ja = "深さ・バー軌道・体幹前傾・バットウィンク・エキセントリック速度を評価"
    first_phase = "eccentric"
    min_rom = 10.0
    velocity_point = "shoulder"   # bar rests on the upper back ~ shoulder landmark

    variants = [
        Variant("full", "BACK SQUAT / FULL", "バックスクワット（フル）", lambda c: _majority(c, "full")),
        Variant("half", "BACK SQUAT / HALF", "バックスクワット（ハーフ）", lambda c: _majority(c, "half")),
        Variant("parallel", "BACK SQUAT / PARALLEL", "バックスクワット（パラレル）"),
    ]
    rep_tags = [RepTag("depth", "深さ", depth_tag)]

    tracked_metrics = [
        Metric("knee", "KNEE", lambda c: c.angle("hip", "knee", "ankle"),
               segments=("thigh", "shank"), label_ja="膝角度"),
        Metric("hip", "HIP", lambda c: c.angle("shoulder", "hip", "knee"), label_ja="股関節角度"),
        Metric("torso", "TORSO", trunk_lean, good=(None, 45), warn=(None, 55),
               segments=("trunk", "neck"), label_ja="体幹前傾角"),
        Metric("bar", "BAR", lambda c: bar_ahead_cm(c, "shoulder"), unit="cm",
               good=(-5, 5), warn=(-9, 9), segments=("upper_arm", "forearm", "shoulders"),
               fmt="{:+.1f}", label_ja="バー位置(ミッドフット基準)"),
        Metric("thigh", "DEPTH", thigh_angle, good=(-5, None), warn=(-15, None), phases=("BTM",),
               segments=("thigh",), fmt="{:+.0f}", label_ja="大腿角(+で平行以下)"),
        Metric("heel", "HEEL", lambda c: rise_cm(c, "heel"), unit="cm", good=(None, 1.5), warn=(None, 3), segments=("foot",), hud=False,
               fmt="{:.1f}", label_ja="踵の浮き"),
    ]
    contour_checks = [
        ContourCheck(good=(-12, 8), warn=(-18, 15), label_ja="腰部の丸まり(バットウィンク)"),
    ]
    scoring_rules = [
        Rule("depth", "深さ", "thigh@max", (-5, None), 25, 20, "°",
             good_msg="ボトムで大腿が床と平行以下まで到達",
             low_msg="深さ不足：ボトムの大腿角 {value}°（水平より上）",
             advice_low="股関節を先に引き、膝を前に出しながら大腿が床と平行になるまでしゃがみましょう。"
                        "ボックスに軽く触れる練習が有効です。",
             variants=("parallel", "full")),
        Rule("bar_path", "バー軌道", "bar@absmax", (-5, 5), 8, 15, "cm", "{:+.1f}",
             good_msg="バーがミッドフット直上（±5cm以内）を通過",
             low_msg="バーがミッドフットより後方に {value}cm ずれています",
             high_msg="バーがミッドフットより前方に {value}cm ずれています",
             advice_low="体重が踵に乗りすぎています。足裏全体で床を押し、バーを土踏まずの真上に保ちましょう。",
             advice_high="つま先側に重心が流れています。切り返しで胸を起こし、バーを土踏まず上に戻しましょう。"),
        Rule("torso", "体幹前傾", "torso@max", (None, 50), 15, 12,
             good_msg="体幹前傾を 50° 以内に制御",
             high_msg="体幹前傾 {value}° が大きすぎます（目安 ≤ {hi}°）",
             advice_high="胸を張って上体を起こし、膝をもう少し前に出しましょう。足首の可動性ドリルも有効です。"),
        Rule("butt_wink", "腰の丸まり", "low_back@max", (None, 8), 12, 15, "°", "{:+.0f}",
             good_msg="ボトムでも腰部ニュートラルを維持（バットウィンクなし）",
             high_msg="ボトムで腰部が {value}° 丸まっています（バットウィンク）",
             advice_high="骨盤が後傾し始める手前の深さで止めるか、ハムストリング・股関節の柔軟性を高めましょう。"),
        Rule("ecc_tempo", "下降テンポ", "ecc_time", (1.0, None), 0.6, 10, "s", "{:.1f}",
             good_msg="エキセントリックを 1 秒以上かけてコントロール",
             low_msg="下降が速すぎます（{value}s）",
             advice_low="下降は 2 秒程度かけ、ボトムで反動を使わずに切り返しましょう。"),
        Rule("heel", "踵の浮き", "heel@max", (None, 1.5), 3, 8, "cm", "{:.1f}",
             good_msg="踵を床に接地したまま挙上", high_msg="踵が {value}cm 浮いています",
             advice_high="足首の背屈可動域を改善するか、ヒールアップシューズの使用を検討しましょう。"),
    ]

    ghost_root = "ankle"
    ghost_keyframes = [
        (0.0, {"shank": 2, "thigh": -2, "trunk": 5, "neck": 10}),
        (0.5, {"shank": 20, "thigh": -40, "trunk": 25, "neck": 30}),
        (1.0, {"shank": 32, "thigh": -82, "trunk": 42, "neck": 45}),
    ]

    def excursion(self, ctx):
        return y_down_cm(ctx, "hip")

    def detect(self, f):
        return (band(f.trunk_incl, 0, 55, 20) * band(f.knee_rng, 45, None, 25)
                * band(f.hip_motion, 0.3, None, 0.2) * band(f.ankle_height_diff, None, 0.25, 0.3)
                * band(f.ankle_motion, None, 0.1, 0.15) * band(f.wrist_below_hip, None, 0.2, 0.3)
                * band(f.wrist_over_head, None, 0.3, 0.4) * band(f.elbow_rng, None, 40, 40))

    def advice(self, ctx, summary):
        if ctx.variant.key == "half":
            return ["ハーフスクワットとして評価しました（深さは減点対象外）。フルレンジの筋肥大効果を狙う場合は"
                    "パラレル以下を目指しましょう。"]
        return []
