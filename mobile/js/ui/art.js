// Artwork with a guaranteed fallback. Generated images live under assets/ and are
// listed in a manifest; anything that is not there - or fails to load - is drawn
// as inline SVG (ui/svgart.js).
//   scripts/generate_assets_nb3.py   -> assets/manifest.json
//     assets/exercises/<exercise id>.png    36 transparent exercise icons
//     assets/body_parts/<body part>.png      6 muscle-highlight maps
//     assets/ui/empty-report.png, camera-ready.png
//   scripts/generate_anatomy_nb3.py  -> assets/anatomy/manifest.json
//     assets/anatomy/<exercise id>_start.png, _peak.png   form guide (black, grey muscle model, red target muscles; a hold has only _peak)
//     assets/anatomy/thumb/<exercise id>.png              small copy for the round list thumbnail
import { pictogramSVG, bodyMapSVG, uiSVG } from "./svgart.js";

export const ASSET_BASE = "assets/";
const have = new Set();           // "exercises/squat", "body_parts/legs", "ui/empty-report", "anatomy/squat_start", "anatomy/thumb/squat"

async function readManifest(url, prefix) {
  try {
    const r = await fetch(url, { cache: "no-cache" });
    if (!r.ok) return;
    const m = await r.json();
    for (const f of Array.isArray(m.files) ? m.files : []) if (typeof f === "string" && /^[\w\-/]+\.png$/.test(f)) have.add(prefix + f.slice(0, -4));
  } catch (e) { /* offline before the first visit, or nothing generated yet */ }
}
/** read the lists of generated images once (no manifest = no images, no failed requests) */
export async function loadAssets(base = ASSET_BASE) {
  await Promise.all([readManifest(`${base}manifest.json`, ""), readManifest(`${base}anatomy/manifest.json`, "anatomy/")]);
  return have.size;
}
export const hasAsset = (id) => have.has(id);
export const assetURL = (id) => `${ASSET_BASE}${id}.png`;
/** an image that turned out to be missing: do not offer it again */
export const dropAsset = (id) => have.delete(id);

/** "anatomy/thumb/squat", "anatomy/squat_peak" -> "squat" */
const anatomyKey = (id) => id.replace(/^anatomy\/(thumb\/)?/, "").replace(/_(start|peak)$/, "");

function fallback(id, cls) {
  const [kind, name] = id.split("/");
  if (kind === "anatomy") return pictogramSVG(anatomyKey(id), cls);
  return kind === "exercises" ? pictogramSVG(name, cls) : kind === "body_parts" ? bodyMapSVG(name, cls) : uiSVG(name, cls);
}
const img = (id, cls) => `<img class="${cls}" src="${assetURL(id)}" alt="" decoding="async" loading="lazy" data-art="${id}">`;
/** <img> of a generated asset, or its SVG fallback */
export function art(id, cls = "art") {
  return have.has(id) ? img(id, cls) : fallback(id, cls);
}
export const exerciseArt = (key, cls) => art(`exercises/${key}`, cls);
export const partArt = (part, cls) => art(`body_parts/${part}`, cls);
export const uiArt = (name, cls) => art(`ui/${name}`, cls);

/** the form-guide frames of an exercise that exist, in order: [{pose: "start" | "peak", id, src}]
 *  poses: the ones its guide shows (data/guide.js guidePoses - a hold has only "peak") */
export function anatomyFrames(key, poses = ["start", "peak"]) {
  return poses.map((pose) => ({ pose, id: `anatomy/${key}_${pose}` })).filter((f) => have.has(f.id)).map((f) => ({ ...f, src: assetURL(f.id) }));
}
/** round thumbnail of an exercise: the anatomy image (its small copy when there is one), else the icon / pictogram */
export function exerciseThumb(key, cls = "art") {
  const id = [`anatomy/thumb/${key}`, `anatomy/${key}_peak`, `anatomy/${key}_start`].find((x) => have.has(x));
  return id ? img(id, `${cls} photo`) : exerciseArt(key, cls);
}

// a listed image that fails to load (deleted file, offline and not cached) falls back too:
// a thumbnail to the next best picture of its exercise, everything else to its SVG
if (typeof document !== "undefined") {
  document.addEventListener("error", (ev) => {
    const im = ev.target;
    if (im?.tagName !== "IMG" || !im.dataset.art) return;
    const id = im.dataset.art, cls = im.className.replace(/\s*\bphoto\b/, "");
    have.delete(id);
    im.outerHTML = id.startsWith("anatomy/") ? exerciseThumb(anatomyKey(id), cls) : fallback(id, cls);
  }, true);
}
