// Stream an exported landmark JSON (tests/mobile_export.py) through the live
// pipeline exactly like the browser app does, and print a JSON summary.
//   node mobile/tests/run_stream.mjs stream.json [exerciseKey]
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const exDir = join(here, "..", "js", "exercises");
// import every exercise module that exists (works while ports are in progress)
for (const f of readdirSync(exDir).sort()) {
  if (f.endsWith(".js") && !["base.js", "common.js", "press.js", "index.js", "specs.generated.js"].includes(f)) {
    try { await import(pathToFileURL(join(exDir, f)).href); }
    catch (e) { console.error(`[run_stream] ${f} failed to load: ${e.message}`); }
  }
}
const { REGISTRY } = await import(pathToFileURL(join(exDir, "base.js")).href);
const { LivePipeline } = await import(pathToFileURL(join(here, "..", "js", "engine", "pipeline.js")).href);

const data = JSON.parse(readFileSync(process.argv[2], "utf-8"));
const key = process.argv[3] || data.key;
const ex = REGISTRY[key];
if (!ex) { console.log(JSON.stringify({ error: `exercise ${key} not ported` })); process.exit(2); }

const pipe = new LivePipeline(ex, { heightCm: data.heightCm });
const metricFinite = {}, metricTotal = {};
const live = { reps: 0, scored: 0, alerts: [], ghostFrames: 0, ghostBad: 0, frames: 0, maxStrobe: 0, errors: 0, phases: {},
  // rep state machine: READY -> away -> turn -> back -> counted
  phaseRegress: 0,        // frames where the away phase came back after the turn / return had been shown
  countFrames: [],        // frame at which REP + 1 was shown, per rep
  countMax: 0, countDrops: 0, provisional: 0, refined: 0, provScores: {}, viewModes: [],
  lateFaults: {} };       // rep index -> { rule key: points the refinement added after the count }
const AWAY = ex.firstPhase === "eccentric" ? "ECC" : "CON";
let seenTurn = false, prevCount = 0;
for (const f of data.frames) {
  const lms = f.lm.map(([x, y, v]) => ({ x, y, visibility: v }));
  const world = f.w ? f.w.map(([x, y, z]) => ({ x, y, z })) : null;
  let mask = null;
  if (f.m && data.mask) {
    const arr = new Float32Array(data.mask.width * data.mask.height);
    let k = 0;
    for (let i = 0; i < f.m.length; i += 2) { arr.fill(f.m[i] / 255, k, k + f.m[i + 1]); k += f.m[i + 1]; }
    mask = { data: arr, width: data.mask.width, height: data.mask.height };
  }
  let st;
  try { st = pipe.process(lms, f.t, data.width, data.height, world, mask); } catch (e) { live.errors++; live.lastError = String(e.stack || e); continue; }
  if (!st) continue;
  live.phases[st.phase] = (live.phases[st.phase] || 0) + 1;
  live.frames++;
  if (st.phase === "HOLD") seenTurn = false;
  else if (st.phase !== AWAY) seenTurn = true;
  else if (seenTurn) live.phaseRegress++;
  if (st.repCount < prevCount) live.countDrops++;
  if (st.repCount > prevCount) for (let k = prevCount; k < st.repCount; k++) live.countFrames.push(st.t);
  prevCount = st.repCount;
  live.countMax = Math.max(live.countMax, st.repCount);
  if (pipe.analyzer.ctx.frozen && live.viewModes[live.viewModes.length - 1] !== st.viewMode) live.viewModes.push(st.viewMode);
  if (st.ghostLines && st.ghostLines.length) {
    live.ghostFrames++;
    // a ghost that is not finite or far off screen would be drawn as garbage
    const bad = st.ghostLines.some((ln) => ln.slice(0, 2).some((p) => !Number.isFinite(p[0]) || !Number.isFinite(p[1])
      || p[0] < -0.5 * data.width || p[0] > 1.5 * data.width || p[1] < -0.5 * data.height || p[1] > 1.5 * data.height));
    if (bad) live.ghostBad++;
  }
  live.maxStrobe = Math.max(live.maxStrobe, ...st.strobes.map((s) => s.length), 0);
  for (const ev of st.events) {
    if (ev.type === "rep") live.reps++;
    if (ev.type === "scored") {
      live.scored++;
      if (ev.provisional) { live.provisional++; live.provScores[ev.unit.index] = Math.round(ev.unit.score * 10) / 10; }
      if (ev.refined) {
        live.refined++;
        if (ev.late && ev.late.length) live.lateFaults[ev.unit.index] = Object.fromEntries(ev.late.map((x) => [x.key, Math.round(x.added * 10) / 10]));
      }
    }
    if (ev.type === "alert") live.alerts.push(ev.key);
  }
  if (pipe.analyzer.ctx.frozen) {
    for (const m of st.metrics) {
      metricTotal[m.key] = (metricTotal[m.key] || 0) + 1;
      if (Number.isFinite(m.value)) metricFinite[m.key] = (metricFinite[m.key] || 0) + 1;
    }
  }
}
const res = pipe.finish();
const s = res.summary;
const out = {
  key, nUnits: res.units.length,
  scores: res.units.map((u) => Math.round(u.score * 10) / 10),
  lost: Object.fromEntries(s.lostPoints.map((lp) => [lp.key, lp.units])),
  good: s.goodPoints.map((g) => g.key),
  variant: res.variant && res.variant.key, view: res.view, side: res.side, facing: res.facing,
  yawDeg: s.cameraYawDeg, has3d: s.angles3d, viewMode: s.viewMode, skipped: s.skipped.map((x) => x.key),
  ruleKeys: [...new Set(res.units.flatMap((u) => u.rules.map((r) => r.key)))].sort(),
  repEnds: res.units.map((u) => u.end), repTurns: res.units.map((u) => u.turn),
  holdS: s.holdS ?? null, velocityLossPct: s.velocityLossPct ?? null,
  conTime: res.units.map((u) => Math.round((u.features.con_time ?? NaN) * 100) / 100),
  eccTime: res.units.map((u) => Math.round((u.features.ecc_time ?? NaN) * 100) / 100),
  pxPerCm: Math.round(res.calibration.pxPerCm * 1000) / 1000,
  metricFiniteFrac: Object.fromEntries(Object.keys(metricTotal).map((k) => [k, Math.round(((metricFinite[k] || 0) / metricTotal[k]) * 100) / 100])),
  advice: s.advice.length, warnings: res.warnings,
  live: { ...live, alerts: [...new Set(live.alerts)] },
  expected: data.expected,
};
console.log(JSON.stringify(out));
