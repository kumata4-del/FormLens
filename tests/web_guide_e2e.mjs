// The PC page (formlens/web/static/index.html) in a headless Chrome: the exercise
// list with round thumbnails, search + body-part pills, and the black exercise
// guide (start <-> peak viewer, HOW TO, select button).
//   node tests/web_guide_e2e.mjs <base url> <chrome> [screenshot dir]
//     -> JSON { ok, failed: [...], checks: {name: bool}, errors: [...] }
// The server is expected to have these anatomy pictures: squat (start, peak,
// thumbnail), bench_press (start only) - nothing else.
// Run by tests/test_web_guide.py (which starts the FastAPI app on a local port).
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [base, chrome, outArg] = process.argv.slice(2);
const outDir = outArg && outArg !== "-" ? outArg : "";
if (!base || !chrome) { console.error("usage: web_guide_e2e.mjs <base url> <chrome> [screenshot dir]"); process.exit(2); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const profile = mkdtempSync(join(tmpdir(), "formlens-e2e-"));
if (outDir) mkdirSync(outDir, { recursive: true });

const proc = spawn(chrome, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
  "--no-default-browser-check", "--disable-gpu", "--mute-audio", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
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
  const pending = new Map();
  ws.addEventListener("message", (m) => {
    const d = JSON.parse(m.data);
    if (d.id && pending.has(d.id)) { pending.get(d.id)(d.result ?? { error: d.error }); pending.delete(d.id); }
    if (d.method === "Runtime.exceptionThrown") errors.push(String(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text).slice(0, 400));
    if (d.method === "Log.entryAdded" && d.params.entry.level === "error") {
      const e = d.params.entry;
      if (/\/favicon\.ico$/.test(e.url || "")) return;            // the page has no icon
      errors.push(`${e.text} ${e.url || ""}`.slice(0, 300));
    }
  });
  const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const ev = async (expr) => {
    const r = await send("Runtime.evaluate", { expression: `(async () => { ${expr} })()`, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(`page: ${r.exceptionDetails.exception?.description || r.exceptionDetails.text}\n  in: ${expr.slice(0, 200)}`);
    return r.result?.value;
  };
  const until = async (expr, ms = 8000, step = 100) => {
    for (const t0 = Date.now(); Date.now() - t0 < ms; await sleep(step)) if (await ev(`return !!(${expr})`)) return true;
    return false;
  };
  const shot = async (name) => {
    if (!outDir) return;
    await sleep(250);
    const r = await send("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(outDir, `${name}.png`), Buffer.from(r.data, "base64"));
  };
  const viewport = (width, height) => send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
  const HELPERS = `
    window.q = (s, r = document) => r.querySelector(s);
    window.qa = (s, r = document) => [...r.querySelectorAll(s)];
    window.tick = () => new Promise((r) => requestAnimationFrame(() => setTimeout(r, 30)));
    window.wait = (ms) => new Promise((r) => setTimeout(r, ms));
    window.rowKeys = () => qa("#exlist button").map((b) => b.dataset.k);
    window.ask = async (v) => { const i = q("#exq"); i.value = v; i.dispatchEvent(new Event("input", { bubbles: true })); await tick(); return rowKeys(); };
    window.frameAt = () => qa("#gviewer img.fr").findIndex((im) => im.classList.contains("on"));
  `;

  await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable");
  await viewport(1280, 900);
  await send("Page.navigate", { url: base });
  const ready = await until(`document.readyState === "complete" && typeof exercises !== "undefined" && exercises.length === 36 && anatomy.size === 5`, 15000);
  await ev(HELPERS);
  check("page_ready", ready, JSON.stringify(await ev(`return { n: typeof exercises === "undefined" ? -1 : exercises.length, pictures: typeof anatomy === "undefined" ? -1 : anatomy.size }`)));

  // ---- list: round thumbnails, pills, search ------------------------------------
  await ev(`q('#mode [data-v="manual"]').click(); await tick();`);
  await until(`q('#exlist button[data-k="squat"] .thumb img')?.naturalWidth > 0`);
  const list = await ev(`const src = (k) => q('#exlist button[data-k="' + k + '"] .thumb img')?.getAttribute("src") || "", cs = getComputedStyle(q("#exlist .thumb"));
    return { pills: qa("#parts button").map((b) => b.textContent.trim()).join("|"), on: qa("#parts button.on").map((b) => b.dataset.p).join(), rows: rowKeys().length, groups: qa("#exlist h3").length,
      thumbs: qa("#exlist .thumb > img, #exlist .thumb > svg").length, muscles: qa("#exlist .mus").filter((m) => m.textContent.trim()).length, round: cs.borderRadius, bg: cs.backgroundColor,
      squat: src("squat"), loaded: q('#exlist button[data-k="squat"] .thumb img').naturalWidth > 0, bench: src("bench_press"), none: !!q('#exlist button[data-k="lunge"] .thumb svg') && !src("lunge"),
      first: q('#exlist button[data-k="squat"] b').textContent + "/" + q('#exlist button[data-k="squat"] .mus').textContent, dialog: q("#guide").open }`);
  check("list_thumbnails_and_pills", list.pills === "All|脚|胸|背中|肩|腕|体幹" && list.on === "all" && list.rows === 36 && list.groups === 6 && list.thumbs === 36 && list.muscles === 36
    && list.round === "50%" && list.bg === "rgb(11, 13, 18)" && list.squat === "/assets/anatomy/thumb/squat.png" && list.loaded && list.bench === "/assets/anatomy/bench_press_start.png"
    && list.none && list.first === "スクワット/大腿四頭筋・大臀筋" && !list.dialog, JSON.stringify(list));
  await shot("pc_01_list");
  const find = await ev(`const a = { kana: await ask("すくわっと"), muscle: (await ask("大胸筋")).length, en: await ask("curl"), none: (await ask("zzz")).length, note: q("#exlist .none")?.textContent || "" };
    await ask(""); q('#parts [data-p="chest"]').click(); await tick(); a.chest = rowKeys().length; a.chestOnly = rowKeys().every((k) => exercises.find((e) => e.key === k).body_part === "chest");
    a.everywhere = await ask("スクワット"); await ask(""); q('#parts [data-p="all"]').click(); await tick(); a.all = rowKeys().length; return a`);
  check("list_search", find.kana.join() === "squat,bulgarian_squat" && find.muscle === 7 && find.en.join() === "curl,hammer_curl,incline_curl" && find.none === 0 && find.note.includes("該当する種目がありません")
    && find.chest === 7 && find.chestOnly && find.everywhere.join() === "squat,bulgarian_squat" && find.all === 36, JSON.stringify(find));

  // ---- a click on a row opens the black guide --------------------------------------
  await ev(`q('#exlist button[data-k="bench_press"]').click(); await tick();`);
  const one = await ev(`return { open: q("#guide").open, title: q("#gtitle").textContent, frames: qa("#gviewer img.fr").length, controls: qa("#gviewer .vnav, #gviewer .vbar").length, pose: q("#gviewer [data-pose]").textContent,
    btn: q("#gpick").textContent, selected }`);
  await ev(`q("#gclose").click(); await tick(); q('#exlist button[data-k="lunge"]').click(); await tick();`);
  const bare = await ev(`const a = { open: q("#guide").open, title: q("#gtitle").textContent, frames: qa("#gviewer img.fr").length, none: !!q("#gviewer .vstage.none svg"), note: q("#gviewer small")?.textContent || "" };
    q("#guide").dispatchEvent(new MouseEvent("click", { bubbles: true })); await tick(); a.backdropCloses = !q("#guide").open; return a`);
  check("guide_frames_fallback", one.open && one.title === "バーベルベンチプレス" && one.frames === 1 && one.controls === 0 && one.pose === "START開始姿勢" && one.btn === "この種目を選択する" && one.selected === "squat"
    && bare.open && bare.title === "ランジ" && bare.frames === 0 && bare.none && bare.note.includes("まだ生成されていません") && bare.backdropCloses, JSON.stringify({ one, bare }));

  // a hold (isometric exercise): its hold picture alone, no arrows, no play bar, nothing switches
  await ev(`q('#exlist button[data-k="plank"]').click(); await tick();`);
  const hold = await ev(`const f = () => qa("#gviewer img.fr"); const a = { open: q("#guide").open, title: q("#gtitle").textContent, src: f().map((im) => im.getAttribute("src")).join("|"),
    alt: f().map((im) => im.alt).join("|"), controls: qa("#gviewer .vnav, #gviewer .vbar").length, pose: q("#gviewer [data-pose]").textContent, peak: q("#gviewer [data-pose]").classList.contains("peak") };
    await wait(1900); a.still = f().length === 1 && f()[0].classList.contains("on") && q("#gviewer [data-pose]").textContent === a.pose;
    q("#gclose").click(); await tick(); a.closed = !q("#guide").open; return a`);
  check("guide_hold_is_one_still_picture", hold.open && hold.title === "プランク" && hold.src === "/assets/anatomy/plank_peak.png" && hold.alt === "プランク 保持姿勢" && hold.controls === 0
    && hold.pose === "HOLD保持姿勢" && hold.peak && hold.still && hold.closed, JSON.stringify(hold));

  await ev(`window.__g0 = performance.now(); q('#exlist button[data-k="squat"]').click(); await tick();`);
  const sh = await ev(`const d = q("#guide"), r = d.getBoundingClientRect(); return { open: d.open, bg: getComputedStyle(d).backgroundColor, title: q("#gtitle").textContent, weight: getComputedStyle(q("#gtitle")).fontWeight,
    close: q("#gclose").getAttribute("aria-label") + q("#gclose").textContent, muscles: qa("#gmeta .mchip").map((m) => m.textContent).join("・"), cam: q("#gcam").textContent, howTo: q("#ghow summary b").textContent,
    howToOpen: q("#ghow").open, btn: q("#gpick").textContent, centred: Math.abs((r.left + r.right) / 2 - document.documentElement.clientWidth / 2) < 2 && r.width <= 520 }`);
  check("guide_dialog", sh.open && sh.bg === "rgb(11, 13, 18)" && sh.title === "スクワット" && Number(sh.weight) >= 800 && sh.close === "閉じる×" && sh.muscles === "大腿四頭筋・大臀筋" && sh.cam.includes("推奨カメラアングル")
    && sh.howTo === "HOW TO" && sh.howToOpen === false && sh.btn === "この種目を選択中（閉じる）" && sh.centred, JSON.stringify(sh));

  // form-guide viewer: start <-> peak cross-fade about every 1.5 s, pause, < > by hand (also the arrow keys)
  const v0 = await ev(`const f = qa("#gviewer img.fr"); return { on: f.map((im) => im.classList.contains("on")).join(), src: f.map((im) => im.getAttribute("src")).join("|"), alts: f.map((im) => im.alt).join("|"),
    pose: q("#gviewer [data-pose]").textContent, nav: qa("#gviewer .vnav").map((n) => n.getAttribute("aria-label")).join("|"), toggle: q('#gviewer [data-v="toggle"]').getAttribute("aria-label"),
    fade: getComputedStyle(f[0]).transitionProperty + " " + getComputedStyle(f[0]).transitionDuration, stacked: getComputedStyle(f[0]).position, hint: q("#gviewer .vhint").textContent }`);
  const flipMs = await ev(`while (frameAt() !== 1 && performance.now() - __g0 < 5000) await wait(20); return Math.round(performance.now() - __g0)`);
  await shot("pc_02_guide");
  const v1 = await ev(`const a = { pose: q("#gviewer [data-pose]").textContent, peak: q("#gviewer [data-pose]").classList.contains("peak"), dots: qa("#gviewer .vdots i").map((d) => d.classList.contains("on")).join(), one: qa("#gviewer img.fr.on").length };
    const toggle = () => q('#gviewer [data-v="toggle"]');
    toggle().click(); await tick(); a.paused = toggle().getAttribute("aria-label"); const held = frameAt(); await wait(1900); a.held = frameAt() === held;
    q('#gviewer [data-v="next"]').click(); await tick(); a.next = frameAt(); q('#gviewer [data-v="next"]').click(); await tick(); a.wrap = frameAt(); q('#gviewer [data-v="prev"]').click(); await tick(); a.prev = frameAt();
    q("#guide").dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true })); await tick(); a.key = frameAt();
    await wait(1900); a.manualStays = frameAt() === a.key; toggle().click(); await tick(); a.playing = toggle().getAttribute("aria-label"); const from = frameAt(); await wait(1900); a.resumed = frameAt() !== from; return a`);
  check("guide_viewer", v0.on === "true,false" && v0.src === "/assets/anatomy/squat_start.png|/assets/anatomy/squat_peak.png" && v0.alts === "スクワット 開始姿勢|スクワット ボトム姿勢" && v0.pose === "START開始姿勢"
    && v0.nav === "前の姿勢|次の姿勢" && v0.toggle === "一時停止" && v0.fade.startsWith("opacity 0.4") && v0.stacked === "absolute" && v0.hint.includes("1.5 秒") && flipMs >= 1400 && flipMs <= 2400
    && v1.pose === "BOTTOMボトム姿勢" && v1.peak && v1.dots === "false,true" && v1.one === 1 && v1.paused === "再生" && v1.held && v1.next === 0 && v1.wrap === 1 && v1.prev === 0 && v1.key === 1
    && v1.manualStays && v1.playing === "一時停止" && v1.resumed, JSON.stringify({ v0, flipMs, v1 }));

  // HOW TO folds out and stays as it was left for the next exercise
  const how = await ev(`const d = q("#ghow"); q("summary", d).click(); await tick(); const a = { open: d.open, heads: qa("h3", d).map((h) => h.textContent).join("|"), points: qa("ol li", d).length, ng: qa("ul li", d).length,
    breathing: q("p", d).textContent, first: q("ol li", d).textContent }; return a`);
  await shot("pc_03_guide_how_to");
  check("guide_how_to", how.open && how.heads === "フォームのポイント|呼吸|NG例" && how.points === 3 && how.ng === 3 && how.breathing.includes("吸") && how.first.includes("ミッドフット"), JSON.stringify(how));

  // the button selects the exercise for the analysis and closes the guide
  await ev(`q("#gclose").click(); await tick(); q('#exlist button[data-k="curl"]').click(); await tick();`);
  const pick = await ev(`const a = { title: q("#gtitle").textContent, kept: q("#ghow").open, pose: "", btn: q("#gpick").textContent, before: selected }; q("#gpick").click(); await tick();
    a.closed = !q("#guide").open; a.selected = selected; a.on = qa("#exlist button.on").map((b) => b.dataset.k).join(); a.current = q('#exlist button[data-k="curl"]').getAttribute("aria-current"); a.hint = q("#exhint").textContent; a.mode = mode; return a`);
  check("guide_selects_exercise", pick.title === "バーベル/ダンベルカール" && pick.kept && pick.btn === "この種目を選択する" && pick.before === "squat" && pick.closed && pick.selected === "curl" && pick.on === "curl"
    && pick.current === "true" && pick.hint.includes("選択中: バーベル/ダンベルカール") && pick.mode === "manual", JSON.stringify(pick));

  // narrow window: the guide becomes a bottom sheet
  await viewport(390, 844);
  await ev(`await tick(); q('#exlist button[data-k="squat"]').click(); await tick();`);
  const narrow = await ev(`const r = q("#guide").getBoundingClientRect(); return { left: Math.round(r.left), width: Math.round(r.width), bottom: Math.round(r.bottom), vw: document.documentElement.clientWidth, vh: innerHeight, scroll: document.documentElement.scrollWidth <= innerWidth }`);
  await shot("pc_04_guide_narrow");
  check("guide_bottom_sheet_when_narrow", narrow.left === 0 && narrow.width === narrow.vw && narrow.bottom === narrow.vh && narrow.scroll, JSON.stringify(narrow));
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
