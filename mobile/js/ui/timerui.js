// Rest timer: one app-wide IntervalTimer (data/timer.js), its card on the workout
// screen, the floating dock on every other screen, and the "time is up" signal.
import { $, ctx, settings, saveSettings, feedback, toast } from "../core.js";
import { IntervalTimer, fmtClock } from "../data/timer.js";
import { TIMER_PRESETS } from "../data/stats.js";

const label = (sec) => (sec % 60 === 0 ? `${sec / 60}分` : `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`);
const persist = () => ctx.store.set("timer", ctx.timer.toJSON()).catch(() => {});

let tickId = null;
function stopTick() {
  if (tickId != null) { clearInterval(tickId); tickId = null; }
}
function syncTick() {
  const t = ctx.timer;
  if (t?.running) {
    if (tickId == null) {
      tickId = setInterval(() => {
        t.tick();
        paintTimer();
        if (!t.running) stopTick();
      }, 250);
    }
  } else {
    stopTick();
  }
}

function done() {
  stopTick();
  // three rising beeps + vibration; the tone needs an unlocked AudioContext
  // (any earlier tap on a timer or camera control has done that)
  if (settings.sound !== "off") {
    feedback._tone(880, 0.18, 0.3);
    feedback._tone(880, 0.18, 0.3, "sine", 0.28);
    feedback._tone(1320, 0.42, 0.32, "sine", 0.56);
  }
  try { navigator.vibrate?.([280, 120, 280, 120, 480]); } catch (e) { /* not supported */ }
  toast("インターバル終了 — 次のセットへ", 4000);
  persist();
}

export function initTimer() {
  const t = new IntervalTimer({ onDone: done });
  t.duration = settings.timerSec;
  t.restore(ctx.store.get("timer", null));
  ctx.timer = t;
  // keep the 250 ms polling loop running only while the timer is actively counting
  for (const m of ["start", "resume", "toggle", "pause", "reset"]) {
    const orig = t[m].bind(t);
    t[m] = (...a) => { const r = orig(...a); syncTick(); return r; };
  }
  syncTick();
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { t.tick(); paintTimer(); syncTick(); } });
  $("timerDock").addEventListener("click", () => ctx.go("record", { workout: true }));
  return t;
}

/** start the rest countdown (seconds default to the chosen interval) */
export function startRest(seconds = settings.timerSec) {
  ctx.timer.start(seconds);
  persist(); paintTimer();
}
export function resetRest() { ctx.timer.reset(); persist(); paintTimer(); }

export function timerCardHTML() {
  return `<section class="card timer" data-timer>
    <div class="timer-top"><h2 class="ttl">インターバル</h2>
      <label class="switch sm"><input type="checkbox" data-timer-auto ${settings.timerAuto ? "checked" : ""}>撮影終了で自動スタート</label></div>
    <div class="timer-main"><b data-timer-time>0:00</b>
      <button class="tbtn" type="button" data-timer-act="reset">リセット</button>
      <button class="tbtn pri" type="button" data-timer-act="toggle">開始</button></div>
    <div class="timer-bar"><i data-timer-bar></i></div>
    <div class="chips presets">${TIMER_PRESETS.map((s) => `<button class="chip" type="button" data-timer-sec="${s}">${label(s)}</button>`).join("")}
      <span class="custom"><input class="in" type="number" inputmode="numeric" min="5" max="3600" step="5" placeholder="秒" aria-label="インターバル秒数（自由入力）" data-timer-custom>
        <button type="button" data-timer-act="custom">設定</button></span></div>
  </section>`;
}

/** choose the interval; a running countdown restarts with the new length */
function choose(sec) {
  sec = Math.min(3600, Math.max(5, Math.round(sec)));
  settings.timerSec = sec;
  saveSettings();
  const t = ctx.timer;
  if (t.active) t.start(sec); else t.duration = sec;
  persist(); paintTimer();
}

export function wireTimerCard(root) {
  const card = root.querySelector("[data-timer]");
  if (!card) return;
  card.addEventListener("click", (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    feedback.unlock();
    const t = ctx.timer;
    if (b.dataset.timerSec) choose(Number(b.dataset.timerSec));
    else if (b.dataset.timerAct === "toggle") { if (t.active) t.toggle(); else t.start(settings.timerSec); persist(); paintTimer(); }
    else if (b.dataset.timerAct === "reset") resetRest();
    else if (b.dataset.timerAct === "custom") {
      const v = Number(card.querySelector("[data-timer-custom]").value);
      if (v >= 5) choose(v); else toast("5 秒以上で入力してください");
    }
  });
  card.querySelector("[data-timer-custom]").addEventListener("keydown", (ev) => { if (ev.key === "Enter") card.querySelector('[data-timer-act="custom"]').click(); });
  card.querySelector("[data-timer-auto]").addEventListener("change", (ev) => { settings.timerAuto = ev.target.checked; saveSettings(); });
  paintTimer();
}

/** refresh the visible timer card and the dock (called four times a second) */
export function paintTimer() {
  const t = ctx.timer;
  if (!t) return;
  const text = fmtClock(t.remainingMs());
  const card = document.querySelector("#views .view:not([hidden]) [data-timer]");
  if (card) {
    card.classList.toggle("running", t.running);
    card.classList.toggle("paused", t.paused);
    card.querySelector("[data-timer-time]").textContent = text;
    card.querySelector("[data-timer-bar]").style.width = `${(t.progress() * 100).toFixed(1)}%`;
    card.querySelector('[data-timer-act="toggle"]').textContent = t.running ? "一時停止" : t.paused ? "再開" : "開始";
    const custom = !TIMER_PRESETS.includes(settings.timerSec);
    for (const c of card.querySelectorAll("[data-timer-sec]")) c.classList.toggle("on", Number(c.dataset.timerSec) === settings.timerSec);
    const inp = card.querySelector("[data-timer-custom]");
    if (custom && document.activeElement !== inp && !inp.value) inp.value = settings.timerSec;
  }
  // the dock stands in for the card wherever the card is not on screen
  const dock = $("timerDock");
  dock.hidden = !t.active || (!!card && !document.body.classList.contains("capturing"));
  dock.classList.toggle("paused", t.paused);
  $("timerDockTime").textContent = text;
}
