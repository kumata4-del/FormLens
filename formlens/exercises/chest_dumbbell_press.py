"""Dumbbell press (side / front-oblique view).

Camera-position independent (3D angles, vertical image travel). The left / right height difference of the dumbbells needs both arms in
view: front / back / oblique."""
from __future__ import annotations

from ._common import forearm_from_vertical, lr_height_diff_cm, y_down_cm
from ._press import (elbow_below_cm, lying_detect, press_ghost_lines,
                     top_sway)
from .base import BaseExercise, Metric, Rule, Variant


class DumbbellPress(BaseExercise):
    key = "dumbbell_press"
    name = "DUMBBELL PRESS"
    name_ja = "ダンベルプレス"
    body_part = "chest"
    order = 2
    camera_angle = ("side", "oblique", "front")
    description_ja = "ボトムのROM・前腕の垂直性・トップの安定性・エキセントリック速度・左右対称性を評価"
    first_phase = "eccentric"
    min_rom = 8.0
    velocity_point = "wrist"

    variants = [Variant("flat", "DUMBBELL PRESS", "ダンベルプレス")]
    tracked_metrics = [
        Metric("elbow_depth", "DEPTH", elbow_below_cm, unit="cm", good=(0, None), warn=(-5, None),
               phases=("BTM",), segments=("upper_arm",), fmt="{:+.0f}", label_ja="肘の深さ(肩基準)"),
        Metric("elbow", "ELBOW", lambda c: c.angle("shoulder", "elbow", "wrist"),
               label_ja="肘角度"),
        Metric("forearm", "FOREARM", forearm_from_vertical, good=(None, 12), warn=(None, 20),
               phases=("ECC", "BTM", "CON"), segments=("forearm",), label_ja="前腕の傾き"),
        Metric("lr_diff", "L/R", lambda c: lr_height_diff_cm(c, "wrist"), unit="cm",
               good=(None, 4), warn=(None, 7), segments=("forearm", "upper_arm"), fmt="{:.1f}",
               views=("front", "back", "oblique"), label_ja="左右差(手首高さ)"),
    ]
    scoring_rules = [
        Rule("rom", "ボトムROM", "elbow_depth@max", (0, None), 8, 20, "cm", "{:+.0f}",
             good_msg="肘が肩の高さ以下まで下がるフルレンジ",
             low_msg="可動域不足：肘が肩より {value}cm（マイナス=高い位置）で切り返し",
             advice_low="ダンベルの重量を下げ、胸のストレッチを感じる位置（肘が体幹より少し下）まで下ろしましょう。"),
        Rule("forearm", "前腕の垂直性", "forearm@turn", (None, 12), 12, 15,
             good_msg="ボトムで前腕がほぼ垂直", high_msg="ボトムで前腕が {value}° 傾いています",
             advice_high="ダンベルを手首の真上に置いたまま、肘の真上で上下させましょう。"),
        Rule("top_sway", "トップの安定性", top_sway, (None, 3.0), 4, 10, "cm", "{:.1f}",
             good_msg="トップでダンベルが安定（横ブレ小）",
             high_msg="トップでダンベルが {value}cm 揺れています",
             advice_high="トップで肘を軽くロックし、ダンベル同士をぶつけずに静止させましょう。",
             views=("side", "oblique")),
        Rule("ecc_tempo", "下降テンポ", "ecc_time", (1.0, None), 0.6, 10, "s", "{:.1f}",
             good_msg="エキセントリックを 1 秒以上かけて制御", low_msg="下降が速すぎます（{value}s）",
             advice_low="2 秒かけて弧を描くように下ろし、胸のストレッチを感じましょう。"),
        Rule("symmetry", "左右対称性", "lr_diff@max", (None, 4.0), 6, 15, "cm", "{:.1f}",
             good_msg="左右のダンベル高さが揃っている", high_msg="左右の高さに最大 {value}cm の差",
             advice_high="弱い側に合わせた重量でテンポを揃え、片側ずつのプレスで左右差を補強しましょう。",
             views=("front", "back", "oblique")),
    ]
    ghost_root = "shoulder"

    def ghost_lines(self, ctx, ghost, t, progress):
        return press_ghost_lines(ctx, ghost, t, progress, drop=0.6, shift=0.1)

    def excursion(self, ctx):
        return y_down_cm(ctx, "wrist")

    def detect(self, f):
        return lying_detect(f) * (1.0 if f.view in ("front", "oblique") else 0.9)
