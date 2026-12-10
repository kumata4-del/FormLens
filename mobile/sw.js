// FormLens Mobile service worker.
//  - app shell (same origin): stale-while-revalidate -> works offline, updates
//    arrive on the next launch
//  - MediaPipe tasks-vision (jsDelivr) and pose models (Google storage):
//    cache-first, they are versioned URLs (several MB, downloaded once)
//  - anatomy form-guide pictures (assets/anatomy/*.png, about 1 MB each): cached
//    when first shown, stale-while-revalidate in a cache of their own
// Bump VERSION to drop the old app shell. The runtime cache (MediaPipe wasm +
// models, versioned URLs) and the picture cache keep their names so an app
// update does not re-download them.
const VERSION = "v9";
const SHELL = `formlens-shell-${VERSION}`;
const RUNTIME = "formlens-runtime-v1";
const PICTURES = "formlens-pictures-v1";
// precache:start
const PRECACHE = [
  "./", "./index.html", "./manifest.json", "./css/app.css",
  "./js/app.js", "./js/audio.js", "./js/camera.js", "./js/capture.js",
  "./js/core.js", "./js/countdown.js", "./js/data/guide.js", "./js/data/stats.js",
  "./js/data/store.js", "./js/data/timer.js", "./js/demo.js", "./js/engine/context.js",
  "./js/engine/contour.js", "./js/engine/engine.js", "./js/engine/gate.js", "./js/engine/geometry.js",
  "./js/engine/ghost.js", "./js/engine/landmarks.js", "./js/engine/oneeuro.js", "./js/engine/pipeline.js",
  "./js/engine/scoring.js", "./js/engine/segmenter.js", "./js/exercises/arms_curl.js", "./js/exercises/arms_hammer_curl.js",
  "./js/exercises/arms_incline_curl.js", "./js/exercises/arms_lying_extension.js", "./js/exercises/arms_overhead_extension.js", "./js/exercises/arms_pressdown.js",
  "./js/exercises/back_extension.js", "./js/exercises/back_face_pull.js", "./js/exercises/back_lat_pulldown.js", "./js/exercises/back_pullup.js",
  "./js/exercises/back_row.js", "./js/exercises/back_straight_arm_pulldown.js", "./js/exercises/base.js", "./js/exercises/chest_bench_press.js",
  "./js/exercises/chest_dips.js", "./js/exercises/chest_dumbbell_press.js", "./js/exercises/chest_fly.js", "./js/exercises/chest_incline_press.js",
  "./js/exercises/chest_machine.js", "./js/exercises/chest_pushup.js", "./js/exercises/common.js", "./js/exercises/core_ab_rollout.js",
  "./js/exercises/core_cable_crunch.js", "./js/exercises/core_leg_raise.js", "./js/exercises/core_plank.js", "./js/exercises/core_side_plank.js",
  "./js/exercises/index.js", "./js/exercises/legs_bulgarian.js", "./js/exercises/legs_deadlift.js", "./js/exercises/legs_hip_thrust.js",
  "./js/exercises/legs_leg_press.js", "./js/exercises/legs_lunge.js", "./js/exercises/legs_rdl.js", "./js/exercises/legs_squat.js",
  "./js/exercises/press.js", "./js/exercises/shoulders_front_raise.js", "./js/exercises/shoulders_press.js", "./js/exercises/shoulders_rear_raise.js",
  "./js/exercises/shoulders_side_raise.js", "./js/exercises/shoulders_upright_row.js", "./js/exercises/specs.generated.js", "./js/hud.js",
  "./js/pose.js", "./js/report.js", "./js/report_css.js", "./js/ui/art.js",
  "./js/ui/charts.js", "./js/ui/guide.js", "./js/ui/history.js", "./js/ui/home.js",
  "./js/ui/pictograms.generated.js", "./js/ui/record.js", "./js/ui/settings.js", "./js/ui/sheets.js",
  "./js/ui/svgart.js", "./js/ui/timerui.js", "./assets/manifest.json", "./assets/anatomy/manifest.json",
  "./assets/icons/apple-touch-icon.png", "./assets/icons/icon-192.png", "./assets/icons/icon-512.png", "./assets/icons/maskable-512.png",
];
// precache:end
const CDN_HOSTS = ["cdn.jsdelivr.net", "storage.googleapis.com"];

self.addEventListener("install", (ev) => {
  ev.waitUntil(caches.open(SHELL).then((c) => c.addAll(PRECACHE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (ev) => {
  ev.waitUntil((async () => {
    for (const k of await caches.keys()) if (![SHELL, RUNTIME, PICTURES].includes(k)) await caches.delete(k);
    await self.clients.claim();
  })());
});

const isCdn = (url) => CDN_HOSTS.includes(url.hostname);
const isPicture = (url) => /\/assets\/anatomy\/.+\.png$/.test(url.pathname);

async function cacheFirst(req) {
  const cache = await caches.open(RUNTIME);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok) cache.put(req, res.clone()).catch(() => {});
  return res;
}

async function staleWhileRevalidate(req, ev, cacheName = SHELL) {
  const cache = await caches.open(cacheName);
  const url = new URL(req.url);
  const key = url.search ? `${url.origin}${url.pathname}` : req;
  const hit = await cache.match(key, { ignoreSearch: true });
  const net = fetch(req).then((res) => {
    if (res.ok) cache.put(key, res.clone()).catch(() => {});
    return res;
  });
  if (hit) {
    ev.waitUntil(net.catch(() => {}));
    return hit;
  }
  try { return await net; }
  catch (e) {
    if (req.mode === "navigate") return (await cache.match("./index.html")) || Response.error();
    throw e;
  }
}

self.addEventListener("fetch", (ev) => {
  const req = ev.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (isCdn(url)) ev.respondWith(cacheFirst(req));
  else if (url.origin === self.location.origin) ev.respondWith(staleWhileRevalidate(req, ev, isPicture(url) ? PICTURES : SHELL));
});

// The page sends the URLs it has already loaded (all exercise modules, the
// wasm runtime, the model) so the very first visit is enough to work offline.
self.addEventListener("message", (ev) => {
  if (ev.data?.type !== "warm") return;
  ev.waitUntil((async () => {
    const shell = await caches.open(SHELL), rt = await caches.open(RUNTIME);
    for (const u of ev.data.urls || []) {
      try {
        const url = new URL(u);
        const cache = isCdn(url) ? rt : url.origin === self.location.origin ? shell : null;
        if (!cache || (await cache.match(u))) continue;
        const res = await fetch(u);
        if (res.ok) await cache.put(u, res);
      } catch (e) { /* best effort */ }
    }
  })());
});
