"""Triceps pressdown (cable, side view)."""
from __future__ import annotations

import numpy as np

from ._common import band, elbow_drift_cm, padded, range_in_rep, trunk_lean, upper_arm_from_down
from .arms_curl import ArmMixin
from .base import BaseExercise, Metric, Rule, Variant


def upper_arm_move(ctx, rep):
    return range_in_rep(ctx, ctx.series["upper_arm"], rep)


def elbow_fix(ctx, rep):
    return range_in_rep(ctx, ctx.series["elbow_drift"], rep)


def torso_change(ctx, rep):
    return range_in_rep(ctx, ctx.series["torso"], rep)


def lockout(ctx, rep):
    return padded(ctx, "elbow", rep, 0.3, np.max)


class TricepsPressdown(ArmMixin, BaseExercise):
    key = "triceps_pressdown"
    name = "TRICEPS PRESSDOWN"
    name_ja = "トライセプスプレスダウン"
    body_part = "arms"
    order = 2
    camera_angle = ("side",)
    description_ja = "肘の固定性(前後ブレ)・ボトムの完全伸展・上体の被せすぎ(体重乗せ)・テンポを評価"
    first_phase = "concentric"
    min_rom = 35.0          # degrees of elbow extension
    velocity_point = "wrist_track"
    velocity_axis = "path"

    variants = [Variant("cable", "TRICEPS PRESSDOWN", "トライセプスプレスダウン")]
    tracked_metrics = [
        Metric("elbow", "ELBOW", lambda c: c.angle("shoulder", "elbow", "wrist"),
               good=(165, None), warn=(155, None), phases=("PEAK",), segments=("forearm",),
               label_ja="肘角度"),
        Metric("upper_arm", "U-ARM", upper_arm_from_down, good=(-15, 20), warn=(-25, 30),
               segments=("upper_arm",), fmt="{:+.0f}", label_ja="上腕の角度"),
        Metric("elbow_drift", "ELB DRIFT", elbow_drift_cm, unit="cm", good=(-4, 4), warn=(-7, 7),
               segments=("upper_arm",), fmt="{:+.1f}", label_ja="肘の前後ブレ", views=("side", "oblique")),
        Metric("torso", "TORSO", trunk_lean, good=(-5, 25), warn=(-10, 35), segments=("trunk",),
               fmt="{:+.0f}", label_ja="上体の前傾"),
    ]
    scoring_rules = [
        Rule("elbow_fix", "肘の固定", elbow_fix, (None, 5), 6, 15, "cm", "{:.1f}",
             good_msg="肘を体側に固定したまま動作", high_msg="肘が前後に {value}cm ブレています",
             advice_high="脇を軽く締めて肘の位置を固定し、肘から先だけを動かしましょう。", views=("side", "oblique")),
        Rule("upper_arm", "上腕の動き", upper_arm_move, (None, 12), 12, 12, "°",
             good_msg="上腕の角度を一定に保持", high_msg="レップ中に上腕が {value}° 動いています",
             advice_high="上腕を動かすと広背筋・胸に負荷が逃げます。肩を固定しましょう。"),
        Rule("lockout", "ボトムの完全伸展", lockout, (165, None), 20, 15,
             good_msg="ボトムで肘を完全伸展", low_msg="ボトムで肘が伸び切っていません（{value}°）",
             advice_low="ボトムで肘を伸ばし切り、上腕三頭筋を 1 秒絞りましょう。"),
        Rule("lean", "上体の被せすぎ", "torso@max", (None, 25), 15, 10, "°", "{:+.0f}",
             good_msg="上体の前傾を適度に保持", high_msg="上体が {value}° 前傾し被さっています",
             advice_high="上体はやや前傾程度に留め、体重でケーブルを押し下げないようにしましょう。"),
        Rule("weight_shift", "体重乗せ", torso_change, (None, 8), 10, 12, "°",
             good_msg="体重を乗せずに腕の力で押し切り", high_msg="押し込み時に上体が {value}° 動いています（体重乗せ）",
             advice_high="重量を下げ、上体を固定したまま三頭筋だけで押し下げましょう。"),
        Rule("ecc", "戻しのテンポ", "ecc_time", (1.0, None), 0.6, 10, "s", "{:.1f}",
             good_msg="戻しを 1 秒以上かけて制御", low_msg="戻しが速すぎます（{value}s）",
             advice_low="ケーブルに引っ張られず、2 秒かけて肘を曲げ戻しましょう。"),
    ]
    ghost_root = "hip"
    ghost_keyframes = [
        (0.0, {"trunk": 12, "neck": 15, "upper_arm": 175, "forearm": 70}),
        (1.0, {"trunk": 12, "neck": 15, "upper_arm": 175, "forearm": 178}),
    ]

    def excursion(self, ctx):
        return ctx.angle("shoulder", "elbow", "wrist")

    def detect(self, f):
        return (band(f.trunk_incl, None, 35, 15) * band(f.elbow_rng, 45, None, 25)
                * band(f.elbow_min, 60, 115, 20) * band(f.upper_arm_rng, None, 25, 20)
                * band(f.wrist_over_shoulder, None, 0.05, 0.1) * band(f.hip_motion, None, 0.08, 0.08))
