// FormLens Mobile - shell of the training log: four tabs over one IndexedDB
// store, the rest timer and the AI camera overlay (capture.js).
import { $, ctx, EX, settings, loadSettings, initSheet, toast } from "./core.js";
import { openStore } from "./data/store.js";
import { dateKey } from "./data/stats.js";
import { loadAssets } from "./ui/art.js";
import { initTimer, paintTimer } from "./ui/timerui.js";
import { renderHome } from "./ui/home.js";
import { renderRecord, showRecord, restoreRecord, recordState, startCapture } from "./ui/record.js";
import { renderHistory, showHistory } from "./ui/history.js";
import { renderSettings } from "./ui/settings.js";
import { app, startSession, stopSession, warmCache, captureOpen } from "./capture.js";

const TABS = {
  home: { render: renderHome },
  record: { render: renderRecord, show: showRecord },
  history: { render: renderHistory, show: showHistory },
  settings: { render: renderSettings },
};
let current = "home";
const viewOf = (tab) => $(`view-${tab}`);

function go(tab, opts = {}) {
  if (!TABS[tab]) return;
  const same = tab === current;
  current = tab;
  for (const t of Object.keys(TABS)) viewOf(t).hidden = t !== tab;
  for (const b of $("tabbar").querySelectorAll("[data-tab]")) b.setAttribute("aria-selected", String(b.dataset.tab === tab));
  TABS[tab].show?.(opts);
  TABS[tab].render(viewOf(tab));
  if (!same || opts.top) viewOf(tab).scrollTop = 0;
  paintTimer();
}
function refresh() {
  TABS[current].render(viewOf(current));
  paintTimer();
}

// ---------------------------------------------------------------------------
// boot
// ---------------------------------------------------------------------------
ctx.store = await openStore();
ctx.go = go;
ctx.refresh = refresh;
loadSettings();
initSheet();
await ctx.store.prune(dateKey()).catch((e) => console.warn(e));
initTimer();
restoreRecord();

// typing in the set table writes silently; every other change repaints the open tab
ctx.store.addEventListener("change", refresh);
// ask the browser to keep the log (no prompt in Chrome / Safari; best effort)
ctx.store.addEventListener("change", () => { navigator.storage?.persist?.().catch(() => {}); }, { once: true });

$("tabbar").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-tab]");
  if (!b) return;
  // a second tap on "record" leaves the workout screen for the exercise list
  if (b.dataset.tab === "record" && current === "record" && recordState.exercise) go("record", { exercise: null, top: true });
  else go(b.dataset.tab, { top: true });
});

go("home");
// Load optional artwork manifest without blocking initial render (works offline/captive Wi-Fi)
loadAssets().then((n) => { if (n > 0) refresh(); });
if (!ctx.store.persistent) toast("このブラウザでは記録を保存できません（プライベートモードなど）", 6000);

if ("serviceWorker" in navigator && location.protocol !== "file:") {
  navigator.serviceWorker.register("sw.js").catch((e) => console.warn("SW registration failed", e));
}
// iOS has no install prompt: show a one-line hint when not installed
const standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
if (!standalone && /iPhone|iPad|iPod/.test(navigator.userAgent)) {
  const h = $("installHint");
  h.textContent = "共有ボタン →「ホーム画面に追加」で全画面アプリとして使えます";
  h.hidden = false;
}
if (document.readyState === "complete") setTimeout(warmCache, 1500);
else window.addEventListener("load", () => setTimeout(warmCache, 1500));

// ?demo=<exercise key> opens that exercise and replays its synthetic demo set
// (shareable demo link); &view=oblique|front replays it from that camera position
const query = new URLSearchParams(location.search);
const demoParam = query.get("demo");
if (demoParam != null) {
  const key = EX.has(demoParam) ? demoParam : "squat";
  go("record", { exercise: key, date: null });
  startCapture({ demo: true, view: query.get("view") || "" });
}

// expose for automated checks
window.__formlens = { app, settings, store: ctx.store, timer: ctx.timer, go, refresh, startSession, stopSession, startCapture, captureOpen, record: recordState };
