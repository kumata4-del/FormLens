"""Barbell / dumbbell curl (side view)."""
from __future__ import annotations

import numpy as np

from ._common import band, elbow_drift_cm, padded, range_in_rep, trunk_lean, upper_arm_from_down
from .base import BaseExercise, Metric, Rule, Variant


def _lr_corr(ctx) -> float:
    a = ctx.angle("shoulder", "elbow", "wrist", "left")
    b = ctx.angle("shoulder", "elbow", "wrist", "right")
    ok = np.isfinite(a) & np.isfinite(b) & ~ctx.seq.imputed[:, 15] & ~ctx.seq.imputed[:, 16]
    if ok.sum() < 10 or np.std(a[ok]) < 5 or np.std(b[ok]) < 5:
        return 1.0
    return float(np.corrcoef(a[ok], b[ok])[0, 1])


def image_track(ctx, joint: str = "wrist") -> np.ndarray:
    """Image track (T, 2) px of the joint as the HUD draws it (strobe trail)."""
    if ctx.view in ("front", "back"):
        return ctx.mid(joint)
    return ctx.P(joint)


def sagittal_track(ctx, joint: str = "wrist", side=None) -> np.ndarray:
    """Track of a joint inside the athlete's sagittal plane, (T, 2) in image px:
    x = fore-aft position, y = image y (height). The speed along this track is
    the speed of the hand on its arc, wherever the camera stands.

    A plain image track loses the fore-aft part of the arc as the camera moves
    to the front (x shrinks with cos(yaw)). Here the image x is corrected like
    ``ctx.ahead_cm``: the left-right part - known from the 3D landmarks - is
    taken out and the rest is divided by the visible share of the forward axis.
    Side-on this is exactly the image track. Nearly head-on the fore-aft axis is
    the camera's depth axis and only the 3D depth estimate is left.
    Without 3D landmarks: the image track."""
    if not ctx.has3d:
        return image_track(ctx, joint)
    p = ctx.P(joint, side)
    w = ctx.W(joint, side)
    fx = float(ctx.fwd3[0])
    if abs(fx) < 0.35:
        x = (w @ ctx.fwd3) * ctx.px_per_m           # world metres -> image px
    else:
        x = (p[:, 0] - (w @ ctx.lat3) * ctx.px_per_m * ctx.lat3[0]) / fx
    return np.stack([np.asarray(x, dtype=np.float64), p[:, 1]], axis=1)


class ArmMixin:
    """Shared by the arm exercises.

    Velocity point (spec ``velocity_point: "wrist_track"``): the wrist on its
    arc in the sagittal plane; the strobe trail on the HUD stays the wrist as
    seen in the picture."""

    def wrist_track(self, ctx):
        return sagittal_track(ctx, "wrist")

    def strobe_tracks(self, ctx):
        return [image_track(ctx, "wrist")]


def swing(ctx):
    """Trunk lean relative to the start posture (deg, - = leaning back)."""
    return ctx.relative_to_baseline(trunk_lean(ctx))


def elbow_fix(ctx, rep):
    return range_in_rep(ctx, ctx.series["elbow_drift"], rep)


def extension(ctx, rep):
    return padded(ctx, "elbow", rep, 0.4, np.max)


class Curl(ArmMixin, BaseExercise):
    key = "curl"
    name = "CURL"
    name_ja = "バーベル/ダンベルカール"
    body_part = "arms"
    order = 1
    camera_angle = ("side",)
    description_ja = "肘の固定性(前後ブレ)・上体のスイング・フルROM(伸展〜収縮)・エキセントリック速度を評価"
    first_phase = "concentric"
    min_rom = 40.0          # degrees of elbow flexion
    velocity_point = "wrist_track"
    velocity_axis = "path"

    variants = [
        Variant("alternating", "ALTERNATING DB CURL", "オルタネイトダンベルカール",
                lambda c: _lr_corr(c) < -0.2),
        Variant("standard", "BARBELL / DB CURL", "バーベル/ダンベルカール"),
    ]
    tracked_metrics = [
        Metric("elbow", "ELBOW", lambda c: c.angle("shoulder", "elbow", "wrist"),
               segments=("forearm",), label_ja="肘角度"),
        Metric("elbow_drift", "ELB DRIFT", elbow_drift_cm, unit="cm", good=(-4, 4), warn=(-7, 7),
               segments=("upper_arm",), fmt="{:+.1f}", label_ja="肘の前後ブレ", views=("side", "oblique")),
        Metric("upper_arm", "U-ARM", upper_arm_from_down, good=(-12, 18), warn=(-20, 28),
               segments=("upper_arm",), fmt="{:+.0f}", label_ja="上腕の角度(鉛直下基準)"),
        Metric("swing", "SWING", swing, good=(-5, 5), warn=(-10, 10), segments=("trunk",),
               fmt="{:+.0f}", label_ja="上体のスイング"),
    ]
    scoring_rules = [
        Rule("elbow_fix", "肘の固定", elbow_fix, (None, 5), 6, 15, "cm", "{:.1f}",
             good_msg="肘を体側に固定したまま挙上", high_msg="肘が前後に {value}cm ブレています",
             advice_high="肘を脇腹に軽く当てて固定し、前腕だけを動かすイメージで。", views=("side", "oblique")),
        Rule("upper_arm", "上腕の振り上げ", "upper_arm@max", (None, 20), 15, 10, "°", "{:+.0f}",
             good_msg="上腕を垂直に保ち三角筋の関与を抑制", high_msg="トップで上腕が {value}° 前に出ています",
             advice_high="トップで肘を前に出さず、上腕二頭筋の収縮で止めましょう。"),
        Rule("swing_back", "上体のスイング", "swing@min", (-5, None), 8, 15, "°", "{:+.0f}",
             good_msg="上体の反動なしで挙上", low_msg="上体が {value}° 後ろへ反っています（反動）",
             advice_low="壁に背中をつける・プリーチャーカールで反動なしの感覚を覚えましょう。"),
        Rule("extension", "ボトムの伸展", extension, (150, None), 25, 12,
             good_msg="ボトムで肘をしっかり伸ばすフルレンジ",
             low_msg="ボトムで肘が伸び切っていません（{value}°）",
             advice_low="毎レップ肘を伸ばし切り、二頭筋のストレッチを使いましょう。"),
        Rule("contraction", "トップの収縮", "elbow@min", (None, 60), 30, 12,
             good_msg="トップまでしっかり巻き上げ", high_msg="トップの巻き上げ不足（肘角度 {value}°）",
             advice_high="前腕が垂直を越えるまで巻き上げ、トップで一瞬絞りましょう。"),
        Rule("ecc", "下降テンポ", "ecc_time", (1.2, None), 0.7, 10, "s", "{:.1f}",
             good_msg="下降を 1.2 秒以上かけて制御", low_msg="下降が速すぎます（{value}s）",
             advice_low="下ろす局面は 2〜3 秒かけて、ネガティブで効かせましょう。"),
    ]
    ghost_root = "hip"
    ghost_keyframes = [
        (0.0, {"trunk": 0, "neck": 0, "upper_arm": 180, "forearm": 178}),
        (1.0, {"trunk": 0, "neck": 0, "upper_arm": 178, "forearm": 25}),
    ]

    def excursion(self, ctx):
        flex = 180.0 - ctx.angle("shoulder", "elbow", "wrist")
        if _lr_corr(ctx) < -0.2:
            other = 180.0 - ctx.angle("shoulder", "elbow", "wrist", ctx.other_side)
            flex = np.fmax(flex, other)
        return flex

    def detect(self, f):
        return (band(f.trunk_incl, None, 25, 15) * band(f.elbow_rng, 70, None, 25)
                * band(f.elbow_min, None, 65, 20) * band(f.upper_arm_rng, None, 30, 20)
                * band(f.wrist_over_head, None, 0.02, 0.05) * band(f.hip_motion, None, 0.08, 0.08)
                * band(f.wrist_rel_y_rng, 0.3, None, 0.2)
                # the elbows stay at the sides (an upright row lifts them out sideways)
                * band(f.shoulder_rng, None, 40, 20))
