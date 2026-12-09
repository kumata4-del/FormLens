// AI camera: full-screen overlay opened from a workout screen. Camera / video
// file / demo sources, live loop, recording, wake lock, audio feedback and the
// set report. The finished set is handed to the training log (onSet).
import { getExercise } from "./exercises/index.js";
import { LivePipeline } from "./engine/pipeline.js";
import { PoseEstimator } from "./pose.js";
import { drawHUD } from "./hud.js";
import { openCamera, stopStream, waitLoadedData, Recorder, saveBlob, WakeLock } from "./camera.js";
import { buildReportHTML } from "./report.js";
import { loadDemo } from "./demo.js";
import { $, EX, CAMERA_JA, settings, saveSettings, feedback, toast, stamp } from "./core.js";
import { uiArt, hasAsset, assetURL } from "./ui/art.js";
import { Countdown } from "./countdown.js";

const els = {
  root: $("capture"), video: $("video"), canvas: $("view"), intro: $("intro"), status: $("status"),
  exChip: $("exChip"), btnRec: $("btnRec"), recLabel: $("recLabel"), btnFlip: $("btnFlip"), back: $("capBack"),
  btnSound: $("btnSound"), soundLabel: $("soundLabel"), btnGhost: $("btnGhost"), btnSettings: $("btnSettings"),
  report: $("report"), repFrame: $("repFrame"),
  btnCamera: $("btnCamera"), btnFile: $("btnFile"), btnDemo: $("btnDemo"),
};
const g = els.canvas.getContext("2d");
const SOUND_LABEL = { beep: "ビープ", voice: "音声", off: "OFF" };

const pose = new PoseEstimator();
const recorder = new Recorder();
const wake = new WakeLock();
let fileUrl = null;
let recCanvasStream = null;
let loopHandle = null;   // { kind: "timeout" | "rvfc" | "raf", id }
let loopGen = 0;
let cameraBusy = false;
let lastInferAt = 0;
let lastVideoTime = -1;
const MIN_CAMERA_INTERVAL_MS = 30;
export const app = {
  source: null,          // "camera" | "file" | "demo"
  stream: null, facing: "environment",
  running: false,        // render loop active
  session: null,         // {pipeline, t0, startedAt}
  st: null, alert: null, alertUntil: 0, lastUnit: null,
  result: null, recBlob: null, recName: "", fileName: "",
  demo: null, demoView: "",
  countdown: null,       // Countdown between pressing "start" and the analysis (camera only)
  gateSince: 0,          // since when the count is paused / locked (ms clock)
};
// what the overlay is filming: set by openCapture()
const cap = { open: false, exercise: "", setNumber: 1, onStart: null, onSet: null, onClose: null, onSettings: null };

// ---------------------------------------------------------------------------
// overlay
// ---------------------------------------------------------------------------
function syncChip() {
  const e = EX.get(cap.exercise);
  els.exChip.textContent = e ? `${e.nameJa}｜セット ${cap.setNumber}` : "";
}
export function syncToggles() {
  feedback.mode = settings.sound;
  els.soundLabel.textContent = SOUND_LABEL[settings.sound];
  els.btnSound.classList.toggle("off", settings.sound === "off");
  els.btnGhost.classList.toggle("off", !settings.ghost);
}

/**
 * Open the camera for one set.
 *   exercise, setNumber   what is filmed (shown in the HUD and the report)
 *   onStart()             a set starts
 *   onSet(res, meta)      a set with at least one rep / hold was analysed; meta = {source, demo}
 *   onClose(outcome)      the overlay closed ("next" | "close" | "back")
 *   demo, view            start the synthetic demo right away (view: "" | "oblique" | "front")
 */
export function openCapture({ exercise, setNumber = 1, onStart = null, onSet = null, onClose = null, onSettings = null, demo = false, view = "" }) {
  if (!EX.has(exercise)) return;
  Object.assign(cap, { open: true, exercise, setNumber, onStart, onSet, onClose, onSettings });
  const e = EX.get(exercise);
  syncChip();
  syncToggles();
  $("introArt").innerHTML = uiArt("camera-ready", "art");
  $("introHint").textContent = `推奨アングル: ${e.cameraAngle.map((c) => CAMERA_JA[c] || c).join(" / ")}（2〜3 m）。スマホを三脚やベンチに立ててください。映像は端末の外に送信されません。`;
  els.intro.hidden = false;
  setStatus("");
  els.root.hidden = false;
  document.body.classList.add("capturing");
  if (demo) startDemo(view).catch((err) => toast(`デモを開始できません: ${err.message}`));
}
export function setCaptureSet(n) { cap.setNumber = n; syncChip(); }

function closeCapture(outcome) {
  if (!cap.open) return;
  stopSource();
  app.source = null; app.st = null; app.recBlob = null;
  cap.open = false;
  els.root.hidden = true;
  document.body.classList.remove("capturing");
  cap.onClose?.(outcome);
}
els.back.addEventListener("click", () => { if (!app.session) closeCapture("back"); });

els.btnSound.addEventListener("click", () => {
  const order = ["beep", "voice", "off"];
  settings.sound = order[(order.indexOf(settings.sound) + 1) % 3];
  feedback.unlock();
  saveSettings(); syncToggles();
  toast(`音声フィードバック: ${SOUND_LABEL[settings.sound]}`);
});
els.btnGhost.addEventListener("click", () => { settings.ghost = !settings.ghost; saveSettings(); syncToggles(); });
els.btnSettings.addEventListener("click", () => { if (!app.session) cap.onSettings?.(); });
/** the capture settings changed while a camera / file is open: reload the model if needed */
export function captureSettingsChanged() {
  syncToggles();
  if (cap.open && (app.source === "camera" || app.source === "file")) ensurePose().catch(() => {});
}

function setStatus(s) { els.status.textContent = s; }
function setRecUI(on, counting = false) {
  els.btnRec.classList.toggle("on", on);
  els.btnRec.setAttribute("aria-label", counting ? "カウントダウンを中止" : on ? "撮影停止" : "撮影開始");
  els.recLabel.textContent = on ? "停止" : "開始";
  els.btnFlip.disabled = on;
  els.btnSettings.disabled = on;
  els.back.disabled = on;
}

// ---------------------------------------------------------------------------
// sources
// ---------------------------------------------------------------------------
async function ensurePose() {
  try {
    const d = await pose.load(settings.model, settings.contour, setStatus);
    setStatus(`${settings.model === "full" ? "Full" : "Lite"} · ${d}`);
    warmCache();
  } catch (e) {
    setStatus("");
    toast(`モデルを読み込めませんでした: ${e.message}`, 5000);
    throw e;
  }
}

async function startCamera(facing = app.facing) {
  if (cameraBusy) return;
  cameraBusy = true;
  stopSource();
  try {
    const { stream, facing: f } = await openCamera(els.video, facing);
    if (!cap.open) { stopStream(stream); return; }
    app.stream = stream;
    app.facing = f === "user" ? "user" : facing;
    app.source = "camera";
    els.intro.hidden = true;
    await ensurePose();
    if (!cap.open || app.source !== "camera") return;
    startLoop();
  } catch (e) {
    toast(e.name === "NotAllowedError" ? "カメラの使用が許可されていません。ブラウザの設定から許可してください。" : `カメラを起動できません: ${e.message}`, 5000);
    els.intro.hidden = false;
  } finally {
    cameraBusy = false;
  }
}

function cancelLoop() {
  app.running = false;
  loopGen++;
  if (!loopHandle) return;
  const { kind, id } = loopHandle;
  loopHandle = null;
  if (kind === "timeout") clearTimeout(id);
  else if (kind === "rvfc") els.video.cancelVideoFrameCallback?.(id);
  else if (kind === "raf") cancelAnimationFrame(id);
}

function stopSource() {
  cancelLoop();
  cancelCountdown(true);
  lastInferAt = 0;
  lastVideoTime = -1;
  if (recCanvasStream) { stopStream(recCanvasStream); recCanvasStream = null; }
  if (app.stream) { stopStream(app.stream); app.stream = null; }
  if (app.demo) { app.demo.stop = true; app.demo = null; }
  els.video.pause();
  els.video.removeAttribute("src");
  els.video.srcObject = null;
  if (fileUrl) { URL.revokeObjectURL(fileUrl); fileUrl = null; }
}

els.video.addEventListener("ended", () => {
  if (app.source === "file" && app.session) stopSession();
});

els.btnCamera.addEventListener("click", () => { feedback.unlock(); startCamera(); });
els.btnFlip.addEventListener("click", () => {
  if (app.session) return;
  if (app.source !== "camera") return startCamera();
  startCamera(app.facing === "user" ? "environment" : "user");
});

els.btnFile.addEventListener("click", () => $("fileInput").click());
$("fileInput").addEventListener("change", async (ev) => {
  const f = ev.target.files?.[0];
  ev.target.value = "";
  if (!f) return;
  feedback.unlock();
  stopSource();
  app.source = "file";
  app.fileName = f.name;
  els.video.srcObject = null;
  fileUrl = URL.createObjectURL(f);
  els.video.src = fileUrl;
  els.video.muted = true;
  els.video.loop = false;
  els.video.load();
  try {
    await waitLoadedData(els.video, 15_000);
    if (!cap.open || app.source !== "file") return;
    els.intro.hidden = true;
    // Draw the initial frame before pausing so the canvas is never blank
    const W = els.video.videoWidth, H = els.video.videoHeight;
    if (W && H) {
      if (!recorder.active && (els.canvas.width !== W || els.canvas.height !== H)) {
        els.canvas.width = W; els.canvas.height = H;
      }
      g.drawImage(els.video, 0, 0, els.canvas.width || W, els.canvas.height || H);
    }
    els.video.pause();
    els.video.currentTime = 0;
    lastVideoTime = -1;
    await ensurePose();
    if (!cap.open || app.source !== "file") return;
    startLoop();
    toast("「開始」で解析を開始します（動画を先頭から再生）");
  } catch (e) {
    stopSource();
    app.source = null;
    els.intro.hidden = false;
    toast(`動画を読み込めませんでした: ${e.message}`, 5000);
  }
});

els.btnDemo.addEventListener("click", () => startDemo().catch((e) => toast(`デモを開始できません: ${e.message}`)));
/** view: "" | "oblique" | "front" - the same set seen from another camera position */
async function startDemo(view = "") {
  feedback.unlock();
  stopSource();
  setStatus("デモデータを読み込み中…");
  // other camera positions exist for a few exercises; otherwise the recommended angle
  const data = await loadDemo(cap.exercise, view).catch((e) => (view ? loadDemo(cap.exercise) : Promise.reject(e)));
  setStatus(`デモ（合成ランドマーク${data.yaw ? `・真横から ${Math.round(data.yaw)}°` : ""}）`);
  app.source = "demo";
  app.demoView = view;
  app.demo = { data, i: 0, stop: false };
  els.intro.hidden = true;
  startLoop();
  await startSession();
}

// ---------------------------------------------------------------------------
// session
// ---------------------------------------------------------------------------
/** "Start" pressed. Camera: the optional countdown first (time to put the phone
 *  down and walk into the rack - nothing is analysed or recorded meanwhile).
 *  Video files and the demo start at once. */
export async function startSession() {
  if (!cap.open || !cap.exercise || app.session || app.countdown) return;
  if (!app.source) { toast("先にカメラを起動してください"); return; }
  feedback.unlock();
  const sec = app.source === "camera" && settings.countdown ? settings.countdownSec : 0;
  if (!(sec > 0)) return beginSession();
  app.countdown = new Countdown(sec, performance.now());
  setRecUI(true, true);
  stepCountdown();
  // its own clock: a stalled camera must not stall the countdown
  countdownTimer = setInterval(stepCountdown, 50);
  await wake.acquire();        // the screen must not sleep while the athlete walks to the bar
}

let countdownTimer = null;
function clearCountdown() {
  if (countdownTimer != null) { clearInterval(countdownTimer); countdownTimer = null; }
  app.countdown = null;
}

/** "Stop" pressed during the countdown: nothing was started. */
function cancelCountdown(silent = false) {
  if (!app.countdown) return;
  clearCountdown();
  setRecUI(false);
  wake.release();
  if (!silent) toast("カウントダウンを中止しました");
}

/** A beep per second, then the set starts. */
function stepCountdown() {
  const c = app.countdown;
  if (!c) return;
  const s = c.step(performance.now());
  if (s.tick) feedback.tick();
  if (!s.go) return;
  clearCountdown();
  feedback.go();
  beginSession(true).catch((e) => { console.error(e); setRecUI(false); toast(`撮影を開始できません: ${e.message}`, 4000); });
}

/** The number of the countdown over the camera picture. */
function drawCountdown(W, H) {
  const n = app.countdown?.shown;
  if (!n) return;
  const u = Math.min(W, H) / 22;
  g.save();
  g.fillStyle = "rgba(10,14,20,.42)";
  g.fillRect(0, 0, W, H);
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.lineWidth = u * 0.5;
  g.strokeStyle = "rgba(0,0,0,.55)";
  g.fillStyle = "#14b8a6";
  g.font = `900 ${u * 9}px system-ui, sans-serif`;
  g.strokeText(String(n), W / 2, H / 2);
  g.fillText(String(n), W / 2, H / 2);
  g.fillStyle = "#e2e8f0";
  g.lineWidth = u * 0.14;
  g.font = `800 ${u * 0.95}px system-ui, "Hiragino Sans", "Noto Sans JP", sans-serif`;
  g.strokeText("スタート位置へ — まもなく計測開始", W / 2, H / 2 + u * 6);
  g.fillText("スタート位置へ — まもなく計測開始", W / 2, H / 2 + u * 6);
  g.restore();
}

async function beginSession(counted = false) {
  if (!cap.open || !cap.exercise || !app.source || app.session) return;
  const ex = getExercise(cap.exercise);
  // the camera position fixed by hand applies to real footage (the demo plays its own angle)
  const view = app.source !== "demo" && settings.view !== "auto" ? settings.view : null;
  app.session = {
    pipeline: new LivePipeline(ex, { heightCm: Number(settings.height) || null, setNumber: cap.setNumber, view }),
    t0: null, startedAt: performance.now(), ex,
  };
  app.gateSince = 0;
  app.lastUnit = null; app.alert = null; app.result = null; app.recBlob = null;
  // recording
  if (settings.rec !== "off" && app.source !== "demo") {
    try {
      const rawCam = settings.rec === "raw" && app.source === "camera";
      const stream = rawCam ? app.stream : els.canvas.captureStream(30);
      if (!rawCam) recCanvasStream = stream;
      recorder.start(stream);
      app.recName = `formlens_${ex.key}_set${cap.setNumber}_${stamp()}.${recorder.ext}`;
    } catch (e) {
      if (recCanvasStream) { stopStream(recCanvasStream); recCanvasStream = null; }
      toast(`録画を開始できません: ${e.message}`, 4000);
    }
  }
  await wake.acquire();
  try { await screen.orientation?.lock?.(screen.orientation.type); } catch (e) { /* not supported outside fullscreen */ }
  if (app.source === "file") { els.video.currentTime = 0; lastVideoTime = -1; await els.video.play(); }
  setRecUI(true);
  if (!counted) feedback.count();   // after a countdown the "go" tone has just played
  cap.onStart?.();
}

export async function stopSession() {
  const s = app.session;
  if (!s) return;
  app.session = null;
  setRecUI(false);
  if (app.source === "file") els.video.pause();
  app.recBlob = await recorder.stop().catch(() => null);
  if (recCanvasStream) { stopStream(recCanvasStream); recCanvasStream = null; }
  await wake.release();
  try { screen.orientation?.unlock?.(); } catch (e) { /* ignore */ }
  const res = s.pipeline.finish();
  if (!res || !res.frames) { toast("人物が検出されませんでした。全身が映る位置に置いてください。", 4500); return; }
  app.result = res;
  // the set goes into the log (and the rest timer starts) the moment it ends
  if (res.units.length) {
    try { await cap.onSet?.(res, { source: app.source, demo: app.source === "demo" }); }
    catch (e) { console.error(e); toast("セットを記録できませんでした", 4000); }
  }
  showReport(res);
}

els.btnRec.addEventListener("click", () => (app.session ? stopSession() : app.countdown ? cancelCountdown() : startSession()));

// ---------------------------------------------------------------------------
// live loop: only the newest frame is processed (no queue)
// ---------------------------------------------------------------------------
function startLoop() {
  if (app.running) return;
  app.running = true;
  const gen = ++loopGen;
  const v = els.video;
  const useRVFC = "requestVideoFrameCallback" in HTMLVideoElement.prototype;
  const schedule = (delay) => {
    if (!app.running || gen !== loopGen) return;
    if (app.source === "demo") loopHandle = { kind: "timeout", id: setTimeout(tick, delay) };
    else if (useRVFC) loopHandle = { kind: "rvfc", id: v.requestVideoFrameCallback(tick) };
    else loopHandle = { kind: "raf", id: requestAnimationFrame(tick) };
  };
  const tick = () => {
    loopHandle = null;
    if (!app.running || gen !== loopGen) return;
    try { frame(); } catch (e) { console.error(e); }
    // demo: one recorded frame per tick at the recording's frame rate (no
    // skipped frames even when the tab is throttled)
    schedule(1000 / (app.demo?.data.fps || 30));
  };
  schedule(0);
}

function frame() {
  if (app.source === "demo") return demoFrame();
  const v = els.video;
  const W = v.videoWidth, H = v.videoHeight;
  if (!W || !H) return;
  if (app.source === "file") {
    if (app.session && v.ended) { stopSession(); return; }
    if (v.currentTime <= lastVideoTime) return;
    lastVideoTime = v.currentTime;
  }
  const now = performance.now();
  if (app.source === "camera" && now - lastInferAt < MIN_CAMERA_INTERVAL_MS) return;
  lastInferAt = now;
  if (!recorder.active && (els.canvas.width !== W || els.canvas.height !== H)) { els.canvas.width = W; els.canvas.height = H; }
  const CW = els.canvas.width || W, CH = els.canvas.height || H;
  const mirror = app.source === "camera" && app.facing === "user";
  g.save();
  if (mirror) { g.translate(CW, 0); g.scale(-1, 1); }
  g.drawImage(v, 0, 0, CW, CH);
  g.restore();
  const det = pose.detect(v, now);
  const time = app.source === "file" ? v.currentTime : now / 1000;
  render(det, time, CW, CH, mirror);
  if (app.source === "file" && app.session && v.ended) stopSession();
}

function render(det, time, W, H, mirror) {
  const s = app.session;
  let st = null, xy = null;
  if (det && s) {
    st = s.pipeline.process(det.landmarks, time, W, H, det.world, det.mask);
    if (st) {
      xy = s.pipeline.analyzer.ctx.xy[st.t];
      handleEvents(st);
    }
  } else if (det) {
    xy = det.landmarks.map((l) => [l.x * W, l.y * H]);
    st = { segStatus: {}, side: null, view: "side", strobes: [], metrics: [], units: [], phase: "SETUP", repCount: 0, holdTime: 0,
      viewMode: "", skipped: [] };
  } else if (s && app.st) {
    st = app.st;   // detection dropout mid-set: keep the panels, hide the skeleton
  }
  app.st = st;
  const now = performance.now();
  if (det) app.lastDetAt = now;
  if (app.alert && now > app.alertUntil) app.alert = null;
  const ex = s?.ex || (cap.exercise ? getExercise(cap.exercise) : null);
  // "count paused" is shown at once for camera handling, after half a second
  // for a hidden joint (single low-confidence frames are normal)
  const note = (s && det && st?.gateNote) || "";
  if (!note) app.gateSince = 0;
  else if (!app.gateSince) app.gateSince = now;
  const gateNote = note && (st.gate.locked || st.gate.camera || now - app.gateSince > 500) ? note : "";
  drawHUD(g, st, {
    W, H, mirror, xy, ghost: settings.ghost, exercise: ex, iso: ex?.mode === "isometric",
    alert: app.alert, lastUnit: app.lastUnit, liveScore: st?.liveScore, gateNote,
    recording: !!s && settings.rec !== "off", elapsed: s ? (now - s.startedAt) / 1000 : 0,
  });
  // only complain after a short dropout (single missed detections are normal)
  if (!det && s && now - (app.lastDetAt || s.startedAt) > 700) drawNoPerson(W, H);
  if (app.countdown) drawCountdown(W, H);
}

function drawNoPerson(W, H) {
  const u = Math.min(W, H) / 22;
  g.fillStyle = "rgba(0,0,0,.45)";
  g.fillRect(0, H / 2 - u, W, u * 2);
  g.fillStyle = "#fff";
  g.font = `800 ${u * 0.9}px system-ui, sans-serif`;
  g.textAlign = "center";
  g.fillText("全身が映る位置に移動してください", W / 2, H / 2 + u * 0.3);
}

function handleEvents(st) {
  for (const ev of st.events) {
    if (ev.type === "rep") feedback.count();
    else if (ev.type === "scored") {
      app.lastUnit = ev.unit;
      // a rep is scored the moment it is counted; the refinement that follows
      // when its exact end is known only updates the number on screen - unless it
      // found a fault that happened after the count (lockout slam, over-extension)
      if (ev.refined) {
        const late = (ev.late || []).filter((r) => r.deduction >= 5).sort((a, b) => b.added - a.added)[0];
        if (late) { app.alert = late.message || late.label; app.alertUntil = performance.now() + 2500; feedback.speak(late.label); }
        continue;
      }
      if (ev.unit.kind === "rep") feedback.rep(ev.unit.score, ev.unit.index);
      else feedback.windowDone(ev.unit.score);
      const worst = ev.unit.rules.filter((r) => r.deduction >= 5).sort((a, b) => b.deduction - a.deduction)[0];
      if (worst) { app.alert = worst.message || worst.label; app.alertUntil = performance.now() + 2500; feedback.speak(worst.label); }
    } else if (ev.type === "alert") {
      app.alert = ev.label;
      app.alertUntil = performance.now() + 1800;
      feedback.alert(ev.key, ev.label);
    } else if (ev.type === "warning") toast(ev.text, 5000);
  }
}

// ---------------------------------------------------------------------------
// demo (synthetic landmarks exported from the Python test generator)
// ---------------------------------------------------------------------------
function demoFrame() {
  const d = app.demo;
  if (!d || d.stop) return;
  const { data } = d;
  const W = data.width, H = data.height;
  if (!recorder.active && (els.canvas.width !== W || els.canvas.height !== H)) { els.canvas.width = W; els.canvas.height = H; }
  if (d.i >= data.frames.length) { cancelLoop(); if (app.session) stopSession(); return; }
  const f = data.frames[d.i++];
  g.fillStyle = "#151a22";
  g.fillRect(0, 0, W, H);
  g.strokeStyle = "#1f2633";
  g.lineWidth = 1;
  for (let x = 0; x < W; x += 40) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H); g.stroke(); }
  for (let y = 0; y < H; y += 40) { g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); }
  const det = { landmarks: f.lm.map(([x, y, v]) => ({ x, y, visibility: v })),
    world: f.w ? f.w.map(([x, y, z]) => ({ x, y, z })) : null };
  render(det, f.t, W, H, false);
}

// ---------------------------------------------------------------------------
// report screen: one self-contained document in an iframe (js/report.js). Its
// controls carry data-act="..." and are wired here. "live" = the set that was
// just filmed; "stored" = a report re-opened from the history.
// ---------------------------------------------------------------------------
const rep = { mode: "live", result: null, date: null, outcome: null };
function reportArt(res) {
  // generated images sit next to the app; the embedded report can link to them
  const part = `body_parts/${res.exercise?.bodyPart}`;
  return { partImage: hasAsset(part) ? assetURL(part) : "", emptyImage: hasAsset("ui/empty-report") ? assetURL("ui/empty-report") : "" };
}
function reportOptions() {
  return { date: rep.date, videoName: rep.mode === "live" && app.source === "file" ? app.fileName : "" };
}
function showReport(res) {
  Object.assign(rep, { mode: "live", result: res, date: new Date(), outcome: null });
  els.repFrame.srcdoc = buildReportHTML(res, {
    ...reportOptions(), ...reportArt(res), embed: true, hasVideo: !!app.recBlob, nextSet: cap.setNumber + 1,
  });
  els.report.showModal();
}
/** re-open the report of a set from the log (history / set table) */
export function showStoredReport(result, date) {
  Object.assign(rep, { mode: "stored", result, date: date ? new Date(date) : new Date(), outcome: null });
  els.repFrame.srcdoc = buildReportHTML(result, { ...reportOptions(), ...reportArt(result), embed: true, stored: true });
  els.report.showModal();
}
els.repFrame.addEventListener("load", () => {
  const doc = els.repFrame.contentDocument;
  if (!doc?.body || !doc.querySelector("[data-act]")) return;
  // env(safe-area-inset-*) is not reliable inside an iframe: hand the value over
  doc.documentElement.style.setProperty("--sab", getComputedStyle($("safeProbe")).paddingBottom || "0px");
  doc.addEventListener("click", (ev) => {
    const b = ev.target.closest?.("[data-act]");
    if (!b || b.disabled) return;
    ev.preventDefault();
    reportAction(b.dataset.act);
  });
  // Esc pressed while the focus is inside the report document
  doc.addEventListener("keydown", (ev) => { if (ev.key === "Escape") els.report.close(); });
});

function printReport() {
  const win = els.repFrame.contentWindow, doc = els.repFrame.contentDocument;
  try {
    // print the folded "not measured" list too
    const closed = [...doc.querySelectorAll("details:not([open])")];
    closed.forEach((d) => { d.open = true; });
    win.addEventListener("afterprint", () => closed.forEach((d) => { d.open = false; }), { once: true });
    win.focus();
    win.print();
  } catch (e) { toast("印刷を開始できません。「HTML を保存」後にブラウザから印刷してください。", 4500); }
}

async function reportAction(act) {
  const ex = rep.result?.exercise?.key || "set";
  if (act === "close") els.report.close();
  else if (act === "next" || act === "retake") { rep.outcome = act; els.report.close(); }
  else if (act === "print") printReport();
  else if (act === "video") {
    if (!app.recBlob) return;
    const r = await saveBlob(app.recBlob, app.recName, true);
    if (r === "downloaded") toast("録画をダウンロードしました");
  } else if (act === "html") {
    const html = buildReportHTML(rep.result, reportOptions());      // stand-alone copy (prints by itself)
    saveBlob(new Blob([html], { type: "text/html" }), `formlens_${ex}_report_${stamp(rep.date)}.html`);
  } else if (act === "json") {
    saveBlob(new Blob([JSON.stringify(rep.result, (k, v) => (typeof v === "number" && !Number.isFinite(v) ? null : v), 2)],
      { type: "application/json" }), `formlens_${ex}_${stamp(rep.date)}.json`);
  }
}

// leaving the report of a filmed set: back to the set table (the set is already
// logged); a retake of an empty set stays in the camera with the same set number
els.report.addEventListener("close", () => {
  const outcome = rep.outcome;
  rep.outcome = null;
  if (rep.mode !== "live") return;
  if (outcome === "retake") {
    if (app.source === "demo") { startDemo(app.demoView || "").catch((e) => toast(`デモを開始できません: ${e.message}`)); return; }
    if (app.source === "file") { startSession(); return; }
    toast(`セット ${cap.setNumber} を撮り直します。準備ができたら「開始」`, 3200);
    return;
  }
  closeCapture(outcome === "next" ? "next" : "close");
});

// ---------------------------------------------------------------------------
// housekeeping
// ---------------------------------------------------------------------------
// let the service worker cache everything loaded so far (modules, wasm, model)
export function warmCache() {
  if (!("serviceWorker" in navigator) || location.protocol === "file:") return;
  navigator.serviceWorker.ready.then((reg) => {
    const urls = performance.getEntriesByType("resource").map((e) => e.name).filter((u) => !u.startsWith("blob:"));
    reg.active?.postMessage({ type: "warm", urls: [location.href, ...urls] });
  }).catch(() => {});
}
window.addEventListener("pagehide", () => { cancelCountdown(true); if (app.session) stopSession(); });
export const captureOpen = () => cap.open;
