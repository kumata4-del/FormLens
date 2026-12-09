// History tab: trend of one exercise, weekly sets per body part, past sessions.
import { ctx, esc, EX, EXS, PARTS, BODY_PARTS, nameOf, partOf, settings } from "../core.js";
import { counted, dateKey, exerciseSeries, fmtDay, fmtDayLong, fmtLoad, sessions, toUnit, weeklyPartSets } from "../data/stats.js";
import { trendChart } from "./charts.js";
import { openDay, scoreText } from "./sheets.js";

const st = { exercise: null, metric: "e1rm", shown: 20 };
const METRICS = {
  weight: { label: "最大重量", pick: (d) => d.maxWeightKg, unit: () => settings.unit, conv: (v) => toUnit(v, settings.unit), digits: 1 },
  e1rm: { label: "推定1RM", pick: (d) => d.maxE1rmKg, unit: () => settings.unit, conv: (v) => toUnit(v, settings.unit), digits: 1 },
  volume: { label: "総ボリューム", pick: (d) => (d.volumeKg > 0 ? d.volumeKg : null), unit: () => settings.unit, conv: (v) => toUnit(v, settings.unit), digits: 0 },
  score: { label: "フォーム", pick: (d) => d.avgScore, unit: () => "点", conv: (v) => v, digits: 0 },
};
const fin = (v) => typeof v === "number" && Number.isFinite(v);
const num = (v, digits) => (digits ? String(Number(v.toFixed(digits))) : Math.round(v).toLocaleString("ja-JP"));

export function showHistory(opts = {}) {
  if (EX.has(opts.exercise)) st.exercise = opts.exercise;
}

export function renderHistory(root) {
  const sets = ctx.store.sets, today = dateKey();
  const logged = counted(sets);
  // exercises with a record, most recently trained first
  const recent = new Map();
  for (const s of logged) if (EX.has(s.exercise) && (recent.get(s.exercise) || "") < s.date) recent.set(s.exercise, s.date);
  const mine = [...recent].sort((a, b) => (a[1] < b[1] ? 1 : -1)).map(([k]) => k);
  if (!st.exercise || !EX.has(st.exercise)) st.exercise = mine[0] || EXS[0].key;

  const m = METRICS[st.metric];
  const series = exerciseSeries(sets, st.exercise);
  const pts = series.map((d) => ({ label: fmtDay(d.date), value: fin(m.pick(d)) ? m.conv(m.pick(d)) : null })).filter((p) => p.value != null).slice(-24);
  let trend;
  if (!pts.length) {
    trend = `<p class="empty-note">${series.length ? `この種目には「${m.label}」のデータがありません。` : "この種目の記録はまだありません。"}</p>`;
  } else {
    const cur = pts[pts.length - 1].value, prev = pts.length > 1 ? pts[pts.length - 2].value : null;
    const d = prev == null ? null : cur - prev;
    trend = `<div class="trend-now"><b data-trend-now>${num(cur, m.digits)}<span>${m.unit()}</span></b>`
      + (d == null ? `<span class="delta">最初の記録</span>`
        : `<span class="delta ${d > 0 ? "up" : d < 0 ? "down" : ""}">前回比 ${d > 0 ? "+" : d < 0 ? "−" : "±"}${num(Math.abs(d), m.digits)}</span>`)
      + `<span class="delta" style="margin-left:auto">${pts.length} 回分</span></div>`
      + trendChart(pts, { fmt: (v) => num(v, v >= 1000 ? 0 : m.digits) });
  }
  const options = (keys) => keys.map((k) => `<option value="${k}" ${k === st.exercise ? "selected" : ""}>${esc(nameOf(k))}</option>`).join("");
  const rest = EXS.filter((e) => !recent.has(e.key));

  const week = weeklyPartSets(sets, partOf, PARTS, today);
  const wmax = Math.max(1, ...PARTS.map((p) => Math.max(week[p].thisWeek, week[p].lastWeek)));
  const all = sessions(sets, { includeDemo: true });

  root.innerHTML = `
    <header class="vhead"><div><h1>履歴・分析</h1><p>${logged.length ? `通算 ${new Set(logged.map((s) => s.date)).size} 日・${logged.length} セット` : "記録したセットがここに貯まります"}</p></div></header>
    <section class="card">
      <h2 class="ttl">種目別の推移</h2>
      <div class="hsel">
        <label class="field"><select id="hEx" aria-label="種目">
          ${mine.length ? `<optgroup label="記録のある種目">${options(mine)}</optgroup>` : ""}
          ${PARTS.map((p) => { const list = rest.filter((e) => e.bodyPart === p).map((e) => e.key); return list.length ? `<optgroup label="${BODY_PARTS[p]}">${options(list)}</optgroup>` : ""; }).join("")}
        </select></label>
        <div class="seg" role="group" aria-label="指標">${Object.entries(METRICS).map(([k, v]) => `<button type="button" data-metric="${k}" class="${k === st.metric ? "on" : ""}" aria-pressed="${k === st.metric}">${v.label}</button>`).join("")}</div>
      </div>
      ${trend}
    </section>
    <section class="card">
      <h2 class="ttl">部位別の週間セット数<span class="meta">今週（先週）</span></h2>
      <div class="pbars">${PARTS.map((p) => `<div class="pbar"><span>${BODY_PARTS[p]}</span>
        <span class="track"><i style="width:${((week[p].thisWeek / wmax) * 100).toFixed(1)}%"></i></span>
        <span class="val"><b data-week="${p}">${week[p].thisWeek}</b>（${week[p].lastWeek}）</span></div>`).join("")}</div>
    </section>
    <h2 class="ttl">過去のセッション<span class="meta">${all.length} 日</span></h2>
    ${all.length ? `<ol class="sess">${all.slice(0, st.shown).map((d) => `<li><button type="button" data-day="${d.date}">
        <span class="d">${fmtDayLong(d.date)}<span>${d.nSets} セット${d.volume > 0 ? `・${fmtLoad(d.volume, settings.unit)}` : ""}${d.avgScore != null ? `・${scoreText(d.avgScore)} 点` : ""}</span></span>
        <span class="e">${esc(d.exercises.map((e) => nameOf(e.exercise)).join(" / "))}</span></button></li>`).join("")}</ol>
      ${all.length > st.shown ? `<button class="ghost more" type="button" data-act="more">さらに表示</button>` : ""}`
    : `<p class="empty-note">まだセッションがありません。「記録・撮影」から最初のセットを記録しましょう。</p>`}`;

  root.onclick = (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.dataset.metric) { st.metric = b.dataset.metric; renderHistory(root); }
    else if (b.dataset.day) openDay(b.dataset.day);
    else if (b.dataset.act === "more") { st.shown += 20; renderHistory(root); }
  };
  root.onchange = (ev) => { if (ev.target.id === "hEx") { st.exercise = ev.target.value; renderHistory(root); } };
}
