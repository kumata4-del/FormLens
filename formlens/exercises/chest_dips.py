"""Parallel-bar dips (side view).

Camera-position independent: trunk lean and elbow are 3D angles, depth and the
rep signal are vertical travel, the shrug is a 3D length. Only the fore-aft swing
of the legs needs the side or an oblique view."""
from __future__ import annotations

import numpy as np

from ._common import band, set_median, shrug_cm, trunk_lean, y_down_cm
from .base import BaseExercise, Metric, Rule, Variant


def swing_cm(ctx, rep):
    """Fore-aft travel of the ankles relative to the hands on the bars (cm)."""
    x = ctx.ahead_cm("wrist", "ankle")[rep.start:rep.end]
    x = x[np.isfinite(x)]
    return float(np.percentile(x, 95) - np.percentile(x, 5)) if x.size else np.nan


def _is_chest(ctx) -> bool:
    v = set_median(ctx, "torso", np.max)
    return bool(np.isfinite(v) and v >= 25)


class Dips(BaseExercise):
    key = "dips"
    name = "DIPS"
    name_ja = "ディップス"
    body_part = "chest"
    order = 4
    camera_angle = ("side",)
    description_ja = "体幹前傾によるフォーム分類(胸/三頭)・ボトム深さ(肩と肘の高さ)・肩のすくみ・テンポを評価"
    first_phase = "eccentric"
    min_rom = 8.0
    velocity_point = "shoulder"

    variants = [
        Variant("chest", "CHEST DIP", "チェストディップ（胸寄り）", _is_chest),
        Variant("triceps", "TRICEPS DIP", "トライセプスディップ（三頭寄り）"),
    ]
    tracked_metrics = [
        Metric("torso", "TORSO", trunk_lean, segments=("trunk",), label_ja="体幹前傾角"),
        Metric("sh_elbow", "DEPTH", lambda c: c.up_cm("elbow", "shoulder"), unit="cm",
               good=(-8, 3), warn=(-12, 8), phases=("BTM",), segments=("upper_arm",),
               fmt="{:+.0f}", label_ja="肩の高さ(肘基準)"),
        Metric("elbow", "ELBOW", lambda c: c.angle("shoulder", "elbow", "wrist"),
               segments=("forearm",), label_ja="肘角度"),
        Metric("shrug", "SHRUG", shrug_cm, unit="cm", good=(None, 2.5), warn=(None, 4),
               segments=("neck", "shoulders"), fmt="{:.1f}", label_ja="肩のすくみ"),
    ]
    scoring_rules = [
        Rule("depth", "ボトム深さ", "sh_elbow@turn", (-8, 3), 8, 18, "cm", "{:+.0f}",
             good_msg="肩が肘の高さまで下がる適正な深さ",
             high_msg="ボトムが浅い：肩が肘より {value}cm 高い位置で切り返し",
             low_msg="深すぎ：肩が肘より {value}cm 低い（肩前面への負担大）",
             advice_high="上腕が床と平行になる（肩と肘が同じ高さ）まで下ろしましょう。",
             advice_low="上腕が床と平行になった所で切り返し、肩関節前面のストレスを避けましょう。"),
        Rule("shrug", "肩のすくみ", "shrug@max", (None, 2.5), 3, 12, "cm", "{:.1f}",
             good_msg="肩甲骨を下制したまま動作（すくみなし）",
             high_msg="ボトムで肩が {value}cm すくんでいます",
             advice_high="肩を耳から遠ざけ、胸を張ったまま下ろしましょう。"),
        Rule("lockout", "トップの伸展", "elbow@max", (155, None), 20, 8,
             good_msg="トップで肘を伸展", low_msg="トップで肘が伸び切っていません（{value}°）",
             advice_low="毎レップ肘を伸ばし切ってから次のレップへ。"),
        Rule("swing", "脚の振り", swing_cm, (None, 10), 10, 8, "cm", "{:.0f}",
             good_msg="下半身の振りを抑えて安定", high_msg="脚が {value}cm 前後に振れています",
             advice_high="膝を軽く曲げて足首を組み、体幹を固めて反動を使わないようにしましょう。",
             views=("side", "oblique")),
        Rule("ecc_tempo", "下降テンポ", "ecc_time", (1.0, None), 0.6, 10, "s", "{:.1f}",
             good_msg="下降を 1 秒以上かけて制御", low_msg="下降が速すぎます（{value}s）",
             advice_low="2 秒かけて下ろし、ボトムで反動を使わずに切り返しましょう。"),
    ]
    ghost_root = "wrist"

    def ghost_angles(self, ctx, t, progress):
        chest = ctx.variant is not None and ctx.variant.key == "chest"
        top, bottom = (15, 35) if chest else (3, 12)
        return {"forearm": 180.0, "upper_arm": 180.0 + 75.0 * progress,
                "trunk": top + (bottom - top) * progress}

    def excursion(self, ctx):
        return y_down_cm(ctx, "shoulder")

    def detect(self, f):
        return (band(f.trunk_incl, 0, 45, 20) * band(f.wrist_over_shoulder, None, 0.1, 0.2)
                * band(f.elbow_rng, 40, None, 25) * band(f.shoulder_motion, 0.2, None, 0.15)
                * band(f.ankle_motion, 0.15, None, 0.12) * band(f.wrist_rel_y_rng, 0.2, None, 0.15))
