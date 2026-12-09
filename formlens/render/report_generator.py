"""Set report (self-contained HTML + PDF).

Screen   dark sports UI: hero score ring + three mini KPIs, score / velocity
         charts (two or more reps only), the measured values behind every
         deduction, Good Points vs Lost Points, advice, key frames, the items the
         camera position could not measure (folded away), fixed action bar.
Print    the same document switches to a clean light layout (@media print), so
         the PDF printed by headless Chrome/Edge is a white report.

The stylesheet (report.css) is shared with the mobile PWA report
(mobile/js/report.js; tools/sync_report_css.py). Without a browser a simplified
PDF is drawn with Pillow.
"""
from __future__ import annotations

import base64
import datetime as _dt
import html
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import numpy as np

from ..exercises.base import BODY_PARTS, CAMERA_LABELS

CSS_PATH = Path(__file__).with_name("report.css")
VERDICT = {"tone-good": "良好", "tone-warn": "注意", "tone-bad": "要改善", "tone-none": "評価なし"}


def _e(s) -> str:
    return html.escape(str(s))


def _ok(v) -> bool:
    try:
        return v is not None and bool(np.isfinite(v))
    except TypeError:
        return False


def _tone(s) -> str:
    """score -> accent class (teal / amber / magenta), same thresholds as the HUD"""
    if not _ok(s):
        return "tone-none"
    return "tone-good" if s >= 80 else "tone-warn" if s >= 60 else "tone-bad"


def _num(v, fmt="{:.2f}", none="—"):
    return fmt.format(v) if _ok(v) else none


def _ic(name: str) -> str:
    return f'<i class="ic ic-{name}" aria-hidden="true"></i>'


def variant_badge(name: str, label: str) -> str:
    """Badge text of the classified variation, or "" when it only repeats the
    exercise name (「バーベルベンチプレス [バーベルベンチプレス]」)."""
    norm = lambda t: re.sub(r"[\s・/／]", "", t or "")
    a, b = norm(name), norm(label)
    if not b or a == b or b in a:
        return ""
    if label.startswith(name):
        m = re.fullmatch(r"[（(](.+)[）)]", label[len(name):].strip())
        if m:
            return m.group(1)
    return label


# ---------------------------------------------------------------------------
# SVG charts (colours come from the stylesheet: dark on screen, light in print)
# ---------------------------------------------------------------------------

def svg_bars(values, labels, avg=None, w=360, h=176) -> str:
    n = max(len(values), 1)
    pl, pr, pt, pb = 26, 6, 18, 22
    iw, ih = w - pl - pr, h - pt - pb
    bw = min(30.0, iw / n * 0.58)
    every = 2 if n > 12 else 1
    out = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="スコアの推移">']
    for g in (0, 50, 100):
        y = pt + ih * (1 - g / 100)
        out.append(f'<line class="g" x1="{pl}" x2="{w - pr}" y1="{y:.1f}" y2="{y:.1f}"/>'
                   f'<text class="ax" x="{pl - 6}" y="{y + 3.5:.1f}" text-anchor="end">{g}</text>')
    for i, (v, lab) in enumerate(zip(values, labels)):
        if not _ok(v):
            continue
        cx = pl + iw * (i + 0.5) / n
        bh = max(3.0, ih * max(0.0, min(v, 100.0)) / 100)
        out.append(f'<rect class="b {_tone(v)}" x="{cx - bw / 2:.1f}" y="{pt + ih - bh:.1f}" width="{bw:.1f}" '
                   f'height="{bh:.1f}" rx="{min(5.0, bw / 2):.1f}"/>')
        if n <= 14:
            out.append(f'<text class="v" x="{cx:.1f}" y="{pt + ih - bh - 5:.1f}" text-anchor="middle">{v:.0f}</text>')
        if i % every == 0:
            out.append(f'<text class="ax" x="{cx:.1f}" y="{h - 6}" text-anchor="middle">{_e(lab)}</text>')
    if _ok(avg):
        y = pt + ih * (1 - avg / 100)
        out.append(f'<line class="ref" x1="{pl}" x2="{w - pr}" y1="{y:.1f}" y2="{y:.1f}"/>')
    out.append("</svg>")
    return "".join(out)


def svg_lines(series: dict, labels, w=360, h=176, vmin=None, band=None, digits=2) -> str:
    """series: {name: (values, colour class "c-teal" | "c-orange")}; the first one gets the area fill"""
    allv = [v for vals, _ in series.values() for v in vals if _ok(v)]
    if not allv:
        return ""
    raw_lo, raw_hi = min(allv), max(allv)
    pad = max((raw_hi - raw_lo) * 0.25, max(abs(raw_lo), abs(raw_hi)) * 0.06, 1e-3)
    if vmin is not None:
        lo = vmin
    elif raw_lo >= 0.0:
        lo = max(0.0, raw_lo - pad)
    else:
        lo = raw_lo - pad
    hi = raw_hi + pad
    if hi <= lo:
        hi = lo + max(pad, 1e-3)
    n = max(len(labels), 1)
    legend = len(series) > 1
    pl, pr, pt, pb = 34, 10, (30 if legend else 20), 22
    iw, ih = w - pl - pr, h - pt - pb
    X = lambda i: pl + iw * (i + 0.5) / n
    Y = lambda v: pt + ih * (1 - (v - lo) / (hi - lo))
    every = 2 if n > 12 else 1
    out = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="{_e(" / ".join(series))}">']
    if band:
        b0 = lo if band[0] is None else max(lo, band[0])
        b1 = hi if band[1] is None else min(hi, band[1])
        if b1 > b0:
            out.append(f'<rect class="band" x="{pl}" y="{Y(b1):.1f}" width="{iw}" height="{Y(b0) - Y(b1):.1f}"/>')
    for k in range(3):
        v = lo + (hi - lo) * k / 2
        out.append(f'<line class="g" x1="{pl}" x2="{w - pr}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>'
                   f'<text class="ax" x="{pl - 6}" y="{Y(v) + 3.5:.1f}" text-anchor="end">{v:.{digits}f}</text>')
    for i, lab in enumerate(labels):
        if i % every == 0:
            out.append(f'<text class="ax" x="{X(i):.1f}" y="{h - 6}" text-anchor="middle">{_e(lab)}</text>')
    lx = pl
    for k, (name, (vals, cls)) in enumerate(series.items()):
        pts = [(X(i), Y(v)) for i, v in enumerate(vals) if _ok(v)]
        d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        out.append(f'<g class="{cls}">')
        if len(pts) > 1:
            if k == 0:
                out.append(f'<polygon class="a" points="{pts[0][0]:.1f},{pt + ih} {d} {pts[-1][0]:.1f},{pt + ih}"/>')
            out.append(f'<polyline class="l" points="{d}"/>')
        out += [f'<circle class="d" cx="{x:.1f}" cy="{y:.1f}" r="3.6"/>' for x, y in pts]
        if legend:
            out.append(f'<rect class="sw" x="{lx}" y="8" width="10" height="4" rx="2"/>'
                       f'<text class="ax" x="{lx + 14}" y="13">{_e(name)}</text>')
            lx += 14 + 10 * len(name) + 14
        out.append("</g>")
    out.append("</svg>")
    return "".join(out)


def _ring(score) -> str:
    c = 2 * math.pi * 52
    p = min(100.0, max(0.0, score)) / 100 if _ok(score) else 0.0
    arc = (f'<circle class="arc" cx="60" cy="60" r="52" stroke-dasharray="{c:.2f}" '
           f'stroke-dashoffset="{c * (1 - p):.2f}"/>') if p > 0 else ""
    return (f'<div class="ring" role="img" aria-label="総合スコア {_num(score, "{:.0f}", "なし")} / 100">'
            f'<svg viewBox="0 0 120 120" aria-hidden="true"><circle class="trk" cx="60" cy="60" r="52"/>{arc}</svg>'
            f'<div class="mid"><div class="n">{_num(score, "{:.0f}")}</div><div class="of">/ 100</div></div></div>')


def _mini(label: str, value: str, unit: str = "", alert: bool = False) -> str:
    u = f"<small>{_e(unit)}</small>" if unit and value != "—" else ""
    return (f'<div class="card mini{" alert" if alert else ""}"><div class="lbl">{_e(label)}</div>'
            f'<div class="val">{_e(value)}{u}</div></div>')


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

def _kpis(res) -> list:
    """(label, value, unit) rows of the plain-text summary (Pillow PDF fallback)."""
    s = res.summary
    out = [("総合スコア", _num(s.get("score_avg"), "{:.0f}"), "/ 100")]
    if res.is_isometric:
        out += [("保持時間", _num(s.get("hold_s"), "{:.1f}"), "秒"),
                ("区間数", str(s.get("n_units", 0)), f"{res.exercise.window_s:.0f}秒刻み"),
                ("最高 / 最低", f"{_num(s.get('score_max'), '{:.0f}')} / {_num(s.get('score_min'), '{:.0f}')}", "点"),
                ("スコア低下", _num(s.get("score_drop", 0), "{:+.0f}"), "最初→最後")]
    else:
        ecc, con = _tempo(res)
        out += [("レップ数", str(s.get("n_units", 0)), "reps"),
                ("最高 / 最低", f"{_num(s.get('score_max'), '{:.0f}')} / {_num(s.get('score_min'), '{:.0f}')}", "点"),
                ("速度低下率", _num(s.get("velocity_loss_pct"), "{:.0f}"), "% (VL)"),
                ("ベスト速度", _num(s.get("velocity_best"), "{:.2f}"), "m/s (平均挙上速度)"),
                ("平均テンポ", f"{_num(ecc, '{:.1f}')}-{_num(con, '{:.1f}')}", "秒 (下降-挙上)")]
    return out


def _tempo(res) -> tuple:
    tempo = [x for x in (res.summary.get("tempo") or []) if _ok(x.get("ecc")) and _ok(x.get("con"))]
    if not tempo:
        return None, None
    return float(np.mean([x["ecc"] for x in tempo])), float(np.mean([x["con"] for x in tempo]))


def _rep_table(res) -> str:
    units = res.units
    rules = [r for r in units[0].rules]
    word = "区間" if res.is_isometric else "REP"
    head = [word, "スコア"]
    if not res.is_isometric:
        head += ["ECC(s)", "CON(s)", "平均速度", "ピーク"]
    else:
        head += ["時間"]
    head += [r.label for r in rules]
    rows = []
    for u in units:
        cells = [f"<td><b>{u.index}</b></td>",
                 f'<td><span class="score {_tone(u.score)}">{u.score:.0f}</span></td>']
        if not res.is_isometric:
            cells += [f"<td>{_num(u.features.get('ecc_time'), '{:.1f}')}</td>",
                      f"<td>{_num(u.features.get('con_time'), '{:.1f}')}</td>",
                      f"<td>{_num(u.velocity.get('con_mean'))}</td>",
                      f"<td>{_num(u.velocity.get('con_peak'))}</td>"]
        else:
            cells += [f"<td>{u.t_start:.0f}–{u.t_end:.0f}s</td>"]
        for rr in u.rules:
            cls = "bad" if rr.deduction >= 5 else "warn" if rr.deduction > 0 else ""
            unit = "" if rr.unit in ("°",) else rr.unit
            val = rr.value_str + ("°" if rr.unit == "°" and rr.value_str != "--" else unit)
            ded = f" <small>(−{rr.deduction:.0f})</small>" if rr.deduction > 0.5 else ""
            cells.append(f'<td class="{cls}">{_e(val)}{ded}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    tags = ""
    if any(u.tags for u in units):
        tags = '<p class="sub">分類: ' + " / ".join(
            f"{_e(word)}{_e(u.index)}: {', '.join(_e(v) for v in u.tags.values())}" for u in units if u.tags) + "</p>"
    return ('<div class="tblwrap"><table><thead><tr>' + "".join(f"<th>{_e(h)}</th>" for h in head)
            + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>" + tags)


def _empty_state(res, rec: str) -> str:
    word = "区間" if res.is_isometric else "レップ"
    tips = [f"推奨アングル（{rec}）から、頭から足先まで全身が画面に収まる位置で撮影する",
            "カメラは三脚などで固定し、撮影中に動かさない",
            "開始姿勢で 1〜2 秒静止してから、可動域いっぱいまで動く",
            "逆光や暗い場所を避け、体と背景の明暗差を確保する"]
    return (f'<section class="card empty"><div class="big">{_ic("cam")}</div>'
            f"<h2>有効な{word}が検出されませんでした</h2>"
            "<p>動きを最後まで追跡できなかったため、このセットは採点していません。次の点を確認して撮り直してください。</p>"
            '<ul class="tips">' + "".join(f"<li>{_ic('check')}<span>{_e(t)}</span></li>" for t in tips) + "</ul>"
            f'<a class="btn pri" data-web hidden href="/?set={res.set_number}&amp;exercise={quote(res.exercise.key)}">'
            f'{_ic("redo")}<span>別の動画で解析し直す</span></a></section>')


# print by itself; controls that need the local web UI appear only when served by it
_SCRIPT = ("<script>(function(){var d=document,o=[],b=d.querySelector('[data-act=print]');"
           "if(b)b.addEventListener('click',function(){window.print()});"
           "if(/^https?:$/.test(location.protocol)&&/\\/files\\//.test(location.pathname))"
           "[].forEach.call(d.querySelectorAll('[data-web]'),function(x){x.hidden=false});"
           "addEventListener('beforeprint',function(){o=[].slice.call(d.querySelectorAll('details:not([open])'));"
           "o.forEach(function(x){x.open=true})});"
           "addEventListener('afterprint',function(){o.forEach(function(x){x.open=false});o=[]});})();</script>")


def build_html(res, captures: Optional[dict] = None, video_name: str = "",
               links: Optional[dict] = None) -> str:
    """``links``: file names next to the report - {"video": "hud.mp4", "json": "analysis.json"}."""
    ex, s = res.exercise, res.summary
    captures = captures or {}
    links = links or {}
    iso = res.is_isometric
    units = res.units
    n = len(units)
    word = "区間" if iso else "レップ"
    labels = [f"S{u.index}" if iso else f"R{u.index}" for u in units]
    score = s.get("score_avg") if n else None
    tone = _tone(score)
    rec = "/".join(CAMERA_LABELS.get(c, c) for c in ex.camera_angle)
    view = CAMERA_LABELS.get(res.ctx.view, res.ctx.view)
    skipped = s.get("skipped") or []
    view_name = re.sub(r"（.*）$", "", s.get("view_mode") or f"{view}モード")
    yaw = s.get("camera_yaw_deg")
    det = res.detection

    # ---- header: name, variation badge, status pills
    badge = variant_badge(ex.name_ja, res.variant.label_ja)
    source = video_name or res.seq.meta.get("source", "")
    pills = [f'<span class="pill">{_e(_dt.datetime.now().strftime("%Y/%m/%d %H:%M"))}</span>',
             f'<span class="pill">セット <b>{res.set_number}</b></span>',
             f'<span class="pill">{_e(BODY_PARTS.get(ex.body_part, ""))}</span>',
             f'<span class="pill">{_ic("cam")}{_e(view_name)}'
             + (f" · 真横から <b>{yaw:.0f}°</b>" if yaw is not None else "") + "</span>"]
    if skipped:
        pills.append('<span class="pill cut">一部項目省略</span>')
    pills.append(f'<span class="pill"><b>{res.T / res.fps:.1f}</b> 秒 @ {res.fps:.0f}fps</span>')
    if det.get("auto"):
        pills.append('<span class="pill">種目を自動判定</span>')
    if source:
        pills.append(f'<span class="pill">{_e(source)}</span>')

    # ---- hero score + three mini KPIs
    stats = []
    if n >= 2:
        stats.append(f"<span>最高<b>{_num(s.get('score_max'), '{:.0f}')}</b></span>"
                     f"<span>最低<b>{_num(s.get('score_min'), '{:.0f}')}</b></span>")
    ecc, con = _tempo(res) if not iso else (None, None)
    if _ok(ecc) and _ok(con):
        stats.append(f"<span>平均テンポ<b>下降 {ecc:.1f}s · 挙上 {con:.1f}s</b></span>")
    hero = (f'<div class="card hero {tone}">{_ring(score)}<div><div class="lbl">総合スコア</div>'
            f'<div class="verdict">{VERDICT[tone]}</div>'
            + (f'<div class="stats">{"".join(stats)}</div>' if stats else "") + "</div></div>")
    if iso:
        drop = s.get("score_drop") or 0
        minis = (_mini("保持時間", _num(s.get("hold_s"), "{:.1f}"), "秒")
                 + _mini("スコア低下", _num(drop, "{:.0f}") if n >= 2 else "—", "点", drop >= 15)
                 + _mini("評価区間", str(n), f"× {ex.window_s:.0f}秒"))
    else:
        vl = s.get("velocity_loss_pct") or 0
        minis = (_mini("レップ数", str(n), "reps")
                 + _mini("速度低下率", _num(vl, "{:.0f}") if n >= 2 else "—", "%", n >= 2 and vl >= 35)
                 + _mini("ベスト速度", _num(s.get("velocity_best"), "{:.2f}"), "m/s"))

    # ---- charts: only with two or more units (no placeholders)
    charts = ""
    if n >= 2:
        if iso:
            m0 = res.metrics[0]
            vals = []
            for u in units:
                v = res.ctx.series[m0.key][u.start:u.end]
                v = v[np.isfinite(v)]
                vals.append(float(np.mean(v)) if v.size else np.nan)
            name = m0.label_ja or m0.label
            second = svg_lines({name: (vals, "c-orange")}, labels, band=m0.good, digits=1)
            title2 = f'{_ic("pulse")}{_e(name)}<span class="meta">区間平均</span>'
        else:
            cm = [u.velocity.get("con_mean") for u in units]
            cp = [u.velocity.get("con_peak") for u in units]
            second = svg_lines({"平均挙上速度": (cm, "c-teal"), "ピーク速度": (cp, "c-orange")}, labels, vmin=0)
            title2 = f'{_ic("pulse")}挙上速度<span class="meta">m/s · 低下率 {s.get("velocity_loss_pct", 0):.0f}%</span>'
        charts = (f'<div class="grid2"><section class="card"><h2 class="ttl">{_ic("bars")}{word}別スコア'
                  f'<span class="meta">平均 {_num(s.get("score_avg"), "{:.0f}")}</span></h2>'
                  f'{svg_bars([u.score for u in units], labels, s.get("score_avg"))}</section>'
                  + (f'<section class="card"><h2 class="ttl">{title2}</h2>{second}</section>' if second else "")
                  + "</div>")
    table = (f'<section class="card"><h2 class="ttl">{_ic("list")}{word}別の計測値と減点'
             f'<span class="meta">{n} {"区間" if iso else "reps"}</span></h2>{_rep_table(res)}</section>') if n else ""

    # ---- feedback
    good = s.get("good_points", [])
    lost = s.get("lost_points", [])
    good_card = (f'<section class="card good tone-good"><h2 class="ttl">{_ic("check")}Good Points'
                 f'<span class="ja">良かった点</span><span class="cnt">{len(good)}</span></h2>'
                 + ('<ul class="pts">' + "".join(f"<li>{_ic('check')}<span>{_e(g['text'])}</span></li>" for g in good)
                    + "</ul>" if good else '<p class="none">基準をクリアした項目はまだありません。</p>') + "</section>")
    lost_items = "".join(
        f'<li class="{"tone-bad" if lp["avg_deduction"] >= 5 else "tone-warn"}"><div class="row"><b>{_e(lp["label"])}</b>'
        f'<span class="ded">−{lp["avg_deduction"]:.1f}<small>点／{word}</small></span></div>'
        f'<p>{_e(lp["text"])}</p><p class="ev">{_e(lp["evidence"])}</p>'
        + (f'<p class="adv">→ {_e(lp["advice"])}</p>' if lp.get("advice") else "") + "</li>" for lp in lost)
    lost_card = (f'<section class="card lost tone-bad{"" if lost else " zero"}"><h2 class="ttl">{_ic("alert")}Lost Points'
                 f'<span class="ja">改善点</span><span class="cnt">{len(lost)}</span></h2>'
                 + (f'<ul class="losts">{lost_items}</ul>' if lost
                    else f'<p class="none">{_ic("check")}減点項目はありません。素晴らしいセットです。</p>') + "</section>")
    advice = s.get("advice", [])
    adv_card = (f'<section class="card"><h2 class="ttl">{_ic("zap")}次セットへのアドバイス</h2><ol class="steps">'
                + "".join(f"<li><span>{_e(a)}</span></li>" for a in advice) + "</ol></section>") if advice else ""

    shots = []
    for name, cap in (("best", "ベスト"), ("worst", "要改善")):
        if name in captures:
            b64 = base64.b64encode(captures[name]).decode()
            shots.append(f'<figure class="shot"><img src="data:image/jpeg;base64,{b64}" alt="{cap}">'
                         f'<figcaption><b>{cap}</b>{_e(captures.get(name + "_meta", ""))}</figcaption></figure>')
    shots_card = (f'<section class="card"><h2 class="ttl">{_ic("cam")}キーフレーム<span class="meta">ターンアラウンド時点</span></h2>'
                  f'<div class="shots">{"".join(shots)}</div></section>') if shots else ""

    # ---- items this camera position cannot measure: folded away, never deducted
    skip_html = ""
    if skipped:
        skip_html = (f'<details class="skip"><summary>{_ic("info")}計測対象外の項目（減点なし）'
                     f'<span class="n">{len(skipped)} 項目</span>{_ic("chev")}</summary><div class="body">'
                     f"<p>{_e(view_name)}：この撮影位置からは物理的に測れないため評価から外しました。"
                     f"推奨アングル（{_e(rec)}）で撮影すると評価されます。</p><div class=\"chips\">"
                     + "".join(f'<span class="chip">{_e(x["label"])}</span>' for x in skipped) + "</div></div></details>")
    warn_html = "".join(f'<div class="note">{_ic("alert")}<span>{_e(w)}</span></div>'
                        for w in res.warnings
                        # not twice: the folded list covers "not measured", the empty state "nothing detected"
                        if not (skipped and "計測対象外" in w) and not (n == 0 and "検出できません" in w))

    det_txt = ""
    if det.get("auto"):
        cands = ", ".join(f"{c['key']}={c['score']:.2f}" for c in det.get("candidates", [])[:3])
        det_txt = f"種目は自動判定（候補: {cands}）。"
    if s.get("angles_3d"):
        view_txt = "関節角度・体幹角は 3D ワールド座標（単眼推定）のベクトルから計算しています。"
    else:
        view_txt = "数値は単眼カメラの 2D 推定値です。"

    # ---- chrome (screen only)
    exports = (f'<div class="exports"><a class="btn sm" href="{_e(links["json"])}" download>{_ic("dl")}解析データ (JSON)</a></div>'
               if links.get("json") else "")
    bar = []
    if links.get("video"):
        bar.append(f'<a class="btn col" href="{_e(links["video"])}" download>{_ic("dl")}<span>動画を保存</span></a>')
    bar.append(f'<button class="btn col" type="button" data-act="print">{_ic("print")}<span>PDF / 印刷</span></button>')
    if n:
        bar.append(f'<a class="btn pri" data-web hidden href="/?set={res.set_number + 1}&amp;exercise={quote(ex.key)}">'
                   f'<span>次のセットへ</span><small>セット {res.set_number + 1}</small>{_ic("next")}</a>')

    css = CSS_PATH.read_text(encoding="utf-8")
    body = (f'<section class="kpis">{hero}<div class="minis">{minis}</div></section>{charts}{table}'
            f'<div class="duo">{good_card}{lost_card}</div>{adv_card}{shots_card}') if n else _empty_state(res, rec)
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0A0E14">
<title>FORMLENS {_e(ex.name_ja)} セットレポート</title><style>{css}</style></head><body>
<header class="topbar"><div class="brand">FORM<b>LENS</b></div><div class="where">SET REPORT</div></header>
<main class="wrap">
<section class="head"><div class="eyebrow">FORMLENS · SET REPORT</div>
<h1>{_e(ex.name_ja)}{f'<span class="pill var">{_e(badge)}</span>' if badge else ''}</h1>
<div class="pills">{"".join(pills)}</div></section>
{body}
{skip_html}
{warn_html}
{exports}
<footer class="foot"><p>キャリブレーション: {_e(res.calib.note)}（{res.calib.px_per_cm:.2f} px/cm）。{_e(det_txt)}{_e(view_txt)}
カメラが動かない状態で{_e(rec)}から撮影すると精度が上がります。</p>
<p>骨格の色: ティール＝良好／アンバー＝注意／マゼンタ＝要改善。白い骨格は本人の体節長で生成した理想動作のゴースト、オレンジのドットはバー（手首）軌道です。</p>
<p>本レポートはトレーニングの参考情報であり、医学的診断ではありません。痛みがある場合は専門家に相談してください。</p></footer>
</main>
<nav class="actbar" aria-label="レポートの操作"><div class="in">{"".join(bar)}</div></nav>
{_SCRIPT}</body></html>"""


def key_frame_captures(res) -> tuple[dict, dict]:
    """({frame_index: name}, {name_meta: caption}) for best / worst rep turnarounds."""
    if not res.units:
        return {}, {}
    best = max(res.units, key=lambda u: u.score)
    worst = min(res.units, key=lambda u: u.score)
    word = "区間" if res.is_isometric else "REP"
    cap = {best.turn: "best"}
    if worst.index != best.index:
        cap[worst.turn] = "worst"
    meta = {"best_meta": f"{word} {best.index} — {best.score:.0f}点",
            "worst_meta": f"{word} {worst.index} — {worst.score:.0f}点"}
    return cap, meta


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------

def find_chrome() -> Optional[str]:
    env = os.environ.get("FORMLENS_CHROME")
    if env and Path(env).exists():
        return env
    for name in ("msedge", "chrome", "google-chrome", "chromium", "chromium-browser",
                 "google-chrome-stable"):
        p = shutil.which(name)
        if p:
            return p
    cands = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    ]
    return next((c for c in cands if Path(c).exists()), None)


def html_to_pdf_chrome(html_path: Path, pdf_path: Path, timeout: int = 90) -> bool:
    exe = find_chrome()
    if not exe:
        return False
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as prof:
            cmd = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                   f"--user-data-dir={prof}", "--no-pdf-header-footer", "--print-to-pdf-no-header",
                   f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
    except Exception:
        return False
    return pdf_path.exists() and pdf_path.stat().st_size > 1000


def _find_font() -> Optional[str]:
    for f in (r"C:\Windows\Fonts\meiryo.ttc", r"C:\Windows\Fonts\YuGothM.ttc",
              r"C:\Windows\Fonts\msgothic.ttc", "/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc",
              "/System/Library/Fonts/Hiragino Sans GB.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"):
        if Path(f).exists():
            return f
    return None


def pdf_fallback_pillow(res, pdf_path: Path, captures: Optional[dict] = None) -> bool:
    """Simplified two-page PDF drawn with Pillow (no browser required)."""
    import io

    from PIL import Image, ImageDraw, ImageFont

    W, H = 1240, 1754
    fp = _find_font()
    font = lambda size: ImageFont.truetype(fp, size) if fp else ImageFont.load_default()
    s = res.summary
    pages = []

    def new_page(title):
        img = Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, W, 150], fill=(20, 23, 28))
        d.rectangle([0, 146, W, 152], fill=(0, 168, 150))
        d.text((70, 30), "FORMLENS", font=font(22), fill=(143, 230, 220))
        d.text((70, 62), title, font=font(46), fill="white")
        return img, d

    def wrap(d, text, x, y, size, width, fill=(22, 24, 29)):
        f = font(size)
        line = ""
        for ch in text:
            if d.textlength(line + ch, font=f) > width:
                d.text((x, y), line, font=f, fill=fill)
                y += int(size * 1.5)
                line = ch
            else:
                line += ch
        if line:
            d.text((x, y), line, font=f, fill=fill)
            y += int(size * 1.5)
        return y

    img, d = new_page("  ".join(x for x in (res.exercise.name_ja, variant_badge(res.exercise.name_ja, res.variant.label_ja)) if x))
    y = 190
    for label, val, sub in _kpis(res):
        d.text((70, y), f"{label}: {val} {sub}", font=font(28), fill=(22, 24, 29))
        y += 46
    y += 20
    d.text((70, y), "レップ／区間別スコア", font=font(30), fill=(0, 120, 108))
    y += 50
    for u in res.units:
        col = (0, 168, 150) if u.score >= 80 else (224, 155, 0) if u.score >= 60 else (214, 36, 159)
        d.rectangle([260, y + 6, 260 + int(8 * u.score), y + 32], fill=col)
        d.text((70, y), f"#{u.index}  {u.score:.0f}点", font=font(26), fill=(22, 24, 29))
        y += 44
    y += 10
    y = wrap(d, "キャリブレーション: " + res.calib.note, 70, y, 22, W - 140, (90, 96, 110))
    for w in res.warnings:
        y = wrap(d, "⚠ " + w, 70, y, 22, W - 140, (160, 100, 0))
    pages.append(img)

    img, d = new_page("フィードバック")
    y = 190
    d.text((70, y), "Good Points", font=font(32), fill=(0, 140, 125))
    y += 52
    for g in s.get("good_points", []):
        y = wrap(d, "✓ " + g["text"], 90, y, 24, W - 180)
    y += 20
    d.text((70, y), "Lost Points", font=font(32), fill=(214, 36, 159))
    y += 52
    for lp in s.get("lost_points", []):
        y = wrap(d, f"! {lp['label']} (-{lp['deduction']:.0f}点) {lp['text']}", 90, y, 24, W - 180)
        y = wrap(d, lp["evidence"], 120, y, 20, W - 220, (90, 96, 110))
    y += 20
    d.text((70, y), "次セットへのアドバイス", font=font(32), fill=(255, 140, 0))
    y += 52
    for i, a in enumerate(s.get("advice", []), 1):
        y = wrap(d, f"{i}. {a}", 90, y, 24, W - 180)
    if captures:
        x = 70
        for name in ("best", "worst"):
            if name in captures and y < H - 420:
                im = Image.open(io.BytesIO(captures[name])).convert("RGB")
                im.thumbnail((520, 400))
                img.paste(im, (x, y + 20))
                x += 560
    pages.append(img)
    pages[0].save(pdf_path, "PDF", resolution=150.0, save_all=True, append_images=pages[1:])
    return pdf_path.exists()


def generate_report(res, out_dir, captures: Optional[dict] = None, pdf: bool = True,
                    video_name: str = "", basename: str = "report", links: Optional[dict] = None) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{basename}.html"
    html_path.write_text(build_html(res, captures, video_name, links), encoding="utf-8")
    out = {"html": str(html_path), "pdf": None, "pdf_engine": None}
    if pdf:
        pdf_path = out_dir / f"{basename}.pdf"
        if pdf_path.exists():
            pdf_path.unlink()
        if html_to_pdf_chrome(html_path, pdf_path):
            out.update(pdf=str(pdf_path), pdf_engine="chromium")
        elif pdf_fallback_pillow(res, pdf_path, captures):
            out.update(pdf=str(pdf_path), pdf_engine="pillow")
    return out
