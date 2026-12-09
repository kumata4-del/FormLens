"""Overhead / shoulder press (side view). Strict vs push press by knee angle.

Camera position: the joint angles (elbow, knee), the trunk lean and the seated /
push-press classification come from the 3D landmarks and read the same from
every side. Two things are only visible from the side / at an angle and are
skipped from the front / back: the fore-aft bar position over the mid-foot /
shoulder (the camera's depth axis there) and the lumbar silhouette (side only).
"""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ._common import band, bar_ahead_cm, padded, trunk_lean, y_up_cm
from .base import BaseExercise, ContourCheck, Metric, Rule, Variant


def _seated(ctx) -> bool:
    thigh = np.abs(ctx.incline("hip", "knee"))
    thigh = np.where(thigh > 90, 180 - thigh, thigh)
    return bool(G.nanmedian_safe(thigh, 0) > 55)


def _min_knee_in_reps(ctx) -> float:
    vals = [padded(ctx, "knee", r, 0.3, np.min) for r in ctx.reps]
    vals = [v for v in vals if np.isfinite(v)]
    return float(np.median(vals)) if vals else 180.0


def bar_over_shoulder_cm(ctx):
    """Fore-aft offset of the bar (wrist) from the shoulder joint (cm, + = in front)."""
    return ctx.ahead_cm("shoulder", "wrist")


def lockout(ctx, rep):
    return padded(ctx, "elbow", rep, 0.2, np.max)


class ShoulderPress(BaseExercise):
    key = "shoulder_press"
    name = "SHOULDER PRESS"
    name_ja = "ショルダープレス"
    body_part = "shoulders"
    order = 1
    camera_angle = ("side",)
    description_ja = "膝角度によるストリクト/プッシュプレス分類・腰の反り(輪郭)・肘ロックアウト・ミッドフット直上フィニッシュ・エキセントリック速度を評価"
    first_phase = "concentric"
    min_rom = 12.0
    velocity_point = "wrist"

    variants = [
        Variant("seated", "SEATED SHOULDER PRESS", "シーテッドショルダープレス", _seated),
        Variant("push_press", "PUSH PRESS", "プッシュプレス", lambda c: _min_knee_in_reps(c) < 170),
        Variant("strict", "STRICT PRESS", "ストリクトプレス"),
    ]
    tracked_metrics = [
        Metric("elbow", "ELBOW", lambda c: c.angle("shoulder", "elbow", "wrist"),
               good=(170, None), warn=(160, None), phases=("PEAK",),
               segments=("upper_arm", "forearm"), label_ja="肘角度"),
        Metric("bar_mf", "BAR", lambda c: bar_ahead_cm(c, "wrist"), unit="cm",
               good=(-5, 5), warn=(-9, 9), phases=("PEAK",), segments=("forearm",),
               fmt="{:+.1f}", label_ja="バー位置(ミッドフット基準)", views=("side", "oblique")),
        Metric("bar_sh", "BAR/SH", bar_over_shoulder_cm, unit="cm", fmt="{:+.1f}", hud=False,
               label_ja="バー位置(肩基準)", views=("side", "oblique")),
        Metric("torso", "TORSO", trunk_lean, good=(-8, 10), warn=(-15, 15), segments=("trunk",),
               fmt="{:+.0f}", label_ja="体幹角度(-で後傾)"),
        Metric("knee", "KNEE", lambda c: c.angle("hip", "knee", "ankle"), segments=("thigh", "shank"),
               label_ja="膝角度"),
    ]
    contour_checks = [
        ContourCheck(good=(-10, 10), warn=(-18, 15), label_ja="腰部の反り",
                     label="LOW BACK"),
    ]
    scoring_rules = [
        Rule("arch", "腰の反り", "low_back@min", (-10, None), 10, 20, "°", "{:+.0f}",
             good_msg="腰を反らさずに体幹を固定", low_msg="挙上時に腰部が {value}° 反っています",
             advice_low="お尻と腹筋を締めて肋骨を下げ、腰を反らずに真上へ押しましょう。重量を下げるのも有効です。"),
        Rule("lean_back", "上体の後傾", "torso@min", (-8, None), 10, 10, "°", "{:+.0f}",
             good_msg="上体が後ろへ倒れず垂直を維持", low_msg="上体が {value}° 後傾しています",
             advice_low="バーが顔の前を通過したら頭を前に入れ、体幹を垂直に戻しましょう。"),
        Rule("lockout", "肘のロックアウト", lockout, (170, None), 15, 12,
             good_msg="トップで肘を完全にロックアウト", low_msg="トップで肘が伸び切っていません（{value}°）",
             advice_low="トップで肘を伸ばし切り、肩をすくめるように押し切りましょう。"),
        Rule("bar_top", "フィニッシュ位置", "bar_mf@turn", (-5, 5), 8, 12, "cm", "{:+.1f}",
             good_msg="フィニッシュでバーがミッドフット直上",
             low_msg="フィニッシュでバーがミッドフットより後方 {value}cm",
             high_msg="フィニッシュでバーがミッドフットより前方 {value}cm",
             advice_low="バーが頭上を越えすぎています。肩の真上〜ミッドフット上で止めましょう。",
             advice_high="バーが前に残っています。頭を前に入れ、バーを肩・ミッドフットの真上に収めましょう。",
             variants=("strict", "push_press")),
        Rule("bar_top_seated", "フィニッシュ位置", "bar_sh@turn", (-6, 6), 8, 12, "cm", "{:+.1f}",
             good_msg="フィニッシュでバーが肩の真上",
             low_msg="フィニッシュでバーが肩より後方 {value}cm",
             high_msg="フィニッシュでバーが肩より前方 {value}cm",
             advice_high="バーを肩関節の真上で止めると肩への負担が減ります。",
             variants=("seated",)),
        Rule("ecc", "下降テンポ", "ecc_time", (1.0, None), 0.6, 10, "s", "{:.1f}",
             good_msg="下降を 1 秒以上かけて制御", low_msg="下降が速すぎます（{value}s）",
             advice_low="バーを鎖骨の高さまで 1.5〜2 秒かけて下ろしましょう。"),
    ]
    ghost_root = "ankle"      # legs follow the athlete, so the trunk still starts at the real hip
    ghost_keyframes = [
        (0.0, {"trunk": 0, "neck": 0, "upper_arm": 155, "forearm": 0}),
        (1.0, {"trunk": 0, "neck": 3, "upper_arm": 0, "forearm": 0}),
    ]

    def excursion(self, ctx):
        return y_up_cm(ctx, "wrist")

    def detect(self, f):
        return (band(f.trunk_incl, None, 25, 15) * band(f.wrist_over_head, 0.2, 0.9, 0.2)
                * band(f.elbow_rng, 45, None, 25) * band(f.shoulder_max, 140, None, 25)
                * band(f.hip_motion, None, 0.12, 0.12) * band(f.ankle_motion, None, 0.1, 0.1)
                * band(f.wrist_down_up, None, 0.95, 0.4)
                # the upper arm travels (an overhead triceps extension keeps it parked)
                * band(f.shoulder_rng, 40, None, 25))
