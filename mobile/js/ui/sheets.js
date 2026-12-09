// Bottom sheets shared by several tabs: one training day in detail, the stored
// form report of a filmed set, and the RM calculator.
import { ctx, esc, nameOf, settings, sheet, toast, tone } from "../core.js";
import { dateKey, e1rm, fmtDayLong, fmtLoad, fmtWeight, fromUnit, parseNum, pctTable, sessions, toUnit, volumeOf } from "../data/stats.js";
import { exerciseArt } from "./art.js";
import { showStoredReport } from "../capture.js";

/** "60 kg × 8" / "45 秒" / "自重 × 12" */
export function setText(s, unit = settings.unit) {
  if (s.holdS > 0) return `${s.weightKg > 0 ? `${fmtWeight(s.weightKg, unit)} ${unit}・` : ""}${Math.round(s.holdS)} 秒`;
  const w = s.weightKg > 0 ? `${fmtWeight(s.weightKg, unit)} ${unit}` : "自重";
  return `${w} × ${s.reps ?? s.targetReps ?? "—"}`;
}
export const scoreText = (v) => (typeof v === "number" && Number.isFinite(v) ? String(Math.round(v)) : "—");

/** re-open the form report that was saved with a filmed set */
export async function openReport(reportId) {
  const rec = reportId ? await ctx.store.getReport(reportId).catch(() => null) : null;
  if (!rec?.result) { toast("このセットのフォームレポートは保存されていません"); return; }
  showStoredReport(rec.result, rec.createdAt);
}

/** everything logged on one day; tap a score to re-open its form report */
export function openDay(date) {
  const today = dateKey();
  const day = sessions(ctx.store.sets, { includeDemo: true }).find((d) => d.date === date);
  let html;
  if (!day) {
    html = `<p class="empty-note">この日の記録はありません。</p>`;
  } else {
    html = `<div class="today-sum"><span>種目<b>${day.exercises.length}</b></span><span>セット<b>${day.nSets}</b></span>`
      + `<span>総負荷量<b>${fmtLoad(day.volume, settings.unit)}</b></span>`
      + (day.avgScore != null ? `<span>平均スコア<b>${scoreText(day.avgScore)}</b></span>` : "") + `</div>`
      + day.exercises.map(({ exercise, sets }) => {
        const vol = sets.reduce((a, s) => a + (s.demo ? 0 : volumeOf(s)), 0);
        return `<section class="card"><div class="dex"><span class="pic">${exerciseArt(exercise)}</span><b>${esc(nameOf(exercise))}</b>`
          + `<small>${sets.length} セット${vol > 0 ? `・${fmtLoad(vol, settings.unit)}` : ""}</small></div><ol class="dsets">`
          + sets.map((s, i) => {
            const e = e1rm(s.weightKg, s.reps);
            const sc = s.reportId
              ? `<button class="sc ${tone(s.score)}" type="button" data-report="${esc(s.reportId)}" aria-label="フォームレポートを開く">${scoreText(s.score)}</button>`
              : (s.score != null ? `<span class="num">${scoreText(s.score)}</span>` : "");
            const tags = [e != null && s.reps > 1 ? `1RM ${fmtWeight(e, settings.unit)}` : "", s.assisted ? "補助あり" : "", s.demo ? "デモ" : ""].filter(Boolean).join("・");
            return `<li><span class="n">${i + 1}</span><span>${esc(setText(s))}${tags ? ` <small class="muted">${esc(tags)}</small>` : ""}</span>${sc}`
              + (s.memo ? `<span class="memo">${esc(s.memo)}</span>` : "") + `</li>`;
          }).join("") + `</ol></section>`;
      }).join("");
  }
  if (date <= today) {
    html += `<div class="actions"><button class="primary" type="button" data-edit>${date === today ? "今日の記録を開く" : "この日の記録を追加・編集"}</button></div>`;
  }
  const body = sheet.open(fmtDayLong(date), html);
  body.addEventListener("click", (ev) => {
    const r = ev.target.closest("[data-report]");
    if (r) { openReport(r.dataset.report); return; }
    if (ev.target.closest("[data-edit]")) { sheet.close(); ctx.go("record", { date, exercise: null }); }
  });
}

/** estimated 1RM (Epley) and the load for each % of it */
export function openRM({ weightKg = null, reps = null } = {}) {
  const unit = settings.unit;
  const body = sheet.open("RM計算機", `
    <div class="row2">
      <label class="field">重量（${unit}）<input id="rmW" type="text" inputmode="decimal" autocomplete="off" value="${weightKg > 0 ? fmtWeight(weightKg, unit) : ""}" placeholder="例 60"></label>
      <label class="field">回数<input id="rmR" type="text" inputmode="numeric" autocomplete="off" value="${reps > 0 ? reps : ""}" placeholder="例 8"></label>
    </div>
    <div id="rmOut"></div>
    <p class="info">推定1RM = 重量 ×（1 + 回数 ÷ 30）〔Epley 式〕。回数が 10 回を超えると誤差が大きくなります。</p>`);
  const paint = () => {
    const w = parseNum(body.querySelector("#rmW").value), r = parseNum(body.querySelector("#rmR").value);
    const one = w > 0 && r > 0 ? e1rm(fromUnit(w, unit), Math.round(r)) : null;
    body.querySelector("#rmOut").innerHTML = one == null
      ? `<p class="empty-note">重量と回数を入力すると、推定1RM と %換算表を表示します。</p>`
      : `<div class="rm-out"><small>推定 1RM</small><b>${toUnit(one, unit).toFixed(1)}<span>${unit}</span></b></div>
         <table class="pct"><thead><tr><th>%1RM</th><th>重量（${unit}）</th><th>回数の目安</th></tr></thead><tbody>`
        + pctTable(one).map((p) => `<tr><td>${p.pct}%</td><td>${toUnit(p.weight, unit).toFixed(1)}</td><td>${p.pct === 100 ? 1 : p.reps} 回</td></tr>`).join("")
        + `</tbody></table>`;
  };
  body.addEventListener("input", paint);
  paint();
  if (!(weightKg > 0)) body.querySelector("#rmW").focus();
}
