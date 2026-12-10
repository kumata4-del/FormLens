// Exercise detail sheet, black like the anatomy artwork: exercise name + close
// button, the form-guide viewer (start <-> peak cross-fade, 1.5 s per pose, pause
// and < > arrows; a hold is one still picture), the target muscles, a collapsible HOW TO (form points,
// breathing, common mistakes) and the button that opens the workout screen.
// The pictures come from scripts/generate_anatomy_nb3.py; without them the
// exercise's pictogram is shown instead.
import { esc, EX, CAMERA_JA, sheet } from "../core.js";
import { PoseCycle, POSE_PERIOD_MS, guidePoses, poseLabel } from "../data/guide.js";
import { anatomyFrames, dropAsset, exerciseArt } from "./art.js";

let howToOpen = false;        // the HOW TO stays as it was left
let stopViewer = () => {};

const svg = (d, extra = "") => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"${extra}/></svg>`;
const ICON = {
  prev: svg("M14.5 5.5 8 12l6.5 6.5"),
  next: svg("M9.5 5.5 16 12l-6.5 6.5"),
  pause: svg("M9 6v12M15 6v12"),
  play: `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l11-6.5z" fill="currentColor"/></svg>`,
  chev: svg("M6.5 9.5 12 15l5.5-5.5"),
};

function viewerHTML(ex, frames) {
  if (!frames.length) {
    return `<div class="vstage none"><span class="vfall">${exerciseArt(ex.key)}</span><small>解剖イラストはまだ生成されていません</small></div>`;
  }
  const many = frames.length > 1;
  return `<div class="vstage">
      ${frames.map((f, i) => `<img class="fr${i === 0 ? " on" : ""}" data-anat="${f.id}" src="${f.src}" alt="${esc(ex.nameJa)} ${poseLabel(f.pose, ex).ja}" decoding="async">`).join("")}
      <span class="vpose" data-pose></span>
      ${many ? `<button class="vnav prev" type="button" data-v="prev" aria-label="前の姿勢">${ICON.prev}</button>
      <button class="vnav next" type="button" data-v="next" aria-label="次の姿勢">${ICON.next}</button>` : ""}
    </div>
    ${many ? `<div class="vbar"><button class="vplay" type="button" data-v="toggle"></button>
      <span class="vdots" aria-hidden="true">${frames.map(() => "<i></i>").join("")}</span>
      <span class="vhint">${POSE_PERIOD_MS / 1000} 秒ごとに切替</span></div>` : ""}`;
}

/** start <-> peak viewer inside `el`. Returns a function that stops its timer. */
function mountViewer(el, ex) {
  let timer = 0, cycle = null, frames = [];
  const stop = () => { clearInterval(timer); timer = 0; };
  const paint = () => {
    const i = cycle ? cycle.index : 0, label = poseLabel(frames[i].pose, ex);
    el.querySelectorAll("img.fr").forEach((im, k) => im.classList.toggle("on", k === i));
    el.querySelectorAll(".vdots i").forEach((d, k) => d.classList.toggle("on", k === i));
    const pose = el.querySelector("[data-pose]");
    pose.innerHTML = `<b>${label.en}</b>${label.ja}`;
    pose.classList.toggle("peak", frames[i].pose === "peak");
    const btn = el.querySelector('[data-v="toggle"]');
    if (btn) {
      btn.innerHTML = cycle.playing ? ICON.pause : ICON.play;
      btn.setAttribute("aria-label", cycle.playing ? "一時停止" : "再生");
    }
  };
  const render = () => {
    stop();
    frames = anatomyFrames(ex.key, guidePoses(ex));
    cycle = null;
    el.innerHTML = viewerHTML(ex, frames);
    if (!frames.length) return;
    // a listed picture that does not load: carry on with what is left
    for (const im of el.querySelectorAll("img.fr")) im.addEventListener("error", () => { dropAsset(im.dataset.anat); render(); }, { once: true });
    if (frames.length > 1) {
      cycle = new PoseCycle(frames.length, { playing: !matchMedia("(prefers-reduced-motion: reduce)").matches, now: performance.now() });
      timer = setInterval(() => { if (!document.hidden && cycle.tick(performance.now())) paint(); }, 100);
    }
    paint();
  };
  el.onclick = (ev) => {
    const b = ev.target.closest("[data-v]");
    if (!b || !cycle) return;
    if (b.dataset.v === "toggle") cycle.toggle(performance.now());
    else cycle.step(b.dataset.v === "next" ? 1 : -1);
    paint();
  };
  render();
  return stop;
}

function howToHTML(h) {
  if (!h) return "";
  const li = (t) => `<li>${esc(t)}</li>`;
  return `<details class="howto"${howToOpen ? " open" : ""}>
    <summary><b>HOW TO</b><span>フォームのポイント・呼吸・NG例</span>${ICON.chev}</summary>
    <div class="howto-in">
      <h3>フォームのポイント</h3><ol>${h.points.map(li).join("")}</ol>
      <h3>呼吸</h3><p>${esc(h.breathing)}</p>
      <h3 class="ng">NG例</h3><ul>${h.ng.map(li).join("")}</ul>
    </div></details>`;
}

/** Open the detail sheet of an exercise. onRecord(key): shows the button
 *  「この種目を記録・撮影する」 and is called when it is pressed. */
export function openGuide(key, { onRecord = null } = {}) {
  const ex = EX.get(key);
  if (!ex) return null;
  stopViewer();
  const body = sheet.open(ex.nameJa, `
    <div class="viewer" data-viewer></div>
    <div class="gmeta"><span class="glabel">TARGET</span>${ex.musclesJa.map((m) => `<span class="mchip">${esc(m)}</span>`).join("")}</div>
    <p class="gcam">${esc(ex.bodyPartJa)}・推奨カメラアングル ${esc(ex.cameraAngle.map((c) => CAMERA_JA[c] || c).join(" / "))}${ex.mode === "isometric" ? "・保持種目" : ""}</p>
    ${howToHTML(ex.howTo)}
    ${onRecord ? `<div class="gfoot"><button class="primary" type="button" data-act="record">この種目を記録・撮影する</button></div>` : ""}`,
  { dark: true, onClose: () => { stopViewer(); stopViewer = () => {}; } });
  stopViewer = mountViewer(body.querySelector("[data-viewer]"), ex);
  body.querySelector("details.howto")?.addEventListener("toggle", (ev) => { howToOpen = ev.target.open; });
  body.querySelector('[data-act="record"]')?.addEventListener("click", () => { sheet.close(); onRecord(key); });
  return body;
}
