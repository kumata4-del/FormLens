// End-to-end check of the training log in a real (headless) Chrome, phone-sized:
// four tabs, IndexedDB persistence across a reload, set table, rest timer, the
// AI camera writing a set into the table (synthetic demo), history, backup.
//   node mobile/tests/e2e_log.mjs <base url> <chrome executable> [screenshot dir | -] [assets]
// "assets": the server lists generated images in assets/manifest.json (squat, curl, legs,
// camera-ready and empty-report exist; deadlift is listed but missing) and anatomy
// pictures in assets/anatomy/manifest.json (squat: start, peak and thumbnail; bench press:
// start only; row: start, the peak picture is listed but missing; deadlift: only a peak
// picture that is listed but missing) - checks that the images are used and that a
// missing one falls back (other picture / icon / inline SVG).
//   -> JSON { ok, failed: [...], checks: {...}, errors: [...] }
// Run by tests/test_mobile_app.py (which serves mobile/ on a local port).
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [base, chrome, outArg, mode] = process.argv.slice(2);
const outDir = outArg && outArg !== "-" ? outArg : "";
const withAssets = mode === "assets";
if (!base || !chrome) { console.error("usage: e2e_log.mjs <base url> <chrome> [screenshot dir]"); process.exit(2); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const profile = mkdtempSync(join(tmpdir(), "formlens-e2e-"));
if (outDir) mkdirSync(outDir, { recursive: true });

const proc = spawn(chrome, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
  "--no-default-browser-check", "--disable-gpu", "--mute-audio", "--autoplay-policy=no-user-gesture-required", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const port = await new Promise((ok, fail) => {
  let buf = "";
  const timer = setTimeout(() => fail(new Error("Chrome did not start")), 30000);
  proc.stderr.on("data", (d) => {
    buf += d;
    const m = buf.match(/DevTools listening on ws:\/\/127\.0\.0\.1:(\d+)\//);
    if (m) { clearTimeout(timer); ok(Number(m[1])); }
  });
  proc.on("exit", () => fail(new Error("Chrome exited: " + buf.slice(-400))));
});

const checks = {}, failed = [], errors = [];
const check = (name, cond, info = "") => { checks[name] = !!cond; if (!cond) failed.push(info ? `${name}: ${info}` : name); };
let ws;
try {
  let page;
  for (let i = 0; i < 40 && !page; i++) {
    page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((t) => t.type === "page");
    if (!page) await sleep(250);
  }
  ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r, f) => { ws.addEventListener("open", r); ws.addEventListener("error", f); });
  let id = 0;
  let offlineMode = false;
  const pending = new Map();
  ws.addEventListener("message", (m) => {
    const d = JSON.parse(m.data);
    if (d.id && pending.has(d.id)) { pending.get(d.id)(d.result ?? { error: d.error }); pending.delete(d.id); }
    if (d.method === "Runtime.exceptionThrown") errors.push(String(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text).slice(0, 400));
    if (d.method === "Log.entryAdded" && d.params.entry.level === "error") {
      const e = d.params.entry;
      if (withAssets && /\/(deadlift(_peak)?|row_peak)\.png/.test(e.url || "")) return;  // the images that are listed but missing (on purpose)
      if (offlineMode && /ERR_INTERNET_DISCONNECTED|Failed to fetch|network/i.test(e.text || "")) return;
      errors.push(`${e.text} ${e.url || ""}`.slice(0, 300));
    }
  });
  const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const ev = async (expr) => {
    const r = await send("Runtime.evaluate", { expression: `(async () => { ${expr} })()`, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(`page: ${r.exceptionDetails.exception?.description || r.exceptionDetails.text}\n  in: ${expr.slice(0, 200)}`);
    return r.result?.value;
  };
  const until = async (expr, ms = 8000, step = 150) => {
    for (const t0 = Date.now(); Date.now() - t0 < ms; await sleep(step)) if (await ev(`return !!(${expr})`)) return true;
    return false;
  };
  const shot = async (name) => {
    if (!outDir) return;
    await sleep(250);
    const r = await send("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(outDir, `${name}.png`), Buffer.from(r.data, "base64"));
  };
  // helpers that live in the page
  const HELPERS = `
    window.q = (s, r = document) => r.querySelector(s);
    window.qa = (s, r = document) => [...r.querySelectorAll(s)];
    window.V = (tab) => document.getElementById("view-" + tab);
    window.type = (el, v) => { el.focus(); el.value = v; el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true })); };
    window.tab = (t) => q('#tabbar [data-tab="' + t + '"]').click();
    window.rows = () => qa("#view-record .setrow");
    window.F = window.__formlens;
    window.confirm = () => true;
    window.tick = () => new Promise((r) => setTimeout(r, 60));`;
  const open = async (url) => {
    await send("Page.navigate", { url });
    if (!(await until("window.__formlens && document.querySelector('#view-home h1')", 20000))) throw new Error("app did not boot");
    await ev(HELPERS);
  };

  await send("Runtime.enable"); await send("Page.enable"); await send("Log.enable"); await send("DOM.enable"); await send("Network.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await send("Emulation.setTouchEmulationEnabled", { enabled: true });
  await open(base);

  // ---- shell: four tabs, home dashboard -----------------------------------
  const shell = await ev(`return { tabs: qa("#tabbar [data-tab]").map((b) => b.textContent.trim()), home: !V("home").hidden,
    persistent: F.store.persistent, days: qa("#view-home .day").length, quick: qa("#view-home .qbtn").map((b) => b.textContent.trim()),
    chart: !!q("#view-home svg.chart"), total: q("[data-total-days]").textContent, bg: getComputedStyle(document.body).backgroundColor }`);
  check("four_tabs", shell.tabs.join("|") === "ホーム|記録・撮影|履歴・分析|設定", shell.tabs.join("|"));
  check("indexeddb", shell.persistent);
  check("home_dashboard", shell.home && shell.days >= 28 && shell.chart && shell.total === "0" && shell.quick.length === 2, JSON.stringify(shell));
  check("dark_theme", shell.bg === "rgb(10, 14, 20)", shell.bg);
  await shot("01_home_empty");

  // RM calculator: 100 kg x 5 -> 116.7 (Epley), % table 100..50
  await ev(`q('#view-home [data-act="rm"]').click(); await tick(); type(q("#rmW"), "100"); type(q("#rmR"), "5");`);
  const rm = await ev(`return { open: q("#sheet").open, one: q(".rm-out b").textContent, rows: qa("table.pct tbody tr").length, r90: qa("table.pct tbody tr")[2].textContent }`);
  check("rm_calculator", rm.open && rm.one.startsWith("116.7") && rm.rows === 11 && rm.r90.includes("105.0"), JSON.stringify(rm));
  await shot("02_rm");
  await ev(`q("#sheetClose").click()`);

  // ---- record: searchable exercise list -> guide sheet -> workout ----------------
  await ev(`tab("record"); await tick();`);
  const pick = await ev(`const n = {}; for (const p of qa("#view-record .pill").map((b) => b.dataset.part)) { q('#view-record .pill[data-part="' + p + '"]').click(); await tick(); n[p] = qa("#view-record .exrow").length; }
    q('#view-record .pill[data-part="all"]').click(); await tick();
    return { pills: qa("#view-record .pill").map((b) => b.textContent.trim()), n, on: qa("#view-record .pill.on").map((b) => b.dataset.part).join(), groups: qa("#view-record .exgroup").length,
      thumbs: qa("#view-record .exrow .thumb > svg, #view-record .exrow .thumb > img").length, muscles: qa("#view-record .exrow .mus").filter((m) => m.textContent.trim()).length,
      count: q("#view-record [data-count]").textContent, round: getComputedStyle(q("#view-record .exrow .thumb")).borderRadius, thumbBg: getComputedStyle(q("#view-record .exrow .thumb")).backgroundColor }`);
  const partSum = Object.entries(pick.n).filter(([p]) => p !== "all").reduce((a, [, v]) => a + v, 0);
  check("picker", pick.pills.join("|") === "All|脚|胸|背中|肩|腕|体幹" && pick.n.all === 36 && partSum === 36 && pick.on === "all" && pick.groups === 6 && pick.thumbs === 36
    && pick.muscles === 36 && pick.count.startsWith("36 / 36") && pick.round === "50%" && pick.thumbBg === "rgb(11, 13, 18)", JSON.stringify(pick));
  await shot("03_picker");
  if (withAssets) {
    // the thumbnails load lazily: bring the rows with a missing picture into view and let them settle
    await ev(`for (const k of ["row", "deadlift"]) { q('#view-record .exrow[data-row="' + k + '"]').scrollIntoView({ block: "center" }); await new Promise((r) => setTimeout(r, 400)); }`);
    await until(`q('#view-record .exrow[data-row="squat"] .thumb img')?.naturalWidth > 0 && q('#view-record .exrow[data-row="deadlift"] .thumb svg') && q('#view-record .exrow[data-row="row"] .thumb img')?.naturalWidth > 0`);
    const im = await ev(`const src = (k) => q('#view-record .exrow[data-row="' + k + '"] .thumb img')?.getAttribute("src") || ""; const svg = (k) => !!q('#view-record .exrow[data-row="' + k + '"] .thumb svg');
      const a = { squat: src("squat"), loaded: q('#view-record .exrow[data-row="squat"] .thumb img').naturalWidth > 0, bench: src("bench_press"), icon: src("curl"), next: src("row"),
        missing: svg("deadlift") && !src("deadlift"), none: svg("lunge") && !src("lunge") }; q("#view-record").scrollTop = 0; scrollTo(0, 0); return a`);
    // small copy of the anatomy picture -> the picture itself (peak, then start) -> the flat icon -> the pictogram, also when a listed file is missing
    check("asset_images_with_fallback", im.squat.endsWith("assets/anatomy/thumb/squat.png") && im.loaded && im.bench.endsWith("assets/anatomy/bench_press_start.png")
      && im.icon.endsWith("assets/exercises/curl.png") && im.next.endsWith("assets/anatomy/row_start.png") && im.missing && im.none, JSON.stringify(im));
  } else {
    check("svg_fallback_without_assets", await ev(`return qa("#view-record img").length === 0`));
  }

  // search (kana / width folded, every word must match) together with the body-part pills
  const find = await ev(`const inp = q("#view-record [data-q]"), keys = () => qa("#view-record .exrow").map((b) => b.dataset.row);
    const ask = async (v) => { inp.focus(); inp.value = v; inp.dispatchEvent(new Event("input", { bubbles: true })); await tick(); return keys(); };
    const a = { kana: await ask("すくわっと"), focus: document.activeElement === inp, groups: qa("#view-record .exgroup").length, muscle: (await ask("大胸筋")).length, en: await ask("curl"),
      words: await ask("ダンベル　プレス"), none: (await ask("zzz")).length, note: q("#view-record .empty-note")?.textContent };
    q('#view-record .pill[data-part="chest"]').click(); await tick(); a.inPart = (await ask("スクワット")).length; a.offer = q("#view-record .exlist [data-part]")?.textContent;
    q("#view-record .exlist [data-part]").click(); await tick(); a.everywhere = keys(); a.part = F.record.part; a.clearShown = !q('#view-record [data-act="clearq"]').hidden;
    q('#view-record [data-act="clearq"]').click(); await tick(); a.cleared = keys().length; a.q = inp.value; a.clearHidden = q('#view-record [data-act="clearq"]').hidden; inp.blur(); return a`);
  check("picker_search", find.kana.join() === "squat,bulgarian_squat" && find.focus && find.groups === 0 && find.muscle === 7 && find.en.join() === "curl,hammer_curl,incline_curl"
    && find.words.join() === "dumbbell_press" && find.none === 0 && find.note.includes("該当する種目がありません") && find.inPart === 0 && find.offer.includes("2 件")
    && find.everywhere.join() === "squat,bulgarian_squat" && find.part === "all" && find.clearShown && find.cleared === 36 && find.q === "" && find.clearHidden, JSON.stringify(find));

  // a tap on a row opens the black guide sheet of that exercise
  await ev(`window.__g0 = performance.now(); q('#view-record .exrow[data-row="squat"]').click(); await tick();`);
  const sh = await ev(`const d = q("#sheet"), b = q("#sheetBody"); return { open: d.open, dark: d.classList.contains("anat"), bg: getComputedStyle(d).backgroundColor, title: q("#sheetTitle").textContent,
    weight: getComputedStyle(q("#sheetTitle")).fontWeight, close: q("#sheetClose").getAttribute("aria-label"), muscles: qa(".mchip", b).map((m) => m.textContent).join("・"),
    howTo: q("details.howto summary b", b)?.textContent, howToOpen: q("details.howto", b)?.open, btn: q('[data-act="record"]', b)?.textContent.trim(),
    frames: qa(".vstage img.fr", b).length, none: !!q(".vstage.none svg, .vstage.none img", b) }`);
  check("exercise_sheet", sh.open && sh.dark && sh.bg === "rgb(11, 13, 18)" && sh.title === "スクワット" && Number(sh.weight) >= 800 && sh.close === "閉じる" && sh.muscles === "大腿四頭筋・大臀筋"
    && sh.howTo === "HOW TO" && sh.howToOpen === false && sh.btn === "この種目を記録・撮影する", JSON.stringify(sh));
  if (withAssets) {
    // form-guide viewer: start <-> peak cross-fade about every 1.5 s, pause, < > by hand
    const v0 = await ev(`const b = q("#sheetBody"); return { on: qa("img.fr", b).map((im) => im.classList.contains("on")).join(), pose: q("[data-pose]", b).textContent, alts: qa("img.fr", b).map((im) => im.alt).join("|"),
      src: qa("img.fr", b).map((im) => im.getAttribute("src")).join("|"), nav: qa(".vnav", b).map((n) => n.getAttribute("aria-label")).join("|"), toggle: q('[data-v="toggle"]', b).getAttribute("aria-label"),
      fade: getComputedStyle(q("img.fr", b)).transitionProperty + " " + getComputedStyle(q("img.fr", b)).transitionDuration, stacked: getComputedStyle(q("img.fr", b)).position }`);
    const flipMs = await ev(`const peak = () => qa("#sheetBody img.fr")[1]; while (!peak().classList.contains("on") && performance.now() - __g0 < 5000) await new Promise((r) => setTimeout(r, 20)); return Math.round(performance.now() - __g0)`);
    await shot("03b_guide");
    const v1 = await ev(`const b = q("#sheetBody"), at = () => qa("img.fr", b).findIndex((im) => im.classList.contains("on")), wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const a = { pose: q("[data-pose]", b).textContent, peak: q("[data-pose]", b).classList.contains("peak"), dots: qa(".vdots i", b).map((d) => d.classList.contains("on")).join(), one: qa("img.fr.on", b).length };
      q('[data-v="toggle"]', b).click(); await tick(); a.paused = q('[data-v="toggle"]', b).getAttribute("aria-label"); const held = at(); await wait(1900); a.held = at() === held;
      q('[data-v="next"]', b).click(); await tick(); a.next = at(); q('[data-v="next"]', b).click(); await tick(); a.wrap = at(); q('[data-v="prev"]', b).click(); await tick(); a.prev = at();
      await wait(1900); a.manualStays = at() === a.prev; a.stillPaused = q('[data-v="toggle"]', b).getAttribute("aria-label");
      q('[data-v="toggle"]', b).click(); await tick(); a.playing = q('[data-v="toggle"]', b).getAttribute("aria-label"); const from = at(); await wait(1900); a.resumed = at() !== from; return a`);
    check("guide_viewer", v0.on === "true,false" && v0.pose === "START開始姿勢" && v0.alts === "スクワット 開始姿勢|スクワット ボトム姿勢" && v0.src === "assets/anatomy/squat_start.png|assets/anatomy/squat_peak.png"
      && v0.nav === "前の姿勢|次の姿勢" && v0.toggle === "一時停止" && v0.fade.startsWith("opacity 0.4") && v0.stacked === "absolute" && flipMs >= 1400 && flipMs <= 2400
      && v1.pose === "BOTTOMボトム姿勢" && v1.peak && v1.dots === "false,true" && v1.one === 1 && v1.paused === "再生" && v1.held && v1.next === 0 && v1.wrap === 1 && v1.prev === 0
      && v1.manualStays && v1.stillPaused === "再生" && v1.playing === "一時停止" && v1.resumed, JSON.stringify({ v0, flipMs, v1 }));
    // one picture only, a listed picture that is missing, no picture at all: never a broken image
    const look = async (key) => {
      await ev(`q("#sheetClose").click(); await tick(); q('#view-record .exrow[data-row="${key}"]').click(); await tick();`);
      await sleep(700);
      return ev(`const b = q("#sheetBody"); return { frames: qa("img.fr", b).length, controls: qa(".vnav, .vbar", b).length, pose: q("[data-pose]", b)?.textContent || "", none: !!q(".vstage.none svg", b), note: q(".vstage.none small", b)?.textContent || "",
        src: qa("img.fr", b).map((im) => im.getAttribute("src")).join("|"), on: qa("img.fr.on", b).length }`);
    };
    const single = await look("bench_press"), broken = await look("row"), gone = await look("deadlift"), bare = await look("lunge");
    check("guide_frames_fallback", single.frames === 1 && single.controls === 0 && single.pose === "START開始姿勢" && broken.frames === 1 && broken.controls === 0 && !broken.none
      && gone.frames === 0 && gone.none && bare.frames === 0 && bare.none && bare.note.includes("まだ生成されていません"), JSON.stringify({ single, broken, gone, bare }));
    // a hold (isometric exercise): its hold picture alone, no arrows, no play bar - the listed set-up picture is not part of the guide
    const hold = await look("side_plank");
    await sleep(1900);
    const later = await ev(`const b = q("#sheetBody"); return qa("img.fr", b).length + "|" + qa("img.fr.on", b).length + "|" + (q("[data-pose]", b)?.textContent || "")`);
    check("guide_hold_is_one_still_picture", hold.frames === 1 && hold.on === 1 && hold.controls === 0 && hold.pose === "HOLD保持姿勢" && hold.src === "assets/anatomy/side_plank_peak.png"
      && later === "1|1|HOLD保持姿勢", JSON.stringify({ hold, later }));
    await ev(`q("#sheetClose").click(); await tick(); q('#view-record .exrow[data-row="squat"]').click(); await tick();`);
  } else {
    check("guide_without_images", sh.frames === 0 && sh.none, JSON.stringify(sh));
  }
  // HOW TO folds out: form points, breathing, common mistakes
  const how = await ev(`const d = q("#sheetBody details.howto"); q("summary", d).click(); await tick();
    return { open: d.open, heads: qa("h3", d).map((h) => h.textContent).join("|"), points: qa("ol li", d).length, ng: qa("ul li", d).length, breathing: q("p", d).textContent, first: q("ol li", d).textContent }`);
  check("guide_how_to", how.open && how.heads === "フォームのポイント|呼吸|NG例" && how.points === 3 && how.ng === 3 && how.breathing.includes("吸") && how.first.includes("ミッドフット"), JSON.stringify(how));
  await shot("03c_guide_how_to");
  // 「この種目を記録・撮影する」 -> the workout screen of that exercise
  await ev(`q('#sheetBody [data-act="record"]').click(); await tick(); await tick();`);
  await until(`rows().length === 1`);
  await ev(`type(q('[data-f="weight"]', rows()[0]), "60"); type(q('[data-f="reps"]', rows()[0]), "8"); await tick();`);
  const r1 = await ev(`return { e1: q("[data-e1]", rows()[0]).textContent, done: rows()[0].classList.contains("done"), pr: q("[data-pr]").textContent, cta: q("[data-cta-set]").textContent,
    head: q("#view-record .whead h1").textContent }`);
  check("set_row_e1rm", r1.e1 === "76.0" && r1.done && r1.pr.includes("60 kg") && r1.pr.includes("76.0"), JSON.stringify(r1));
  // the thumbnail in the workout header opens the same guide (without the button that leads here)
  const wg = await ev(`q('#view-record .whead [data-act="guide"]').click(); await tick(); const a = { open: q("#sheet").open, title: q("#sheetTitle").textContent, viewer: !!q("#sheetBody .vstage"),
    howTo: q("#sheetBody details.howto")?.open, btn: !!q('#sheetBody [data-act="record"]') }; q("#sheetClose").click(); await tick(); a.closed = !q("#sheet").open; a.stay = F.record.exercise === "squat" && rows().length === 1; return a`);
  check("guide_from_workout", wg.open && wg.title === "スクワット" && wg.viewer && wg.howTo === true && !wg.btn && wg.closed && wg.stay, JSON.stringify(wg));
  // new row inherits the weight; +2.5 kg fine adjustment; copy a row; delete a row
  await ev(`q('#view-record [data-act="add"]').click(); await tick(); await tick();`);
  await until(`rows().length === 2`);
  const r2 = await ev(`const w0 = q('[data-f="weight"]', rows()[1]).value; q('[data-act="inc"]', rows()[1]).click(); await tick();
    const w1 = q('[data-f="weight"]', rows()[1]).value; type(q('[data-f="reps"]', rows()[1]), "5"); await tick();
    q('[data-act="copy"]', rows()[1]).click(); await tick(); await tick();
    return { w0, w1, n: rows().length, w3: q('[data-f="weight"]', rows()[2])?.value, reps3: q('[data-f="reps"]', rows()[2])?.value, stored: F.store.sets.length }`);
  check("inherit_step_copy", r2.w0 === "60" && r2.w1 === "62.5" && r2.n === 3 && r2.w3 === "62.5" && r2.reps3 === "5" && r2.stored === 3, JSON.stringify(r2));
  await ev(`q('[data-f="assisted"]', rows()[2]).click(); type(q('[data-f="memo"]', rows()[2]), "ラスト粘った"); await tick();`);
  // kg <-> lbs is a display unit: 62.5 kg = 137.8 lb, stored weight unchanged
  const lb = await ev(`q('#view-record [data-unit="lbs"]').click(); await tick(); const shown = q('[data-f="weight"]', rows()[1]).value; const kg = F.store.sets.map((s) => s.weightKg).sort().join(",");
    q('#view-record [data-unit="kg"]').click(); await tick(); return { shown, kg, back: q('[data-f="weight"]', rows()[1]).value }`);
  check("kg_lbs", lb.shown === "137.8" && lb.kg === "60,62.5,62.5" && lb.back === "62.5", JSON.stringify(lb));

  // ---- rest timer -----------------------------------------------------------
  const tm = await ev(`q('#view-record [data-timer-sec="90"]').click(); await tick(); q('#view-record [data-timer-act="toggle"]').click(); await tick();
    const a = { running: F.timer.running, sec: F.settings.timerSec, text: q("[data-timer-time]").textContent, presets: qa("[data-timer-sec]").map((b) => b.dataset.timerSec).join(",") };
    tab("home"); await new Promise((r) => setTimeout(r, 400)); a.dock = !q("#timerDock").hidden; a.dockText = q("#timerDockTime").textContent; q("#timerDock").click(); await tick();
    a.backToWorkout = !V("record").hidden && !!q("#view-record .timer");
    q('#view-record [data-timer-act="toggle"]').click(); await tick(); a.paused = F.timer.paused;
    q('#view-record [data-timer-act="reset"]').click(); await tick(); a.idle = !F.timer.active; return a`);
  check("timer_controls", tm.running && tm.sec === 90 && /^1:(30|29)$/.test(tm.text) && tm.presets === "60,90,120,180,240" && tm.dock && tm.backToWorkout && tm.paused && tm.idle, JSON.stringify(tm));
  // completion: beep + vibration + toast
  const fin = await ev(`window.__vib = null; navigator.vibrate = (p) => { window.__vib = p; return true; }; let tones = 0; const t0 = F.app;
    const fb = (await import("./js/core.js")).feedback; const orig = fb._tone.bind(fb); fb._tone = (...a) => { tones++; return orig(...a); };
    type(q("[data-timer-custom]"), "2"); q('#view-record [data-timer-act="custom"]').click(); await tick(); const refused = F.settings.timerSec; tones = 0;
    F.timer.start(1); await new Promise((r) => setTimeout(r, 1700));
    return { refused, tones, vib: window.__vib, toast: q("#toast").textContent, toastShown: !q("#toast").hidden, active: F.timer.active }`);
  check("timer_done_signal", fin.refused === 90 && fin.tones === 3 && Array.isArray(fin.vib) && fin.toast.includes("インターバル終了") && !fin.active, JSON.stringify(fin));
  await ev(`q('#view-record [data-timer-sec="120"]').click(); await tick();`);
  await shot("04_workout");

  // ---- AI camera -> active row (synthetic demo set) ------------------------
  await ev(`q('#view-record [data-act="add"]').click(); await tick(); await tick();`);
  await until(`rows().length === 4`);
  await ev(`q('#view-record [data-act="camera"]').click(); await tick();`);
  const cap = await ev(`return { open: !q("#capture").hidden, chip: q("#exChip").textContent, intro: !q("#intro").hidden, art: !!q("#introArt svg, #introArt img") }`);
  check("capture_overlay", cap.open && cap.chip.includes("スクワット") && cap.chip.includes("セット 4") && cap.intro && cap.art, JSON.stringify(cap));
  if (withAssets) check("asset_images_in_workout_and_camera", await ev(`return !!q("#introArt img") && !!q("#view-record .whead .pic img")`));
  await shot("05_capture");

  // ---- capture settings: camera position fixed by hand, start countdown ---------
  await ev(`q("#btnSettings").click(); await tick();`);
  const cs = await ev(`const b = q("#sheetBody"); return { open: q("#sheet").open, views: qa('[data-set="view"]', b).map((r) => r.value), view: qa('[data-set="view"]', b).find((r) => r.checked)?.value,
    cd: q('[data-set="countdown"]', b)?.checked, sec: q('[data-set="countdownSec"]', b)?.value, secs: qa('[data-set="countdownSec"] option', b).map((o) => o.value) }`);
  check("capture_settings_view_and_countdown", cs.open && cs.views.join() === "auto,front,oblique,side" && cs.view === "auto" && cs.cd === true && cs.sec === "3" && cs.secs.join() === "3,5,10", JSON.stringify(cs));
  await shot("05b_capture_settings");
  const saved = await ev(`const b = q("#sheetBody"); const fire = (el) => el.dispatchEvent(new Event("change", { bubbles: true }));
    const r = q('[data-set="view"][value="side"]', b); r.checked = true; fire(r);
    const sel = q('[data-set="countdownSec"]', b); sel.value = "5"; fire(sel);
    const c = q('[data-set="countdown"]', b); c.checked = false; fire(c); await tick(); await tick();
    const kept = F.store.get("settings"); const a = { view: F.settings.view, sec: F.settings.countdownSec, cd: F.settings.countdown, kv: [kept.view, kept.countdownSec, kept.countdown] };
    sel.value = "3"; fire(sel); c.checked = true; fire(c); await tick(); q("#sheetClose").click(); await tick(); return a`);
  check("capture_settings_saved", saved.view === "side" && saved.sec === 5 && saved.cd === false && saved.kv.join() === "side,5,false", JSON.stringify(saved));

  // "start" with a camera: 3 .. 2 .. 1 with a beep each, then the set begins - not
  // before. (No camera in the test browser: the source is declared by hand.)
  const cd1 = await ev(`let tones = 0; const fb = (await import("./js/core.js")).feedback; const orig = fb._tone.bind(fb); fb._tone = (...a) => { tones++; return orig(...a); };
    window.__tones = () => tones; F.settings.rec = "off"; F.app.source = "camera"; q("#btnRec").click(); await tick(); await tick();
    const a = { counting: !!F.app.countdown, shown: F.app.countdown?.shown, session: !!F.app.session, label: q("#btnRec").getAttribute("aria-label"), back: q("#capBack").disabled };
    q("#btnRec").click(); await tick();
    return { ...a, cancelled: !F.app.countdown && !F.app.session, label2: q("#btnRec").getAttribute("aria-label"), back2: q("#capBack").disabled, toast: q("#toast").textContent }`);
  check("countdown_can_be_cancelled", cd1.counting && cd1.shown === 3 && !cd1.session && cd1.label === "カウントダウンを中止" && cd1.back && cd1.cancelled && cd1.label2 === "撮影開始" && !cd1.back2 && cd1.toast.includes("中止"), JSON.stringify(cd1));
  const cdT0 = Date.now();
  await ev(`window.__t0 = window.__tones(); q("#btnRec").click(); await tick();`);
  const early = await ev(`await new Promise((r) => setTimeout(r, 1500)); return { session: !!F.app.session, shown: F.app.countdown?.shown }`);
  const began = await until(`F.app.session`, 8000, 50);
  const cdMs = Date.now() - cdT0;
  const cd2 = await ev(`const a = { tones: window.__tones() - window.__t0, countdown: !!F.app.countdown, view: F.app.session?.pipeline.opts.view, label: q("#btnRec").getAttribute("aria-label") };
    await F.stopSession(); a.stopped = !F.app.session; F.app.source = null; F.settings.rec = "hud"; F.settings.view = "auto"; await F.store.set("settings", { ...F.settings }); return a`);
  // 3 ticks + the "go" tone; the manual camera position reaches the analysis
  check("countdown_then_session", began && !early.session && early.shown === 2 && cdMs >= 2900 && cdMs < 5500 && cd2.tones === 4 && !cd2.countdown && cd2.view === "side" && cd2.label === "撮影停止" && cd2.stopped,
    JSON.stringify({ early, cdMs, cd2 }));

  await ev(`q("#btnDemo").click()`);
  await until(`F.app.session`, 15000);
  check("demo_starts_without_countdown_or_manual_view", await ev(`return !F.app.countdown && F.app.session.pipeline.opts.view == null`));
  check("timer_reset_on_start", await ev(`return !F.timer.active`));
  const reported = await until(`q("#report").open`, 150000, 500);
  check("demo_finished", reported);
  await sleep(600);
  const cam = await ev(`const s = F.store.sets.filter((x) => x.exercise === "squat").sort((a, b) => a.order - b.order); const f = s[3];
    const rep = f.reportId ? await F.store.getReport(f.reportId) : null; const doc = q("#repFrame").contentDocument;
    return { n: s.length, reps: f.reps, units: F.app.result.units.length, score: f.score, avg: F.app.result.summary.scoreAvg, vel: f.bestVel, memo: f.memo, source: f.source, demo: f.demo,
      weight: f.weightKg, nextWeight: s[4]?.weightKg, nextDone: s[4]?.reps, report: !!rep?.result?.units?.length, timer: F.timer.running, left: Math.round(F.timer.remainingMs() / 1000),
      next: q('[data-act="next"] small', doc)?.textContent, active: F.record.activeId === s[4]?.id }`);
  check("camera_fills_row", cam.n === 5 && cam.reps === cam.units && cam.reps > 0 && Math.abs(cam.score - cam.avg) < 0.06 && cam.vel > 0 && cam.source === "demo" && cam.demo && cam.report, JSON.stringify(cam));
  check("camera_next_row_and_timer", cam.weight === 62.5 && cam.nextWeight === 62.5 && cam.nextDone == null && cam.active && cam.timer && cam.left > 100 && cam.left <= 120 && /5/.test(cam.next || ""), JSON.stringify(cam));
  await shot("06_report");
  if (withAssets) {
    await until(`q(".head-art img", q("#repFrame").contentDocument)?.naturalWidth > 0`, 4000);
    check("asset_image_in_report", await ev(`const im = q(".head-art img", q("#repFrame").contentDocument); return !!im && im.naturalWidth > 0 && im.getAttribute("src").endsWith("assets/body_parts/legs.png")`));
  }
  await ev(`q('[data-act="next"]', q("#repFrame").contentDocument).click(); await tick();`);
  await sleep(500);
  const after = await ev(`return { capture: q("#capture").hidden, record: !V("record").hidden, n: rows().length, reps4: q('[data-f="reps"]', rows()[3]).value, sc: q("[data-sc]", rows()[3]).textContent,
    scBtn: q("[data-sc]", rows()[3]).tagName, demoTag: !!q(".tags .badge", rows()[3]), active: rows()[4].classList.contains("active"), cta: q("[data-cta-set]").textContent, timer: q("#view-record .timer").classList.contains("running") }`);
  check("back_on_workout", after.capture && after.record && after.n === 5 && Number(after.reps4) === cam.reps && after.scBtn === "BUTTON" && after.demoTag && after.active && after.cta === "セット 5" && after.timer, JSON.stringify(after));
  await shot("07_workout_after_camera");
  await ev(`F.timer.reset(); q('[data-act="report"]', rows()[3]).click();`);
  await until(`q("#report").open`);
  await sleep(500);
  const stored = await ev(`const doc = q("#repFrame").contentDocument; const a = { acts: qa("[data-act]", doc).map((b) => b.dataset.act), title: q("h1", doc)?.textContent };
    q('[data-act="close"]', doc).click(); await tick(); a.closed = !q("#report").open; a.stay = !V("record").hidden && q("#capture").hidden; return a`);
  check("stored_report", stored.acts.includes("close") && !stored.acts.includes("next") && !stored.acts.includes("retake") && stored.closed && stored.stay, JSON.stringify(stored));

  // ---- isometric exercise: the hold time is logged instead of reps ------------
  await ev(`F.go("record", { exercise: "plank", date: null }); await tick(); await tick();`);
  await until(`rows().length === 1`);
  const isoHead = await ev(`return q("#view-record .sets-head").textContent`);
  await ev(`q('#view-record [data-act="camera"]').click(); await tick(); q("#btnDemo").click();`);
  check("isometric_demo_finished", await until(`q("#report").open`, 150000, 500));
  await sleep(600);
  const iso = await ev(`const s = F.store.sets.filter((x) => x.exercise === "plank").sort((a, b) => a.order - b.order)[0];
    const a = { reps: s.reps, hold: s.holdS, resHold: F.app.result.summary.holdS, score: s.score, report: !!s.reportId };
    q('[data-act="close"]', q("#repFrame").contentDocument).click(); await new Promise((r) => setTimeout(r, 500));
    a.value = q('[data-f="hold"]', rows()[0]).value; a.e1 = q("[data-e1]", rows()[0]).textContent; a.done = rows()[0].classList.contains("done"); a.n = rows().length;
    a.pr = q("[data-pr]").textContent; F.timer.reset(); return a`);
  check("isometric_hold_logged", isoHead.includes("秒") && iso.reps == null && iso.hold > 0 && iso.hold === Math.round(iso.resHold) && iso.report && Number(iso.value) === iso.hold
    && iso.e1 === "—" && iso.done && iso.n === 2, JSON.stringify(iso));

  // ---- a past day (for the history) + last record ---------------------------
  await ev(`const d = new Date(); d.setDate(d.getDate() - 7); const p = (n) => String(n).padStart(2, "0"); window.past = d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
    for (const [i, [w, r]] of [[55, 8], [55, 8], [55, 7]].entries()) await F.store.addSet({ exercise: "squat", date: past, order: i + 1, weightKg: w, reps: r, score: 84 + i }, { silent: true });
    await F.store.addSet({ exercise: "bench_press", date: past, order: 1, weightKg: 40, reps: 10 }, { silent: true });
    await F.store.addSet({ exercise: "plank", date: past, order: 1, holdS: 45 }, { silent: true });
    F.go("record", { exercise: "bench_press", date: null }); await tick(); await tick();`);
  await until(`rows().length === 1`);
  const last = await ev(`const a = { title: q("#view-record .last .ttl").textContent, rows: qa("#view-record .last .rows li").map((l) => l.textContent.trim()) };
    q('#view-record [data-act="copylast"]').click(); await tick(); await tick(); await tick();
    a.n = rows().length; a.w = q('[data-f="weight"]', rows()[0]).value; a.ph = q('[data-f="reps"]', rows()[0]).placeholder; a.done = rows()[0].classList.contains("done");
    q('[data-act="pick"]', rows()[0]).click(); await tick(); await tick(); a.reps = q('[data-f="reps"]', rows()[0]).value; a.done2 = rows()[0].classList.contains("done"); return a`);
  check("last_record_copy", last.title.includes("LAST RECORD") && last.rows.length === 1 && last.rows[0].includes("40 kg × 10") && last.n === 1 && last.w === "40" && last.ph === "10" && !last.done && last.reps === "10" && last.done2, JSON.stringify(last));
  await shot("08_last_record");

  // ---- history --------------------------------------------------------------
  await ev(`F.go("history", { exercise: "squat" }); await tick();`);
  const hist = await ev(`const a = { ex: q("#hEx").value, now: q("[data-trend-now]").textContent, chart: !!q("#view-history svg.chart .l"), dots: qa("#view-history svg.chart .d").length,
      legs: q('[data-week="legs"]').textContent, chest: q('[data-week="chest"]').textContent, sess: qa("#view-history .sess button").length, metrics: qa("#view-history [data-metric]").map((b) => b.textContent).join("|") };
    q('#view-history [data-metric="weight"]').click(); await tick(); a.weight = q("[data-trend-now]").textContent;
    q('#view-history [data-metric="volume"]').click(); await tick(); a.volume = q("[data-trend-now]").textContent;
    q('#view-history [data-metric="score"]').click(); await tick(); a.score = q("[data-trend-now]").textContent; return a`);
  // squat: last week 55x8 (e1RM 69.7) -> today 60x8 (76.0); assisted and demo sets do not count
  check("history_trend", hist.ex === "squat" && hist.now.startsWith("76") && hist.chart && hist.dots === 2 && hist.weight.startsWith("62.5") && hist.volume.startsWith("1,105") && hist.score.startsWith("85")
    && hist.metrics === "最大重量|推定1RM|総ボリューム|フォーム", JSON.stringify(hist));
  check("history_balance_sessions", hist.legs === "3" && hist.chest === "1" && hist.sess === 2, JSON.stringify(hist));
  await shot("09_history");
  await ev(`qa("#view-history .sess button")[0].click(); await tick();`);
  const day = await ev(`const a = { open: q("#sheet").open, title: q("#sheetTitle").textContent, cards: qa("#sheetBody .card").length, sets: qa("#sheetBody .dsets li").length, btn: qa("#sheetBody [data-report]").length };
    q("#sheetBody [data-report]").click(); return a`);
  await until(`q("#report").open`);
  await sleep(400);
  check("day_sheet_report", day.open && day.cards === 3 && day.sets === 6 && day.btn === 2 && await ev(`return q("#report").open && !!q("h1", q("#repFrame").contentDocument)`), JSON.stringify(day));
  await shot("10_day_report");
  await ev(`q('[data-act="close"]', q("#repFrame").contentDocument).click(); await tick(); q("#sheetClose").click(); await tick();`);

  // ---- home with data; persistence across a reload ---------------------------
  await ev(`tab("home"); await tick();`);
  const homeOf = `({ month: q("[data-month-days]").textContent, total: q("[data-total-days]").textContent, on: qa("#view-home .day.on").length, today: !!q("#view-home .day.today.on"),
    v7: q('[data-vol="7"]').textContent, v28: q('[data-vol="28"]').textContent, all: q('[data-vol="all"]').textContent, bars: qa("#view-home svg.chart .b").length, sets: F.store.sets.length })`;
  const home = await ev(`return ${homeOf}`);
  // today 60x8 + 62.5x5 x2 + bench 40x10 = 1505 kg; last week 55x23 + 40x10 = 1665 kg; the demo set adds nothing
  check("home_totals", home.total === "2" && home.today && home.v7.startsWith("1.5") && home.v28 === "3.17t" && home.all === "3.17t" && home.bars === 2, JSON.stringify(home));
  await shot("11_home");
  await ev(`qa("#view-home .day.on").at(-1).click(); await tick();`);
  check("calendar_day_sheet", await ev(`const ok = q("#sheet").open && qa("#sheetBody .dsets li").length > 0; q("#sheetClose").click(); return ok`));
  await open(base);
  const again = await ev(`return ${homeOf}`);
  check("persists_across_reload", JSON.stringify(again) === JSON.stringify(home), JSON.stringify(again));

  // ---- settings: backup -----------------------------------------------------
  await ev(`tab("settings"); await tick(); window.__dl = []; URL.createObjectURL = (b) => { window.__dl.push(b); return "blob:x"; }; HTMLAnchorElement.prototype.click = function () { window.__name = this.download; };`);
  await shot("12_settings");
  const exp = await ev(`q('#view-settings [data-act="export"]').click(); await new Promise((r) => setTimeout(r, 300)); const json = JSON.parse(await __dl.at(-1).text()); const jname = __name;
    q('#view-settings [data-act="csv"]').click(); await tick(); const csv = await __dl.at(-1).text(); const b3 = [...new Uint8Array(await __dl.at(-1).arrayBuffer()).slice(0, 3)].join(",");
    window.__backup = JSON.stringify(json);
    return { app: json.app, sets: json.sets.length, reports: json.reports.length, kv: json.kv.map((r) => r.key).join(","), jname, cname: __name,
      lines: csv.trim().split("\\r\\n").length, head: csv.split("\\r\\n")[0].slice(0, 40), bom: b3 === "239,187,191", count: q("[data-count-sets]").textContent }`);
  check("export_json_csv", exp.app === "formlens" && exp.sets === again.sets && exp.reports === 2 && exp.kv === "settings" && /^formlens_backup_\d{8}_\d{4}\.json$/.test(exp.jname)
    && /\.csv$/.test(exp.cname) && exp.bom && exp.head.includes("date,exercise_id") && exp.lines === 1 + Number(exp.count) + 2, JSON.stringify(exp));
  // wipe everything, then restore the file through the import dialog
  const backupFile = join(profile, "backup.json");
  writeFileSync(backupFile, await ev(`return window.__backup`));
  await ev(`q('#view-settings [data-act="clear"]').click(); await tick(); q("#sheetBody [data-yes]").click(); await new Promise((r) => setTimeout(r, 400));`);
  check("clear_all", await ev(`return F.store.sets.length === 0 && q("[data-count-sets]").textContent === "0"`));
  const { root } = await send("DOM.getDocument", {});
  const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: "#view-settings [data-import]" });
  await send("DOM.setFileInputFiles", { nodeId, files: [backupFile] });
  await until(`q("#sheet").open && q('#sheetBody [data-mode="replace"]')`);
  await ev(`q('#sheetBody [data-mode="replace"]').click(); await new Promise((r) => setTimeout(r, 600));`);
  await open(base);
  const restored = await ev(`const s = F.store.sets.find((x) => x.reportId); return { home: ${homeOf}, report: !!(await F.store.getReport(s.reportId))?.result, unit: F.settings.unit, timerSec: F.settings.timerSec }`);
  check("import_restores", JSON.stringify(restored.home) === JSON.stringify(home) && restored.report && restored.timerSec === 120, JSON.stringify(restored));

  // ---- offline shell: the service worker precached the entire app --------------------
  const sw = await ev(`if (!("serviceWorker" in navigator)) return { skip: true }; const reg = await navigator.serviceWorker.ready; const keys = await caches.keys();
    const c = await caches.open(keys.find((k) => k.startsWith("formlens-shell-"))); const urls = (await c.keys()).map((r) => new URL(r.url).pathname);
    return { active: !!reg.active, n: urls.length, has: ["/js/ui/record.js", "/js/ui/guide.js", "/js/data/guide.js", "/js/data/store.js", "/js/capture.js", "/js/engine/context.js", "/js/exercises/legs_squat.js",
      "/assets/icons/icon-192.png", "/assets/anatomy/manifest.json"].every((u) => urls.some((x) => x.endsWith(u))) }`);
  check("service_worker_precache", sw.skip || (sw.active && sw.has && sw.n >= 75), JSON.stringify(sw));
  // ---- true offline reload (Network disconnected via CDP) ----------------------------
  if (sw.skip) {
    check("offline_reload", true);
  } else {
    offlineMode = true;
    await send("Network.emulateNetworkConditions", { offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0 });
    try {
      await open(base);
      const off = await ev(`F.go("record", { exercise: null }); await tick(); return { sets: F.store.sets.length, pills: qa("#view-record .pill").length, rows: qa("#view-record .exrow").length }`);
      check("offline_reload", off.sets === home.sets && off.pills === 7 && off.rows === 36, JSON.stringify(off));
    } finally {
      await send("Network.emulateNetworkConditions", { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1 });
      offlineMode = false;
    }
  }
  // ---- ?demo=<exercise>: opens that workout and starts its demo set --------------
  await open(`${base}?demo=curl`);
  const link = await until(`F.app.session && !q("#capture").hidden && F.record.exercise === "curl" && !V("record").hidden && q("#exChip").textContent.includes("セット 1")`, 15000);
  check("demo_link", link);
  check("no_page_errors", errors.length === 0, errors.join(" | "));
} catch (e) {
  failed.push(`aborted: ${e.message}`);
} finally {
  try { ws?.close(); } catch (e) { /* already closed */ }
  proc.kill();
  await sleep(400);
  try { rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 }); } catch (e) { /* Chrome still holds a file */ }
}
console.log(JSON.stringify({ ok: failed.length === 0, failed, checks, errors }, null, 1));
process.exit(failed.length ? 1 : 0);
