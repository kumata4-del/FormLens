// Live rep state machine (mobile/js/engine/segmenter.js) on hand-made signals.
//   node mobile/tests/segmenter.test.mjs  ->  JSON { <case>: {...} }
// Checked by tests/test_mobile_views.py.
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const js = (p) => pathToFileURL(join(here, "..", "js", p)).href;
const { RepSegmenter } = await import(js("engine/segmenter.js"));
const { LiveContext } = await import(js("engine/context.js"));

const FPS = 30;
const ease = (x) => 0.5 - 0.5 * Math.cos(Math.PI * Math.min(1, Math.max(0, x)));
/** Deterministic pseudo-noise in [-1, 1]. */
const noise = (i) => Math.sin(i * 12.9898) * Math.cos(i * 4.1414 + 1.7);

/** segs: [[seconds, fromValue, toValue], ...] -> samples at FPS (eased). */
function signal(segs) {
  const out = [];
  for (const [sec, a, b] of segs) {
    const n = Math.round(sec * FPS);
    for (let i = 0; i < n; i++) out.push(a + (b - a) * ease((i + 1) / n));
  }
  return out;
}

function run(exc, ang, exOpts = {}) {
  const ex = { firstPhase: "eccentric", minRom: 10, minRomFrac: 0.35, excursionUnit: "cm", repAngle: null, ...exOpts };
  const ctx = new LiveContext({ heightCm: 170, width: 640, height: 480 });
  const seg = new RepSegmenter(ex, ctx);
  const pt = Array.from({ length: 33 }, () => [320, 240]);
  const phases = [], counts = [], countedAt = [], doneAt = [];
  for (let t = 0; t < exc.length; t++) {
    ctx.push(t / FPS, pt, new Float32Array(33).fill(1), null, null);
    const rep = seg.update(t, exc[t], ang ? ang[t] : NaN);
    if (seg.justCounted) countedAt.push(t);
    if (rep) doneAt.push(t);
    phases.push(ctx.phase[t]);
    counts.push(seg.count);
  }
  // order of the phases shown live, consecutive duplicates removed
  const order = phases.filter((p, i) => i === 0 || p !== phases[i - 1]);
  let drops = 0;
  for (let i = 1; i < counts.length; i++) if (counts[i] < counts[i - 1]) drops++;
  return { order, countedAt, doneAt, final: seg.count, reps: ctx.reps.map((r) => ({ start: r.start, turn: r.turn, end: r.end, rom: Math.round(r.rom * 10) / 10 })), drops, phases };
}

const out = {};

// 1. Noise at the bottom must not bring ECC back. Descent 30 cm, 1.2 s pause at
//    the bottom with +-1.5 cm of wobble (5 % of the ROM), then a full return.
{
  const base = signal([[1.5, 0, 0], [1.2, 0, 30], [1.2, 30, 30], [1.0, 30, 0], [1.5, 0, 0]]);
  const s0 = Math.round(2.7 * FPS), s1 = Math.round(3.9 * FPS);
  const exc = base.map((v, i) => (i >= s0 && i < s1 ? v + 1.5 * noise(i) : v + 0.15 * noise(i)));
  const r = run(exc, null);
  out.bottom_noise = { order: r.order, final: r.final, drops: r.drops, countedAt: r.countedAt, reps: r.reps };
}

// 2. Counted at 85 % of the way back - at once - although the athlete then stays
//    3 cm (10 % of the ROM) above the start position and never "returns".
{
  const exc = signal([[1.5, 0, 0], [1.2, 0, 30], [0.3, 30, 30], [1.0, 30, 3], [3.0, 3, 3]]).map((v, i) => v + 0.1 * noise(i));
  const r = run(exc, null);
  const at85 = exc.findIndex((v, i) => i > Math.round(3.0 * FPS) && v <= 30 - 0.85 * 30);
  out.count_at_85 = { order: r.order, final: r.final, countedAt: r.countedAt, at85, doneAt: r.doneAt, reps: r.reps,
    lagFrames: r.countedAt.length ? r.countedAt[0] - at85 : null,
    refinedAfterS: r.doneAt.length && r.countedAt.length ? (r.doneAt[0] - r.countedAt[0]) / FPS : null };
}

// 3. "knee >= 155 deg": the hip marker comes back only 70 % (camera / tracking
//    drift) but the knee is straight again -> counted from the joint angle.
{
  const exc = signal([[1.5, 0, 0], [1.2, 0, 30], [0.3, 30, 30], [1.0, 30, 9], [2.5, 9, 9]]).map((v, i) => v + 0.1 * noise(i));
  const ang = signal([[1.5, 172, 172], [1.2, 172, 80], [0.3, 80, 80], [1.0, 80, 170], [2.5, 170, 170]]);
  const ra = { joints: ["hip", "knee", "ankle"], minRom: 30, ready: 155, sides: null };
  out.ready_angle = { with: pick(run(exc, ang, { repAngle: ra })), without: pick(run(exc, null)) };
  out.ready_angle.readyFrame = ang.findIndex((v, i) => i > Math.round(3.0 * FPS) && v >= 155);
}

// 4. Witness: 25 cm of vertical travel with a straight knee (camera bump, a step
//    on the spot) is not a squat rep; with the knee bending it is.
{
  const exc = signal([[1.5, 0, 0], [1.0, 0, 25], [0.3, 25, 25], [1.0, 25, 0], [1.5, 0, 0]]).map((v, i) => v + 0.1 * noise(i));
  const flat = exc.map((_, i) => 172 + 0.5 * noise(i));
  const bend = signal([[1.5, 172, 172], [1.0, 172, 85], [0.3, 85, 85], [1.0, 85, 172], [1.5, 172, 172]]);
  const ra = { joints: ["hip", "knee", "ankle"], minRom: 30, ready: 155, sides: null };
  out.witness = { straight: pick(run(exc, flat, { repAngle: ra })), bending: pick(run(exc, bend, { repAngle: ra })) };
}

// 5. A real second descent (deeper by 40 % of the ROM after a pause half-way) is
//    ECC again - the latch is a hysteresis, not a lock.
{
  const exc = signal([[1.5, 0, 0], [0.8, 0, 18], [0.8, 18, 18], [0.8, 18, 30], [0.3, 30, 30], [1.0, 30, 0], [1.5, 0, 0]]).map((v, i) => v + 0.1 * noise(i));
  out.two_stage_descent = pick(run(exc, null));
}

// 6. Five clean reps: count goes 1..5, each counted before its exact end.
{
  const one = [[1.1, 0, 28], [0.25, 28, 28], [0.9, 28, 0], [0.6, 0, 0]];
  const exc = signal([[1.5, 0, 0], ...one, ...one, ...one, ...one, ...one]).map((v, i) => v + 0.15 * noise(i));
  const r = run(exc, null);
  out.five_reps = { final: r.final, drops: r.drops, countedAt: r.countedAt, ends: r.reps.map((x) => x.end),
    regress: regress(r.phases, "ECC") };
}

function pick(r) { return { order: r.order, final: r.final, countedAt: r.countedAt, doneAt: r.doneAt, drops: r.drops, nReps: r.reps.length }; }
/** Frames where the away phase is shown again after the turn / the return, within one rep. */
function regress(phases, away) {
  let seen = false, n = 0;
  for (const p of phases) {
    if (p === "HOLD") seen = false;
    else if (p !== away) seen = true;
    else if (seen) n++;
  }
  return n;
}
out.bottom_noise.regress = regress(run(
  signal([[1.5, 0, 0], [1.2, 0, 30], [1.2, 30, 30], [1.0, 30, 0], [1.5, 0, 0]]).map((v, i) => {
    const s0 = Math.round(2.7 * FPS), s1 = Math.round(3.9 * FPS);
    return i >= s0 && i < s1 ? v + 1.5 * noise(i) : v + 0.15 * noise(i);
  }), null).phases, "ECC");

console.log(JSON.stringify(out));
