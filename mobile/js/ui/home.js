// Home tab: monthly training calendar, total-load summary, quick buttons.
import { ctx, esc, nameOf, settings } from "../core.js";
import { counted, dateKey, fmtDayLong, fmtLoad, monthGrid, parseKey, rowsOf, toUnit, volumeOf, volumeSummary, isDone } from "../data/stats.js";
import { barChart } from "./charts.js";
import { openDay, openRM } from "./sheets.js";

const view = { year: null, month: null };       // month shown in the calendar

/** "12.4" + "t" (kg) / "27.3" + "k lb" */
function loadParts(kg) {
  const [num, ...unit] = fmtLoad(kg, settings.unit).split(" ");
  return `${num}<span>${unit.join(" ")}</span>`;
}
const shortLoad = (kg) => {
  if (!(kg > 0)) return "";
  const v = toUnit(kg, settings.unit) / 1000;
  return v >= 10 ? v.toFixed(0) : v.toFixed(1);
};

export function renderHome(root) {
  const sets = ctx.store.sets, today = dateKey();
  if (view.year == null) { const d = parseKey(today); view.year = d.getFullYear(); view.month = d.getMonth(); }
  const cal = monthGrid(view.year, view.month, sets, today);
  const vol = volumeSummary(sets, today);
  const now = parseKey(today), atNow = view.year === now.getFullYear() && view.month === now.getMonth();

  const todays = counted(sets).filter((s) => s.date === today);
  const todayEx = [...new Set(sets.filter((s) => s.date === today && isDone(s)).map((s) => s.exercise))];
  const todayCard = todayEx.length ? `<section class="card">
      <h2 class="ttl">今日のトレーニング<span class="meta">${todays.length} セット・${fmtLoad(todays.reduce((a, s) => a + volumeOf(s), 0), settings.unit)}</span></h2>
      <div class="chips">${todayEx.map((k) => `<button class="chip" type="button" data-ex="${esc(k)}">${esc(nameOf(k))}<small>${rowsOf(sets, k, today).filter(isDone).length}</small></button>`).join("")}</div>
    </section>` : "";

  root.innerHTML = `
    <header class="vhead"><div><h1>ホーム</h1><p>${fmtDayLong(today)}</p></div><span class="brand">FORM<b>LENS</b></span></header>
    <div class="quick">
      <button class="qbtn pri" type="button" data-act="add"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"/></svg>本日のトレーニングを追加</button>
      <button class="qbtn" type="button" data-act="rm"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="3" width="14" height="18" rx="3" fill="none" stroke="currentColor" stroke-width="1.9"/><path d="M8.5 7.5h7M8.5 12h1M12 12h1M15.5 12h0M8.5 16h1M12 16h1M15.5 16h0" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>RM計算機</button>
    </div>
    ${todayCard}
    <section class="card">
      <h2 class="ttl">トレーニングカレンダー<span class="meta">今月 <b data-month-days>${cal.monthDays}</b> 日・通算 <b data-total-days>${cal.totalDays}</b> 日</span></h2>
      <div class="cal-nav">
        <button class="iconbtn" type="button" data-act="prev" aria-label="前の月"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.5 6 8.5 12l6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
        <b>${view.year}年 ${view.month + 1}月</b>
        <button class="iconbtn" type="button" data-act="next" aria-label="次の月" ${atNow ? "disabled" : ""}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9.5 6l6 6-6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
      </div>
      <div class="cal-grid">${["月", "火", "水", "木", "金", "土", "日"].map((w) => `<span class="wd">${w}</span>`).join("")}
        ${cal.weeks.flat().map((c) => `<button class="day${c.inMonth ? "" : " out"}${c.trained ? " on" : ""}${c.today ? " today" : ""}" type="button" data-day="${c.key}" ${c.future ? "disabled" : ""}
          aria-label="${fmtDayLong(c.key)}${c.trained ? "（実施）" : ""}">${c.day}</button>`).join("")}
      </div>
    </section>
    <section class="card">
      <h2 class="ttl">総負荷量<span class="meta">重量 × 回数</span></h2>
      <div class="vol-main">
        <div><small>7日間</small><b data-vol="7">${loadParts(vol.last7)}</b></div>
        <div><small>28日間</small><b data-vol="28">${loadParts(vol.last28)}</b></div>
        <div><small>総合計</small><b data-vol="all">${loadParts(vol.total)}</b></div>
      </div>
      ${barChart(vol.weeks.map((w, i) => ({ label: w.label, value: w.volume, text: shortLoad(w.volume), now: i === vol.weeks.length - 1 })))}
      ${vol.total > 0 ? "" : `<p class="empty-note">セットを記録すると、週ごとの総負荷量をここで比較できます。</p>`}
    </section>`;

  root.onclick = (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.dataset.day) openDay(b.dataset.day);
    else if (b.dataset.ex) ctx.go("record", { exercise: b.dataset.ex, date: null });
    else if (b.dataset.act === "add") ctx.go("record", { exercise: null, date: null });
    else if (b.dataset.act === "rm") openRM();
    else if (b.dataset.act === "prev" || b.dataset.act === "next") {
      const d = new Date(view.year, view.month + (b.dataset.act === "prev" ? -1 : 1), 1);
      view.year = d.getFullYear(); view.month = d.getMonth();
      renderHome(root);
    }
  };
}
