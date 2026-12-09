// Inline-SVG artwork (pure strings, no DOM): the fallback of every generated
// image under mobile/assets/, so nothing is ever a broken picture.
//   exercise icon   -> stick-figure pictogram of the exercise's key pose
//   body-part map   -> body silhouette with the trained region highlighted
//   UI illustration -> empty report / camera ready
import { PICTOGRAMS } from "./pictograms.generated.js";

const TEAL = "var(--teal, #14B8A6)", INK = "var(--ink, #E2E8F0)", AMBER = "var(--amber, #F59E0B)";

/** stick figure of one exercise (viewBox 0 0 100 100) */
export function pictogramSVG(key, cls = "art") {
  const p = PICTOGRAMS[key];
  if (!p) return `<svg class="${cls}" viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="30" fill="none" stroke="${INK}" stroke-width="4" opacity=".4"/></svg>`;
  const line = (pts) => `<polyline points="${pts.join(" ")}"/>`;
  return `<svg class="${cls}" viewBox="0 0 100 100" aria-hidden="true">`
    + `<g fill="none" stroke="${INK}" stroke-width="5.5" stroke-linecap="round" stroke-linejoin="round">`
    + (p.b.length ? `<g opacity=".32">${p.b.map(line).join("")}</g>` : "")
    + p.a.map(line).join("")
    + `</g><circle cx="${p.h[0]}" cy="${p.h[1]}" r="${p.h[2]}" fill="${INK}"/>`
    + p.w.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="5" fill="${TEAL}"/>`).join("")
    + `</svg>`;
}

// highlighted regions of the body map (viewBox 0 0 100 150, front view; "back" is the rear view)
const REGIONS = {
  legs: `<path d="M43 82 41 110M57 82 59 110" stroke-width="12"/><path d="M41 117 41 141M59 117 59 141" stroke-width="9" opacity=".7"/>`,
  chest: `<path d="M37 34Q43 31 49 33V46Q42 51 37 45ZM63 34Q57 31 51 33V46Q58 51 63 45Z" fill="${TEAL}" stroke="none"/>`,
  back: `<path d="M35 32H65L59 60Q50 66 41 60Z" fill="${TEAL}" stroke="none"/><path d="M44 66H56V76H44Z" fill="${TEAL}" stroke="none" opacity=".65"/>`,
  shoulders: `<circle cx="31" cy="34" r="7" fill="${TEAL}" stroke="none"/><circle cx="69" cy="34" r="7" fill="${TEAL}" stroke="none"/>`,
  arms: `<path d="M29 39 25 58M71 39 75 58" stroke-width="9"/><path d="M24 63 22 82M76 63 78 82" stroke-width="7" opacity=".7"/>`,
  core: `<path d="M42 50H58V75Q50 79 42 75Z" fill="${TEAL}" stroke="none"/>`,
};
/** body silhouette with one of the six body parts highlighted */
export function bodyMapSVG(part, cls = "art") {
  const base = `<g opacity=".24"><circle cx="50" cy="14" r="9" fill="${INK}" stroke="none"/>`
    + `<path d="M35 30Q50 26 65 30L61 76Q50 80 39 76Z" fill="${INK}" stroke="none"/>`
    + `<path d="M30 35 25 58 22 82M70 35 75 58 78 82" stroke-width="8"/>`
    + `<path d="M43 80 41 112 41 142M57 80 59 112 59 142" stroke-width="10"/></g>`;
  const marks = part === "back" ? `<path d="M50 30V76" stroke="var(--bg, #0A0E14)" stroke-width="1.6" opacity=".7"/>`
    : part === "core" ? `<path d="M42 58H58M42 66H58M50 50V77" stroke="var(--bg, #0A0E14)" stroke-width="1.4" opacity=".7"/>` : "";
  return `<svg class="${cls}" viewBox="0 0 100 150" aria-hidden="true"><g fill="none" stroke="${INK}" stroke-linecap="round" stroke-linejoin="round">${base}`
    + `<g stroke="${TEAL}">${REGIONS[part] || ""}</g>${marks}</g></svg>`;
}

const UI = {
  // no reps detected: a camera frame around a figure that is cut off
  "empty-report": `<svg class="CLS" viewBox="0 0 120 120" aria-hidden="true"><g fill="none" stroke-linecap="round" stroke-linejoin="round">`
    + `<path d="M22 40V26H36M84 26H98V40M98 80V94H84M36 94H22V80" stroke="${INK}" stroke-width="4" opacity=".55"/>`
    + `<circle cx="60" cy="47" r="8" fill="${INK}" stroke="none" opacity=".8"/><path d="M60 57V78M60 63 47 71M60 63 73 71M60 78 51 94M60 78 69 94" stroke="${INK}" stroke-width="5" opacity=".8"/>`
    + `<circle cx="88" cy="88" r="15" fill="var(--bg, #0A0E14)" stroke="${AMBER}" stroke-width="4"/><path d="M88 80V90M88 95.5V96" stroke="${AMBER}" stroke-width="4"/></g></svg>`,
  // camera standing by: phone on a tripod, figure in frame
  "camera-ready": `<svg class="CLS" viewBox="0 0 120 120" aria-hidden="true"><g fill="none" stroke-linecap="round" stroke-linejoin="round">`
    + `<rect x="16" y="30" width="30" height="48" rx="6" stroke="${INK}" stroke-width="4"/><circle cx="31" cy="54" r="7" stroke="${TEAL}" stroke-width="4"/>`
    + `<path d="M31 78V88M31 88 20 106M31 88 42 106M31 88V106" stroke="${INK}" stroke-width="4" opacity=".6"/>`
    + `<path d="M50 44 64 38M50 64 64 70" stroke="${TEAL}" stroke-width="3" stroke-dasharray="1 7" opacity=".9"/>`
    + `<circle cx="88" cy="36" r="8" fill="${INK}" stroke="none"/><path d="M88 46V72M88 52 76 62M88 52 100 62M88 72 79 100M88 72 97 100" stroke="${INK}" stroke-width="5"/>`
    + `<path d="M70 106H106" stroke="${INK}" stroke-width="3" opacity=".35"/></g></svg>`,
};
export const uiSVG = (name, cls = "art") => (UI[name] || "").replace("CLS", cls);
