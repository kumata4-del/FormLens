// Per-rep/window features, rule scoring and feedback (port of formlens/core/scoring.py).
import * as G from "./geometry.js";

export function velocityLossPct(values) {
  const v = values.filter((x) => x != null && Number.isFinite(x) && x > 0);
  if (v.length < 2) return 0;
  const best = Math.max(...v);
  return Math.max(0, (best - v[v.length - 1]) / best * 100);
}

/** Aggregate a per-frame series over `frames` of a unit. */
export function aggregate(series, frames, agg, unit) {
  if (!frames.length) return NaN;
  const vals = frames.map((t) => series[t]);
  const f = G.finite(vals);
  if (!f.length) return NaN;
  const at = (t) => {
    t = G.clamp(Math.trunc(t), 0, series.length - 1);
    return G.mean(series.slice(Math.max(0, t - 1), t + 2));
  };
  const startV = at(unit.start);
  switch (agg) {
    case "min": return Math.min(...f);
    case "max": return Math.max(...f);
    case "mean": return G.mean(f);
    case "std": return G.std(f);
    case "range": return G.percentile(f, 97) - G.percentile(f, 3);
    case "absmax": return f.reduce((b, v) => (Math.abs(v) > Math.abs(b) ? v : b), f[0]);
    case "start": return startV;
    case "turn": return at(unit.turn);
    case "end": return at(unit.end - 1);
    case "delta_max": return Math.max(...f) - startV;
    case "delta_min": return Math.min(...f) - startV;
    default:
      if (/^p\d+$/.test(agg)) return G.percentile(f, Number(agg.slice(1)));
      throw new Error(`unknown aggregation ${agg}`);
  }
}

export function repBuiltinFeatures(ctx, rep, speed, track) {
  const out = {
    ecc_time: rep.phaseDuration("ECC", ctx),
    con_time: rep.phaseDuration("CON", ctx),
    turn_time: rep.phaseDuration("BTM", ctx) + rep.phaseDuration("PEAK", ctx),
    rep_time: rep.duration(ctx),
  };
  const cf = rep.phaseFrames("CON"), ef = rep.phaseFrames("ECC");
  const sp = (fr) => fr.map((t) => speed[t]);
  out.con_v_mean = cf.length ? G.mean(sp(cf)) : NaN;
  out.con_v_peak = cf.length ? G.maxOf(sp(cf)) : NaN;
  out.ecc_v_mean = ef.length ? G.mean(sp(ef)) : NaN;
  out.ecc_v_peak = ef.length ? G.maxOf(sp(ef)) : NaN;
  const a = track[rep.start], b = track[rep.turn];
  out.rom_cm = a && b ? ctx.cm(Math.hypot(b[0] - a[0], b[1] - a[1])) : NaN;
  return out;
}

export function unitFeature(ctx, feature, unit, builtin) {
  if (typeof feature === "function") return Number(feature(ctx, unit));
  if (feature in builtin) return Number(builtin[feature]);
  if (!feature.includes("@")) throw new Error(`unknown feature ${feature}`);
  let [key, agg] = feature.split("@");
  let phase = null;
  if (agg.includes("/")) [agg, phase] = agg.split("/");
  const series = ctx.series[key];
  if (!series) return NaN;
  const frames = phase ? unit.phaseFrames(phase) : unit.frames();
  return aggregate(series, frames, agg, unit);
}

/** -> {score, rules: RuleResult[], features} */
export function scoreUnit(ctx, rules, unit, builtin) {
  const results = [], feats = { ...builtin };
  let total = 0;
  for (const r of rules) {
    let v;
    try { v = unitFeature(ctx, r.feature, unit, builtin); } catch (e) { v = NaN; }
    feats[r.key] = v;
    if (v == null || !Number.isFinite(v)) {
      results.push({ key: r.key, label: r.label, value: NaN, valueStr: "--", unit: r.unit, deduction: 0, kind: "na", message: "" });
      continue;
    }
    const [ded, side] = r.evaluate(v);
    const kind = side || "good";
    total += ded;
    results.push({ key: r.key, label: r.label, value: v, valueStr: r.fmtValue(v), unit: r.unit, deduction: ded, kind, message: r.message(kind, v) });
  }
  return { score: Math.max(0, 100 - total), rules: results, features: feats };
}

export function summarizeFeedback(rules, units, unitWord = "レップ") {
  const good = [], lost = [];
  const n = units.length;
  for (const r of rules) {
    const rr = units.map((u) => [u, u.rules.find((x) => x.key === r.key)]).filter(([, x]) => x && x.kind !== "na");
    if (!rr.length) continue;
    const vals = rr.map(([, x]) => x.value);
    const bad = rr.filter(([, x]) => x.deduction >= 0.95);
    if (!bad.length) {
      const m = G.mean(vals);
      const msg = r.goodMsg ? r.message("good", m) : `${r.label}: 良好`;
      good.push({ key: r.key, label: r.label, text: `${msg}（全${rr.length}${unitWord}・平均 ${r.fmtValue(m)}${r.unit}）` });
      continue;
    }
    const ded = bad.reduce((s, [, x]) => s + x.deduction, 0);
    const counts = {};
    for (const [, x] of bad) counts[x.kind] = (counts[x.kind] || 0) + 1;
    const kind = Object.entries(counts).sort((a, b) => b[1] - a[1])[0][0];
    const worst = bad.reduce((w, p) => (p[1].deduction > w[1].deduction ? p : w), bad[0]);
    const ids = bad.map(([u]) => u.index).join(", ");
    const [lo, hi] = r.good || [null, null];
    const target = kind === "low" && lo != null ? `目標 ≥ ${r.fmtValue(lo)}${r.unit}`
      : hi != null ? `目標 ≤ ${r.fmtValue(hi)}${r.unit}` : "";
    const evidence = bad.slice(0, 6).map(([u, x]) => `#${u.index}: ${x.valueStr}${r.unit}`).join(" / ");
    lost.push({
      key: r.key, label: r.label, deduction: Math.round(ded * 10) / 10,
      avgDeduction: Math.round(ded / Math.max(n, 1) * 10) / 10,
      units: ids, count: bad.length, total: rr.length,
      text: worst[1].message || `${r.label} が基準外`,
      evidence: `${unitWord} ${ids} で基準外（${evidence}、${target}）`,
      advice: kind === "low" ? r.adviceLow : r.adviceHigh,
    });
  }
  lost.sort((a, b) => b.deduction - a.deduction);
  return { goodPoints: good, lostPoints: lost };
}

export function velocityAdvice(vl, nReps) {
  if (nReps < 2) return null;
  const p = vl.toFixed(0);
  if (vl >= 35) return `速度低下率 ${p}%：疲労がかなり大きい状態です。次セットは重量を 5〜10% 下げるか、レップ数を ${Math.max(1, nReps - 2)} 回程度に抑えるとフォームを保てます。`;
  if (vl >= 20) return `速度低下率 ${p}%：筋肥大向けの目安（20〜30%）の範囲です。同重量で次セットも同程度のレップを目標にしましょう。`;
  if (vl >= 10) return `速度低下率 ${p}%：余力を残したセットです。筋力・パワー狙いなら最適な範囲です。`;
  return `速度低下率 ${p}%：まだ十分な余力があります。次セットは 2.5〜5% の増量か 1〜2 レップの追加を検討しましょう。`;
}
