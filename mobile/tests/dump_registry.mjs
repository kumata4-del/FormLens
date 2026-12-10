// Dump the declarative part of every registered exercise (as built from
// specs.generated.js) in the spec's own snake_case layout, so the Python tests
// can compare it 1:1 with specs/exercises.json and with the Python registry.
//   node mobile/tests/dump_registry.mjs
import { readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const exDir = join(here, "..", "js", "exercises");
// index.js is what the app loads; with --all every module in the directory is
// loaded instead (exercises under development that are not registered yet)
if (process.argv.includes("--all")) {
  for (const f of readdirSync(exDir).sort()) {
    if (!f.endsWith(".js") || ["base.js", "common.js", "press.js", "index.js", "specs.generated.js"].includes(f)) continue;
    try { await import(pathToFileURL(join(exDir, f)).href); }
    catch (e) { console.error(`[dump_registry] ${f} failed to load: ${e.message}`); }
  }
}
const { REGISTRY } = await import(pathToFileURL(join(exDir, "index.js")).href);
const { BODY_PARTS, CAMERA_LABELS, MUSCLES } = await import(pathToFileURL(join(here, "..", "js", "exercises", "base.js")).href);

const metric = (m) => ({ key: m.key, label: m.label, label_ja: m.labelJa, unit: m.unit, good: m.good, warn: m.warn,
  phases: m.phases, segments: m.segments, fmt: m.fmt, hud: m.hud, views: m.views });
const rule = (r) => ({ key: r.key, label: r.label, feature: typeof r.feature === "function" ? "fn" : r.feature,
  good: r.good, tolerance: r.tolerance, max_deduction: r.maxDeduction, unit: r.unit, fmt: r.fmt, good_msg: r.goodMsg,
  low_msg: r.lowMsg, high_msg: r.highMsg, advice_low: r.adviceLow, advice_high: r.adviceHigh, variants: r.variants,
  views: r.views });

const out = { body_parts: BODY_PARTS, camera_labels: CAMERA_LABELS, muscles: MUSCLES, exercises: {} };
for (const [key, ex] of Object.entries(REGISTRY)) {
  out.exercises[key] = {
    name: ex.name, name_ja: ex.nameJa, body_part: ex.bodyPart, order: ex.order, mode: ex.mode,
    camera_angle: ex.cameraAngle, description_ja: ex.descriptionJa, first_phase: ex.firstPhase,
    primary_muscles: ex.primaryMuscles, how_to: ex.howTo, muscles_ja: ex.info().musclesJa,
    min_rom_frac: ex.minRomFrac, min_rep_s: ex.minRepS, min_rom: ex.minRom, velocity_point: ex.velocityPoint,
    velocity_axis: ex.velocityAxis, window_s: ex.windowS, excursion_unit: ex.excursionUnit,
    variants: ex.variants.map((v) => ({ key: v.key, label: v.label, label_ja: v.labelJa, default: !v.when })),
    rep_tags: ex.repTags.map((t) => ({ key: t.key, label_ja: t.labelJa })),
    metrics: ex.trackedMetrics.map(metric),
    contour_checks: ex.contourChecks.map((c) => ({ key: c.key, label: c.label, label_ja: c.labelJa, relative: c.relative,
      good: c.good, warn: c.warn, phases: c.phases, segments: c.segments, views: c.views,
      roi: { s_range: c.roi.sRange, depth: c.roi.depth, n_rays: c.roi.nRays } })),
    rules: ex.scoringRules.map(rule),
    ghost: { root: ex.ghostRoot, views: ex.ghostViews, both_sides: ex.ghostBothSides, keyframes: ex.ghostKeyframes },
    rep_angle: ex.repAngle ? { joints: ex.repAngle.joints, min_rom: ex.repAngle.minRom, ready: ex.repAngle.ready, sides: ex.repAngle.sides } : null,
    has: { excursion: Object.hasOwn(ex, "excursion"), holding: Object.hasOwn(ex, "holding") },
    inline: ex._inline ? {
      metrics: Object.values(ex._inline.metrics).map(metric),
      rules: Object.values(ex._inline.rules).map(rule),
    } : null,
  };
}
console.log(JSON.stringify(out));
