// Artwork with a guaranteed fallback. Generated images (scripts/generate_assets_nb3.py)
// live under assets/ and are listed in assets/manifest.json; anything that is not
// there - or fails to load - is drawn as inline SVG (ui/svgart.js).
//   assets/exercises/<exercise id>.png    36 transparent exercise icons
//   assets/body_parts/<body part>.png      6 muscle-highlight maps
//   assets/ui/empty-report.png, camera-ready.png
import { pictogramSVG, bodyMapSVG, uiSVG } from "./svgart.js";

export const ASSET_BASE = "assets/";
const have = new Set();           // "exercises/squat", "body_parts/legs", "ui/empty-report"

/** read the list of generated images once (no manifest = no images, no failed requests) */
export async function loadAssets(base = ASSET_BASE) {
  try {
    const r = await fetch(`${base}manifest.json`, { cache: "no-cache" });
    if (!r.ok) return 0;
    const m = await r.json();
    for (const f of Array.isArray(m.files) ? m.files : []) if (typeof f === "string" && /^[\w\-/]+\.png$/.test(f)) have.add(f.slice(0, -4));
  } catch (e) { /* offline before the first visit, or nothing generated yet */ }
  return have.size;
}
export const hasAsset = (id) => have.has(id);
export const assetURL = (id) => `${ASSET_BASE}${id}.png`;

function fallback(id, cls) {
  const [kind, name] = id.split("/");
  return kind === "exercises" ? pictogramSVG(name, cls) : kind === "body_parts" ? bodyMapSVG(name, cls) : uiSVG(name, cls);
}
/** <img> of a generated asset, or its SVG fallback */
export function art(id, cls = "art") {
  return have.has(id) ? `<img class="${cls}" src="${assetURL(id)}" alt="" decoding="async" loading="lazy" data-art="${id}">` : fallback(id, cls);
}
export const exerciseArt = (key, cls) => art(`exercises/${key}`, cls);
export const partArt = (part, cls) => art(`body_parts/${part}`, cls);
export const uiArt = (name, cls) => art(`ui/${name}`, cls);

// a listed image that fails to load (deleted file, offline and not cached) falls back too
if (typeof document !== "undefined") {
  document.addEventListener("error", (ev) => {
    const im = ev.target;
    if (im?.tagName !== "IMG" || !im.dataset.art) return;
    have.delete(im.dataset.art);
    im.outerHTML = fallback(im.dataset.art, im.className);
  }, true);
}
