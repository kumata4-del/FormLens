"""Barbell bench press (side view).

Camera-position independent: joint / forearm angles are 3D, heights are vertical
image travel. Only the bar's
position *along the body* (bar_x, the J curve) needs the side or an oblique
view - from the head or foot end that axis points at the camera."""
from __future__ import annotations

from ._common import forearm_from_vertical, rise_cm, y_down_cm
from ._press import (bar_height_cm, bar_x_rel_cm, bounce, j_curve,
                     lying_detect, press_ghost_lines)
from .base import BaseExercise, Metric, Rule, Variant


class BenchPress(BaseExercise):
    key = "bench_press"
    name = "BENCH PRESS"
    name_ja = "バーベルベンチプレス"
    body_part = "chest"
    order = 1
    camera_angle = ("side",)
    description_ja = "バー軌道(Jカーブ)・ボトム深さ/バウンス・前腕の垂直性・臀部浮き・エキセントリック速度を評価"
    first_phase = "eccentric"
    min_rom = 8.0
    velocity_point = "wrist"

    variants = [Variant("flat", "BENCH PRESS", "バーベルベンチプレス")]
    tracked_metrics = [
        Metric("bar_h", "BAR", bar_height_cm, unit="cm", fmt="{:.0f}", label_ja="バー高さ(肩基準)"),
        Metric("bar_x", "BAR X", bar_x_rel_cm, unit="cm", fmt="{:+.1f}", hud=False,
               views=("side", "oblique"), label_ja="バー水平位置(肩基準)"),
        Metric("elbow", "ELBOW", lambda c: c.angle("shoulder", "elbow", "wrist"),
               segments=("upper_arm",), label_ja="肘角度"),
        Metric("forearm", "FOREARM", forearm_from_vertical, good=(None, 12), warn=(None, 20),
               phases=("ECC", "BTM", "CON"), segments=("forearm",), label_ja="前腕の傾き"),
        Metric("hip_lift", "HIPS", lambda c: rise_cm(c, "hip"), unit="cm", good=(None, 2),
               warn=(None, 4), segments=("hips", "thigh"), fmt="{:.1f}", label_ja="臀部の浮き"),
    ]
    scoring_rules = [
        Rule("depth", "ボトム深さ", "bar_h@turn", (None, 14), 10, 15, "cm",
             good_msg="バーを胸まで下ろしてフルレンジを確保",
             high_msg="ボトムが浅い：バーが肩から {value}cm 上で切り返し",
             advice_high="バーをみぞおち〜乳首の高さで胸に軽く触れるまで下ろしましょう。"),
        Rule("j_curve", "バー軌道(Jカーブ)", j_curve, (2, 18), 6, 10, "cm", "{:+.1f}",
             good_msg="トップは肩の上・ボトムは胸の下部という自然な J カーブ",
             low_msg="J カーブが不足：ボトムでのバー位置が {value}cm（肩寄り/頭側）",
             high_msg="バーが足側へ {value}cm 流れています",
             advice_low="下ろす位置はみぞおち寄りに。肘を軽く畳み (45〜70°)、肩への負担を減らしましょう。",
             advice_high="ボトム位置が低すぎます。乳首〜みぞおちの間に下ろし、押し上げで肩の上へ戻しましょう。",
             views=("side", "oblique")),
        Rule("forearm", "前腕の垂直性", "forearm@turn", (None, 12), 12, 15,
             good_msg="ボトムで前腕がほぼ垂直（力が真っ直ぐバーに伝達）",
             high_msg="ボトムで前腕が {value}° 傾いています",
             advice_high="グリップ幅を調整し、ボトムで手首が肘の真上に来る位置を探しましょう。"),
        Rule("bounce", "バウンス", bounce, (None, 0.30), 0.3, 12, "m/s", "{:.2f}",
             good_msg="胸でのバウンスなしで切り返し",
             high_msg="ボトム直前の速度 {value}m/s：胸でバウンスさせています",
             advice_high="ボトム手前で減速し、胸に触れたら一瞬静止してから押し上げましょう。"),
        Rule("hip_lift", "臀部の浮き", "hip_lift@max", (None, 2.0), 4, 15, "cm", "{:.1f}",
             good_msg="臀部をベンチに接地したまま挙上", high_msg="臀部が {value}cm 浮いています",
             advice_high="脚の踏ん張りは床を前後に押す方向へ。重量を少し下げて臀部接地を優先しましょう。"),
        Rule("ecc_tempo", "下降テンポ", "ecc_time", (1.0, None), 0.6, 10, "s", "{:.1f}",
             good_msg="エキセントリックを 1 秒以上かけて制御", low_msg="下降が速すぎます（{value}s）",
             advice_low="2 秒かけてバーを下ろし、肩甲骨の寄せを保ちましょう。"),
    ]
    ghost_root = "shoulder"

    def ghost_lines(self, ctx, ghost, t, progress):
        return press_ghost_lines(ctx, ghost, t, progress, drop=0.35, shift=0.3)

    def excursion(self, ctx):
        return y_down_cm(ctx, "wrist")

    def detect(self, f):
        # side view cannot tell a bar from dumbbells -> bench is the default
        return lying_detect(f) * (1.0 if f.view == "side" else 0.85)
