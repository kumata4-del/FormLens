// Counting gate, time guards, view locking and the start countdown on hand-made input.
//   node mobile/tests/gate.test.mjs  ->  JSON { <case>: null | "error" }
// Checked by tests/test_mobile_gate.py.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const js = (p) => pathToFileURL(join(here, "..", "js", p)).href;
const { CountGate, GATE, requiredJoints, gateNote } = await import(js("engine/gate.js"));
const { RepSegmenter, MIN_REP_S, CONFIRM_FRAMES } = await import(js("engine/segmenter.js"));
const { LiveContext } = await import(js("engine/context.js"));
const { viewModeLabel } = await import(js("engine/engine.js"));
const { Countdown, COUNTDOWN_CHOICES } = await import(js("countdown.js"));
const { listExercises, getExercise } = await import(js("exercises/index.js"));

const FPS = 30;
const out = {};
const test = (name, fn) => { try { fn(); out[name] = null; } catch (e) { out[name] = String(e.stack || e).slice(0, 900); } };

// ---------------------------------------------------------------------------
// landmarks of a standing person, 2.5 m away, filmed side-on (x: 0.45 .. 0.55)
// ---------------------------------------------------------------------------
const IDX = { ls: 11, rs: 12, le: 13, re: 14, lw: 15, rw: 16, lh: 23, rh: 24, lk: 25, rk: 26, la: 27, ra: 28 };
function person(over = {}) {
  const lms = Array.from({ length: 33 }, () => ({ x: 0.5, y: 0.2, visibility: 0.95 }));
  const set = (i, x, y) => { lms[i] = { x, y, visibility: 0.95 }; };
  set(IDX.ls, 0.49, 0.3); set(IDX.rs, 0.52, 0.3);
  set(IDX.le, 0.49, 0.42); set(IDX.re, 0.52, 0.42);
  set(IDX.lw, 0.5, 0.52); set(IDX.rw, 0.53, 0.52);
  set(IDX.lh, 0.49, 0.55); set(IDX.rh, 0.52, 0.55);
  set(IDX.lk, 0.5, 0.72); set(IDX.rk, 0.53, 0.72);
  set(IDX.la, 0.49, 0.9); set(IDX.ra, 0.52, 0.9);
  for (const [k, v] of Object.entries(over)) lms[IDX[k]] = { ...lms[IDX[k]], ...v };
  return lms;
}
const squat = getExercise("squat"), bench = getExercise("bench_press");
/** feed `frames` (array of landmark sets) at 30 fps from time t0; returns the states */
function feed(gate, frames, t0 = 0) { return frames.map((lms, i) => gate.update(lms, t0 + i / FPS, 720, 1280)); }
const rep = (lms, n) => Array.from({ length: n }, () => lms);

test("required_joints_shoulder_hip_and_the_bending_joint", () => {
  assert.deepEqual(requiredJoints(squat), ["shoulder", "hip", "knee"]);
  assert.deepEqual(requiredJoints(getExercise("deadlift")), ["shoulder", "hip", "knee"]);
  assert.deepEqual(requiredJoints(bench), ["shoulder", "hip", "elbow"]);
  assert.deepEqual(requiredJoints(getExercise("side_raise")), ["shoulder", "hip", "elbow"]);
  assert.deepEqual(requiredJoints(getExercise("chest_machine")), ["shoulder", "hip", "elbow"]);   // no witness angle: by body part
  assert.deepEqual(requiredJoints(getExercise("plank")), ["shoulder", "hip", "knee"]);
  for (const e of listExercises()) {
    const req = requiredJoints(getExercise(e.key));
    assert.equal(req.length, 3, e.key);
    assert.ok(req.includes("shoulder") && req.includes("hip"), e.key);
    assert.ok(!req.includes("ankle") && !req.includes("wrist"), `${e.key}: ${req}`);   // hidden by benches / plates
    if (e.bodyPart === "legs") assert.ok(req.includes("knee"), e.key);
  }
});

test("one_side_is_enough", () => {
  // side-on: the far (right) side is occluded by the body
  const hidden = { visibility: 0.05 };
  const g = new CountGate(squat);
  const sts = feed(g, rep(person({ rs: hidden, re: hidden, rw: hidden, rh: hidden, rk: hidden, ra: hidden }), 30));
  assert.ok(sts.every((s) => s.ok && !s.locked && !s.missing.length), JSON.stringify(sts[0]));
  // mixed: left shoulder + right hip + left knee
  const g2 = new CountGate(squat);
  assert.ok(feed(g2, rep(person({ rs: hidden, lh: hidden, rk: hidden }), 10)).every((s) => s.ok));
  // exactly at the threshold passes, just below does not
  assert.equal(new CountGate(squat).update(person({ rk: hidden, lk: { visibility: GATE.visOk } }), 0, 720, 1280).ok, true);
  const below = new CountGate(squat).update(person({ rk: hidden, lk: { visibility: GATE.visOk - 0.01 } }), 0, 720, 1280);
  assert.equal(below.ok, false);
  assert.deepEqual(below.missing, ["knee"]);
});

test("ankles_and_wrists_are_not_required", () => {
  const hidden = { visibility: 0.0 };
  const g = new CountGate(squat);
  // ankles behind a bench, and one of them outside the picture
  const sts = feed(g, rep(person({ la: hidden, ra: { visibility: 0.9, y: 1.08 } }), 30));
  assert.ok(sts.every((s) => s.ok), JSON.stringify(sts[0]));
  const g2 = new CountGate(bench);
  assert.ok(feed(g2, rep(person({ lw: hidden, rw: hidden, la: hidden, ra: hidden, lk: hidden, rk: hidden }), 30)).every((s) => s.ok));
});

test("hidden_joint_pauses_without_lock", () => {
  const hidden = { visibility: 0.1 };
  const g = new CountGate(squat);
  const sts = feed(g, rep(person({ lk: hidden, rk: hidden }), 60));
  assert.ok(sts.every((s) => !s.ok && !s.locked && !s.camera), "knees hidden: paused, never locked");
  assert.deepEqual(sts[0].missing, ["knee"]);
  assert.match(gateNote(sts[0]), /膝.*一時停止/);
  // a joint outside the picture is not "seen" even when the model is confident
  const off = new CountGate(squat).update(person({ lk: { x: -0.05 }, rk: { x: 1.2 } }), 0, 720, 1280);
  assert.deepEqual(off.missing, ["knee"]);
  // back in view: counted again on the very next frame
  assert.equal(g.update(person(), 2.1, 720, 1280).ok, true);
});

test("both_hips_lost_locks_after_three_frames", () => {
  const g = new CountGate(squat);
  const lost = person({ lh: { visibility: 0.39 }, rh: { visibility: 0.2 } });
  const sts = feed(g, [person(), person(), lost, lost, lost, lost]);
  assert.deepEqual(sts.map((s) => s.ok), [true, true, false, false, false, false]);       // paused from the first frame
  assert.deepEqual(sts.map((s) => s.locked), [false, false, false, false, true, true]);   // confirmed on the third
  assert.equal(sts[4].changed, "lock");
  assert.equal(sts[4].reason, "hips");
  assert.match(gateNote(sts[4]), /カメラ操作中/);
  // one hip at 0.40 is not "both lost" (the hip is merely below the 0.45 of a required joint)
  const g2 = new CountGate(squat);
  const one = feed(g2, rep(person({ lh: { visibility: 0.4 }, rh: { visibility: 0.1 } }), 20));
  assert.ok(one.every((s) => !s.locked && !s.camera && !s.ok && s.missing.includes("hip")));
  // both hips confident but below the picture edge: lost as well
  const g3 = new CountGate(squat);
  const cut = feed(g3, rep(person({ lh: { y: 1.02 }, rh: { y: 1.05 } }), 5));
  assert.equal(cut[4].locked, true);
  // two bad frames only: no lock
  const g4 = new CountGate(squat);
  assert.ok(feed(g4, [lost, lost, person(), lost, lost, person()]).every((s) => !s.locked));
});

test("close_up_locks_at_55_percent_of_the_width", () => {
  const wide = (r) => person({ ls: { x: 0.5 - r / 2, y: 0.5 }, rs: { x: 0.5 + r / 2, y: 0.5 } });
  const g = new CountGate(squat);
  const sts = feed(g, rep(wide(0.56), 5));
  assert.deepEqual(sts.map((s) => s.locked), [false, false, true, true, true]);
  assert.ok(sts.every((s) => !s.ok));
  assert.equal(sts[2].reason, "closeup");
  assert.ok(Math.abs(sts[0].shoulderRatio - 0.56) < 1e-9);
  // 54 %: a wide athlete filmed from the front is not a close-up
  const g2 = new CountGate(squat);
  assert.ok(feed(g2, rep(wide(0.54), 30)).every((s) => s.ok && !s.locked));
  assert.equal(GATE.closeUp, 0.55);
});

test("lock_is_released_after_half_a_second_of_clear_frames", () => {
  const g = new CountGate(squat);
  const lost = person({ lh: { visibility: 0.1 }, rh: { visibility: 0.1 } });
  feed(g, rep(lost, 5));
  assert.equal(g.locked, true);
  const sts = feed(g, rep(person(), 20), 5 / FPS);
  const firstOk = sts.findIndex((s) => s.ok);
  assert.ok(sts.slice(0, firstOk).every((s) => s.locked && !s.camera));
  assert.ok(Math.abs(firstOk / FPS - GATE.releaseS) <= 1.5 / FPS, `released after ${firstOk} frames`);
  assert.equal(sts[firstOk].changed, "release");
  // a camera frame during the release period starts the wait again
  const g2 = new CountGate(squat);
  feed(g2, rep(lost, 5));
  const mix = feed(g2, [...rep(person(), 10), lost, ...rep(person(), 10)], 5 / FPS);
  assert.ok(mix.every((s) => s.locked), "not released: the clear time was interrupted");
});

test("person_lost_for_a_second_locks", () => {
  const g = new CountGate(squat);
  feed(g, rep(person(), 10));
  const s = g.update(person(), 10 / FPS + 1.2, 720, 1280);     // nothing detected for 1.2 s (hand over the lens)
  assert.equal(s.locked, true);
  assert.equal(s.reason, "lost");
  assert.equal(g.update(person(), 10 / FPS + 1.2 + 0.6, 720, 1280).ok, true);
  // an ordinary dropped frame (0.2 s) does nothing
  const g2 = new CountGate(squat);
  feed(g2, rep(person(), 10));
  assert.equal(g2.update(person(), 10 / FPS + 0.2, 720, 1280).ok, true);
});

// ---------------------------------------------------------------------------
// rep state machine: time guard, 3-frame confirmation, pause and lock
// ---------------------------------------------------------------------------
const ease = (x) => 0.5 - 0.5 * Math.cos(Math.PI * Math.min(1, Math.max(0, x)));
const noise = (i) => Math.sin(i * 12.9898) * Math.cos(i * 4.1414 + 1.7);
function signal(segs) {
  const o = [];
  for (const [sec, a, b] of segs) {
    const n = Math.round(sec * FPS);
    for (let i = 0; i < n; i++) o.push(a + (b - a) * ease((i + 1) / n));
  }
  return o;
}
/** mode(t) -> "lock" | "pause" | undefined */
function run(exc, mode = () => undefined, exOpts = {}) {
  const ex = { firstPhase: "eccentric", minRom: 10, minRomFrac: 0.35, excursionUnit: "cm", repAngle: null, ...exOpts };
  const ctx = new LiveContext({ heightCm: 170, width: 640, height: 480 });
  const seg = new RepSegmenter(ex, ctx);
  const pt = Array.from({ length: 33 }, () => [320, 240]);
  const countedAt = [], doneAt = [], counts = [], phases = [];
  for (let t = 0; t < exc.length; t++) {
    ctx.push(t / FPS, pt, new Float32Array(33).fill(1), null, null);
    const m = mode(t);
    const r = m === "lock" ? seg.lock(t) : m === "pause" ? seg.pause(t) : seg.update(t, exc[t], NaN);
    if (seg.justCounted) countedAt.push(t);
    if (r) doneAt.push(t);
    counts.push(seg.count);
    phases.push(ctx.phase[t]);
  }
  const last = seg.finish(exc.length - 1);
  if (last) doneAt.push(exc.length - 1);
  return { seg, ctx, countedAt, doneAt, counts, phases, final: seg.count, reps: ctx.reps };
}
const wob = (v, i) => v + 0.12 * noise(i);

test("rep_shorter_than_0_7_s_is_dropped", () => {
  assert.equal(MIN_REP_S, 0.7);
  // 25 cm away and back in 0.5 s: a jumping landmark, not a squat
  const spike = signal([[1.5, 0, 0], [0.25, 0, 25], [0.25, 25, 0], [2.0, 0, 0]]).map(wob);
  const r = run(spike);
  assert.equal(r.final, 0, `counted ${r.final}`);
  assert.equal(r.reps.length, 0);
  assert.equal(r.countedAt.length, 0);
  assert.equal(r.seg.rejected, 1);
  // the same movement in 0.9 s is a (fast) rep
  const fast = signal([[1.5, 0, 0], [0.45, 0, 25], [0.45, 25, 0], [2.0, 0, 0]]).map(wob);
  const f = run(fast);
  assert.equal(f.final, 1);
  assert.equal(f.seg.rejected, 0);
  const d = (f.reps[0].end - f.reps[0].start) / FPS;
  assert.ok(d >= MIN_REP_S, `duration ${d}`);
});

test("spikes_between_real_reps_do_not_add_to_the_count", () => {
  const one = [[1.1, 0, 28], [0.25, 28, 28], [0.9, 28, 0], [0.8, 0, 0]];
  const spike = [[0.2, 0, 22], [0.2, 22, 0], [0.8, 0, 0]];
  const exc = signal([[1.5, 0, 0], ...one, ...spike, ...one, ...spike, ...one]).map(wob);
  const r = run(exc);
  assert.equal(r.final, 3, `counted ${r.final}`);
  assert.equal(r.seg.rejected, 2);
  for (let i = 1; i < r.counts.length; i++) assert.ok(r.counts[i] >= r.counts[i - 1], "a counted rep is never taken back");
});

test("turn_and_return_need_three_frames_in_a_row", () => {
  assert.equal(CONFIRM_FRAMES, 3);
  // going down steadily; two single-frame glitches 8 cm back up must not be read as the turn
  const base = signal([[1.5, 0, 0], [1.4, 0, 30], [0.4, 30, 30], [1.0, 30, 0], [1.5, 0, 0]]).map(wob);
  const glitch = base.slice();
  const g1 = Math.round((1.5 + 0.8) * FPS), g2 = g1 + 7;
  glitch[g1] -= 14; glitch[g2] -= 14;
  const r = run(glitch);
  const order = r.phases.filter((p, i) => i === 0 || p !== r.phases[i - 1]);
  assert.deepEqual(order, ["HOLD", "ECC", "BTM", "CON", "HOLD"], order.join(">"));
  assert.equal(r.final, 1);
  // the count comes 3 frames after the return condition first held, not later
  const clean = run(base);
  const at85 = base.findIndex((v, i) => i > Math.round(3.3 * FPS) && v <= 30 - 0.85 * 30);
  assert.ok(clean.countedAt[0] - at85 >= CONFIRM_FRAMES - 1 && clean.countedAt[0] - at85 <= 6, `lag ${clean.countedAt[0] - at85}`);
});

test("pause_keeps_the_rep_in_progress", () => {
  const exc = signal([[1.5, 0, 0], [1.2, 0, 30], [0.3, 30, 30], [1.0, 30, 0], [1.5, 0, 0]]).map(wob);
  // the knee is hidden for 0.3 s on the way down and 0.2 s on the way up
  const a = Math.round(2.0 * FPS), b = Math.round(3.4 * FPS);
  const r = run(exc, (t) => ((t >= a && t < a + 9) || (t >= b && t < b + 6) ? "pause" : undefined));
  assert.equal(r.final, 1);
  assert.equal(r.reps.length, 1);
  assert.ok(Math.abs(r.reps[0].rom - 30) < 2, `rom ${r.reps[0].rom}`);
  // nothing is counted on a paused frame
  const during = run(exc, (t) => (t >= Math.round(3.0 * FPS) ? "pause" : undefined));
  assert.equal(during.countedAt.length, 0);
});

test("lock_drops_the_rep_in_progress_and_keeps_counted_reps", () => {
  const one = (b) => [[1.1, b, b + 28], [0.25, b + 28, b + 28], [0.9, b + 28, b], [0.8, b, b]];
  // rep 1, rep 2, then half-way down in rep 3 the athlete grabs the phone (2 s)
  // - the signal jumps around meanwhile. The phone ends up a little lower, so
  // the start posture reads 12 cm afterwards; two more reps follow.
  const before = signal([[1.5, 0, 0], ...one(0), ...one(0), [0.6, 0, 20]]);
  const handling = signal([[1.0, 20, -40], [1.0, -40, 12]]);
  const after = signal([[1.5, 12, 12], ...one(12), ...one(12)]);
  const exc = [...before, ...handling, ...after].map(wob);
  const l0 = before.length, l1 = l0 + handling.length;
  const r = run(exc, (t) => (t >= l0 && t < l1 ? "lock" : undefined));
  assert.equal(r.final, 4, `counted ${r.final}`);
  assert.equal(r.reps.length, 4);
  for (let i = 1; i < r.counts.length; i++) assert.ok(r.counts[i] >= r.counts[i - 1], "count went down");
  assert.ok(r.counts.slice(l0, l1).every((c) => c === 2), "locked: no count");
  assert.ok(r.phases.slice(l0, l1).every((p) => p === "HOLD"));
  assert.ok(r.reps[2].start >= l1, "the reps after the lock are segmented on frames after it");
  assert.ok(Math.abs(r.reps[2].rom - 28) < 2 && Math.abs(r.reps[3].rom - 28) < 2, "start posture learned afresh");
  // without the lock the same signal is miscounted (the handling is read as part of a rep)
  assert.notEqual(run(exc).final, 4, "the test signal must be able to fool an unguarded counter");
});

test("lock_right_after_the_count_keeps_that_rep", () => {
  const exc = signal([[1.5, 0, 0], [1.1, 0, 28], [0.25, 28, 28], [0.9, 28, 0], [1.5, 0, 0]]).map(wob);
  const plain = run(exc);
  const at = plain.countedAt[0] + 2;           // counted, exact end not yet known
  const r = run(exc, (t) => (t >= at ? "lock" : undefined));
  assert.equal(r.final, 1);
  assert.equal(r.reps.length, 1);
  assert.ok(r.reps[0].end <= at);
  assert.deepEqual(r.doneAt, [at]);            // closed by the lock itself
});

// ---------------------------------------------------------------------------
// camera position: calm detection + manual lock
// ---------------------------------------------------------------------------
test("detected_view_needs_two_equal_estimates_to_change", () => {
  const c = new LiveContext({});
  assert.equal(c._settleView("side"), "side");            // the first estimate is taken as it is
  assert.equal(c._settleView("oblique"), "side");         // one deviating estimate: ignored
  assert.equal(c._settleView("side"), "side");
  assert.equal(c._settleView("oblique"), "side");
  assert.equal(c._settleView("front"), "side");           // a different candidate starts again
  assert.equal(c._settleView("front"), "front");          // twice in a row: accepted
  assert.equal(c._settleView("side", true), "side");      // the set starts: the estimate of that moment
});

test("view_boundaries_have_a_hysteresis", () => {
  const at = (yaw, prev) => {
    const c = new LiveContext({});
    c.has3d = true; c.lat3 = [0.9, 0, 0.4]; c.yawDeg = yaw; c.viewAuto = prev;
    return c._detectView([]);
  };
  assert.equal(at(25, null), "side");
  assert.equal(at(26, null), "oblique");                  // no previous view: the plain thresholds (as in Python)
  assert.equal(at(27, "side"), "side");                   // 25 + 3: stays
  assert.equal(at(29, "side"), "oblique");
  assert.equal(at(23, "oblique"), "oblique");             // 25 - 3: stays
  assert.equal(at(21, "oblique"), "side");
  assert.equal(at(57, "oblique"), "oblique");
  assert.equal(at(59, "oblique"), "front");
  assert.equal(at(53, "front"), "front");
  assert.equal(at(51, "front"), "oblique");
});

test("manual_view_overrides_the_detection", () => {
  for (const v of ["side", "oblique"]) {
    const c = new LiveContext({ view: v });
    assert.equal(c._settleView("front"), v);
    assert.equal(c._settleView("front", true), v);
    assert.equal(c.viewAuto, "front");                    // the detection is still kept (shown in the report data)
  }
  const f = new LiveContext({ view: "front" });
  f._frontal = "back";
  assert.equal(f._settleView("side"), "back");            // "front" = frontal: which way the athlete faces stays detected
  f._frontal = "front";
  assert.equal(f._settleView("side"), "front");
  assert.equal(new LiveContext({ view: "auto" }).viewLock, null);
  assert.equal(new LiveContext({ view: "upside-down" }).viewLock, null);
  assert.equal(viewModeLabel("side", false, true), "側面モード（手動）");
  assert.equal(viewModeLabel("front", true, true), "正面モード（手動・一部項目省略）");
  assert.equal(viewModeLabel("front", true), "正面モード（一部項目省略）");
  assert.equal(viewModeLabel("side", false), "側面モード");
});

// ---------------------------------------------------------------------------
// start countdown
// ---------------------------------------------------------------------------
test("countdown_three_two_one_go", () => {
  assert.deepEqual(COUNTDOWN_CHOICES, [3, 5, 10]);
  const c = new Countdown(3, 1000);
  const seen = [], ticks = [], gos = [];
  for (let now = 1000; now <= 4400; now += 33) {
    const s = c.step(now);
    if (seen[seen.length - 1] !== s.remaining) seen.push(s.remaining);
    if (s.tick) ticks.push(s.remaining);
    if (s.go) gos.push(now);
  }
  assert.deepEqual(seen, [3, 2, 1, 0]);
  assert.deepEqual(ticks, [3, 2, 1]);                     // one beep per number
  assert.equal(gos.length, 1);                            // the set starts exactly once
  assert.ok(gos[0] >= 4000 && gos[0] < 4040, `go at ${gos[0]}`);
  // a stalled camera (no frames for 5 s) still ends it on the next frame
  const d = new Countdown(5, 0);
  d.step(10);
  assert.deepEqual(d.step(9000), { remaining: 0, tick: false, go: true });
  assert.equal(d.step(9033).go, false);
});

console.log(JSON.stringify(out));
