// Shared app state and small UI helpers of the training log shell.
import { listExercises, BODY_PARTS } from "./exercises/index.js";
import { Feedback } from "./audio.js";
import { COUNTDOWN_CHOICES } from "./countdown.js";

export const $ = (id) => document.getElementById(id);
export const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));

export const EXS = listExercises();                       // [{key, nameJa, bodyPart, bodyPartJa, mode, cameraAngle, cameraJa, ...}]
export const EX = new Map(EXS.map((e) => [e.key, e]));
export const PARTS = Object.keys(BODY_PARTS);             // legs, chest, back, shoulders, arms, core
export { BODY_PARTS };
export const partOf = (key) => EX.get(key)?.bodyPart;
export const nameOf = (key) => EX.get(key)?.nameJa || key;
export const CAMERA_JA = { side: "側面", front: "正面", back: "背面", oblique: "斜め前" };

/** score -> accent class, same thresholds as the live HUD and the set report */
export const tone = (s) => (typeof s !== "number" || !Number.isFinite(s) ? "tone-none" : s >= 90 ? "tone-good" : s >= 70 ? "tone-warn" : "tone-bad");

export const feedback = new Feedback();

// ---- app-wide singletons, filled by app.js at boot --------------------------
export const ctx = {
  store: null,          // data/store.js Store
  timer: null,          // data/timer.js IntervalTimer
  go: () => {},         // go(tab, options): switch tab
  refresh: () => {},    // re-render the visible tab
};

// ---- settings (kept in IndexedDB "kv"; part of the JSON backup) -------------
export const DEFAULTS = { height: "", model: "lite", rec: "hud", sound: "beep", contour: false, ghost: true,
  unit: "kg", timerSec: 120, timerAuto: true,
  view: "auto",                       // camera position: detected, or fixed by hand (front / oblique / side)
  countdown: true, countdownSec: 3 }; // countdown between pressing "start" and the analysis
export const settings = { ...DEFAULTS };
export function loadSettings() {
  let old = {};
  // settings of the pre-log version lived in localStorage: take them over once
  try { old = JSON.parse(localStorage.getItem("formlens.mobile") || "{}"); } catch (e) { /* private mode */ }
  const saved = ctx.store.get("settings", null);
  for (const k of Object.keys(DEFAULTS)) {
    const v = (saved ?? old)[k];
    if (v !== undefined && typeof v === typeof DEFAULTS[k]) settings[k] = v;
  }
  if (!["kg", "lbs"].includes(settings.unit)) settings.unit = DEFAULTS.unit;
  if (!["lite", "full"].includes(settings.model)) settings.model = DEFAULTS.model;
  if (!["hud", "raw", "off"].includes(settings.rec)) settings.rec = DEFAULTS.rec;
  if (!["beep", "voice", "off"].includes(settings.sound)) settings.sound = DEFAULTS.sound;
  if (!["auto", "front", "oblique", "side"].includes(settings.view)) settings.view = DEFAULTS.view;
  if (!COUNTDOWN_CHOICES.includes(settings.countdownSec)) settings.countdownSec = DEFAULTS.countdownSec;
  if (!Number.isFinite(settings.timerSec) || settings.timerSec < 5 || settings.timerSec > 3600) settings.timerSec = DEFAULTS.timerSec;
  settings.timerSec = Math.round(settings.timerSec);
}
export function saveSettings() { return ctx.store.set("settings", { ...settings }).catch((e) => console.warn("settings not saved", e)); }

// ---- toast ------------------------------------------------------------------
let toastTimer = 0;
export function toast(msg, ms = 2600) {
  const el = $("toast");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, ms);
}

// ---- bottom sheet (one at a time) ------------------------------------------
let sheetClosed = null;
export const sheet = {
  /** html: sheet content. Returns the body element (wire its controls there). */
  open(title, html, { onClose = null, wide = false, dark = false } = {}) {
    const dlg = $("sheet");
    if (dlg.open) dlg.close();
    $("sheetTitle").textContent = title;
    // a fresh element per sheet: handlers wired to it go away with it
    const inner = Object.assign(document.createElement("div"), { className: "sheet-in", innerHTML: html });
    $("sheetBody").replaceChildren(inner);
    dlg.classList.toggle("wide", wide);
    dlg.classList.toggle("anat", dark);      // black sheet of the exercise guide (ui/guide.js)
    sheetClosed = onClose;
    dlg.showModal();
    $("sheetBody").scrollTop = 0;
    return inner;
  },
  close() { const dlg = $("sheet"); if (dlg.open) dlg.close(); },
};
export function initSheet() {
  const dlg = $("sheet");
  $("sheetClose").addEventListener("click", () => dlg.close());
  dlg.addEventListener("click", (ev) => { if (ev.target === dlg) dlg.close(); });      // tap on the backdrop
  dlg.addEventListener("close", () => { const f = sheetClosed; sheetClosed = null; $("sheetBody").innerHTML = ""; f?.(); });
}

export function download(text, filename, type) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}
export function stamp(d = new Date()) {
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}_${p(d.getHours())}${p(d.getMinutes())}`;
}
