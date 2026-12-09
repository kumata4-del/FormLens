"""Feature extraction per rep/window, rule scoring and feedback synthesis."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from .rep_segmenter import BTM, CON, ECC, PEAK


@dataclass
class RuleResult:
    key: str
    label: str
    value: float
    value_str: str
    unit: str
    deduction: float
    kind: str          # good | low | high | na
    message: str


@dataclass
class UnitResult:
    """A scored repetition (rep_based) or time window (isometric)."""
    kind: str
    index: int
    start: int
    end: int
    turn: int
    t_start: float
    t_end: float
    score: float
    rules: list = field(default_factory=list)
    features: dict = field(default_factory=dict)
    tags: dict = field(default_factory=dict)
    velocity: dict = field(default_factory=dict)

    @property
    def deductions(self) -> list:
        return [r for r in self.rules if r.deduction > 0]

    def to_dict(self) -> dict:
        return {
            "kind": self.kind, "index": self.index, "start": self.start, "end": self.end,
            "turn": self.turn, "t_start": round(self.t_start, 2), "t_end": round(self.t_end, 2),
            "score": round(self.score, 1), "tags": self.tags,
            "velocity": {k: (None if v is None or not np.isfinite(v) else round(float(v), 3))
                         for k, v in self.velocity.items()},
            "features": {k: (None if v is None or not np.isfinite(v) else round(float(v), 2))
                         for k, v in self.features.items()},
            "rules": [{"key": r.key, "label": r.label, "value": r.value_str, "unit": r.unit,
                       "deduction": round(r.deduction, 1), "kind": r.kind,
                       "message": r.message} for r in self.rules],
        }


# ---------------------------------------------------------------------------
# features
# ---------------------------------------------------------------------------

def _finite(x):
    x = np.asarray(x, dtype=np.float64)
    return x[np.isfinite(x)]


def aggregate(series: np.ndarray, frames: np.ndarray, agg: str, unit) -> float:
    if frames.size == 0:
        return np.nan
    vals = series[frames]
    f = _finite(vals)
    if f.size == 0:
        return np.nan

    def at(t):
        t = int(np.clip(t, 0, len(series) - 1))
        w = _finite(series[max(0, t - 1):t + 2])
        return float(np.mean(w)) if w.size else np.nan

    start_v = at(unit.start)
    if agg == "min":
        return float(f.min())
    if agg == "max":
        return float(f.max())
    if agg == "mean":
        return float(f.mean())
    if agg == "std":
        return float(f.std())
    if agg == "range":
        return float(np.percentile(f, 97) - np.percentile(f, 3))
    if agg == "absmax":
        return float(f[np.argmax(np.abs(f))])
    if agg == "start":
        return start_v
    if agg == "turn":
        return at(unit.turn)
    if agg == "end":
        return at(unit.end - 1)
    if agg == "delta_max":
        return float(f.max() - start_v)
    if agg == "delta_min":
        return float(f.min() - start_v)
    if agg.startswith("p") and agg[1:].isdigit():
        return float(np.percentile(f, int(agg[1:])))
    raise ValueError(f"unknown aggregation {agg!r}")


def _point_at(track: np.ndarray, idx: int) -> np.ndarray:
    n = len(track)
    i = int(np.clip(idx, 0, n - 1))
    p = track[i]
    if np.isfinite(p).all():
        return p
    win = track[max(0, i - 1):min(n, i + 2)]
    ok = np.isfinite(win).all(axis=-1)
    if ok.any():
        return np.median(win[ok], axis=0)
    return p


def rep_builtin_features(ctx, rep, speed: np.ndarray, track: np.ndarray) -> dict:
    fps = ctx.fps
    out = {
        "ecc_time": rep.phase_duration(ECC, fps),
        "con_time": rep.phase_duration(CON, fps),
        "turn_time": rep.phase_duration(BTM, fps) + rep.phase_duration(PEAK, fps),
        "rep_time": (rep.end - rep.start) / fps,
    }
    cf, ef = rep.phase_frames(CON), rep.phase_frames(ECC)
    out["con_v_mean"] = float(np.mean(speed[cf])) if cf.size else np.nan
    out["con_v_peak"] = float(np.max(speed[cf])) if cf.size else np.nan
    out["ecc_v_mean"] = float(np.mean(speed[ef])) if ef.size else np.nan
    out["ecc_v_peak"] = float(np.max(speed[ef])) if ef.size else np.nan
    disp = _point_at(track, rep.turn) - _point_at(track, rep.start)
    out["rom_cm"] = float(ctx.cm(np.hypot(*disp))) if np.isfinite(disp).all() else np.nan
    return out


def unit_feature(ctx, feature, unit, builtin: dict) -> float:
    if callable(feature):
        return float(feature(ctx, unit))
    if feature in builtin:
        return float(builtin[feature])
    if "@" not in feature:
        raise KeyError(f"unknown feature {feature!r}")
    key, agg = feature.split("@", 1)
    phase = None
    if "/" in agg:
        agg, phase = agg.split("/", 1)
    series = ctx.series.get(key)
    if series is None:
        return np.nan
    frames = unit.phase_frames(phase) if phase else unit.frames()
    return aggregate(series, frames, agg, unit)


def score_unit(ctx, rules, unit, builtin: dict) -> tuple[float, list, dict]:
    results, feats = [], dict(builtin)
    total = 0.0
    for r in rules:
        try:
            v = unit_feature(ctx, r.feature, unit, builtin)
        except Exception:
            v = np.nan
        feats[r.key] = v
        if v is None or not np.isfinite(v):
            results.append(RuleResult(r.key, r.label, np.nan, "--", r.unit, 0.0, "na", ""))
            continue
        ded, side = r.evaluate(v)
        kind = side or "good"
        total += ded
        results.append(RuleResult(r.key, r.label, float(v), r.fmt_value(v), r.unit, ded, kind,
                                  r.message(kind, v)))
    return max(0.0, 100.0 - total), results, feats


# ---------------------------------------------------------------------------
# feedback
# ---------------------------------------------------------------------------

def summarize_feedback(rules, units: list, unit_word: str = "レップ") -> dict:
    good, lost = [], []
    n = len(units)
    for r in rules:
        rr = [(u, next((x for x in u.rules if x.key == r.key), None)) for u in units]
        rr = [(u, x) for u, x in rr if x is not None and x.kind != "na"]
        if not rr:
            continue
        vals = np.array([x.value for _, x in rr])
        bad = [(u, x) for u, x in rr if x.deduction >= 0.95]  # ignore rounding-level misses
        if not bad:
            mean = float(np.mean(vals))
            msg = r.message("good", mean) if r.good_msg else f"{r.label}: 良好"
            good.append({"key": r.key, "label": r.label,
                         "text": f"{msg}（全{len(rr)}{unit_word}・平均 {r.fmt_value(mean)}{r.unit}）"})
            continue
        ded = sum(x.deduction for _, x in bad)
        kinds = [x.kind for _, x in bad]
        kind = max(sorted(set(kinds)), key=kinds.count)
        worst = max(bad, key=lambda p: p[1].deduction)
        ids = ", ".join(str(u.index) for u, _ in bad)
        lo, hi = r.good if r.good else (None, None)
        target = (f"目標 ≥ {r.fmt_value(lo)}{r.unit}" if kind == "low" and lo is not None else
                  f"目標 ≤ {r.fmt_value(hi)}{r.unit}" if hi is not None else "")
        evidence = " / ".join(f"#{u.index}: {x.value_str}{r.unit}" for u, x in bad[:6])
        lost.append({
            "key": r.key, "label": r.label, "deduction": round(ded, 1),
            "avg_deduction": round(ded / max(n, 1), 1),
            "units": ids, "count": len(bad), "total": len(rr),
            "text": worst[1].message or f"{r.label} が基準外",
            "evidence": f"{unit_word} {ids} で基準外（{evidence}、{target}）",
            "advice": r.advice_low if kind == "low" else r.advice_high,
        })
    lost.sort(key=lambda d: -d["deduction"])
    return {"good_points": good, "lost_points": lost}


def velocity_advice(vl_pct: float, n_reps: int) -> Optional[str]:
    if n_reps < 2:
        return None
    if vl_pct >= 35:
        return (f"速度低下率 {vl_pct:.0f}%：疲労がかなり大きい状態です。次セットは重量を 5〜10% 下げるか、"
                f"レップ数を {max(1, n_reps - 2)} 回程度に抑えるとフォームを保てます。")
    if vl_pct >= 20:
        return (f"速度低下率 {vl_pct:.0f}%：筋肥大向けの目安（20〜30%）の範囲です。"
                "同重量で次セットも同程度のレップを目標にしましょう。")
    if vl_pct >= 10:
        return f"速度低下率 {vl_pct:.0f}%：余力を残したセットです。筋力・パワー狙いなら最適な範囲です。"
    return (f"速度低下率 {vl_pct:.0f}%：まだ十分な余力があります。次セットは 2.5〜5% の増量か "
            "1〜2 レップの追加を検討しましょう。")
