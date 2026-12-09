// Replay every demo stream (mobile/demo/<exercise>.json) through the live
// pipeline, loading the exercises through index.js exactly like the app does.
//   node mobile/tests/run_demos.mjs  ->  JSON { <exercise>: { units, holdS, ghostFrames, frames, errors } }
import { readFileSync, existsSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const js = (p) => pathToFileURL(join(here, "..", "js", p)).href;
const { listExercises, getExercise } = await import(js("exercises/index.js"));
const { LivePipeline } = await import(js("engine/pipeline.js"));
const { decodeDemo } = await import(js("demo.js"));

function replay(file, key) {
  const data = JSON.parse(readFileSync(file, "utf-8"));
  const frames = decodeDemo(data);
  const pipe = new LivePipeline(getExercise(key), { heightCm: data.heightCm });
  const r = { key: data.key, frames: frames.length, ghostFrames: 0, reps: 0, errors: 0 };
  for (const f of frames) {
    try {
      const st = pipe.process(f.lm.map(([x, y, v]) => ({ x, y, visibility: v })), f.t, data.width, data.height,
        f.w ? f.w.map(([x, y, z]) => ({ x, y, z })) : null, null);
      if (!st) continue;
      if (st.ghostLines && st.ghostLines.length) r.ghostFrames++;
      for (const ev of st.events) if (ev.type === "rep") r.reps++;
    } catch (e) { r.errors++; r.lastError = String(e.stack || e); }
  }
  const res = pipe.finish();
  r.units = res.units.length;
  r.holdS = res.summary.holdS ?? null;
  r.scores = res.units.map((u) => Math.round(u.score));
  r.lost = res.summary.lostPoints.map((lp) => lp.key);
  r.view = res.view;
  r.viewMode = res.summary.viewMode;
  r.skipped = res.summary.skipped.map((x) => x.key);
  r.has3d = res.summary.angles3d;
  return r;
}

const out = {};
for (const info of listExercises()) {
  const file = join(here, "..", "demo", `${info.key}.json`);
  out[info.key] = existsSync(file) ? replay(file, info.key) : { missing: true };
}
// the same sets filmed from other camera positions (demo/views/<key>@<view>.json)
const views = {};
const vdir = join(here, "..", "demo", "views");
if (existsSync(vdir)) {
  for (const f of readdirSync(vdir).filter((n) => n.endsWith(".json")).sort()) {
    const name = f.slice(0, -5);
    views[name] = replay(join(vdir, f), name.split("@")[0]);
  }
}
console.log(JSON.stringify({ ...out, "@views": views }));
