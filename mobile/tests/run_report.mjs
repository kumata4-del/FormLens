// Build the set report (mobile/js/report.js) for a few representative sets by
// replaying demo streams through the live pipeline.
//   node mobile/tests/run_report.mjs [outDir]
//     -> JSON { <case>: { units, embed, saved } }   (embed / saved: report HTML)
//     with outDir: also writes <case>.html (embedded variant) for visual checks
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const js = (p) => pathToFileURL(join(here, "..", "js", p)).href;
const { getExercise } = await import(js("exercises/index.js"));
const { LivePipeline } = await import(js("engine/pipeline.js"));
const { decodeDemo } = await import(js("demo.js"));
const { buildReportHTML, variantBadge, tone } = await import(js("report.js"));

/** stop: null = whole set, "one" = just after the first counted rep, number = first N frames */
function analyse(file, key, stop = null) {
  const data = JSON.parse(readFileSync(join(here, "..", "demo", file), "utf-8"));
  const frames = decodeDemo(data);
  const pipe = new LivePipeline(getExercise(key), { heightCm: data.heightCm, setNumber: 2 });
  let reps = 0, left = Infinity;
  for (const [i, f] of frames.entries()) {
    if (typeof stop === "number" && i >= stop) break;
    const st = pipe.process(f.lm.map(([x, y, v]) => ({ x, y, visibility: v })), f.t, data.width, data.height,
      f.w ? f.w.map(([x, y, z]) => ({ x, y, z })) : null, null);
    for (const ev of st?.events || []) if (ev.type === "rep") reps++;
    if (stop === "one" && reps >= 1 && left === Infinity) left = 8;
    if (--left <= 0) break;
  }
  return pipe.finish();
}

const CASES = {
  squat: ["squat.json", "squat", null],
  squat_front: ["views/squat@front.json", "squat", null],
  bench_press: ["bench_press.json", "bench_press", null],
  plank: ["plank.json", "plank", null],
  squat_one: ["squat.json", "squat", "one"],
  squat_none: ["squat.json", "squat", 12],
};
const outDir = process.argv[2];
if (outDir) mkdirSync(outDir, { recursive: true });
const date = new Date(2026, 11, 9, 14, 5);
const out = {};
for (const [name, [file, key, stop]] of Object.entries(CASES)) {
  const res = analyse(file, key, stop);
  const embed = buildReportHTML(res, { date, embed: true, hasVideo: name !== "plank", nextSet: 3 });
  const saved = buildReportHTML(res, { date, videoName: "set2.mp4" });
  out[name] = { units: res.units.length, frames: res.frames, variant: res.variant?.labelJa ?? null, name: res.exercise.nameJa,
    skipped: res.summary.skipped.length, embed, saved };
  if (outDir) writeFileSync(join(outDir, `${name}.html`), embed);
}
out["@badge"] = {
  same: variantBadge("バーベルベンチプレス", "バーベルベンチプレス"),
  contained: variantBadge("ルーマニアンデッドリフト（RDL）", "ルーマニアンデッドリフト"),
  paren: variantBadge("サイドプランク", "サイドプランク（肘つき）"),
  other: variantBadge("デッドリフト", "スモウデッドリフト"),
};
out["@tone"] = [95, 75, 40, null].map(tone);
console.log(JSON.stringify(out));
