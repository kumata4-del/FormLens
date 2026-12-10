// Declarative exercise plugin interface - port of formlens/exercises/base.py.
//
// An exercise is a plain object created with defineExercise({...}) that
// declares identity, variants, rep tags, tracked metrics, contour checks,
// scoring rules and ghost keyframes, and implements ONE per-frame signal:
//   excursion(c) -> number   (rep_based: ~0 at the start posture, grows with the movement)
//   holding(c)   -> boolean  (isometric: true while the hold is held)
// Metric functions are per-frame: fn(c) -> number, evaluated at frame c.t.
// Rule features: "metric@agg[/PHASE]" | builtin name | (ctx, rep) => number
// where ctx.series[key] is the per-frame history array of a metric.
import { interpKeyframes, GhostModel } from "../engine/ghost.js";
import { LumbarROI } from "../engine/contour.js";
import { band } from "../engine/geometry.js";
import SPECS from "./specs.generated.js";

export { band, LumbarROI, SPECS };

export const REGISTRY = {};
// Shared specification (specs/exercises.json): single source of truth for
// every declarative value. Code supplies only the measuring functions.
export const BODY_PARTS = SPECS.body_parts;
export const CAMERA_LABELS = SPECS.camera_labels;
export const MUSCLES = SPECS.muscles || {};       // muscle key -> Japanese name

export function inRange(v, rng) {
  if (rng == null || v == null || !Number.isFinite(v)) return true;
  const [lo, hi] = rng;
  return (lo == null || v >= lo) && (hi == null || v <= hi);
}

/** Python-style "{:.1f}" / "{:+.0f}" formatter (subset used by the rules). */
export function pyfmt(fmt, v) {
  if (v == null || !Number.isFinite(v)) return "--";
  const m = /\{:(\+)?\.(\d+)f\}/.exec(fmt);
  if (!m) return String(v);
  let s = v.toFixed(Number(m[2]));
  if (/^-0(\.0+)?$/.test(s)) s = s.slice(1);          // "-0" -> "0" like Python's rounding display
  if (m[1] && !s.startsWith("-")) s = "+" + s;
  return fmt.replace(m[0], s);
}

export class Metric {
  constructor({ key, label, fn, unit = "°", good = null, warn = null, phases = null, segments = [],
    fmt = "{:.0f}", hud = true, labelJa = "", views = null }) {
    Object.assign(this, { key, label, fn, unit, good, warn, phases, segments, fmt, hud, labelJa, views });
  }
  status(v, phase) {
    if (v == null || !Number.isFinite(v)) return "";
    if (this.phases && !this.phases.includes(phase)) return "";
    if (this.good == null && this.warn == null) return "";
    if (inRange(v, this.good)) return "good";
    if (this.warn != null && inRange(v, this.warn)) return "warn";
    return "bad";
  }
}

export class ContourCheck {
  constructor({ key = "low_back", label = "LOW BACK", labelJa = "腰部の丸まり/反り", roi = new LumbarROI(),
    relative = true, good = [-8, 8], warn = [-15, 15], phases = null, segments = ["trunk"], views = ["side"] } = {}) {
    // views: the back edge is a silhouette only side-on
    Object.assign(this, { key, label, labelJa, roi, relative, good, warn, phases, segments, views });
  }
  toMetric() {
    const { roi, relative, key } = this;
    const fn = (c) => {
      const x = c.lumbarCurve(roi);
      return relative ? c.relativeToBaseline(`contour:${key}`, x) : x;
    };
    return new Metric({ key, label: this.label, fn, unit: "°", good: this.good, warn: this.warn,
      phases: this.phases, segments: this.segments, fmt: "{:+.0f}", labelJa: this.labelJa, views: this.views });
  }
}

export class Rule {
  constructor({ key, label, feature, good, tol, max, unit = "°", fmt = "{:.0f}", goodMsg = "", lowMsg = "",
    highMsg = "", adviceLow = "", adviceHigh = "", variants = null, views = null }) {
    Object.assign(this, { key, label, feature, good, tolerance: tol, maxDeduction: max, unit, fmt,
      goodMsg, lowMsg, highMsg, adviceLow, adviceHigh, variants, views });
  }
  /** -> [deduction, side] side in '', 'low', 'high' */
  evaluate(value) {
    if (value == null || !Number.isFinite(value) || this.good == null) return [0, ""];
    const [lo, hi] = this.good;
    if (lo != null && value < lo) return [Math.min(1, (lo - value) / this.tolerance) * this.maxDeduction, "low"];
    if (hi != null && value > hi) return [Math.min(1, (value - hi) / this.tolerance) * this.maxDeduction, "high"];
    return [0, ""];
  }
  fmtValue(v) { return pyfmt(this.fmt, v); }
  message(kind, value) {
    const [lo, hi] = this.good || [null, null];
    const tpl = { good: this.goodMsg, low: this.lowMsg, high: this.highMsg }[kind] || "";
    return tpl.replaceAll("{value}", this.fmtValue(value)).replaceAll("{lo}", String(lo))
      .replaceAll("{hi}", String(hi)).replaceAll("{unit}", this.unit);
  }
}

export class Variant {
  constructor(key, label, labelJa, when = null) { Object.assign(this, { key, label, labelJa, when }); }
}

export class RepTag {
  constructor(key, labelJa, classify) { Object.assign(this, { key, labelJa, classify }); }
}

const DEFAULTS = {
  key: "", name: "", nameJa: "", bodyPart: "", order: 99, mode: "rep_based", cameraAngle: ["side"],
  descriptionJa: "", variants: [], repTags: [], trackedMetrics: [], contourChecks: [], scoringRules: [],
  primaryMuscles: [],        // form guide: keys of the spec's "muscles" table
  howTo: null,               // form guide: {points: [...], breathing: "...", ng: [...]}
  firstPhase: "eccentric", minRomFrac: 0.35, minRepS: 0.7, minRom: 0, velocityPoint: "wrist",
  velocityAxis: "vertical", windowS: 5.0, ghostRoot: "ankle", ghostKeyframes: [], ghostViews: ["side", "oblique"],
  ghostBothSides: true,      // false: asymmetric lifts (split stance) keep one chain
  repAngle: null,            // {joints: [a,b,c], minRom, ready?, sides?} - 3D joint angle that witnesses a rep
  // excursion unit only matters for the fallback minimum ROM
  excursionUnit: "cm",
};

const METHODS = {
  selectSide(ctx) { return null; },
  excursion(c) { throw new Error(`${this.key}: excursion() not implemented`); },
  holding(c) { throw new Error(`${this.key}: holding() not implemented`); },
  /** Per-frame point whose speed is reported. */
  velocityTrack(c) {
    const vp = this.velocityPoint;
    if (typeof this[vp] === "function") return this[vp](c);
    if ((c.view === "front" || c.view === "back") && !vp.startsWith("mid_")) return c.mid(vp);
    return c.P(vp);
  },
  /** Per-frame points drawn as orange strobe trails. */
  strobeTracks(c) { return [this.velocityTrack(c)]; },
  ghostAngles(c, t, progress) { return interpKeyframes(this.ghostKeyframes, progress); },
  ghostLines(c, ghost, t, progress) { return this.fkGhostLines(c, ghost, t, progress); },
  /** The keyframe ghost. With 3D landmarks the sagittal model is projected for
   *  the current camera yaw (both sides away from the pure side view), so it is
   *  valid from any direction; in 2D only from ghostViews. */
  fkGhostLines(c, ghost, t, progress) {
    if (!ghost.has3d && !this.ghostViews.includes(c.view)) return null;
    if (!this.ghostKeyframes.length && this.ghostAngles === METHODS.ghostAngles) return null;
    const ideal = this.ghostAngles(c, t, progress);
    if (!ideal || !Object.keys(ideal).length) return null;
    return ghost.figure(t, ideal, ghost.bothSides && this.ghostBothSides);
  },
  /** 3D joint angle (deg) that witnesses a rep next to the primary excursion
   *  (spec `rep_angle`), or NaN when the exercise declares none. */
  repAngleAt(c, t = c.t) {
    const ra = this.repAngle;
    if (!ra) return NaN;
    const [a, b, cc] = ra.joints;
    if (ra.sides === "both") return 0.5 * (c.angle(a, b, cc, "left", t) + c.angle(a, b, cc, "right", t));
    return c.angle(a, b, cc, null, t);
  },
  ghostRootFor(c) { return this.ghostRoot; },
  advice(ctx, summary) { return []; },
  _combinedMetrics() {
    if (!this._allMetricsBase) {
      this._allMetricsBase = [...this.trackedMetrics, ...this.contourChecks.map((cc) => cc.toMetric())];
    }
    return this._allMetricsBase;
  },
  allMetrics(ctx) {
    const view = ctx.view;
    const cache = (this._allMetricsByView ||= {});
    if (!(view in cache)) {
      cache[view] = this._combinedMetrics().filter((m) => m.views == null || m.views.includes(view));
    }
    return cache[view];
  },
  /** metric key -> views it can be measured from (null = any). */
  metricViews() {
    const out = {};
    for (const m of this.trackedMetrics) out[m.key] = m.views;
    for (const c of this.contourChecks) out[c.key] = c.views;
    return out;
  },
  /** Views a rule can be scored from: its own views narrowed by the views of
   *  the metric it reads (null = any view). */
  ruleViews(r) {
    let mv = null;
    if (typeof r.feature === "string" && r.feature.includes("@")) mv = this.metricViews()[r.feature.split("@")[0]] ?? null;
    if (r.views == null || mv == null) return mv == null ? r.views : mv;
    return r.views.filter((v) => mv.includes(v));
  },
  ruleMeasurable(r, view) { const rv = this.ruleViews(r); return rv == null || rv.includes(view); },
  /** Rules scored in this set. A rule that cannot physically be measured from
   *  the current camera position is left out: not measured, no deduction. */
  rulesFor(ctx, variantKey) {
    return this.scoringRules.filter((r) => (r.variants == null || r.variants.includes(variantKey))
      && this.ruleMeasurable(r, ctx.view));
  },
  /** Items the recommended camera angle would measure but this view cannot
   *  (計測対象外): [{key, label, kind}] - rules first, then HUD metrics. */
  skippedFor(ctx, variantKey) {
    const ref = this.cameraAngle[0] || "side";
    if (ctx.view === ref) return [];
    const out = [], seen = new Set();
    for (const r of this.scoringRules) {
      if (r.variants != null && !r.variants.includes(variantKey)) continue;
      if (this.ruleMeasurable(r, ref) && !this.ruleMeasurable(r, ctx.view) && !seen.has(r.label)) {
        seen.add(r.label);
        out.push({ key: r.key, label: r.label, kind: "rule" });
      }
    }
    for (const m of this._combinedMetrics()) {
      if (m.views != null && m.views.includes(ref) && !m.views.includes(ctx.view)) {
        const lab = m.labelJa || m.label;
        if (!seen.has(lab)) { seen.add(lab); out.push({ key: m.key, label: lab, kind: "metric" }); }
      }
    }
    return out;
  },
  classifyVariant(ctx) {
    let dflt = null;
    for (const v of this.variants) {
      if (!v.when) { dflt = dflt || v; continue; }
      try { if (v.when(ctx)) return v; } catch (e) { /* insufficient data yet */ }
    }
    return dflt || new Variant(this.key, this.name, this.nameJa);
  },
  info() {
    return { key: this.key, name: this.name, nameJa: this.nameJa, bodyPart: this.bodyPart,
      bodyPartJa: BODY_PARTS[this.bodyPart] || "", mode: this.mode, cameraAngle: [...this.cameraAngle],
      cameraJa: this.cameraAngle.map((c) => CAMERA_LABELS[c] || c).join("/"),
      variants: this.variants.map((v) => v.labelJa), description: this.descriptionJa, firstPhase: this.firstPhase,
      primaryMuscles: [...this.primaryMuscles], musclesJa: this.primaryMuscles.map((m) => MUSCLES[m] || m), howTo: this.howTo };
  },
};

const SIMPLE = { name: "name", name_ja: "nameJa", body_part: "bodyPart", order: "order", mode: "mode",
  description_ja: "descriptionJa", first_phase: "firstPhase", min_rom_frac: "minRomFrac", min_rep_s: "minRepS",
  min_rom: "minRom", velocity_point: "velocityPoint", velocity_axis: "velocityAxis", window_s: "windowS",
  excursion_unit: "excursionUnit" };

/** Build the declarations of `ex` from its specs/exercises.json entry. The
 *  measuring functions come from ex.metricFns / featureFns / variantFns /
 *  tagFns (by key) or from inline Metric / Rule / Variant objects with that key. */
function applySpec(ex, sp) {
  for (const [k, js] of Object.entries(SIMPLE)) if (k in sp) ex[js] = sp[k];
  if (sp.camera_angle) ex.cameraAngle = [...sp.camera_angle];
  ex.primaryMuscles = [...(sp.primary_muscles || [])];
  ex.howTo = sp.how_to || null;
  const byKey = (arr) => Object.fromEntries((arr || []).map((x) => [x.key, x]));
  const inM = byKey(ex.trackedMetrics), inR = byKey(ex.scoringRules), inV = byKey(ex.variants), inT = byKey(ex.repTags);
  ex._inline = { metrics: inM, rules: inR, variants: inV };   // legacy inline declarations (tests compare them to the spec)
  const need = (fn, key, what) => {
    if (typeof fn !== "function") throw new TypeError(`exercise ${ex.key}: no ${what} function for "${key}" (declared in specs/exercises.json)`);
    return fn;
  };
  ex.trackedMetrics = (sp.metrics || []).map((m) => new Metric({
    key: m.key, label: m.label, fn: need(ex.metricFns?.[m.key] ?? inM[m.key]?.fn, m.key, "metric"),
    unit: m.unit ?? "°", good: m.good ?? null, warn: m.warn ?? null, phases: m.phases ?? null,
    segments: m.segments ?? [], fmt: m.fmt ?? "{:.0f}", hud: m.hud ?? true, labelJa: m.label_ja ?? "", views: m.views ?? null }));
  ex.contourChecks = (sp.contour_checks || []).map((c) => {
    const roi = c.roi || {};
    return new ContourCheck({ key: c.key ?? "low_back", label: c.label ?? "LOW BACK", labelJa: c.label_ja ?? "腰部の丸まり/反り",
      roi: new LumbarROI(roi.s_range ?? [0.12, 0.55], roi.depth ?? 0.45, roi.n_rays ?? 12), relative: c.relative ?? true,
      good: c.good ?? [-8, 8], warn: c.warn ?? [-15, 15], phases: c.phases ?? null, segments: c.segments ?? ["trunk"],
      views: c.views ?? ["side"] });
  });
  ex.scoringRules = (sp.rules || []).map((r) => new Rule({
    key: r.key, label: r.label,
    feature: r.feature === "fn"
      ? need(ex.featureFns?.[r.key] ?? (typeof inR[r.key]?.feature === "function" ? inR[r.key].feature : null), r.key, "rule feature")
      : r.feature,
    good: r.good, tol: r.tolerance, max: r.max_deduction, unit: r.unit ?? "°", fmt: r.fmt ?? "{:.0f}",
    goodMsg: r.good_msg ?? "", lowMsg: r.low_msg ?? "", highMsg: r.high_msg ?? "", adviceLow: r.advice_low ?? "",
    adviceHigh: r.advice_high ?? "", variants: r.variants ?? null, views: r.views ?? null }));
  ex.variants = (sp.variants || []).map((v) => new Variant(v.key, v.label, v.label_ja,
    v.default ? null : need(ex.variantFns?.[v.key] ?? inV[v.key]?.when, v.key, "variant")));
  ex.repTags = (sp.rep_tags || []).map((t) => new RepTag(t.key, t.label_ja,
    need(ex.tagFns?.[t.key] ?? inT[t.key]?.classify, t.key, "rep tag")));
  const g = sp.ghost || {};
  if (g.root) ex.ghostRoot = g.root;
  if (g.views) ex.ghostViews = [...g.views];
  if ("both_sides" in g) ex.ghostBothSides = !!g.both_sides;
  const ra = sp.rep_angle;
  ex.repAngle = ra ? { joints: [...ra.joints], minRom: ra.min_rom, ready: ra.ready ?? null, sides: ra.sides ?? null } : null;
  ex.ghostKeyframes = (g.keyframes || []).map(([p, a]) => [p, { ...a }]);
  ex._allMetricsBase = null;
  ex._allMetricsByView = null;
}

/** Create and register an exercise. Any METHODS entry may be overridden. */
export function defineExercise(spec) {
  const ex = Object.assign(Object.create(METHODS), DEFAULTS, spec);
  if (!ex.key) throw new Error("exercise key required");
  const sp = SPECS.exercises[ex.key];
  if (sp) applySpec(ex, sp);
  if (REGISTRY[ex.key] && REGISTRY[ex.key] !== ex) throw new Error(`duplicate exercise key ${ex.key}`);
  REGISTRY[ex.key] = ex;
  return ex;
}
