"""Pull-up / chin-up (back or side view).

Camera-position independent: the rep signal and the chin height are vertical
distances, elbow / hip are 3D joint angles, the grip width and the forward
drive of the elbows (pull-up vs chin-up) come from the 3D world landmarks. The
fore-aft leg swing (kipping) is the camera's depth axis from the front / back
and is only measured from the side / at an angle; the hip angle still catches a
kip from behind."""
from __future__ import annotations

import numpy as np

from ..core import geometry as G
from ._common import band, padded, range_in_rep, upper_arm_from_down, y_up_cm
from .base import BaseExercise, Metric, Rule, Variant


def grip_ratio(ctx) -> float:
    """Grip width / shoulder width (clip medians of the left-right distances).
    3D, so the same from any camera position; without world landmarks it is the
    image width, which only a front / back view shows (see :func:`grip_known`)."""
    gw = G.nanmedian_safe(np.abs(ctx.lateral_cm("wrist", "wrist", "right", "left")))
    sw = G.nanmedian_safe(np.abs(ctx.lateral_cm("shoulder", "shoulder", "right", "left")))
    return gw / sw if np.isfinite(gw) and np.isfinite(sw) and sw > 1 else np.nan


def grip_known(ctx) -> bool:
    """The grip width is measurable: always in 3D, in 2D only from the front / back."""
    return bool(ctx.has3d or ctx.view in ("front", "back"))


def _two_link(s, w, l1, l2, out):
    """Elbow of a two-link arm from shoulder s to wrist w, bulging to the side ``out``."""
    v = w - s
    d = float(np.clip(np.linalg.norm(v), abs(l1 - l2) + 1e-6, l1 + l2 - 1e-6))
    u = v / (np.linalg.norm(v) or 1.0)
    a = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    h = float(np.sqrt(max(l1 * l1 - a * a, 0.0)))
    n = np.array([-u[1], u[0]])
    if n[0] * out < 0:
        n = -n
    return s + a * u + h * n


def frontal_hang_ghost(ctx, t, progress):
    """Front / back view ghost: the body hangs from the athlete's own grip and
    rises from a full dead hang (p=0) until the chin clears the bar (p=1),
    legs straight down, no swing."""
    p = float(np.clip(progress, 0.0, 1.0)) if np.isfinite(progress) else 0.0
    wr = {s: ctx.P("wrist", s)[t] for s in ("left", "right")}
    sh = {s: ctx.P("shoulder", s)[t] for s in ("left", "right")}
    hp = {s: ctx.P("hip", s)[t] for s in ("left", "right")}
    if not all(np.isfinite(v).all() for d in (wr, sh, hp) for v in d.values()):
        return None
    bar_y = (wr["left"][1] + wr["right"][1]) / 2
    lu = {s: ctx.seg_len("shoulder", "elbow", s) for s in sh}
    lf = {s: ctx.seg_len("elbow", "wrist", s) for s in sh}
    hang = np.mean([np.sqrt(max((0.97 * (lu[s] + lf[s])) ** 2 - (wr[s][0] - sh[s][0]) ** 2,
                                (0.3 * (lu[s] + lf[s])) ** 2)) for s in sh])
    top = 0.7 * np.mean([ctx.seg_len("shoulder", "ear", s) for s in sh])
    sy = bar_y + hang + (top - hang) * p
    mid_x = (sh["left"][0] + sh["right"][0]) / 2
    S = {s: np.array([sh[s][0], sy]) for s in sh}
    lines = [(S["left"], S["right"])]
    for s in sh:
        out = np.sign(sh[s][0] - mid_x) or (1.0 if s == "left" else -1.0)
        el = _two_link(S[s], wr[s], lu[s], lf[s], out)
        lines += [(S[s], el), (el, wr[s])]
    hip_y = sy + ctx.trunk_len()
    Hp = {s: np.array([mid_x + (hp[s][0] - (hp["left"][0] + hp["right"][0]) / 2), hip_y]) for s in sh}
    lines += [(np.array([mid_x, sy]), np.array([mid_x, hip_y])), (Hp["left"], Hp["right"])]
    for s in sh:
        kn = Hp[s] + np.array([0.0, ctx.seg_len("hip", "knee", s)])
        lines += [(Hp[s], kn), (kn, kn + np.array([0.0, ctx.seg_len("knee", "ankle", s)]))]
    return lines


def hang_ghost(ctx, ghost, t, progress):
    """The hang ghost for every camera position (3D landmarks): the same body as
    :func:`frontal_hang_ghost` - hanging from the athlete's own grip, rising from
    a full dead hang (p=0) until the chin clears the bar (p=1), trunk and legs
    straight down - built in the world and drawn through the image axes. The
    segments have their true lengths, the wrist-shoulder offset counts in all
    three axes and the elbow hangs below the shoulder-wrist line, turned the way
    the athlete's own arm bends (out to the sides with a wide overhand grip,
    forward in a chin-up). From behind this is the frontal figure, from the side
    the same body in profile."""
    p = float(np.clip(progress, 0.0, 1.0)) if np.isfinite(progress) else 0.0
    sides = ("left", "right") if ghost.both_sides else (ctx.side,)
    L, k = ghost._len, ctx.px_per_m

    def P(n, s):
        return ctx.P(n, s)[t]

    def rel(a, b, s):
        # a -> b on the image scale: image x / y, depth from the world landmarks
        d = P(b, s) - P(a, s)
        return np.array([d[0], d[1], (ctx.W(b, s)[t][2] - ctx.W(a, s)[t][2]) * k])

    arm = {s: rel("shoulder", "wrist", s) for s in sides}
    upper = {s: rel("shoulder", "elbow", s) for s in sides}
    if not all(np.isfinite(v).all() for d in (arm, upper) for v in d.values())             or not all(np.isfinite(P("hip", s)).all() for s in sides):
        return None
    reach = {s: L[s]["upper_arm"] + L[s]["forearm"] for s in sides}
    hang = np.mean([np.sqrt(max((0.97 * reach[s]) ** 2 - arm[s][0] ** 2 - arm[s][2] ** 2, (0.3 * reach[s]) ** 2))
                    for s in sides])
    top = 0.7 * np.mean([L[s]["neck"] for s in sides])
    sy = float(np.mean([P("wrist", s)[1] for s in sides])) + hang + (top - hang) * p
    S = {s: np.array([P("shoulder", s)[0], sy]) for s in sides}
    lines = [(S["left"], S["right"])] if len(sides) == 2 else []
    for s in sides:
        wr, l1, l2 = P("wrist", s), L[s]["upper_arm"], L[s]["forearm"]
        v = np.array([wr[0] - S[s][0], wr[1] - sy, arm[s][2]])
        d = float(np.clip(np.linalg.norm(v), abs(l1 - l2) + 1e-6, l1 + l2 - 1e-6))
        u = v / (np.linalg.norm(v) or 1.0)
        a = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
        h = float(np.sqrt(max(l1 * l1 - a * a, 0.0)))
        # elbow direction (pole): down, a little outward, and where the athlete's own
        # elbow sits off the shoulder-wrist line (in upper-arm lengths)
        ua = arm[s] / (np.linalg.norm(arm[s]) or 1.0)
        b = (np.array([0.0, 1.0, 0.0]) + 0.35 * (1.0 if s == "left" else -1.0) * ctx.lat3
             + (upper[s] - (upper[s] @ ua) * ua) / (l1 or 1.0))
        n = b - (b @ u) * u
        n = n / (np.linalg.norm(n) or 1.0)
        el = S[s] + (a * u + h * n)[:2]
        lines += [(S[s], el), (el, wr)]
    mid_x = float(np.mean([S[s][0] for s in sides]))
    hip_mid = float(np.mean([P("hip", s)[0] for s in sides]))
    hip_y = sy + float(np.mean([L[s]["trunk"] for s in sides]))
    Hp = {s: np.array([mid_x + P("hip", s)[0] - hip_mid, hip_y]) for s in sides}
    lines.append((np.array([mid_x, sy]), np.array([mid_x, hip_y])))
    if len(sides) == 2:
        lines.append((Hp["left"], Hp["right"]))
    for s in sides:
        kn = Hp[s] + np.array([0.0, L[s]["thigh"]])
        lines += [(Hp[s], kn), (kn, kn + np.array([0.0, L[s]["shank"]]))]
    return lines


def elbow_forward(ctx, side: str | None = None):
    """How far the elbow points to the front (deg, + = in front of the
    shoulder): the angle of the upper arm out of the frontal plane. ~0 in the
    dead hang and when the elbows travel out to the sides (pull-up), clearly +
    at the top of a chin-up. Without 3D: the side-view angle from straight down."""
    if ctx.has3d:
        v = ctx.vec3("shoulder", "elbow", side)
        with np.errstate(invalid="ignore", divide="ignore"):
            s = (v @ ctx.fwd3) / np.linalg.norm(v, axis=-1)
        return np.degrees(np.arcsin(np.clip(s, -1.0, 1.0)))
    return upper_arm_from_down(ctx, side)


def _is_chinup(ctx) -> bool:
    """Narrow (supinated) grip, or the elbows driven forward at the top. Both are
    3D quantities, so the answer does not depend on where the camera stands; in
    the 2D fallback only the one the view shows is used."""
    r = grip_ratio(ctx)
    narrow = bool(grip_known(ctx) and np.isfinite(r) and r < 1.2)
    tops = [ctx.series["upper_arm"][rep.turn] for rep in ctx.reps]
    forward = bool(tops) and float(np.nanmedian(tops)) > 18
    if ctx.has3d:
        return narrow or forward
    return narrow if ctx.view in ("front", "back") else forward


def chin_over_bar(ctx):
    """Chin (approx. nose - 3%% trunk) above the bar/hands (cm): a vertical
    distance, true to scale from every camera position."""
    chin = ctx.P("nose") if ctx.view != "back" else ctx.mid("ear")
    return ctx.dy_cm(ctx.mid("wrist") if ctx.view in ("front", "back") else ctx.P("wrist"), chin)


def swing(ctx):
    """Fore-aft ankle travel relative to the shoulders (cm, kipping). Declared
    ``views: ["side", "oblique"]``: from the front / back it is the depth axis."""
    x = ctx.ahead_cm("shoulder", "ankle")
    return x - ctx.baseline(x)


def kip_swing(ctx, rep):
    return range_in_rep(ctx, ctx.series["swing"], rep)


def hip_flex_change(ctx, rep):
    return range_in_rep(ctx, ctx.series["hip"], rep)


def hang_extension(ctx, rep):
    return padded(ctx, "elbow", rep, 0.5, np.max)


class PullUp(BaseExercise):
    key = "pull_up"
    name = "PULL-UP"
    name_ja = "懸垂（プルアップ/チンアップ）"
    body_part = "back"
    order = 1
    camera_angle = ("back", "side")
    description_ja = "プルアップ/チンアップの分類・ボトム伸展〜トップ引き切り(ROM)・キッピング検知・エキセントリック制御を評価"
    first_phase = "concentric"
    min_rom = 10.0
    velocity_point = "shoulder"

    variants = [
        Variant("chin_up", "CHIN-UP", "チンアップ（逆手・狭め）", _is_chinup),
        Variant("pull_up", "PULL-UP", "プルアップ（順手・広め）"),
    ]
    tracked_metrics = [
        Metric("chin", "CHIN/BAR", chin_over_bar, unit="cm", good=(0, None), warn=(-6, None),
               phases=("PEAK",), segments=("neck",), fmt="{:+.0f}", label_ja="顎の高さ(バー基準)"),
        Metric("elbow", "ELBOW", lambda c: c.angle("shoulder", "elbow", "wrist"),
               segments=("upper_arm", "forearm"), label_ja="肘角度"),
        Metric("swing", "SWING", swing, unit="cm", good=(-6, 6), warn=(-12, 12),
               segments=("thigh", "shank"), fmt="{:+.0f}", label_ja="脚の振り", views=("side", "oblique")),
        Metric("hip", "HIP", lambda c: c.angle("shoulder", "hip", "knee"), hud=False,
               label_ja="股関節角度"),
        Metric("upper_arm", "U-ARM", elbow_forward, hud=False, label_ja="上腕の向き"),
    ]
    scoring_rules = [
        Rule("top", "トップの引き切り", "chin@max", (0, None), 10, 20, "cm", "{:+.0f}",
             good_msg="毎レップ顎がバーを越えるまで引き切り",
             low_msg="引き切り不足：顎がバーより {value}cm（マイナス=下）",
             advice_low="胸をバーに近づける意識で肩甲骨を下げ切りましょう。届かない場合はバンド補助で可動域を優先。"),
        Rule("hang", "ボトムの伸展", hang_extension, (155, None), 25, 15,
             good_msg="ボトムで肘を伸ばし切るフルレンジ",
             low_msg="ボトムで肘が伸び切っていません（{value}°）",
             advice_low="毎レップ腕を伸ばし切ってから引き始め、広背筋のストレッチを使いましょう。"),
        Rule("kip", "キッピング(脚振り)", kip_swing, (None, 10), 15, 15, "cm", "{:.0f}",
             good_msg="反動・脚振りなしのストリクトな動作",
             high_msg="脚が {value}cm 振れています（キッピング）",
             advice_high="脚を揃えて軽く前に出し、体幹を固めて反動なしで引きましょう。",
             views=("side", "oblique")),
        Rule("hip_kip", "股関節の反動", hip_flex_change, (None, 25), 20, 10, "°",
             good_msg="股関節の曲げ伸ばしによる反動なし",
             high_msg="股関節が {value}° 屈伸しています（反動）",
             advice_high="腹圧を入れて骨盤を固定し、腕と背中だけで引き上げましょう。"),
        Rule("ecc", "エキセントリック制御", "ecc_time", (1.0, None), 0.6, 12, "s", "{:.1f}",
             good_msg="下降を 1 秒以上かけて制御", low_msg="下降が速すぎます（{value}s、落下気味）",
             advice_low="2 秒かけて下りると、ネガティブ局面の刺激で回数も伸びやすくなります。"),
    ]
    ghost_root = "wrist"
    ghost_keyframes = [
        (0.0, {"forearm": 0, "upper_arm": 0, "trunk": 0, "neck": 0, "thigh": -3, "shank": 3}),
        (1.0, {"forearm": 8, "upper_arm": 165, "trunk": -8, "neck": -5, "thigh": -3, "shank": 3}),
    ]

    def excursion(self, ctx):
        return y_up_cm(ctx, "shoulder")

    def ghost_lines(self, ctx, ghost, t, progress):
        """With 3D landmarks the hang ghost is built in the world and projected
        for the camera position (one figure for every view). Without: the frontal
        figure from the front / back, the sagittal keyframe ghost from the side."""
        if ghost.has3d:
            return hang_ghost(ctx, ghost, t, progress)
        if ctx.view in ("front", "back"):
            return frontal_hang_ghost(ctx, t, progress)
        return self.fk_ghost_lines(ctx, ghost, t, progress)

    def detect(self, f):
        return (band(f.wrist_over_head, 0.75, None, 0.3) * band(f.shoulder_motion, 0.25, None, 0.15)
                * band(f.ankle_motion, 0.2, None, 0.15) * band(f.hip_med, 130, None, 30)
                * band(f.trunk_incl, None, 35, 20))
