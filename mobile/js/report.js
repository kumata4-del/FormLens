// Instant post-set report: one self-contained HTML document used for the
// in-app report screen (iframe), printing to PDF and the HTML download.
// Dark sports UI on screen, clean light layout in print (see report.css).
import { REPORT_CSS } from "./report_css.js";
import { bodyMapSVG, uiSVG } from "./ui/svgart.js";

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fin = (v) => typeof v === "number" && Number.isFinite(v);
const f1 = (v, d = 1) => (fin(v) ? v.toFixed(d) : "—");
/** score -> accent class (teal / amber / magenta), same thresholds as the live HUD */
export const tone = (s) => (!fin(s) ? "tone-none" : s >= 90 ? "tone-good" : s >= 70 ? "tone-warn" : "tone-bad");
const VERDICT = { "tone-good": "良好", "tone-warn": "注意", "tone-bad": "要改善", "tone-none": "評価なし" };
const VIEW_JA = { side: "側面", front: "正面", back: "背面", oblique: "斜め" };
const ic = (name) => `<i class="ic ic-${name}" aria-hidden="true"></i>`;

/**
 * Badge text of the classified variation, or "" when it only repeats the
 * exercise name (「バーベルベンチプレス [バーベルベンチプレス]」).
 */
export function variantBadge(name, label) {
  const norm = (t) => String(t || "").replace(/[\s・/／]/g, "");
  const a = norm(name), b = norm(label);
  if (!b || a === b || a.includes(b)) return "";
  const m = String(label).startsWith(name) && String(label).slice(name.length).trim().match(/^[（(](.+)[）)]$/);
  return m ? m[1] : String(label);
}

function scoreBars(values, labels, avg) {
  const w = 360, h = 176, pl = 26, pr = 6, pt = 18, pb = 22, iw = w - pl - pr, ih = h - pt - pb, n = values.length;
  const bw = Math.min(30, (iw / n) * 0.58), every = n > 12 ? 2 : 1;
  let s = `<svg class="chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="スコアの推移">`;
  for (const g of [0, 50, 100]) {
    const y = pt + ih * (1 - g / 100);
    s += `<line class="g" x1="${pl}" x2="${w - pr}" y1="${y}" y2="${y}"/><text class="ax" x="${pl - 6}" y="${y + 3.5}" text-anchor="end">${g}</text>`;
  }
  values.forEach((v, i) => {
    if (!fin(v)) return;
    const cx = pl + (iw * (i + 0.5)) / n, bh = Math.max(3, (ih * Math.min(100, Math.max(0, v))) / 100);
    s += `<rect class="b ${tone(v)}" x="${(cx - bw / 2).toFixed(1)}" y="${(pt + ih - bh).toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="${Math.min(5, bw / 2).toFixed(1)}"/>`;
    if (n <= 14) s += `<text class="v" x="${cx.toFixed(1)}" y="${(pt + ih - bh - 5).toFixed(1)}" text-anchor="middle">${Math.round(v)}</text>`;
    if (i % every === 0) s += `<text class="ax" x="${cx.toFixed(1)}" y="${h - 6}" text-anchor="middle">${esc(labels[i])}</text>`;
  });
  if (fin(avg)) {
    const y = pt + ih * (1 - avg / 100);
    s += `<line class="ref" x1="${pl}" x2="${w - pr}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}"/>`;
  }
  return s + "</svg>";
}

function lineChart(values, labels, { cls = "c-orange", digits = 2, label = "推移" } = {}) {
  const ok = values.filter(fin);
  const w = 360, h = 176, pl = 34, pr = 10, pt = 20, pb = 22, iw = w - pl - pr, ih = h - pt - pb, n = values.length;
  let lo = Math.min(...ok), hi = Math.max(...ok);
  const pad = Math.max((hi - lo) * 0.25, Math.abs(hi) * 0.06, 1e-3);
  lo = Math.max(0, lo - pad); hi += pad;
  const X = (i) => pl + (iw * (i + 0.5)) / n, Y = (v) => pt + ih * (1 - (v - lo) / (hi - lo));
  const every = n > 12 ? 2 : 1;
  let s = `<svg class="chart ${cls}" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(label)}">`;
  for (let k = 0; k <= 2; k++) {
    const v = lo + ((hi - lo) * k) / 2;
    s += `<line class="g" x1="${pl}" x2="${w - pr}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}"/><text class="ax" x="${pl - 6}" y="${(Y(v) + 3.5).toFixed(1)}" text-anchor="end">${v.toFixed(digits)}</text>`;
  }
  const pts = values.map((v, i) => (fin(v) ? [X(i), Y(v)] : null)).filter(Boolean);
  const path = pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  s += `<polygon class="a" points="${pts[0][0].toFixed(1)},${pt + ih} ${path} ${pts[pts.length - 1][0].toFixed(1)},${pt + ih}"/>`;
  s += `<polyline class="l" points="${path}"/>`;
  values.forEach((v, i) => {
    if (i % every === 0) s += `<text class="ax" x="${X(i).toFixed(1)}" y="${h - 6}" text-anchor="middle">${esc(labels[i])}</text>`;
    if (!fin(v)) return;
    s += `<circle class="d" cx="${X(i).toFixed(1)}" cy="${Y(v).toFixed(1)}" r="4"/>`;
    if (n <= 8) s += `<text class="v" x="${X(i).toFixed(1)}" y="${(Y(v) - 9).toFixed(1)}" text-anchor="middle">${v.toFixed(digits)}</text>`;
  });
  return s + "</svg>";
}

function ring(score) {
  const C = 2 * Math.PI * 52, p = fin(score) ? Math.min(100, Math.max(0, score)) / 100 : 0;
  return `<div class="ring" role="img" aria-label="総合スコア ${fin(score) ? Math.round(score) : "なし"} / 100">`
    + `<svg viewBox="0 0 120 120" aria-hidden="true"><circle class="trk" cx="60" cy="60" r="52"/>`
    + (p > 0 ? `<circle class="arc" cx="60" cy="60" r="52" stroke-dasharray="${C.toFixed(2)}" stroke-dashoffset="${(C * (1 - p)).toFixed(2)}"/>` : "")
    + `</svg><div class="mid"><div class="n">${fin(score) ? Math.round(score) : "—"}</div><div class="of">/ 100</div></div></div>`;
}

const mini = (label, value, unit = "", alert = false) =>
  `<div class="card mini${alert ? " alert" : ""}"><div class="lbl">${esc(label)}</div><div class="val">${esc(value)}${unit && value !== "—" ? `<small>${esc(unit)}</small>` : ""}</div></div>`;

function emptyState(ex, unitWord, embed, image) {
  const tips = [
    `推奨アングル（${ex.cameraJa}）から、頭から足先まで全身が画面に収まる位置に置く`,
    "スマホは三脚やベンチで固定し、撮影中に動かさない",
    "「開始」を押してから開始姿勢で 1〜2 秒静止し、可動域いっぱいまで動く",
    "逆光や暗い場所を避け、体と背景の明暗差を確保する",
  ];
  // generated illustration (assets/ui/empty-report.png) when there is one, else the inline drawing
  const pic = image ? `<img class="pic" src="${esc(image)}" alt="">` : uiSVG("empty-report", "pic");
  return `<section class="card empty">${pic}`
    + `<h2>有効な${esc(unitWord)}が検出されませんでした</h2>`
    + `<p>動きを最後まで追跡できなかったため、このセットは採点していません。次の点を確認して撮り直してください。</p>`
    + `<ul class="tips">${tips.map((t) => `<li>${ic("check")}<span>${esc(t)}</span></li>`).join("")}</ul>`
    + (embed ? `<button class="btn pri" type="button" data-act="retake">${ic("redo")}<span>再撮影する</span></button>` : "")
    + `</section>`;
}

/**
 * opts: date, videoName,
 *   embed       true inside the app (the app wires every [data-act] control)
 *   hasVideo    a recording of this set can be saved
 *   nextSet     number shown on 「次のセットへ」
 *   stored      a report re-opened from the history: nothing to save or continue
 *   partImage   URL of the body-part map (assets/body_parts/<part>.png); inline SVG without it
 *   emptyImage  URL of the empty-state illustration (assets/ui/empty-report.png)
 */
export function buildReportHTML(res, { date = new Date(), videoName = "", embed = false, hasVideo = false, nextSet = null,
  stored = false, partImage = "", emptyImage = "" } = {}) {
  const s = (res && typeof res.summary === "object" && res.summary) || {};
  const ex = (res && typeof res.exercise === "object" && res.exercise) || { key: "", nameJa: "", bodyPart: "", bodyPartJa: "", mode: "rep", cameraJa: "" };
  const units = Array.isArray(res?.units) ? res.units.filter((u) => u && typeof u === "object") : [];
  const iso = ex.mode === "isometric";
  const unitWord = s.unitWord || (iso ? "区間" : "レップ");
  const n = units.length;
  const labels = units.map((u) => (iso ? `S${u.index}` : `#${u.index}`));
  const t = tone(n ? s.scoreAvg : null);

  // ---- header: name, variation badge, status pills
  const badge = res.variant ? variantBadge(ex.nameJa, res.variant.labelJa) : "";
  const skippedList = s.skipped || [];
  const viewName = String(s.viewMode || `${VIEW_JA[res.view] || res.view || ""}モード`).replace(/（.*）$/, "");
  const pills = [
    `<span class="pill">${esc(date.toLocaleString("ja-JP", { dateStyle: "medium", timeStyle: "short" }))}</span>`,
    `<span class="pill">セット <b>${esc(res.setNumber)}</b></span>`,
    `<span class="pill">${esc(ex.bodyPartJa)}</span>`,
    `<span class="pill">${ic("cam")}${esc(viewName)}${s.cameraYawDeg != null ? ` · 真横から <b>${Math.round(s.cameraYawDeg)}°</b>` : ""}</span>`,
    skippedList.length ? `<span class="pill cut">一部項目省略</span>` : "",
    fin(res.durationS) ? `<span class="pill"><b>${f1(res.durationS)}</b> 秒</span>` : "",
    videoName ? `<span class="pill">${esc(videoName)}</span>` : "",
  ].join("");

  // ---- hero score + three mini KPIs
  const stats = [];
  if (n >= 2) stats.push(`<span>最高<b>${f1(s.scoreMax, 0)}</b></span><span>最低<b>${f1(s.scoreMin, 0)}</b></span>`);
  if (!iso && n) {
    const avg = (k) => { const v = units.map((u) => u.features?.[k]).filter(fin); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
    const e = avg("ecc_time"), c = avg("con_time");
    if (fin(e) && fin(c)) stats.push(`<span>平均テンポ<b>下降 ${e.toFixed(1)}s · 挙上 ${c.toFixed(1)}s</b></span>`);
  }
  const hero = `<div class="card hero ${t}">${ring(n ? s.scoreAvg : null)}<div><div class="lbl">総合スコア</div>`
    + `<div class="verdict">${VERDICT[t]}</div>${stats.length ? `<div class="stats">${stats.join("")}</div>` : ""}</div></div>`;
  const minis = iso
    ? mini("保持時間", f1(s.holdS), "秒")
      + mini("スコア低下", n >= 2 ? f1(s.scoreDrop ?? 0, 0) : "—", "点", (s.scoreDrop || 0) >= 15)
      + mini("評価区間", String(n), "区間")
    : mini("レップ数", String(n), "reps")
      + mini("速度低下率", n >= 2 ? f1(s.velocityLossPct ?? 0, 0) : "—", "%", n >= 2 && (s.velocityLossPct || 0) >= 35)
      + mini("ベスト速度", fin(s.velocityBest) ? s.velocityBest.toFixed(2) : "—", "m/s");

  // ---- charts: only with two or more units (no placeholders)
  let charts = "";
  if (n >= 2) {
    const vel = units.map((u) => u.velocity?.con_mean);
    const second = !iso && vel.filter(fin).length >= 2
      ? `<section class="card"><h2 class="ttl">${ic("pulse")}挙上速度<span class="meta">平均 m/s</span></h2>${lineChart(vel, labels, { label: "挙上速度の推移" })}</section>`
      : "";
    charts = `<div class="grid2"><section class="card"><h2 class="ttl">${ic("bars")}${esc(unitWord)}別スコア<span class="meta">平均 ${f1(s.scoreAvg, 0)}</span></h2>`
      + `${scoreBars(units.map((u) => u.score), labels, s.scoreAvg)}</section>${second}</div>`;
  }

  // ---- per-unit list
  const rows = units.map((u) => {
    const ded = (Array.isArray(u.rules) ? u.rules : []).filter((r) => r && fin(r.deduction) && r.deduction >= 0.95)
      .sort((a, b) => b.deduction - a.deduction)
      .map((r) => `<span class="chip ded${r.deduction >= 5 ? " hi" : ""}">${esc(r.label)} −${r.deduction.toFixed(0)}</span>`).join("");
    const v = u.velocity?.con_mean;
    const tm = iso ? `${f1(u.tStart)}–${f1(u.tEnd)} 秒`
      : (fin(u.features?.ecc_time) && fin(u.features?.con_time) ? `下降 ${u.features.ecc_time.toFixed(1)}s · 挙上 ${u.features.con_time.toFixed(1)}s` : "");
    const sc = fin(u.score) ? u.score.toFixed(0) : "--";
    return `<li class="${tone(u.score)}"><span class="ix">${iso ? "S" : "#"}${esc(u.index)}</span><span class="sc">${sc}</span>`
      + `<span class="tm">${tm}</span><span class="vel">${!iso && fin(v) ? `${v.toFixed(2)}<small>m/s</small>` : ""}</span>`
      + (ded ? `<div class="chips">${ded}</div>` : "") + `</li>`;
  }).join("");
  const list = n ? `<section class="card"><h2 class="ttl">${ic("list")}${esc(unitWord)}一覧<span class="meta">${n} ${iso ? "区間" : "reps"}</span></h2><ul class="reps">${rows}</ul></section>` : "";

  // ---- feedback
  const good = s.goodPoints || [], lost = s.lostPoints || [];
  const goodCard = `<section class="card good tone-good"><h2 class="ttl">${ic("check")}Good Points<span class="ja">良かった点</span><span class="cnt">${good.length}</span></h2>`
    + (good.length ? `<ul class="pts">${good.map((g) => `<li>${ic("check")}<span>${esc(g.text)}</span></li>`).join("")}</ul>`
      : `<p class="none">基準をクリアした項目はまだありません。</p>`) + `</section>`;
  const lostCard = `<section class="card lost tone-bad${lost.length ? "" : " zero"}"><h2 class="ttl">${ic("alert")}Lost Points<span class="ja">改善点</span><span class="cnt">${lost.length}</span></h2>`
    + (lost.length ? `<ul class="losts">${lost.map((l) => {
      const d = Number(l.avgDeduction) || 0;
      return `<li class="${d >= 5 ? "tone-bad" : "tone-warn"}"><div class="row"><b>${esc(l.label)}</b><span class="ded">−${d.toFixed(1)}<small>点／${esc(unitWord)}</small></span></div>`
        + `<p>${esc(l.text)}</p>${l.evidence ? `<p class="ev">${esc(l.evidence)}</p>` : ""}</li>`;
    }).join("")}</ul>` : `<p class="none">${ic("check")}減点項目はありません。</p>`) + `</section>`;
  const advice = (s.advice || []).length
    ? `<section class="card"><h2 class="ttl">${ic("zap")}次セットへのアドバイス</h2><ol class="steps">${s.advice.map((a) => `<li><span>${esc(a)}</span></li>`).join("")}</ol></section>` : "";

  // ---- items this camera position cannot measure: listed quietly, never deducted
  const skipped = skippedList.length
    ? `<details class="skip"><summary>${ic("info")}計測対象外の項目（減点なし）<span class="n">${skippedList.length} 項目</span>${ic("chev")}</summary>`
      + `<div class="body"><p>${esc(viewName)}：この撮影位置からは物理的に測れないため評価から外しました。推奨アングル（${esc(ex.cameraJa)}）で撮影すると評価されます。</p>`
      + `<div class="chips">${skippedList.map((x) => `<span class="chip">${esc(x.label)}</span>`).join("")}</div></div></details>`
    : "";
  // not twice: the folded list above covers "not measured", the empty state covers "nothing detected"
  const warnings = (res.warnings || []).filter((w) => !w.includes("計測対象外") && !(n === 0 && w.includes("検出できません")));
  const warn = warnings.map((w) => `<div class="note">${ic("alert")}<span>${esc(w)}</span></div>`).join("");

  // ---- chrome
  const exportsRow = embed
    ? `<div class="exports"><button class="btn sm" type="button" data-act="html">${ic("dl")}HTML を保存</button>`
      + `<button class="btn sm" type="button" data-act="json">${ic("dl")}データ (JSON)</button></div>` : "";
  const topbar = `<header class="topbar"><div class="brand">FORM<b>LENS</b></div><div class="where">SET REPORT</div>`
    + (embed ? `<button class="iconbtn" type="button" data-act="close" aria-label="レポートを閉じる">${ic("x")}</button>` : "") + `</header>`;
  const btnVideo = `<button class="btn col" type="button" data-act="video"${hasVideo ? "" : " disabled"}>${ic("dl")}<span>${hasVideo ? "動画を保存" : "録画なし"}</span></button>`;
  const btnPrint = `<button class="btn col" type="button" data-act="print">${ic("print")}<span>PDF / 印刷</span></button>`;
  let actbar;
  const btnClose = `<button class="btn col" type="button" data-act="close">${ic("x")}<span>閉じる</span></button>`;
  if (!embed) actbar = btnPrint;
  else if (stored) actbar = (n ? btnPrint : "") + btnClose;
  else if (!n) actbar = btnVideo + btnClose;
  else {
    actbar = btnVideo + btnPrint
      + `<button class="btn pri" type="button" data-act="next"><span>次のセットへ</span>${nextSet ? `<small>セット ${esc(nextSet)}</small>` : ""}${ic("next")}</button>`;
  }
  // the app wires the controls of the embedded report; a saved copy prints by itself
  const script = embed ? "" : `<script>(function(){var d=document,b=d.querySelector("[data-act=print]"),o=[];`
    + `if(b)b.addEventListener("click",function(){window.print()});`
    + `addEventListener("beforeprint",function(){o=[].slice.call(d.querySelectorAll("details:not([open])"));o.forEach(function(x){x.open=true})});`
    + `addEventListener("afterprint",function(){o.forEach(function(x){x.open=false});o=[]});})();</` + `script>`;

  return `<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0A0E14">
<title>FORMLENS ${esc(ex.nameJa)} セットレポート</title>
<style>${REPORT_CSS}</style></head><body>
${topbar}
<main class="wrap">
<section class="head"><div class="head-main"><div class="eyebrow">FORMLENS · SET REPORT</div>
<h1>${esc(ex.nameJa)}${badge ? `<span class="pill var">${esc(badge)}</span>` : ""}</h1>
<div class="pills">${pills}</div></div>
<div class="head-art" title="${esc(ex.bodyPartJa)}">${partImage ? `<img class="art" src="${esc(partImage)}" alt="">` : bodyMapSVG(ex.bodyPart, "art")}</div></section>
${n ? `<section class="kpis">${hero}<div class="minis">${minis}</div></section>` : emptyState(ex, unitWord, embed && !stored, emptyImage)}
${charts}
${list}
${n ? `<div class="duo">${goodCard}${lostCard}</div>` : ""}
${n ? advice : ""}
${skipped}
${warn}
${exportsRow}
<footer class="foot"><p>FORMLENS Mobile（ブラウザ内リアルタイム解析・${esc(res.calibration?.note || "")}・関節角度は${s.angles3d ? " 3D ワールド座標（単眼推定）" : " 2D 画像座標"}から計算）。精密解析は録画した元映像を PC 版 FORMLENS（Heavy モデル）で解析してください。</p>
<p>本レポートはトレーニングの参考情報であり、医学的診断ではありません。</p></footer>
</main>
<nav class="actbar" aria-label="レポートの操作"><div class="in">${actbar}</div></nav>
${script}</body></html>`;
}
