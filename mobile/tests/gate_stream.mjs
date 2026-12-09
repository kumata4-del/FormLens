// Counting gate and time guard on a whole synthetic set, through the same
// LivePipeline the browser app uses. The exported stream (tests/mobile_export.py)
// is replayed as it is and in variants a gym produces: far side and ankles
// hidden, knees hidden for a moment, the phone picked up between / during reps,
// a jittering landmark playing a rep in fast motion, a camera position set by hand.
//   node mobile/tests/gate_stream.mjs stream.json  ->  JSON { plain: {...}, <variant>: {...} }
// Checked by tests/test_mobile_gate.py.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const js = (p) => pathToFileURL(join(here, "..", "js", p)).href;
const { getExercise } = await import(js("exercises/index.js"));
const { LivePipeline } = await import(js("engine/pipeline.js"));

const data = JSON.parse(readFileSync(process.argv[2], "utf-8"));
const ex = getExercise(data.key);
const DT = 1 / data.fps;

/** frames: [{lm: [[x, y, v] x33], w?}] - timestamps are assigned here (constant frame rate) */
function run(frames, opts = {}) {
  const pipe = new LivePipeline(ex, { heightCm: data.heightCm, ...opts });
  const o = { frames: 0, counts: [], drops: 0, repEvents: 0, notOk: 0, locked: 0, paused: 0, locks: 0, releases: 0,
    countedWhileLocked: 0, notes: new Set(), viewModes: new Set(), errors: 0 };
  let prev = 0;
  frames.forEach((f, i) => {
    const lms = f.lm.map(([x, y, v]) => ({ x, y, visibility: v }));
    const world = f.w ? f.w.map(([x, y, z]) => ({ x, y, z })) : null;
    let st;
    try { st = pipe.process(lms, i * DT, data.width, data.height, world, null); } catch (e) { o.errors++; o.lastError = String(e.stack || e); return; }
    if (!st) return;
    o.frames++;
    if (st.repCount < prev) o.drops++;
    if (st.repCount > prev && st.gate && !st.gate.ok) o.countedWhileLocked++;
    prev = st.repCount;
    o.counts.push(st.repCount);
    if (st.gate && !st.gate.ok) { o.notOk++; if (st.gate.locked) o.locked++; else o.paused++; }
    if (st.gateNote) o.notes.add(st.gateNote);
    o.viewModes.add(st.viewMode);
    for (const ev of st.events) {
      if (ev.type === "rep") o.repEvents++;
      if (ev.type === "gate") { if (ev.locked) o.locks++; else o.releases++; }
    }
  });
  const res = pipe.finish();
  return {
    ...o, notes: [...o.notes], viewModes: [...o.viewModes], counts: undefined, lastCount: prev,
    nUnits: res ? res.units.length : 0, view: res?.view, viewMode: res?.summary.viewMode, viewLocked: res?.summary.viewLocked,
    viewDetected: res?.summary.viewDetected, scores: res ? res.units.map((u) => Math.round(u.score * 10) / 10) : [],
    units: res ? res.units.map((u) => [u.start, u.end]) : [], rejected: pipe.analyzer?.seg?.rejected ?? 0,
    holdS: res?.summary.holdS ?? null, warnings: res?.warnings || [],
  };
}

const clone = (f) => ({ lm: f.lm.map((p) => [...p]), w: f.w });
const RIGHT = [12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32], LEFT = RIGHT.map((i) => i - 1);
const FEET = [27, 28, 29, 30, 31, 32];
const hide = (f, idx, v = 0.05) => { const g = clone(f); for (const i of idx) g.lm[i][2] = v; return g; };

/** The athlete holds the phone: face and shoulders fill the picture, hips are
 *  below the lower edge. The picture shakes (i = frame number). */
function handling(i) {
  const j = 0.04 * Math.sin(i * 0.9);
  const lm = Array.from({ length: 33 }, () => [0.5 + j, 0.45 + j, 0.2]);
  for (let k = 0; k <= 10; k++) lm[k] = [0.5 + j, 0.3 + j, 0.98];
  lm[11] = [0.84 + j, 0.72 + j, 0.95]; lm[12] = [0.16 + j, 0.72 + j, 0.95];
  lm[13] = [0.97, 1.1, 0.3]; lm[14] = [0.03, 1.1, 0.3];
  lm[23] = [0.7 + j, 1.45, 0.15]; lm[24] = [0.3 + j, 1.45, 0.15];
  lm[25] = [0.7, 1.9, 0.05]; lm[26] = [0.3, 1.9, 0.05];
  return { lm };
}
const handle = (n) => Array.from({ length: n }, (_, i) => handling(i));

const out = {};
const F = data.frames;
const plain = out.plain = run(F);
out.no_gate = run(F, { gate: false });

// far side occluded by the body + feet behind a bench, for the whole set
// (which side is "far" is not known to the test: both are tried)
out.right_side_and_feet_hidden = run(F.map((f) => hide(f, [...RIGHT, ...FEET])));
out.left_side_and_feet_hidden = run(F.map((f) => hide(f, [...LEFT, ...FEET])));

// close-up before the set (start pressed, phone put down) and after it (phone picked up to stop)
out.handling_before_and_after = run([...handle(40), ...F, ...handle(40)]);
// ... and the same without the gate: what the guard is for
out.handling_before_and_after_no_gate = run([...handle(40), ...F, ...handle(40)], { gate: false });

if (ex.mode !== "isometric" && plain.units.length >= 3) {
  const [s1, e1] = plain.units[0], [s2, e2] = plain.units[1], [s3] = plain.units[2];
  // the bending joint hidden on both sides for 0.2 s, twice during rep 2
  const mid = [PAIRED_MID(ex)].flat();
  const a = s2 + Math.round((e2 - s2) * 0.3), b = s2 + Math.round((e2 - s2) * 0.7);
  out.joint_hidden_briefly = run(F.map((f, i) => ((i >= a && i < a + 6) || (i >= b && i < b + 6) ? hide(f, mid, 0.1) : f)));

  // the phone is picked up for 1.5 s in the pause between rep 2 and rep 3; the
  // athlete then stands still for a second before going on
  const gap = Math.min(e2 + Math.max(2, Math.round((s3 - e2) / 2)), s3);
  const still = Array.from({ length: Math.round(1.0 * data.fps) }, () => F[gap]);
  const between = [...F.slice(0, gap), ...handle(45), ...still, ...F.slice(gap)];
  out.handling_between_reps = run(between);
  out.handling_between_reps_no_gate = run(between, { gate: false });

  // ... and in the middle of rep 3 (on the way to the turn): that rep is lost, the others stay
  const midRep = s3 + Math.round((plain.units[2][1] - s3) * 0.25);
  out.handling_mid_rep = run([...F.slice(0, midRep), ...handle(45), ...F.slice(midRep)]);

  // rep 1 played again in fast motion (under 0.6 s) at the end of the set: sensor noise, not a rep
  const n = e1 - s1, step = Math.max(2, Math.ceil(n / Math.floor(0.55 * data.fps)));
  const fast = [];
  for (let i = s1; i <= e1; i += step) fast.push(F[i]);
  const rest = Array.from({ length: Math.round(1.5 * data.fps) }, () => F[F.length - 1]);
  out.fast_replay = run([...F, ...rest, ...fast, ...rest]);
  out.fast_replay.fastS = fast.length * DT;
  // the same rep at its real speed is counted
  out.normal_replay = run([...F, ...rest, ...F.slice(s1, e1 + 1), ...rest]);
}

// camera position fixed by hand
out.manual_front = run(F, { view: "front" });
out.manual_side = run(F, { view: "side" });
out.manual_auto = run(F, { view: "auto" });

/** landmark indices (both sides) of the joint that bends in this exercise */
function PAIRED_MID(e) {
  const j = (e.repAngle?.joints || []).find((x) => x === "knee" || x === "elbow") || (e.bodyPart === "legs" ? "knee" : "elbow");
  return j === "knee" ? [25, 26] : [13, 14];
}

console.log(JSON.stringify(out));
