"""Push-up (side view).

Camera-position independent: body line, head position and elbow are 3D angles,
heights are vertical image travel."""
from __future__ import annotations

from ..core import geometry as G
from ._common import band, body_line_dev, y_down_cm
from .base import BaseExercise, Metric, Rule, Variant


def head_drop(ctx):
    """Head relative to the trunk line (deg): + = head drops toward the floor
    (the ear in front of the hip-shoulder line), - = head lifted. 3D bend of the
    hip - shoulder - ear line (left-right mid-points)."""
    return -ctx.line_dev("hip", "shoulder", "ear")


def chest_height_cm(ctx):
    """Shoulder height above the wrist (cm)."""
    return ctx.up_cm("wrist", "shoulder")


def hands_vs_feet_cm(ctx):
    """Hands higher than feet (cm): + incline push-up, - decline push-up."""
    return G.nanmedian_safe(ctx.up_cm("ankle", "wrist"), 0.0)


class PushUp(BaseExercise):
    key = "push_up"
    name = "PUSH-UP"
    name_ja = "プッシュアップ"
    body_part = "chest"
    order = 3
    camera_angle = ("side",)
    description_ja = "頭〜肩〜腰〜足首の一直線(腰落ち/尻上がり)・胸の深さ・肘角度・テンポを評価"
    first_phase = "eccentric"
    min_rom = 6.0
    velocity_point = "shoulder"

    variants = [
        Variant("incline", "INCLINE PUSH-UP", "インクラインプッシュアップ",
                lambda c: hands_vs_feet_cm(c) > 20),
        Variant("decline", "DECLINE PUSH-UP", "デクラインプッシュアップ",
                lambda c: hands_vs_feet_cm(c) < -20),
        Variant("standard", "PUSH-UP", "プッシュアップ"),
    ]
    tracked_metrics = [
        Metric("hip_line", "BODY LINE", body_line_dev, good=(-8, 8), warn=(-15, 15),
               segments=("trunk", "thigh", "shank"), fmt="{:+.0f}",
               label_ja="体幹ライン(+腰落ち/-尻上がり)"),
        Metric("head", "HEAD", head_drop, good=(-15, 20), warn=(-25, 30), segments=("neck",),
               fmt="{:+.0f}", label_ja="頭の位置(+下がり)"),
        Metric("elbow", "ELBOW", lambda c: c.angle("shoulder", "elbow", "wrist"),
               good=(None, 95), warn=(None, 110), phases=("BTM",),
               segments=("upper_arm", "forearm"), label_ja="肘角度"),
        Metric("chest_h", "CHEST", chest_height_cm, unit="cm",
               label_ja="肩の高さ(手首基準)"),
    ]
    scoring_rules = [
        Rule("sag", "腰落ち", "hip_line@max", (None, 8), 10, 20, "°", "{:+.0f}",
             good_msg="腰が落ちず体幹が一直線", high_msg="腰が {value}° 落ちています",
             advice_high="お腹を引き締め、お尻を軽く締めて骨盤を後傾ぎみに保ちましょう。"),
        Rule("pike", "尻上がり", "hip_line@min", (-10, None), 10, 12, "°", "{:+.0f}",
             good_msg="お尻が上がらず体幹が一直線", low_msg="お尻が {value}° 上がっています",
             advice_low="頭からかかとまで一本の板のように。お尻を下げ、肩の真下に手を置きましょう。"),
        Rule("depth", "胸の深さ", "elbow@min", (None, 90), 30, 20,
             good_msg="肘 90° 以下まで胸を下ろすフルレンジ",
             high_msg="ボトムが浅い：肘角度 {value}°",
             advice_high="胸が床から拳一つの高さになるまで下ろしましょう。難しければ膝つきで深さを優先。"),
        Rule("lockout", "トップの伸展", "elbow@max", (155, None), 20, 8,
             good_msg="トップで肘をしっかり伸展", low_msg="トップで肘が伸び切っていません（{value}°）",
             advice_low="毎レップ肘を伸ばし切り、肩甲骨を開いてから次のレップへ。"),
        Rule("head", "頭の位置", "head@max", (None, 20), 15, 8, "°", "{:+.0f}",
             good_msg="頭が体幹の延長線上に保たれている", high_msg="頭が {value}° 下がっています",
             advice_high="視線を手の少し前に置き、首を体幹の延長線上に保ちましょう。"),
        Rule("ecc_tempo", "下降テンポ", "ecc_time", (0.8, None), 0.5, 10, "s", "{:.1f}",
             good_msg="下降を 0.8 秒以上かけて制御", low_msg="下降が速すぎます（{value}s）",
             advice_low="2 秒で下ろし 1 秒で押す、のテンポで筋への刺激を高めましょう。"),
    ]
    ghost_root = "ankle"

    def ghost_angles(self, ctx, t, progress):
        # the athlete's own ankle -> shoulder line (sagittal inclination, 3D), made straight
        line = float(ctx.incline("ankle", "shoulder")[t])
        return {"shank": line, "thigh": line, "trunk": line, "neck": line}

    def excursion(self, ctx):
        return y_down_cm(ctx, "shoulder")

    def detect(self, f):
        return (band(f.trunk_incl, 62, None, 15) * band(f.face_up, None, 0.02, 0.08)
                * band(f.feet_below_hip, None, 0.45, 0.3)
                * band(f.knee_med, 145, None, 25) * band(f.elbow_rng, 35, None, 25)
                * band(f.wrist_over_shoulder, None, 0.2, 0.3) * band(f.shoulder_motion, 0.12, None, 0.1))
