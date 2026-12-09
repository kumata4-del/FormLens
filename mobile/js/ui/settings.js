// Settings tab: units, rest timer, capture options, backup (JSON export / import, CSV).
import { ctx, esc, EX, DEFAULTS, settings, loadSettings, saveSettings, sheet, toast, download, stamp } from "../core.js";
import { TIMER_PRESETS, counted, toCSV } from "../data/stats.js";
import { captureSettingsChanged } from "../capture.js";
import { COUNTDOWN_CHOICES } from "../countdown.js";

export const APP_VERSION = "2.0";

const radio = (key, options) => `<div class="seg">${options.map(([v, label]) =>
  `<label><input type="radio" name="set-${key}" data-set="${key}" value="${v}" ${settings[key] === v ? "checked" : ""}><span>${label}</span></label>`).join("")}</div>`;
const check = (key, label) => `<label class="switch"><input type="checkbox" data-set="${key}" ${settings[key] ? "checked" : ""}>${label}</label>`;

/** camera / analysis options (also opened as a sheet from the camera screen) */
export function captureSettingsHTML() {
  return `<form class="set-grid" onsubmit="return false">
    <label class="field">身長（cm）— バーの移動距離・速度の換算に使います
      <input type="text" inputmode="decimal" autocomplete="off" data-set="height" value="${esc(settings.height)}" placeholder="例 172（未入力でも解析できます）"></label>
    <fieldset><legend>姿勢推定モデル</legend>${radio("model", [["lite", "Lite（軽快）"], ["full", "Full（高精度）"]])}</fieldset>
    <fieldset><legend>カメラ位置（撮影の向き）</legend>${radio("view", [["auto", "自動"], ["front", "正面"], ["oblique", "斜め"], ["side", "側面"]])}
      <p class="info">自動: セット開始時の向きを検知し、そのセットの間は固定します。検知が合わないときは手動で固定してください。</p></fieldset>
    <fieldset><legend>開始カウントダウン</legend>
      ${check("countdown", "「開始」を押してからカウントダウン後に計測を始める")}
      <label class="field">カウントダウンの長さ
        <select data-set="countdownSec">${COUNTDOWN_CHOICES.map((s) => `<option value="${s}" ${s === settings.countdownSec ? "selected" : ""}>${s} 秒</option>`).join("")}</select></label>
      <p class="info">スマホを置いてラックに入るまでの動きがカウントされません（カメラ撮影のみ）。</p></fieldset>
    <fieldset><legend>録画</legend>${radio("rec", [["hud", "解析表示つき"], ["raw", "元映像"], ["off", "録画しない"]])}</fieldset>
    <fieldset><legend>音声フィードバック</legend>${radio("sound", [["beep", "ビープ"], ["voice", "音声"], ["off", "OFF"]])}</fieldset>
    ${check("ghost", "ゴースト（お手本の軌道）を表示")}
    ${check("contour", "腰部の輪郭解析を使う（側面のみ・処理が重くなります）")}
  </form>`;
}

/** bind every [data-set] control under root to the settings object */
export function wireSettings(root, onChange = () => {}) {
  const apply = (el) => {
    const k = el.dataset.set;
    if (!(k in DEFAULTS)) return;
    if (el.type === "checkbox") settings[k] = el.checked;
    else if (el.type === "radio") { if (!el.checked) return; settings[k] = el.value; }
    else if (typeof DEFAULTS[k] === "number") { const v = Number(el.value); if (!(v > 0)) return; settings[k] = v; }
    else settings[k] = el.value.trim();
    saveSettings();
    onChange(k);
  };
  root.onchange = (ev) => { if (ev.target.dataset?.set) apply(ev.target); };
}

function changed(key) {
  if (key === "timerSec" && !ctx.timer.active) ctx.timer.duration = settings.timerSec;
  captureSettingsChanged();
}

export function renderSettings(root) {
  const store = ctx.store, n = counted(store.sets).length, withReport = store.sets.filter((s) => s.reportId).length;
  const secs = [...new Set([...TIMER_PRESETS, settings.timerSec])].sort((a, b) => a - b);
  root.innerHTML = `
    <header class="vhead"><div><h1>設定</h1><p>単位・タイマー・撮影・バックアップ</p></div></header>
    <section class="card set-grid">
      <h2 class="ttl" style="margin:0">記録</h2>
      <fieldset><legend>重量の単位</legend>${radio("unit", [["kg", "kg"], ["lbs", "lbs"]])}</fieldset>
      <label class="field">インターバルタイマーの長さ
        <select data-set="timerSec">${secs.map((s) => `<option value="${s}" ${s === settings.timerSec ? "selected" : ""}>${s} 秒${s % 60 === 0 ? `（${s / 60} 分）` : ""}</option>`).join("")}</select></label>
      ${check("timerAuto", "撮影終了後に自動でタイマーを開始")}
    </section>
    <section class="card"><h2 class="ttl">AIカメラ・解析</h2>${captureSettingsHTML()}</section>
    <section class="card set-grid">
      <h2 class="ttl" style="margin:0">データとバックアップ</h2>
      <dl class="kv"><dt>記録済みセット</dt><dd data-count-sets>${n}</dd><dt>フォームレポート</dt><dd>${withReport} 件</dd>
        <dt>保存先</dt><dd data-storage>${store.persistent ? "この端末（IndexedDB）" : "一時メモリ（保存されません）"}</dd><dt>使用量</dt><dd data-usage>—</dd></dl>
      <div class="btn-col">
        <button class="primary" type="button" data-act="export">JSON エクスポート（バックアップ）</button>
        <button class="ghost" type="button" data-act="import">JSON インポート（復元）</button>
        <button class="ghost" type="button" data-act="csv">CSV 書き出し（表計算用）</button>
        <input type="file" accept="application/json,.json" data-import hidden>
      </div>
      <p class="info">記録はこの端末のブラウザ内にだけ保存されます（映像・データとも外部に送信しません）。機種変更やブラウザのデータ削除に備えて、定期的にエクスポートしてください。</p>
      <button class="danger" type="button" data-act="clear">すべての記録を削除</button>
    </section>
    <p class="info" style="text-align:center">FORMLENS Mobile v${APP_VERSION}</p>`;
  wireSettings(root, changed);
  if (navigator.storage?.estimate) {
    Promise.all([navigator.storage.estimate(), navigator.storage.persisted?.() ?? false]).then(([e, kept]) => {
      const el = root.querySelector("[data-usage]");
      if (el) el.textContent = `${((e.usage || 0) / 1048576).toFixed(1)} MB${kept ? "（永続化済み）" : ""}`;
    }).catch(() => {});
  }

  root.onclick = async (ev) => {
    const act = ev.target.closest("button")?.dataset.act;
    if (act === "export") {
      const data = await store.exportAll();
      download(JSON.stringify(data), `formlens_backup_${stamp()}.json`, "application/json");
      toast(`${data.sets.length} セット・${data.reports.length} レポートを書き出しました`);
    } else if (act === "csv") {
      if (!n) { toast("書き出す記録がまだありません"); return; }
      // BOM: Excel opens the Japanese text correctly
      download("﻿" + toCSV(store.sets, (k) => EX.get(k)), `formlens_sets_${stamp()}.csv`, "text/csv;charset=utf-8");
      toast("CSV を書き出しました");
    } else if (act === "import") root.querySelector("[data-import]").click();
    else if (act === "clear") confirmClear();
  };
  root.querySelector("[data-import]").onchange = async (ev) => {
    const f = ev.target.files?.[0];
    ev.target.value = "";
    if (!f) return;
    let data;
    try { data = JSON.parse(await f.text()); } catch (e) { toast("JSON を読み込めませんでした", 4000); return; }
    confirmImport(data);
  };
}

function confirmImport(data) {
  if (!data || data.app !== "formlens" || !Array.isArray(data.sets)) { toast("FORMLENS のバックアップファイルではありません", 4000); return; }
  const when = data.exportedAt ? new Date(data.exportedAt).toLocaleString("ja-JP") : "不明";
  const body = sheet.open("バックアップから復元", `
    <dl class="kv"><dt>書き出し日時</dt><dd>${esc(when)}</dd><dt>セット</dt><dd>${data.sets.length}</dd>
      <dt>フォームレポート</dt><dd>${Array.isArray(data.reports) ? data.reports.length : 0} 件</dd></dl>
    <p class="info">「置き換え」は現在の記録をすべて消してバックアップの内容に戻します。「追加」は現在の記録を残したまま取り込みます（同じセットは上書き）。</p>
    <div class="btn-col"><button class="primary" type="button" data-mode="replace">置き換えて復元</button>
      <button class="ghost" type="button" data-mode="merge">現在の記録に追加</button></div>`);
  body.onclick = async (ev) => {
    const mode = ev.target.closest("button")?.dataset.mode;
    if (!mode) return;
    try {
      const r = await ctx.store.importAll(data, { mode });
      loadSettings();
      sheet.close();
      toast(`${r.sets} セットを復元しました${r.skipped ? `（${r.skipped} 件は不正なためスキップ）` : ""}`, 4000);
    } catch (e) { toast(`復元できませんでした: ${e.message}`, 5000); }
  };
}

function confirmClear() {
  const body = sheet.open("すべての記録を削除", `
    <p class="info">セットの記録・フォームレポート・設定をこの端末から削除します。元に戻せません。必要なら先に JSON エクスポートでバックアップしてください。</p>
    <div class="btn-col"><button class="danger" type="button" data-yes>削除する</button><button class="ghost" type="button" data-no>キャンセル</button></div>`);
  body.onclick = async (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if ("yes" in b.dataset) {
      await ctx.store.clearAll();
      Object.assign(settings, DEFAULTS);
      toast("すべての記録を削除しました");
    }
    sheet.close();
  };
}
