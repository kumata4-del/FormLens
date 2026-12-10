// Exercise-guide logic without a browser: data/guide.js (search + body-part
// filter of the exercise list, pose labels, the start <-> peak cycle of the viewer)
// against the real exercise registry.
//   node mobile/tests/guide.test.mjs  ->  JSON { <case>: null | "what failed" }
// Checked by tests/test_mobile_app.py.
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const js = (p) => pathToFileURL(join(here, "..", "js", p)).href;
const G = await import(js("data/guide.js"));
const { listExercises, BODY_PARTS } = await import(js("exercises/index.js"));

const LIST = listExercises();
const keys = (opts) => G.filterExercises(LIST, opts).map((e) => e.key);

const out = {};
function test(name, fn) {
  try { fn(); out[name] = null; } catch (e) { out[name] = String(e.message || e).slice(0, 600); }
}

test("fold", () => {
  assert.equal(G.fold("すくわっと"), G.fold("スクワット"));             // hiragana -> katakana
  assert.equal(G.fold("ｽｸﾜｯﾄ"), G.fold("スクワット"));                  // half-width kana
  assert.equal(G.fold("ＢＥＮＣＨ　Press"), "benchpress");             // full-width letters, case, spaces
  assert.equal(G.fold("ルーマニアンデッドリフト（RDL）"), "ルーマニアンデッドリフトrdl");
  assert.equal(G.fold("脚・臀部"), "脚臀部");
  assert.equal(G.fold("bench_press"), G.fold("Bench Press"));
  assert.equal(G.fold(null), "");
  assert.equal(G.fold(undefined), "");
});

test("list_is_complete", () => {
  assert.equal(LIST.length, 36);
  for (const e of LIST) {
    assert.ok(e.musclesJa.length >= 1 && e.musclesJa.every((m) => m && !/^[a-z_]+$/.test(m)), `${e.key}: muscle names`);
    assert.ok(e.howTo && e.howTo.points.length >= 2 && e.howTo.breathing && e.howTo.ng.length >= 1, `${e.key}: how to`);
    assert.ok(["eccentric", "concentric"].includes(e.firstPhase), `${e.key}: first phase`);
  }
});

test("filter_by_part", () => {
  assert.equal(keys().length, 36);
  assert.equal(keys({ part: G.ALL }).length, 36);
  let sum = 0;
  for (const part of Object.keys(BODY_PARTS)) {
    const hit = G.filterExercises(LIST, { part });
    assert.ok(hit.length >= 5 && hit.every((e) => e.bodyPart === part), part);
    sum += hit.length;
  }
  assert.equal(sum, 36);
  assert.deepEqual(keys({ part: "nowhere" }), []);
  assert.deepEqual(keys({ part: "legs" }), LIST.filter((e) => e.bodyPart === "legs").map((e) => e.key));   // order kept
});

test("search", () => {
  assert.deepEqual(keys({ query: "スクワット" }), ["squat", "bulgarian_squat"]);
  assert.deepEqual(keys({ query: "すくわっと" }), ["squat", "bulgarian_squat"]);
  assert.deepEqual(keys({ query: "SQUAT" }), ["squat", "bulgarian_squat"]);
  assert.deepEqual(keys({ query: "curl" }), ["curl", "hammer_curl", "incline_curl"]);
  assert.deepEqual(keys({ query: "rdl" }), ["romanian_deadlift"]);
  assert.deepEqual(keys({ query: "bench press" }), ["bench_press"]);            // every word, in the English name / key
  // by target muscle and by body part
  const pecs = keys({ query: "大胸筋" });
  assert.equal(pecs.length, 7);
  assert.ok(pecs.every((k) => LIST.find((e) => e.key === k).bodyPart === "chest"));
  assert.deepEqual(keys({ query: "体幹" }), keys({ part: "core" }));
  // every word must match; the kind of space does not matter
  assert.deepEqual(keys({ query: "ダンベル　プレス" }), ["dumbbell_press"]);
  assert.deepEqual(keys({ query: "  プレス   ダンベル " }), ["dumbbell_press"]);
  assert.deepEqual(keys({ query: "スクワット 大胸筋" }), []);
  assert.deepEqual(keys({ query: "zzz" }), []);
  // blank query = no restriction
  assert.equal(keys({ query: "   " }).length, 36);
  assert.equal(keys({ query: null }).length, 36);
});

test("search_within_part", () => {
  assert.deepEqual(keys({ part: "chest", query: "プレス" }), keys({ query: "プレス" }).filter((k) => LIST.find((e) => e.key === k).bodyPart === "chest"));
  assert.ok(keys({ part: "chest", query: "プレス" }).includes("bench_press"));
  assert.ok(!keys({ part: "chest", query: "プレス" }).includes("shoulder_press"));
  assert.deepEqual(keys({ part: "chest", query: "スクワット" }), []);
  assert.equal(keys({ part: G.ALL, query: "スクワット" }).length, 2);
});

test("part_short", () => {
  assert.deepEqual(Object.values(BODY_PARTS).map(G.partShort), ["脚", "胸", "背中", "肩", "腕", "体幹"]);
  assert.equal(G.partShort(undefined), "");
});

test("pose_label", () => {
  const ex = (k) => LIST.find((e) => e.key === k);
  assert.deepEqual(G.poseLabel("start", ex("squat")), { en: "START", ja: "開始姿勢" });
  assert.deepEqual(G.poseLabel("peak", ex("squat")), { en: "BOTTOM", ja: "ボトム姿勢" });         // starts by lowering
  assert.deepEqual(G.poseLabel("peak", ex("bench_press")), { en: "BOTTOM", ja: "ボトム姿勢" });
  assert.deepEqual(G.poseLabel("peak", ex("curl")), { en: "PEAK", ja: "最大収縮姿勢" });          // starts by lifting
  assert.deepEqual(G.poseLabel("peak", ex("pull_up")), { en: "PEAK", ja: "最大収縮姿勢" });
  assert.deepEqual(G.poseLabel("peak", ex("plank")), { en: "HOLD", ja: "保持姿勢" });
  assert.deepEqual(G.poseLabel("start", ex("plank")), { en: "START", ja: "開始姿勢" });
  assert.deepEqual(G.poseLabel("peak"), { en: "BOTTOM", ja: "ボトム姿勢" });
});

test("guide_poses", () => {
  const ex = (k) => LIST.find((e) => e.key === k);
  assert.deepEqual(G.guidePoses(ex("squat")), ["start", "peak"]);
  assert.deepEqual(G.guidePoses(), ["start", "peak"]);
  // a hold has nothing that moves: its guide is the hold picture alone, so nothing switches
  assert.deepEqual(G.guidePoses(ex("plank")), ["peak"]);
  assert.deepEqual(LIST.filter((e) => G.guidePoses(e).length === 1).map((e) => e.key).sort(), ["plank", "side_plank"]);
});

test("cycle_auto", () => {
  assert.equal(G.POSE_PERIOD_MS, 1500);
  const c = new G.PoseCycle(2, { now: 1000 });
  assert.equal(c.index, 0);
  assert.ok(c.playing);
  assert.equal(c.tick(1100), false);
  assert.equal(c.tick(2499), false);
  assert.equal(c.tick(2500), true);
  assert.equal(c.index, 1);
  assert.equal(c.tick(2600), false);
  assert.equal(c.tick(3999), false);
  assert.equal(c.tick(4000), true);
  assert.equal(c.index, 0);
  // a late clock (tab in the background) moves one step and starts a full period
  assert.equal(c.tick(60000), true);
  assert.equal(c.index, 1);
  assert.equal(c.tick(61499), false);
  assert.equal(c.tick(61500), true);
  // custom period
  const fast = new G.PoseCycle(3, { periodMs: 100, now: 0 });
  assert.deepEqual([100, 200, 300, 400].map((t) => (fast.tick(t), fast.index)), [1, 2, 0, 1]);
});

test("cycle_manual", () => {
  const c = new G.PoseCycle(2, { now: 0 });
  assert.equal(c.step(1), true);
  assert.equal(c.index, 1);
  assert.equal(c.playing, false);                    // an arrow pauses auto-play
  assert.equal(c.tick(99999), false);
  assert.equal(c.index, 1);
  c.step(1);
  assert.equal(c.index, 0);                          // wraps
  c.step(-1);
  assert.equal(c.index, 1);
  // play again: a full period from now
  assert.equal(c.toggle(5000), true);
  assert.equal(c.tick(6499), false);
  assert.equal(c.tick(6500), true);
  assert.equal(c.index, 0);
  assert.equal(c.toggle(6600), false);
  assert.equal(c.tick(99999), false);
  // starts paused when asked to (reduced motion)
  const still = new G.PoseCycle(2, { playing: false, now: 0 });
  assert.equal(still.tick(5000), false);
  assert.equal(still.toggle(5000), true);
});

test("cycle_single_frame", () => {
  for (const n of [0, 1]) {
    const c = new G.PoseCycle(n, { now: 0 });
    assert.equal(c.playing, false);
    assert.equal(c.tick(99999), false);
    assert.equal(c.step(1), false);
    assert.equal(c.toggle(0), false);
    assert.equal(c.index, 0);
  }
});

console.log(JSON.stringify(out, null, 1));
