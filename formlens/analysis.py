"""End-to-end analysis: PoseSequence -> scored AnalysisResult."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

from .core.calibrator import Calibration, ReferenceLength, calibrate, track_velocity, velocity_loss_pct
from .core.classifier import detect_exercise
from .core.context import Context
from .core.ghost_model import GhostModel
from .core.landmarks import PoseSequence
from .core.rep_segmenter import segment_isometric, segment_reps
from .core.scoring import (UnitResult, rep_builtin_features, score_unit, summarize_feedback,
                           velocity_advice)
from .exercises import BODY_PARTS, get_exercise
from .exercises.base import CAMERA_LABELS, BaseExercise, Metric, Variant

ProgressFn = Optional[Callable[[float, str], None]]


@dataclass
class AnalysisResult:
    exercise: BaseExercise
    ctx: Context
    calib: Calibration
    variant: Variant
    metrics: list                      # list[Metric]
    status: dict                       # metric key -> (T,) status strings
    phase: np.ndarray
    progress: np.ndarray
    unit_id: np.ndarray                # rep / window id per frame (0 = none)
    units: list                        # list[UnitResult]
    track: np.ndarray                  # velocity point (T,2) px
    speed: np.ndarray                  # (T,) m/s along the exercise axis
    summary: dict
    set_number: int = 1
    detection: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)
    ghost: Optional[GhostModel] = None
    strobe_tracks: list = field(default_factory=list)

    # ---- convenience ---------------------------------------------------
    @property
    def seq(self) -> PoseSequence:
        return self.ctx.seq

    @property
    def fps(self) -> float:
        return self.ctx.fps

    @property
    def T(self) -> int:
        return self.ctx.T

    @property
    def is_isometric(self) -> bool:
        return self.exercise.mode == "isometric"

    def series(self, key: str) -> np.ndarray:
        return self.ctx.series[key]

    def hold_time(self, t: int) -> float:
        h = self.ctx.hold
        return 0.0 if h is None else h.hold_time(t, self.fps)

    def completed_units(self, t: int) -> list:
        return [u for u in self.units if u.end <= t]

    def ghost_lines(self, t: int):
        if self.ghost is None:
            return None
        try:
            return self.exercise.ghost_lines(self.ctx, self.ghost, t, float(self.progress[t]))
        except Exception:
            return None

    def to_dict(self) -> dict:
        """Plain-Python, strict-JSON-safe dict (numpy -> python, NaN -> None)."""
        ex = self.exercise
        return jsonable({
            "exercise": ex.info(),
            "variant": {"key": self.variant.key, "label": self.variant.label,
                        "label_ja": self.variant.label_ja},
            "set_number": self.set_number,
            "view": self.ctx.view, "side": self.ctx.side, "facing": self.ctx.facing,
            "fps": self.fps, "frames": self.T, "duration_s": round(self.T / self.fps, 2),
            "width": self.seq.width, "height": self.seq.height,
            "calibration": self.calib.to_dict(),
            "detection": self.detection,
            "summary": self.summary,
            "units": [u.to_dict() for u in self.units],
            "warnings": self.warnings,
        })

    def save_json(self, path) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, ensure_ascii=False, indent=2, allow_nan=False)


VIEW_MODE_JA = {"side": "側面モード", "oblique": "斜めモード", "front": "正面モード", "back": "背面モード"}


def view_mode_label(view: str, skipped: bool) -> str:
    """HUD / report label of the camera position, e.g. 「正面モード（一部項目省略）」."""
    return VIEW_MODE_JA.get(view, view) + ("（一部項目省略）" if skipped else "")


def jsonable(o):
    """Recursively convert to JSON-native types; non-finite floats become None."""
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return jsonable(o.tolist())
    if isinstance(o, (bool, np.bool_)):
        return bool(o)
    if isinstance(o, (int, np.integer)):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return float(o) if np.isfinite(o) else None
    if o is None or isinstance(o, str):
        return o
    return str(o)


def analyze_sequence(seq: PoseSequence, exercise: str = "auto", height_cm: float | None = None,
                     reference: ReferenceLength | None = None, set_number: int = 1,
                     progress: ProgressFn = None) -> AnalysisResult:
    warnings: list[str] = []
    calib = calibrate(seq, height_cm, reference)
    ctx0 = Context(seq, calib)
    detection = {}
    if not exercise or exercise == "auto":
        key, scores, feats = detect_exercise(ctx0)
        detection = {"auto": True, "key": key,
                     "candidates": [{"key": k, "score": round(s, 3)} for k, s in scores[:5]],
                     "features": feats.to_dict()}
        if scores[0][1] < 0.3:
            warnings.append("種目の自動判定の確信度が低いため、手動で種目を選択することを推奨します。")
        exercise = key
    else:
        detection = {"auto": False, "key": exercise}
    ex = get_exercise(exercise)
    side = ex.select_side(ctx0)
    if side and side != ctx0.side:
        ctx = Context(seq, calib, side=side, view=ctx0.view)
    else:
        ctx = ctx0
    if progress:
        progress(0.0, "segmenting")

    if not ctx.has3d:
        warnings.append("3Dワールド座標が取得できないため、2D（画像平面）の角度計算にフォールバックしました。"
                        "推奨アングル以外では角度の精度が低下します。")
    if seq.masks is None and any(c.views is None or ctx.view in c.views for c in ex.contour_checks):
        warnings.append("セグメンテーションマスクが無いため輪郭チェックはスキップされました。")

    T = seq.T
    if ex.mode == "rep_based":
        exc = np.asarray(ex.excursion(ctx), dtype=np.float64)
        try:
            wit = ex.rep_angle_series(ctx)
        except Exception:
            wit = None
        seg = segment_reps(exc, ctx.fps, ex.first_phase, ex.min_rom_frac, ex.min_rep_s,
                           min_abs_rom=ex.min_rom, witness=wit,
                           witness_min=float((ex.rep_angle or {}).get("min_rom", 0.0)))
        ctx.seg = seg
        phase, prog, unit_id = seg.phase, seg.progress, seg.rep_id
        if not seg.reps:
            warnings.append("レップを検出できませんでした。撮影アングル・種目選択を確認してください。")
    else:
        hold = segment_isometric(np.asarray(ex.holding(ctx), bool), ctx.fps, ex.window_s)
        ctx.hold = hold
        phase, prog, unit_id = hold.phase, np.zeros(T), hold.window_id
        if not hold.found:
            warnings.append("ホールド姿勢を検出できませんでした。")

    # ---- metrics -------------------------------------------------------
    metrics: list[Metric] = ex.all_metrics(ctx)
    status = {}
    for m in metrics:
        try:
            vals = np.asarray(m.fn(ctx), dtype=np.float64).reshape(-1)
            if vals.size != T:
                raise ValueError("length mismatch")
        except Exception as e:  # keep going; metric shows as "--"
            warnings.append(f"指標 {m.label} を計算できませんでした: {e}")
            vals = np.full(T, np.nan)
        ctx.series[m.key] = vals
        status[m.key] = np.array([m.status(vals[t], str(phase[t])) for t in range(T)], dtype=object)

    # ---- velocity --------------------------------------------------------
    track = np.asarray(ex.velocity_track(ctx), dtype=np.float64)
    vel = track_velocity(track, ctx.fps, calib,
                         timestamps=seq.times() if seq.timestamps is not None else None)
    speed = np.abs(vel["vy"]) if ex.velocity_axis == "vertical" else vel["speed"]
    ctx.series["_speed"] = speed

    # ---- reps / windows ------------------------------------------------
    units: list[UnitResult] = []
    rep_tags = {}
    if ex.mode == "rep_based":
        for r in ctx.reps:
            rep_tags[r.index] = {t.key: t.classify(ctx, r) for t in ex.rep_tags}
    ctx.rep_tags = rep_tags
    variant = ex.classify_variant(ctx)
    ctx.variant = variant
    rules = ex.rules_for(ctx, variant.key)
    skipped = ex.skipped_for(ctx, variant.key)
    if skipped:
        warnings.append(
            f"{view_mode_label(ctx.view, True)}: 推奨アングル「{CAMERA_LABELS.get(ex.camera_angle[0], ex.camera_angle[0])}」"
            "でしか測れない次の項目は計測対象外（減点なし）としました: "
            + "、".join(x["label"] for x in skipped))

    if ex.mode == "rep_based":
        for r in ctx.reps:
            builtin = rep_builtin_features(ctx, r, speed, track)
            score, rr, feats = score_unit(ctx, rules, r, builtin)
            units.append(UnitResult(
                "rep", r.index, r.start, r.end, r.turn, r.start / ctx.fps, r.end / ctx.fps,
                score, rr, feats, rep_tags.get(r.index, {}),
                {"con_mean": builtin["con_v_mean"], "con_peak": builtin["con_v_peak"],
                 "ecc_mean": builtin["ecc_v_mean"]}))
    elif ctx.hold is not None:
        for w in ctx.hold.windows:
            builtin = {"duration": (w.end - w.start) / ctx.fps}
            score, rr, feats = score_unit(ctx, rules, w, builtin)
            units.append(UnitResult("window", w.index, w.start, w.end, w.turn,
                                    w.start / ctx.fps, w.end / ctx.fps, score, rr, feats))

    summary = _summary(ex, ctx, rules, units, warnings)
    summary["view"] = ctx.view
    summary["camera_yaw_deg"] = round(ctx.yaw_deg, 1) if np.isfinite(ctx.yaw_deg) else None
    summary["angles_3d"] = bool(ctx.has3d)
    summary["skipped"] = skipped
    summary["view_mode"] = view_mode_label(ctx.view, bool(skipped))
    ghost = None
    try:
        ghost = GhostModel(seq, ctx.side, ctx.facing, ex.ghost_root_for(ctx), ctx)
    except Exception as e:
        warnings.append(f"ゴーストモデルを生成できませんでした: {e}")
    try:
        strobes = [np.asarray(x, float) for x in ex.strobe_tracks(ctx)]
    except Exception:
        strobes = [track]
    return AnalysisResult(ex, ctx, calib, variant, metrics, status, phase, prog, unit_id, units,
                          track, speed, summary, set_number, detection, warnings, ghost, strobes)


def _summary(ex, ctx, rules, units, warnings) -> dict:
    iso = ex.mode == "isometric"
    scores = [u.score for u in units]
    s = {
        "n_units": len(units),
        "unit_word": "区間" if iso else "レップ",
        "score_avg": round(float(np.mean(scores)), 1) if scores else None,
        "score_min": round(float(np.min(scores)), 1) if scores else None,
        "score_max": round(float(np.max(scores)), 1) if scores else None,
        "scores": [round(x, 1) for x in scores],
    }
    if iso:
        h = ctx.hold
        s["hold_s"] = round((h.hold_end - h.hold_start) / ctx.fps, 1) if h and h.found else 0.0
        if len(scores) >= 2:
            s["score_drop"] = round(scores[0] - scores[-1], 1)
    else:
        cm = [u.velocity.get("con_mean") for u in units]
        s["velocity_con_mean"] = [None if v is None or not np.isfinite(v) else round(v, 3) for v in cm]
        s["velocity_con_peak"] = [None if (v := u.velocity.get("con_peak")) is None or not np.isfinite(v)
                                  else round(v, 3) for u in units]
        s["velocity_loss_pct"] = round(velocity_loss_pct([v for v in cm if v is not None]), 1)
        fin = [v for v in cm if v is not None and np.isfinite(v)]
        s["velocity_best"] = round(max(fin), 3) if fin else None
        s["tempo"] = [{"ecc": round(u.features.get("ecc_time", np.nan), 2),
                       "con": round(u.features.get("con_time", np.nan), 2)} for u in units]
    fb = summarize_feedback(rules, units, s["unit_word"])
    s.update(fb)
    advice = []
    for lp in fb["lost_points"][:3]:
        if lp.get("advice"):
            advice.append(lp["advice"])
    if not iso:
        va = velocity_advice(s.get("velocity_loss_pct", 0.0), len(units))
        if va:
            advice.append(va)
    else:
        if s.get("score_drop", 0) >= 15:
            advice.append(f"後半でスコアが {s['score_drop']:.0f} 点低下しています。崩れ始める前の秒数を"
                          "1セットの目安にし、質の高いホールドを複数セット行いましょう。")
        elif s.get("hold_s", 0) > 0:
            advice.append("フォームが最後まで安定しています。次は保持時間を 10〜15 秒延ばすか、"
                          "片手/片脚プランクで負荷を上げましょう。")
    try:
        extra = ex.advice(ctx, s)
    except Exception:
        extra = []
    advice += [a for a in extra if a]
    if not fb["lost_points"] and units:
        advice.insert(0, "全項目で基準をクリアしています。このフォームを維持したまま負荷を漸進的に上げましょう。")
    s["advice"] = advice
    return s


POSE_CACHE_VERSION = 2


def _need_masks(exercise: str) -> bool:
    """True unless the user explicitly selected an exercise with no contour checks."""
    if not exercise or exercise == "auto":
        return True
    from .exercises import REGISTRY

    ex = REGISTRY.get(exercise)
    return True if ex is None else bool(ex.contour_checks)


def _cache_fingerprint(video_path, model: str) -> dict:
    from pathlib import Path

    p = Path(video_path)
    st = p.stat()
    return {
        "cache_version": POSE_CACHE_VERSION,
        "source_name": p.name,
        "source_size": int(st.st_size),
        "source_mtime_ns": int(st.st_mtime_ns),
        "model": f"pose_landmarker_{model}",
    }


def _cache_valid(seq: PoseSequence, fp: dict, need_masks: bool) -> bool:
    meta = seq.meta or {}
    for k in ("cache_version", "source_size", "source_mtime_ns", "model"):
        if meta.get(k) != fp[k]:
            return False
    if need_masks and seq.masks is None:
        return False
    return True


def analyze_video(video_path, exercise: str = "auto", height_cm: float | None = None,
                  reference: ReferenceLength | None = None, set_number: int = 1,
                  model: str = "heavy", progress: ProgressFn = None,
                  pose_cache: str | None = None) -> AnalysisResult:
    from pathlib import Path
    from .core.pose_tracker import PoseTracker

    need_masks = _need_masks(exercise)
    fp = _cache_fingerprint(video_path, model) if Path(video_path).exists() else None
    seq = None
    if pose_cache and Path(pose_cache).exists():
        try:
            cand = PoseSequence.load(pose_cache)
            if fp is not None and _cache_valid(cand, fp, need_masks):
                seq = cand
        except Exception:
            seq = None
    if seq is None:
        tracker = PoseTracker(model=model, with_masks=need_masks)
        seq = tracker.extract(video_path, progress=(lambda p, m: progress(0.6 * p, m)) if progress else None)
        if fp is not None:
            seq.meta.update(fp)
        if pose_cache:
            seq.save(pose_cache)
    seq.meta["source"] = str(video_path)
    return analyze_sequence(seq, exercise, height_cm, reference, set_number,
                            progress=(lambda p, m: progress(0.6 + 0.05 * p, m)) if progress else None)
