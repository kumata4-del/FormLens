// Record tab: exercise list (search, body-part pills, round anatomy thumbnails;
// a tap opens the exercise's guide sheet) and the workout screen of one exercise
// (PR, rest timer, last record, set table, AI camera).
import { ctx, esc, EX, EXS, PARTS, BODY_PARTS, CAMERA_JA, nameOf, settings, saveSettings, sheet, toast, tone } from "../core.js";
import { ALL, filterExercises, partShort } from "../data/guide.js";
import { STEP, addDays, agoLabel, counted, dateKey, e1rm, fmtDay, fmtDayLong, fmtWeight, fromUnit, isDone, lastSession, parseNum, prOf,
  rowFromResult, rowsOf, toUnit } from "../data/stats.js";
import { exerciseThumb } from "./art.js";
import { openGuide } from "./guide.js";
import { openReport, scoreText, setText } from "./sheets.js";
import { paintTimer, resetRest, startRest, timerCardHTML, wireTimerCard } from "./timerui.js";
import { captureSettingsHTML, wireSettings } from "./settings.js";
import { openCapture, captureSettingsChanged } from "../capture.js";

// what the tab shows: exercise == null -> exercise list (filtered by part / query), otherwise that exercise's workout
const st = { exercise: null, part: ALL, query: "", date: dateKey(), pinned: false, activeId: null };
let creating = false;

const blankRow = (s) => !isDone(s) && s.weightKg == null && !s.targetReps && !s.memo;
/** rows that were opened but never filled in are not kept */
async function dropBlank(exercise, date) {
  if (!exercise) return;
  for (const s of rowsOf(ctx.store.sets, exercise, date).filter(blankRow)) await ctx.store.deleteSet(s.id, { silent: true });
}

/** opts: {exercise} open that workout (null = picker), {date} log on another day, {workout: true} keep the screen */
export function showRecord(opts = {}) {
  const today = dateKey(), was = { exercise: st.exercise, date: st.date };
  // the tab follows "today" unless another day was opened on purpose (calendar / history)
  if ("date" in opts) { st.date = opts.date && opts.date <= today ? opts.date : today; st.pinned = st.date !== today; }
  else if (!st.pinned) st.date = today;
  if ("exercise" in opts) st.exercise = EX.has(opts.exercise) ? opts.exercise : null;
  if (was.exercise !== st.exercise || was.date !== st.date) {
    st.activeId = null;
    dropBlank(was.exercise, was.date);
    ctx.store.set("ui", { exercise: st.exercise, part: st.part }).catch(() => {});
  }
}
export function restoreRecord() {
  const ui = ctx.store.get("ui", null);
  if (ui && (ui.part === ALL || PARTS.includes(ui.part))) st.part = ui.part;
  if (ui && EX.has(ui.exercise)) st.exercise = ui.exercise;
}
export const recordState = st;

export function renderRecord(root) {
  if (st.exercise) workout(root); else picker(root);
}

// ---------------------------------------------------------------------------
// exercise list
// ---------------------------------------------------------------------------
const LIST_ICON = {
  search: `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="m16 16 4.5 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>`,
  clear: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7l10 10M17 7 7 17" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/></svg>`,
  cam: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5h3.2L9 5h6l1.8 2.5H20a1 1 0 0 1 1 1V18a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8.5a1 1 0 0 1 1-1z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><circle cx="12" cy="13" r="3.2" fill="none" stroke="currentColor" stroke-width="2"/></svg>`,
  chev: `<svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9.5 6 15.5 12l-6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
};

/** rows of the exercises that pass the pill and the search box (grouped by body part when nothing is filtered) */
function listHTML() {
  const sets = ctx.store.sets, today = dateKey();
  const found = filterExercises(EXS, { part: st.part, query: st.query });
  if (!found.length) {
    const elsewhere = st.part === ALL ? 0 : filterExercises(EXS, { query: st.query }).length;
    return `<p class="empty-note">該当する種目がありません</p>`
      + (elsewhere ? `<button class="ghost more" type="button" data-part="${ALL}">すべての部位で探す（${elsewhere} 件）</button>` : "");
  }
  const done = new Set(sets.filter((s) => s.date === st.date && isDone(s)).map((s) => s.exercise));
  const grouped = st.part === ALL && !st.query.trim();
  let html = "", part = "";
  for (const e of found) {
    if (grouped && e.bodyPart !== part) {
      part = e.bodyPart;
      html += `<h3 class="exgroup">${esc(BODY_PARTS[part])}<span>${EXS.filter((x) => x.bodyPart === part).length}</span></h3>`;
    }
    const last = lastSession(sets, e.key, addDays(today, 1));
    const best = last ? last.sets.reduce((a, s) => ((s.weightKg ?? 0) > (a.weightKg ?? 0) ? s : a), last.sets[0]) : null;
    html += `<button class="exrow${done.has(e.key) ? " done" : ""}" type="button" data-row="${e.key}">
      <span class="thumb">${exerciseThumb(e.key)}</span>
      <span class="tx"><b>${esc(e.nameJa)}${e.mode === "isometric" ? `<span class="badge amber">保持</span>` : ""}</b>
        <span class="mus">${esc(e.musclesJa.join("・"))}</span>
        <small>${LIST_ICON.cam}${esc(e.cameraAngle.map((c) => CAMERA_JA[c] || c).join("・"))}<i></i>${last ? `${esc(setText(best))}・${agoLabel(last.date, today)}` : "記録なし"}</small></span>
      ${LIST_ICON.chev}</button>`;
  }
  return html;
}

function picker(root) {
  const sets = ctx.store.sets, today = dateKey();
  const dayEx = [...new Set(sets.filter((s) => s.date === st.date && isDone(s)).map((s) => s.exercise))];
  const pill = (p, label) => `<button class="pill${p === st.part ? " on" : ""}" type="button" role="tab" aria-selected="${p === st.part}" data-part="${p}">${esc(label)}</button>`;
  root.innerHTML = `
    <header class="vhead"><div><h1>記録・撮影</h1><p>${st.date === today ? "種目を選んでセットを記録。AIカメラでフォームも自動記録。" : `${fmtDayLong(st.date)} の記録を編集中`}</p></div>
      ${st.date === today ? "" : `<button class="ghost small" type="button" data-act="today">今日に戻る</button>`}</header>
    ${dayEx.length ? `<section class="card"><h2 class="ttl">${st.date === today ? "今日" : fmtDay(st.date)}のメニュー<span class="meta">タップで続きから</span></h2>
      <div class="chips">${dayEx.map((k) => `<button class="chip" type="button" data-ex="${esc(k)}">${esc(nameOf(k))}<small>${rowsOf(sets, k, st.date).filter(isDone).length}</small></button>`).join("")}</div></section>` : ""}
    <div class="exfind">
      <label class="search">${LIST_ICON.search}<input type="search" data-q value="${esc(st.query)}" placeholder="種目名・筋肉名で検索" autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="search" aria-label="種目を検索">
        <button type="button" data-act="clearq" aria-label="検索語を消す"${st.query ? "" : " hidden"}>${LIST_ICON.clear}</button></label>
      <div class="pills" role="tablist" aria-label="部位">${pill(ALL, "All")}${PARTS.map((p) => pill(p, partShort(BODY_PARTS[p]))).join("")}</div>
    </div>
    <h2 class="ttl">種目<span class="meta" data-count></span></h2>
    <div class="exlist" data-list></div>`;
  /** the search box keeps its focus: only the rows, the pills and the counter change */
  const paint = () => {
    root.querySelector("[data-list]").innerHTML = listHTML();
    for (const b of root.querySelectorAll(".pill")) { b.classList.toggle("on", b.dataset.part === st.part); b.setAttribute("aria-selected", String(b.dataset.part === st.part)); }
    root.querySelector("[data-count]").textContent = `${root.querySelectorAll(".exrow").length} / ${EXS.length} 種目`;
    root.querySelector('[data-act="clearq"]').hidden = !st.query;
  };
  paint();
  root.onclick = (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.dataset.part) { st.part = b.dataset.part; ctx.store.set("ui", { exercise: null, part: st.part }).catch(() => {}); paint(); }
    else if (b.dataset.row) openGuide(b.dataset.row, { onRecord: (key) => ctx.go("record", { exercise: key, date: st.date }) });
    else if (b.dataset.ex) ctx.go("record", { exercise: b.dataset.ex, date: st.date });
    else if (b.dataset.act === "today") ctx.go("record", { exercise: null, date: null });
    else if (b.dataset.act === "clearq") { st.query = ""; const q = root.querySelector("[data-q]"); q.value = ""; paint(); q.focus(); }
  };
  root.oninput = (ev) => { if (ev.target.dataset && "q" in ev.target.dataset) { st.query = ev.target.value; paint(); } };
  root.onchange = null;
}

// ---------------------------------------------------------------------------
// workout screen
// ---------------------------------------------------------------------------
const rowsNow = () => rowsOf(ctx.store.sets, st.exercise, st.date);
const activeOf = (rows) => rows.find((s) => s.id === st.activeId && !isDone(s)) || rows.find((s) => !isDone(s)) || null;

/** a new row at the end of the table; the weight carries over from the row before */
function addRow(extra = {}, opts) {
  const rows = rowsNow(), last = rows[rows.length - 1];
  return ctx.store.addSet({ exercise: st.exercise, date: st.date, order: (last?.order ?? 0) + 1, weightKg: last?.weightKg ?? null, ...extra }, opts);
}

function prHTML(ex) {
  const sets = ctx.store.sets, unit = settings.unit;
  if (ex.mode === "isometric") {
    const best = Math.max(0, ...counted(sets).filter((s) => s.exercise === ex.key).map((s) => s.holdS || 0));
    return `<span class="tag">PR</span>${best > 0 ? `<span>最長保持<b>${Math.round(best)} 秒</b></span>` : `<span>まだ記録がありません</span>`}`;
  }
  const pr = prOf(sets, ex.key);
  if (pr.maxWeightKg == null) return `<span class="tag">PR</span><span>まだ記録がありません — 最初のセットを記録しましょう</span>`;
  return `<span class="tag">PR</span><span>最大重量<b data-pr-weight>${fmtWeight(pr.maxWeightKg, unit)} ${unit}</b></span>`
    + `<span>最大推定1RM<b data-pr-e1rm>${toUnit(pr.maxE1rmKg, unit).toFixed(1)} ${unit}</b></span>`;
}

function lastHTML(ex) {
  const last = lastSession(ctx.store.sets, ex.key, st.date);
  if (!last) {
    return `<section class="card last"><h2 class="ttl">LAST RECORD<span class="meta">前回の記録</span></h2>
      <p class="empty-note">この種目の過去の記録はまだありません。</p></section>`;
  }
  return `<section class="card last"><h2 class="ttl">LAST RECORD<span class="meta">${fmtDay(last.date)}（${agoLabel(last.date, st.date)}）${last.avgScore != null ? `・平均 ${scoreText(last.avgScore)} 点` : ""}</span></h2>
    <ol class="rows">${last.sets.map((s, i) => `<li><span class="n">${i + 1}</span><span>${esc(setText(s))}${s.assisted ? ` <small class="muted">補助</small>` : ""}</span>`
      + `<span class="sc ${tone(s.score)}">${s.score != null ? scoreText(s.score) : ""}</span></li>`).join("")}</ol>
    <div class="acts"><button class="primary" type="button" data-act="copylast">今日のセット表へコピー</button>
      <button class="ghost" type="button" data-act="history">履歴を見る</button></div></section>`;
}

const ICON = {
  copy: `<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.9"/><path d="M16 5V4.5A1.5 1.5 0 0 0 14.5 3h-10A1.5 1.5 0 0 0 3 4.5v10A1.5 1.5 0 0 0 4.5 16H5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>`,
  del: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  cam: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5h3.2L9 5h6l1.8 2.5H20a1 1 0 0 1 1 1V18a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8.5a1 1 0 0 1 1-1z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/><circle cx="12" cy="13" r="3.4" fill="none" stroke="currentColor" stroke-width="2"/></svg>`,
  back: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14.5 6 8.5 12l6 6" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
};

const e1Text = (s) => { const e = e1rm(s.weightKg, s.reps); return e == null ? "—" : toUnit(e, settings.unit).toFixed(1); };
function scoreCell(s) {
  if (s.score == null) return `<span class="e1 muted" data-sc>—</span>`;
  return s.reportId
    ? `<button class="sc ${tone(s.score)}" type="button" data-act="report" data-sc aria-label="スコア ${scoreText(s.score)}・フォームレポートを開く">${scoreText(s.score)}</button>`
    : `<span class="sc ${tone(s.score)}" data-sc>${scoreText(s.score)}</span>`;
}
function rowHTML(s, i, iso) {
  const unit = settings.unit, step = STEP[unit];
  return `<li class="setrow${isDone(s) ? " done" : ""}" data-id="${esc(s.id)}">
    <button class="no" type="button" data-act="pick" aria-label="セット ${i + 1}">${i + 1}</button>
    <div class="wt"><button type="button" data-act="dec" aria-label="${step} ${unit} 減らす">−</button>
      <input class="in" data-f="weight" type="text" inputmode="decimal" autocomplete="off" value="${fmtWeight(s.weightKg, unit)}" placeholder="${iso ? "自重" : "0"}" aria-label="セット ${i + 1} の重量（${unit}）">
      <button type="button" data-act="inc" aria-label="${step} ${unit} 増やす">＋</button></div>
    <span class="x">×</span>
    <input class="in" data-f="${iso ? "hold" : "reps"}" type="text" inputmode="numeric" autocomplete="off" value="${iso ? (s.holdS ? Math.round(s.holdS) : "") : (s.reps ?? "")}"
      placeholder="${iso ? "秒" : (s.targetReps ?? "回")}" aria-label="セット ${i + 1} の${iso ? "保持秒数" : "回数"}">
    <span class="e1" data-e1>${iso ? "—" : e1Text(s)}</span>
    ${scoreCell(s)}
    <div class="l2"><label class="switch sm"><input type="checkbox" data-f="assisted" ${s.assisted ? "checked" : ""}>補助</label>
      <input class="in memo" data-f="memo" type="text" autocomplete="off" maxlength="400" value="${esc(s.memo)}" placeholder="メモ" aria-label="セット ${i + 1} のメモ">
      <button type="button" data-act="copy" aria-label="セット ${i + 1} をコピー">${ICON.copy}</button>
      <button type="button" data-act="del" aria-label="セット ${i + 1} を削除">${ICON.del}</button></div>
    ${s.demo ? `<div class="tags"><span class="badge amber">デモ（統計には含めません）</span></div>` : ""}
  </li>`;
}

function workout(root) {
  const ex = EX.get(st.exercise), iso = ex.mode === "isometric", unit = settings.unit, today = dateKey();
  const rows = rowsNow();
  if (!rows.length && !creating) {
    // a workout screen always has a row to fill in
    creating = true;
    addRow({}, { silent: true }).catch((e) => console.error(e)).finally(() => { creating = false; if (st.exercise === ex.key) renderRecord(root); });
  }
  root.innerHTML = `
    <header class="whead">
      <button class="iconbtn" type="button" data-act="back" aria-label="種目一覧に戻る">${ICON.back}</button>
      <button class="pic thumb" type="button" data-act="guide" aria-label="フォームガイドを開く">${exerciseThumb(ex.key)}</button>
      <div><h1>${esc(ex.nameJa)}</h1><p>${esc(ex.bodyPartJa)}・推奨アングル ${esc(ex.cameraAngle.map((c) => CAMERA_JA[c] || c).join(" / "))}${st.date === today ? "" : `・<b>${fmtDay(st.date)} の記録</b>`}</p></div>
      <div class="seg mini" role="group" aria-label="重量の単位">${["kg", "lbs"].map((u) => `<button type="button" data-unit="${u}" class="${u === unit ? "on" : ""}" aria-pressed="${u === unit}">${u}</button>`).join("")}</div>
    </header>
    <div class="pr" data-pr>${prHTML(ex)}</div>
    ${timerCardHTML()}
    ${lastHTML(ex)}
    <h2 class="ttl">${st.date === today ? "今日" : fmtDay(st.date)}のセット<span class="meta" data-done-count></span></h2>
    <div class="sets-head"><span>#</span><span>重量（${unit}）</span><span></span><span>${iso ? "秒" : "回数"}</span><span>推定1RM</span><span>スコア</span></div>
    <ol class="sets">${rows.map((s, i) => rowHTML(s, i, iso)).join("")}</ol>
    <button class="addrow" type="button" data-act="add">＋ セットを追加</button>
    ${st.date === today ? `<div class="cta"><button type="button" data-act="camera">${ICON.cam}AIカメラで撮影開始<small data-cta-set></small></button></div>` : ""}`;
  wireTimerCard(root);
  mark(root);

  const rowOf = (el) => { const li = el.closest(".setrow"); return li ? { li, s: ctx.store.sets.find((x) => x.id === li.dataset.id) } : {}; };
  /** write one field; the table is patched in place so the keyboard stays open */
  const commit = async (li, s, patch, { onlyMemo = false } = {}) => {
    try {
      const next = await ctx.store.updateSet(s.id, patch, { silent: true });
      if (!next || onlyMemo) return;
      li.classList.toggle("done", isDone(next));
      if (!iso) li.querySelector("[data-e1]").textContent = e1Text(next);
      root.querySelector("[data-pr]").innerHTML = prHTML(ex);
      mark(root);
    } catch (e) {
      console.error(e);
      toast("保存できませんでした", 3000);
    }
  };
  root.oninput = (ev) => {
    const f = ev.target.dataset?.f, { li, s } = rowOf(ev.target);
    if (!f || !s) return;
    if (f === "weight") { const v = parseNum(ev.target.value); commit(li, s, { weightKg: v != null && v >= 0 ? fromUnit(v, unit) : null }); }
    else if (f === "reps") { const v = parseNum(ev.target.value); commit(li, s, { reps: v > 0 ? Math.round(v) : null, ...(s.source === "camera" || s.demo ? {} : { source: "manual" }) }); }
    else if (f === "hold") { const v = parseNum(ev.target.value); commit(li, s, { holdS: v > 0 ? v : null }); }
    else if (f === "memo") commit(li, s, { memo: ev.target.value }, { onlyMemo: true });
  };
  root.onchange = (ev) => {
    const f = ev.target.dataset?.f, { li, s } = rowOf(ev.target);
    if (!f || !s) return;
    if (f === "assisted") commit(li, s, { assisted: ev.target.checked });
    else if (f === "weight") { const v = parseNum(ev.target.value); ev.target.value = v != null && v >= 0 ? fmtWeight(fromUnit(v, unit), unit) : ""; }
    else if (f === "reps") { const v = parseNum(ev.target.value); ev.target.value = v > 0 ? String(Math.round(v)) : ""; }
  };
  root.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.dataset.unit) { settings.unit = b.dataset.unit; saveSettings(); renderRecord(root); return; }
    const act = b.dataset.act, { li, s } = rowOf(b);
    if (act === "back") ctx.go("record", { exercise: null, date: st.date });
    else if (act === "add") { const r = await addRow({}, { silent: true }); st.activeId = st.activeId || r.id; renderRecord(root); root.querySelector(`[data-id="${r.id}"] [data-f="weight"]`)?.focus(); }
    else if (act === "copylast") copyLast(root);
    else if (act === "history") ctx.go("history", { exercise: ex.key });
    else if (act === "camera") startCapture();
    else if (act === "guide") openGuide(ex.key);
    else if (!s) return;
    else if (act === "inc" || act === "dec") {
      const inp = li.querySelector('[data-f="weight"]');
      const typed = parseNum(inp.value);
      const cur = typed != null && typed >= 0 ? typed : toUnit(s.weightKg ?? 0, unit);
      const v = Math.max(0, Math.round((cur + (act === "inc" ? 1 : -1) * STEP[unit]) * 100) / 100);
      const kg = fromUnit(v, unit);
      inp.value = fmtWeight(kg, unit);
      commit(li, s, { weightKg: kg });
    } else if (act === "pick") {
      if (isDone(s)) return;
      st.activeId = s.id;
      if (!iso && s.targetReps > 0) { li.querySelector('[data-f="reps"]').value = s.targetReps; await commit(li, s, { reps: s.targetReps }); }
      else { mark(root); li.querySelector(`[data-f="${iso ? "hold" : "reps"}"]`).focus(); }
    } else if (act === "copy") {
      await addRow({ weightKg: s.weightKg, reps: s.reps, holdS: s.holdS, targetReps: isDone(s) ? null : s.targetReps, assisted: s.assisted });
    } else if (act === "del") {
      const n = [...li.parentNode.children].indexOf(li) + 1;
      if (isDone(s) && !confirm(`セット ${n} を削除しますか？${s.reportId ? "（フォームレポートも削除されます）" : ""}`)) return;
      await ctx.store.deleteSet(s.id);
    } else if (act === "report") openReport(s.reportId);
  };
}

/** highlight the row the camera will fill and keep the counters current */
function mark(root) {
  const rows = rowsNow(), act = activeOf(rows);
  for (const li of root.querySelectorAll(".setrow")) li.classList.toggle("active", !!act && li.dataset.id === act.id);
  const done = rows.filter(isDone).length;
  const cnt = root.querySelector("[data-done-count]");
  if (cnt) cnt.textContent = `${done} / ${rows.length} セット完了`;
  const cta = root.querySelector("[data-cta-set]");
  if (cta) cta.textContent = `セット ${act ? rows.indexOf(act) + 1 : rows.length + 1}`;
}

/** last session -> today's table: weight and target reps of every set, in one tap */
async function copyLast(root) {
  const last = lastSession(ctx.store.sets, st.exercise, st.date);
  if (!last) return;
  const rows = rowsNow();
  let n = 0;
  for (let i = 0; i < last.sets.length; i++) {
    const src = last.sets[i], plan = { weightKg: src.weightKg, targetReps: src.reps || null, assisted: src.assisted };
    if (rows[i] && isDone(rows[i])) continue;               // already performed today: leave it
    if (rows[i]) await ctx.store.updateSet(rows[i].id, plan, { silent: true });
    else await ctx.store.addSet({ exercise: st.exercise, date: st.date, order: ((rows[rows.length - 1]?.order ?? 0) + 1) + i, ...plan }, { silent: true });
    n++;
  }
  renderRecord(root);
  toast(n ? `前回の ${n} セットをコピーしました（番号をタップで回数を確定）` : "今日のセットはすでに記録済みです", 3200);
}

// ---------------------------------------------------------------------------
// AI camera -> set table
// ---------------------------------------------------------------------------
export function startCapture({ demo = false, view = "" } = {}) {
  const exercise = st.exercise, date = st.date;
  if (!exercise) return;
  const rows = rowsNow(), act = activeOf(rows);
  openCapture({
    exercise, setNumber: act ? rows.indexOf(act) + 1 : rows.length + 1, demo, view,
    onStart: () => resetRest(),
    onSet: (res, meta) => logSet(exercise, date, res, meta),
    onClose: () => { ctx.refresh(); paintTimer(); },
    onSettings: openCaptureSettings,
  });
}

/** a filmed set ends: fill the active row, move on to the next row, start the rest timer */
async function logSet(exercise, date, res, meta) {
  const store = ctx.store, r = rowFromResult(res);
  const rows = () => rowsOf(store.sets, exercise, date);
  let target = activeOf(rows());
  if (!target) {
    const last = rows().at(-1);
    target = await store.addSet({ exercise, date, order: (last?.order ?? 0) + 1, weightKg: last?.weightKg ?? null }, { silent: true });
  }
  // a row whose reps were cleared and that is filmed again: its old report goes away
  if (target.reportId) await store.backend.delete("reports", target.reportId).catch(() => {});
  const reportId = await store.saveReport(target.id, res, { exercise, date });
  target = await store.updateSet(target.id, {
    reps: r.reps, holdS: r.holdS, score: r.score, bestVel: r.bestVel, reportId,
    memo: [target.memo, r.memo].filter(Boolean).join(" / "),
    source: meta.demo ? "demo" : "camera", demo: !!meta.demo,
  }, { silent: true });
  let next = rows().find((s) => !isDone(s));
  if (!next) next = await store.addSet({ exercise, date, order: (rows().at(-1)?.order ?? 0) + 1, weightKg: target.weightKg }, { silent: true });
  st.activeId = next.id;
  if (settings.timerAuto) startRest();
  ctx.refresh();
}

function openCaptureSettings() {
  const body = sheet.open("撮影設定", captureSettingsHTML());
  wireSettings(body, captureSettingsChanged);
}
