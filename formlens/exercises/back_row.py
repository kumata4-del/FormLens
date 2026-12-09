"""Rowing: bent-over / seated / one-arm (side view). Variant auto-classified.

Camera-position independent: the rep signal is the 3D shoulder-wrist distance,
trunk lean / elbow are 3D angles and the variants are decided from 3D angles
and distances. The elbow's offset behind the back plane is a fore-aft quantity
(side / oblique only), the lumbar contour a silhouette (side only)."""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ._common import band, range_in_rep, trunk_lean
from .base import BaseExercise, ContourCheck, Metric, Rule, Variant


def _wrist_motion(ctx, side):
    """Range of the shoulder-wrist distance of one arm over the clip (cm, 3D)."""
    d = ctx.dist_cm("shoulder", "wrist", side)
    d = d[np.isfinite(d)]
    return float(np.percentile(d, 95) - np.percentile(d, 5)) if d.size else 0.0


def is_seated(ctx) -> bool:
    thigh = np.abs(ctx.incline("hip", "knee"))
    thigh = np.where(thigh > 90, 180 - thigh, thigh)
    trunk = np.abs(trunk_lean(ctx))
    return bool(G.nanmedian_safe(thigh, 0) > 55 and G.nanmedian_safe(trunk, 90) < 40)


def is_one_arm(ctx) -> bool:
    ml, mr = _wrist_motion(ctx, "left"), _wrist_motion(ctx, "right")
    lo, hi = min(ml, mr), max(ml, mr)
    raw_ok = (~ctx.seq.imputed[:, [15, 16]]).mean() > 0.6
    return bool(raw_ok and hi > 0 and lo / hi < 0.35)


def elbow_back(ctx):
    """Elbow position relative to the hip-shoulder line (cm, + = behind the back
    plane). A fore-aft offset: declared ``views: ["side", "oblique"]``."""
    return ctx.offset_from_trunk("elbow")


def torso_rise(ctx, rep):
    return range_in_rep(ctx, ctx.series["torso"], rep)


class Row(BaseExercise):
    key = "row"
    name = "ROW"
    name_ja = "ローイング"
    body_part = "back"
    order = 3
    camera_angle = ("side",)
    description_ja = "ベントオーバー/シーテッド/ワンハンドの自動分類・上体起こし(チーティング)・腰の丸まり(輪郭)・肘の引き切り・テンポを評価"
    first_phase = "concentric"
    min_rom = 10.0
    velocity_point = "wrist"
    velocity_axis = "path"

    variants = [
        Variant("seated", "SEATED ROW", "シーテッドロウ", is_seated),
        Variant("one_arm", "ONE-ARM ROW", "ワンハンドロウ", is_one_arm),
        Variant("bent_over", "BENT-OVER ROW", "ベントオーバーロウ"),
    ]
    tracked_metrics = [
        Metric("torso", "TORSO", lambda c: np.abs(trunk_lean(c)), segments=("trunk",),
               label_ja="体幹角度(鉛直から)"),
        Metric("elbow_back", "ELBOW", elbow_back, unit="cm", good=(0, None), warn=(-6, None),
               phases=("PEAK",), segments=("upper_arm",), fmt="{:+.0f}",
               label_ja="肘の引き切り(背面ライン基準)", views=("side", "oblique")),
        Metric("elbow", "ELBOW ANG", lambda c: c.angle("shoulder", "elbow", "wrist"),
               segments=("forearm",), label_ja="肘角度"),
    ]
    contour_checks = [ContourCheck(good=(-10, 8), warn=(-16, 14), label_ja="腰部の丸まり")]
    scoring_rules = [
        Rule("rom", "肘の引き切り", "elbow_back@max", (0, None), 10, 18, "cm", "{:+.0f}",
             good_msg="肘を背面ラインまで引き切れている",
             low_msg="引き切り不足：肘が背面ラインより {value}cm 手前",
             advice_low="肘を天井（後方）へ引き、肩甲骨を寄せ切ってから戻しましょう。"),
        Rule("cheat", "上体起こし(チーティング)", torso_rise, (None, 10), 12, 18, "°",
             good_msg="上体の角度を固定したまま引けている",
             high_msg="1 レップ中に上体が {value}° 起き上がっています（反動）",
             advice_high="上体の角度を固定し、重量を下げて背中で引く感覚を優先しましょう。"),
        Rule("round", "腰の丸まり", "low_back@max", (None, 8), 10, 15, "°", "{:+.0f}",
             good_msg="腰部ニュートラルを維持", high_msg="引き動作中に腰部が {value}° 丸まっています",
             advice_high="胸を張って骨盤を前傾させ、腹圧で腰を固めてから引きましょう。"),
        Rule("ecc", "戻しのテンポ", "ecc_time", (1.0, None), 0.6, 10, "s", "{:.1f}",
             good_msg="戻しを 1 秒以上かけて制御", low_msg="戻しが速すぎます（{value}s）",
             advice_low="ウエイトを下ろす局面も 2 秒かけ、広背筋のストレッチを感じましょう。"),
    ]

    def ghost_root_for(self, ctx):
        return "hip" if ctx.variant is not None and ctx.variant.key == "seated" else "ankle"

    def ghost_angles(self, ctx, t, progress):
        # the athlete's own start posture (sagittal inclinations, 3D): the ghost
        # keeps it and only the arms perform the ideal pull
        frames = ctx.baseline_frames()
        base = {}
        for seg, (a, b) in {"trunk": ("hip", "shoulder"), "thigh": ("knee", "hip"),
                            "shank": ("ankle", "knee")}.items():
            inc = ctx.cached(("row", "ghost", seg, ctx.side), lambda a=a, b=b: ctx.incline(a, b))
            base[seg] = float(np.nanmedian(inc[frames]))
        if ctx.variant is not None and ctx.variant.key == "seated":
            base["trunk"] = 0.0
            return {**base, "upper_arm": 95 + (205 - 95) * progress,
                    "forearm": 90 + 10 * progress, "neck": 0.0}
        top_arm = base["trunk"] + 180 + 20
        return {**base, "upper_arm": 180 + (top_arm - 180) * progress, "forearm": 180.0,
                "neck": base["trunk"]}

    def select_side(self, ctx):
        if is_one_arm(ctx):
            return "left" if _wrist_motion(ctx, "left") > _wrist_motion(ctx, "right") else "right"
        return None

    def excursion(self, ctx):
        return -ctx.dist_cm("shoulder", "wrist")

    def detect(self, f):
        bent = (band(f.trunk_incl, 25, 85, 15) * band(f.elbow_rng, 35, None, 25)
                * band(f.hip_motion, None, 0.12, 0.12) * band(f.wrist_over_shoulder, None, 0.1, 0.2)
                * band(f.face_up, None, 0.05, 0.1) * band(f.shoulder_motion, None, 0.15, 0.15)
                * band(f.feet_below_hip, 0.4, None, 0.3))
        seated = (band(f.thigh_incl, 55, None, 25) * band(f.trunk_incl, None, 40, 15)
                  * band(f.wrist_rel_x_rng, 0.35, None, 0.2) * band(f.wrist_over_head, None, 0.05, 0.1)
                  * band(f.elbow_rng, 35, None, 25)
                  # a row dwells with the arms long; a seated chest machine dwells with the hands at the chest
                  * band(f.wrist_ahead, 0.75, None, 0.3))
        return max(bent, seated)
