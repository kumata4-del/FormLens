// Training-log logic without a browser: data/stats.js, data/store.js (in-memory
// backend), data/timer.js.
//   node mobile/tests/log.test.mjs  ->  JSON { <case>: null | "what failed" }
// Checked by tests/test_mobile_app.py.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const js = (p) => pathToFileURL(join(here, "..", "js", p)).href;
const S = await import(js("data/stats.js"));
const { Store, MemoryBackend, cleanSet } = await import(js("data/store.js"));
const { IntervalTimer, fmtClock } = await import(js("data/timer.js"));

const out = {};
async function test(name, fn) {
  try { await fn(); out[name] = null; } catch (e) { out[name] = String(e.message || e).slice(0, 600); }
}
const near = (a, b, tol = 1e-6) => assert.ok(Math.abs(a - b) <= tol, `${a} != ${b}`);
let seq = 0;
const set = (date, exercise, weightKg, reps, extra = {}) => cleanSet({ id: `s${++seq}`, date, exercise, order: seq, weightKg, reps, ...extra });

// Wednesday 2026-12-09; the week starts on Monday 12-07
const TODAY = "2026-12-09";
const LOG = [
  set("2026-12-09", "squat", 60, 8, { score: 92 }),
  set("2026-12-09", "squat", 62.5, 5, { score: 88 }),
  set("2026-12-09", "squat", 70, 3, { assisted: true }),               // assisted: no PR
  set("2026-12-09", "squat", 100, 5, { demo: true, source: "demo", score: 99 }),   // demo: never counted
  set("2026-12-09", "squat", 62.5, null, { targetReps: 5 }),            // planned, not performed
  set("2026-12-07", "bench_press", 40, 10),
  set("2026-12-02", "squat", 55, 8, { score: 80 }),
  set("2026-12-02", "squat", 55, 7, { score: 84 }),
  set("2026-12-02", "plank", null, null, { holdS: 45, score: 90 }),
  set("2026-11-10", "squat", 50, 10),
  set("2026-10-01", "squat", 45, 10),
];

await test("e1rm_epley", () => {
  near(S.e1rm(60, 8), 76);
  near(S.e1rm(100, 1), 100);                 // a single is its own 1RM
  near(S.e1rm(100, 30), 200);
  assert.equal(S.e1rm(0, 5), null);
  assert.equal(S.e1rm(60, 0), null);
  assert.equal(S.e1rm(null, 5), null);
});

await test("pct_table", () => {
  const t = S.pctTable(100);
  assert.deepEqual(t.map((r) => r.pct), [100, 95, 90, 85, 80, 75, 70, 65, 60, 55, 50]);
  near(t[2].weight, 90);
  assert.equal(t[4].reps, 8);                // 80 % -> 30 x (1 / 0.8 - 1) = 7.5 -> 8
  assert.ok(t.every((r, i) => i === 0 || r.reps >= t[i - 1].reps));
});

await test("units", () => {
  near(S.toUnit(100, "lbs"), 220.46226218);
  near(S.fromUnit(S.toUnit(62.5, "lbs"), "lbs"), 62.5, 1e-9);
  assert.equal(S.fmtWeight(62.5, "kg"), "62.5");
  assert.equal(S.fmtWeight(60, "kg"), "60");
  assert.equal(S.fmtWeight(62.5, "lbs"), "137.8");
  assert.equal(S.fmtWeight(S.fromUnit(135, "lbs"), "lbs"), "135");
  assert.equal(S.fmtWeight(null), "");
  assert.equal(S.fmtLoad(3170, "kg"), "3.17 t");
  assert.equal(S.fmtLoad(12345, "kg"), "12.3 t");
  assert.equal(S.fmtLoad(0, "kg"), "0.00 t");
  assert.equal(S.fmtLoad(1000, "lbs"), "2.2 k lb");
  assert.equal(S.parseNum("62,5"), 62.5);
  assert.equal(S.parseNum(" 60kg"), 60);
  assert.equal(S.parseNum(""), null);
  assert.deepEqual(S.STEP, { kg: 2.5, lbs: 5 });
  assert.deepEqual(S.TIMER_PRESETS, [60, 90, 120, 180, 240]);
});

await test("dates", () => {
  assert.equal(S.weekStart("2026-12-09"), "2026-12-07");
  assert.equal(S.weekStart("2026-12-07"), "2026-12-07");
  assert.equal(S.weekStart("2026-12-13"), "2026-12-07");      // Sunday closes the week
  assert.equal(S.addDays("2026-12-31", 1), "2027-01-01");
  assert.equal(S.addDays("2026-03-01", -1), "2026-02-28");
  assert.equal(S.daysBetween("2026-12-02", "2026-12-09"), 7);
  assert.equal(S.agoLabel("2026-12-09", TODAY), "今日");
  assert.equal(S.agoLabel("2026-12-08", TODAY), "昨日");
  assert.equal(S.agoLabel("2026-12-02", TODAY), "1週間前");
  assert.equal(S.dateKey(new Date(2026, 0, 5)), "2026-01-05");
});

await test("calendar", () => {
  const g = S.monthGrid(2026, 11, LOG, TODAY);
  assert.equal(g.weeks[0][0].key, "2026-11-30");              // Monday-start grid
  assert.ok(g.weeks.every((w) => w.length === 7));
  const cells = g.weeks.flat();
  assert.deepEqual(cells.filter((c) => c.trained).map((c) => c.key), ["2026-12-02", "2026-12-07", "2026-12-09"]);
  assert.equal(g.monthDays, 3);
  assert.equal(g.totalDays, 5);
  assert.equal(cells.find((c) => c.today).key, TODAY);
  assert.ok(cells.find((c) => c.key === "2026-12-10").future);
  assert.ok(!cells.find((c) => c.key === "2026-11-30").inMonth);
  assert.equal(S.monthGrid(2026, 10, LOG, TODAY).monthDays, 1);
  // a demo-only or planned-only day is not a training day
  assert.equal(S.monthGrid(2026, 11, [set("2026-12-05", "squat", 60, 5, { demo: true }), set("2026-12-06", "squat", 60, null)], TODAY).totalDays, 0);
});

await test("volume_summary", () => {
  const v = S.volumeSummary(LOG, TODAY);
  const today = 60 * 8 + 62.5 * 5 + 70 * 3, bench = 400, dec2 = 55 * 15;
  near(v.last7, today + bench);                                // 12-03 .. 12-09
  near(v.last28, today + bench + dec2);                        // 11-12 .. 12-09 (11-10 is out)
  near(v.total, today + bench + dec2 + 500 + 450);
  assert.deepEqual(v.weeks.map((w) => w.label), ["5週前", "4週前", "3週前", "2週前", "先週", "今週"]);
  near(v.weeks[5].volume, today + bench);
  near(v.weeks[4].volume, dec2);
  near(v.weeks[1].volume, 500);                                // week of 11-09
  assert.equal(v.weeks[5].days, 2);
  assert.equal(v.weeks[5].sets, 4);
  assert.equal(v.weeks[5].start, "2026-12-07");
});

await test("pr_last_series", () => {
  const pr = S.prOf(LOG, "squat");
  assert.equal(pr.maxWeightKg, 62.5);                          // 70 was assisted, 100 was a demo
  near(pr.maxE1rmKg, 76);
  assert.equal(pr.e1rmDate, "2026-12-09");
  assert.equal(S.prOf(LOG, "plank").maxWeightKg, null);
  const last = S.lastSession(LOG, "squat", TODAY);
  assert.equal(last.date, "2026-12-02");
  assert.deepEqual(last.sets.map((s) => [s.weightKg, s.reps]), [[55, 8], [55, 7]]);
  near(last.avgScore, 82);
  assert.equal(S.lastSession(LOG, "squat", "2026-10-01"), null);
  assert.equal(S.lastSession(LOG, "lat_pulldown", TODAY), null);
  assert.equal(S.rowsOf(LOG, "squat", TODAY).length, 5);       // the table also shows planned and demo rows
  const ser = S.exerciseSeries(LOG, "squat");
  assert.deepEqual(ser.map((d) => d.date), ["2026-10-01", "2026-11-10", "2026-12-02", "2026-12-09"]);
  const d = ser.at(-1);
  assert.equal(d.maxWeightKg, 62.5);
  near(d.maxE1rmKg, 76);
  near(d.volumeKg, 60 * 8 + 62.5 * 5 + 70 * 3);
  near(d.avgScore, 90);
  assert.equal(d.nSets, 3);
  assert.equal(ser[0].avgScore, null);
  assert.equal(S.exerciseSeries(LOG, "plank")[0].holdS, 45);
});

await test("weekly_parts_sessions", () => {
  const partOf = (k) => ({ squat: "legs", bench_press: "chest", plank: "core" }[k]);
  const w = S.weeklyPartSets(LOG, partOf, ["legs", "chest", "back", "core"], TODAY);
  assert.deepEqual(w, { legs: { thisWeek: 3, lastWeek: 2 }, chest: { thisWeek: 1, lastWeek: 0 }, back: { thisWeek: 0, lastWeek: 0 }, core: { thisWeek: 0, lastWeek: 1 } });
  const ses = S.sessions(LOG);
  assert.deepEqual(ses.map((d) => d.date), ["2026-12-09", "2026-12-07", "2026-12-02", "2026-11-10", "2026-10-01"]);
  assert.equal(ses[0].nSets, 3);
  assert.equal(ses[2].exercises.length, 2);
  const withDemo = S.sessions(LOG, { includeDemo: true })[0];
  assert.equal(withDemo.nSets, 4);
  near(withDemo.volume, ses[0].volume);                        // a demo set carries no load
});

await test("csv", () => {
  const csv = S.toCSV([...LOG, set("2026-12-09", "squat", 60, 5, { memo: 'said "ok", fine\nnext' })], (k) => ({ nameJa: `名前:${k}`, bodyPartJa: "部位" }));
  const lines = csv.split("\r\n");
  assert.ok(lines[0].startsWith("date,exercise_id,exercise,body_part,set,weight_kg,reps,hold_s,est_1rm_kg,volume_kg,form_score"));
  assert.ok(lines[1].startsWith("2026-10-01,squat,名前:squat,部位,1,45,10,,60.0,450,"));
  assert.ok(csv.includes('"said ""ok"", fine\nnext"'));
  assert.ok(csv.includes(",demo,"));
  assert.ok(!csv.includes("62.5,,"));                          // the planned row is not exported
  assert.ok(csv.includes("2026-12-02,plank,名前:plank,部位,1,,,45,,,90,"));
  assert.ok(csv.endsWith("\r\n"));
});

await test("row_from_result", () => {
  const res = { exercise: { mode: "rep" }, units: [{}, {}, {}, {}], summary: { scoreAvg: 87.449, velocityBest: 0.83,
    lostPoints: [{ label: "膝が内側に入る", avgDeduction: 4.25 }, { label: "バー軌道", avgDeduction: 2 }, { label: "三つ目", avgDeduction: 1 }] } };
  assert.deepEqual(S.rowFromResult(res), { reps: 4, holdS: null, score: 87.4, bestVel: 0.83, memo: "改善: 膝が内側に入る（−4.3） / バー軌道（−2.0）" });
  const iso = S.rowFromResult({ exercise: { mode: "isometric" }, units: [{}, {}], summary: { scoreAvg: 91, holdS: 44.6, lostPoints: [] } });
  assert.deepEqual(iso, { reps: null, holdS: 45, score: 91, bestVel: null, memo: "" });
});

await test("store_roundtrip", async () => {
  const backend = new MemoryBackend();
  const store = await new Store(backend).init();
  let changes = 0;
  store.addEventListener("change", () => changes++);
  const a = await store.addSet({ exercise: "squat", date: TODAY, order: 1, weightKg: 60, reps: 8 });
  const b = await store.addSet({ exercise: "squat", date: TODAY, order: 2, weightKg: 60 }, { silent: true });
  assert.equal(changes, 1);
  assert.equal(a.source, "manual");
  assert.equal(b.reps, null);
  await assert.rejects(store.addSet({ exercise: "squat", date: "9 Dec" }));
  const rid = await store.saveReport(b.id, { units: [{ score: 90 }], summary: { scoreAvg: 90, bad: NaN } }, { exercise: "squat", date: TODAY });
  const upd = await store.updateSet(b.id, { reps: 6, score: 90, reportId: rid, source: "camera", weightKg: -5 }, { silent: true });
  assert.equal(upd.reps, 6);
  assert.equal(upd.weightKg, null);                            // negative weights are dropped
  assert.equal((await store.getReport(rid)).result.summary.bad, null);   // NaN never reaches the JSON backup
  await store.set("settings", { unit: "lbs" });
  await store.set("timer", { duration: 90, endAt: 1 });
  // a second Store on the same backend sees everything (what a reload does)
  const again = await new Store(backend).init();
  assert.equal(again.sets.length, 2);
  assert.deepEqual(again.get("settings"), { unit: "lbs" });
  assert.equal(again.sets.find((s) => s.id === b.id).reportId, rid);

  const backup = JSON.parse(JSON.stringify(await store.exportAll()));
  assert.equal(backup.app, "formlens");
  assert.equal(backup.sets.length, 2);
  assert.equal(backup.reports.length, 1);
  assert.deepEqual(backup.kv.map((r) => r.key), ["settings"]);
  await store.clearAll();
  assert.equal(store.sets.length, 0);
  assert.equal(store.get("settings", "none"), "none");
  assert.equal(await store.getReport(rid), undefined);
  const r = await store.importAll(backup, { mode: "replace" });
  assert.deepEqual(r, { sets: 2, reports: 1, skipped: 0 });
  assert.equal((await store.getReport(rid)).setId, b.id);
  assert.deepEqual(store.get("settings"), { unit: "lbs" });
  // merge keeps what is there, overwrites by id, skips broken rows
  const extra = { app: "formlens", version: 1, sets: [{ ...backup.sets[0], reps: 12 }, { id: "new", exercise: "plank", date: TODAY, holdS: 30 }, { exercise: "x" }] };
  const m = await store.importAll(extra, { mode: "merge" });
  assert.deepEqual(m, { sets: 2, reports: 0, skipped: 1 });
  assert.equal(store.sets.length, 3);
  assert.equal(store.sets.find((s) => s.id === a.id).reps, 12);
  await assert.rejects(store.importAll({ app: "other", sets: [] }));
  await assert.rejects(store.importAll({ app: "formlens", version: 99, sets: [] }));
  assert.equal(store.sets.length, 3);                          // a rejected file changes nothing
  // deleting a set removes its report
  await store.deleteSet(b.id);
  assert.equal(await store.getReport(rid), undefined);
});

await test("store_prune", async () => {
  const store = await new Store(new MemoryBackend()).init();
  const add = (p) => store.addSet({ exercise: "squat", order: 1, ...p }, { silent: true });
  const keep1 = await add({ date: "2026-12-01", weightKg: 60, reps: 5 });           // performed
  await add({ date: "2026-12-01", weightKg: 60, targetReps: 5 });                    // planned, old
  await add({ date: TODAY });                                                        // blank row of today
  const keep2 = await add({ date: TODAY, weightKg: 60, targetReps: 5 });             // today's plan stays
  const keep3 = await add({ date: TODAY, holdS: 30 });
  assert.equal(await store.prune(TODAY), 2);
  assert.deepEqual(store.sets.map((s) => s.id).sort(), [keep1.id, keep2.id, keep3.id].sort());
});

await test("timer", () => {
  let now = 1_000_000, done = 0;
  const t = new IntervalTimer({ now: () => now, onDone: () => done++ });
  assert.equal(t.remainingMs(), 120000);
  assert.ok(!t.active);
  t.start(90);
  assert.ok(t.running);
  now += 30000;
  assert.equal(t.remainingMs(), 60000);
  near(t.progress(), 1 / 3);
  assert.equal(fmtClock(t.remainingMs()), "1:00");
  t.pause(); now += 500000;
  assert.ok(t.paused);
  assert.equal(t.remainingMs(), 60000);                        // a paused timer does not run down
  assert.equal(t.tick(), false);
  t.resume(); t.add(15); now += 74000;
  assert.equal(t.tick(), false);
  assert.equal(fmtClock(t.remainingMs()), "0:01");
  now += 1000;
  assert.equal(t.tick(), true);
  assert.equal(done, 1);
  assert.equal(t.tick(), false);                               // fires once
  assert.ok(!t.active);
  assert.equal(t.duration, 90);
  // survives a reload while running; a run that ended while closed is simply over
  t.start(60); now += 10000;
  const saved = JSON.parse(JSON.stringify(t));
  const u = new IntervalTimer({ now: () => now });
  u.restore(saved);
  assert.ok(u.running);
  assert.equal(u.remainingMs(), 50000);
  now += 60000;
  const v = new IntervalTimer({ now: () => now, onDone: () => done++ });
  v.restore(saved);
  assert.ok(!v.active);
  assert.equal(done, 1);
  t.reset(); t.toggle();
  assert.ok(t.running);                                        // toggle from idle starts the chosen interval
  assert.equal(fmtClock(240000), "4:00");
  assert.equal(fmtClock(500), "0:01");
});

console.log(JSON.stringify(out, null, 1));
