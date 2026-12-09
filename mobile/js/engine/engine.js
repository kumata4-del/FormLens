// LiveAnalyzer: streaming counterpart of formlens/analysis.py.
// push(frame) per camera frame -> HUD state; finish() -> set summary.
import * as G from "./geometry.js";
import { LiveContext } from "./context.js";
import { GhostModel } from "./ghost.js";
import { RepSegmenter, HoldTracker, HoldWindow, spanS } from "./segmenter.js";
import { repBuiltinFeatures, scoreUnit, summarizeFeedback, velocityAdvice, velocityLossPct } from "./scoring.js";
import { CAMERA_LABELS } from "../exercises/base.js";
import { OPEN_GATE, gateNote } from "./gate.js";

export const VIEW_MODE_JA = { side: "側面モード", oblique: "斜めモード", front: "正面モード", back: "背面モード" };
/** HUD / report label of the camera position, e.g. 「正面モード（一部項目省略）」. */
export const viewModeLabel = (view, skipped, manual = false) => {
  const notes = [manual ? "手動" : "", skipped ? "一部項目省略" : ""].filter(Boolean);
  return (VIEW_MODE_JA[view] || view) + (notes.length ? `（${notes.join("・")}）` : "");
};

const STATUS_RANK = { "": 0, good: 1, warn: 2, bad: 3 };
const SCORE_DELAY_S = 0.5;     // rules may look 0.3-0.5 s past the rep end (lockout pauses)
const LATE_FAULT_PTS = 3;      // deduction added by the refinement that is announced as a late fault
const STROBE_S = 2.5;

export class LiveAnalyzer {
  /**
   * @param exercise  object from exercises/index.js
   * @param opts {heightCm, reference, width, height, fpsHint, setNumber}
   */
  constructor(exercise, opts = {}) {
    this.ex = exercise;
    this.opts = opts;
    this.ctx = new LiveContext(opts);
    this.iso = exercise.mode === "isometric";
    this.seg = this.iso ? null : new RepSegmenter(exercise, this.ctx);
    this.hold = this.iso ? new HoldTracker(exercise, this.ctx) : null;
    this.track = [];
    this.speed = [];        // causal live speed (m/s)
    this.strobe = [];       // [trackIdx][t] -> [x,y]
    this.units = [];
    this.pending = [];      // reps waiting for SCORE_DELAY_S
    this.warnings = [];
    this.ghost = null;
    this._ghostAt = -1;
    this._lastBad = {};
    this._viewWarned = false;
    this.ctx.sideOverride = null;
  }

  get T() { return this.ctx.T; }

  /**
   * @param f {time (s), xy: Array<[x,y]> px, vis: number[], world?: Array<[x,y,z]> metres, mask?: {...},
   *           gate?: state of the counting gate for this frame (engine/gate.js)}
   */
  push(f) {
    const ctx = this.ctx, ex = this.ex;
    const gate = f.gate || OPEN_GATE;
    // camera handling: these frames (phone in the hand) say nothing about the set.
    // View, side and calibration are estimated on the frames after the lock.
    if (gate.locked) ctx.statsFrom = ctx.T + 1;
    ctx.push(f.time, f.xy, f.vis, f.world || null, f.mask || null, gate.locked || gate.camera);
    const t = ctx.t;
    if (!ctx.frozen) {
      const s = safe(() => ex.selectSide(ctx), null);
      if (s && s !== ctx.side) { ctx.sideOverride = s; ctx.side = s; ctx._seg = {}; ctx._cache = {}; }
    }
    const events = [];

    // ---- segmentation signal ------------------------------------------
    if (gate.changed) events.push({ type: "gate", locked: gate.locked, reason: gate.reason });
    if (this.iso) {
      // camera handling is never a hold; a hidden joint alone does not end one
      const h = !gate.locked && !gate.camera && !!safe(() => ex.holding(ctx), false);
      const r = this.hold.update(t, h);
      for (const w of r.closed) events.push(this._scoreWindow(w));
      if (r.replaced) events.push(this._scoreWindow(r.replaced, true));
    } else {
      // locked: camera handling (rep in progress dropped) / paused: a required
      // joint is hidden on both sides (the state machine stands still)
      const rep = gate.locked ? this.seg.lock(t)
        : !gate.ok ? this.seg.pause(t)
        : this.seg.update(t, safe(() => ex.excursion(ctx), NaN), safe(() => ex.repAngleAt(ctx), NaN));
      // counted on the way back (85 % of the ROM / joint angle at ready): REP + 1 now
      if (this.seg.justCounted) { this._counted = this.seg.justCounted; events.push({ type: "rep", rep: this._counted.index }); }
      if (rep) {
        this.pending.push(rep);
        if (!rep.wasCounted) events.push({ type: "rep", rep: rep.index });
      }
    }
    const phase = ctx.phase[t];

    // ---- metrics --------------------------------------------------------
    const metrics = ex.allMetrics(ctx);
    const mstate = [];
    const segStatus = {};
    for (const m of metrics) {
      const v = Number(safe(() => m.fn(ctx), NaN));
      (ctx.series[m.key] ||= [])[t] = v;
      const st = m.status(v, phase);
      mstate.push({ key: m.key, label: m.label, labelJa: m.labelJa, value: v, unit: m.unit,
        text: Number.isFinite(v) ? fmtMetric(m.fmt, v) : "--", status: st, hud: m.hud });
      for (const s of m.segments) if (STATUS_RANK[st] > STATUS_RANK[segStatus[s] || ""]) segStatus[s] = st;
      if (st === "bad" && (this._lastBad[m.key] == null || f.time - this._lastBad[m.key] > 2.0)) {
        if (this._prevStatus?.[m.key] !== "bad") events.push({ type: "alert", key: m.key, label: m.labelJa || m.label });
        this._lastBad[m.key] = f.time;
      }
    }
    this._prevStatus = Object.fromEntries(mstate.map((m) => [m.key, m.status]));

    // ---- velocity -------------------------------------------------------
    const pt = safe(() => ex.velocityTrack(ctx), [NaN, NaN]);
    this.track[t] = pt;
    let sp = NaN;
    if (t > 0 && G.ok(pt) && G.ok(this.track[t - 1])) {
      const dt = Math.max(1e-3, ctx.times[t] - ctx.times[t - 1]);
      const k = 1 / ctx.calib.pxPerCm / 100 / dt;
      const vx = ctx.ema("_vx", (pt[0] - this.track[t - 1][0]) * k, 0.15);
      const vy = ctx.ema("_vy", -(pt[1] - this.track[t - 1][1]) * k, 0.15);
      sp = ex.velocityAxis === "vertical" ? Math.abs(vy) : Math.hypot(vx, vy);
    }
    this.speed[t] = sp;
    (ctx.series._speed ||= [])[t] = sp;
    const st = safe(() => ex.strobeTracks(ctx), [pt]);
    st.forEach((p, i) => { (this.strobe[i] ||= [])[t] = p; });

    // ---- rep scoring ----------------------------------------------------
    // a rep counted this frame gets its score at once (from the frames so far) ...
    if (this._counted) {
      const ev = safe(() => this._scoreRep(this._counted), null);
      if (ev) {
        ev.provisional = true; ev.unit.provisional = true; events.push(ev);
        (this._prov ||= {})[ev.unit.index] = Object.fromEntries(ev.unit.rules.map((r) => [r.key, r.deduction || 0]));
      }
      this._counted = null;
    }
    // ... and is refined once its exact end (+ the lockout pause rules look at) is in
    while (this.pending.length && spanS(ctx, this.pending[0].end, t) >= SCORE_DELAY_S) {
      const r = this.pending.shift();
      const ev = this._scoreRep(r, this.units.length >= r.index);
      ev.refined = !!r.wasCounted;
      if (ev.refined) {
        // faults that only exist once the rep has really ended (slamming into the
        // lockout, leaning back past the start posture): the count was shown on the
        // way back, before they happened - they are reported with the refinement
        const prov = (this._prov || {})[r.index] || {};
        ev.late = ev.unit.rules.filter((x) => (x.deduction || 0) - (prov[x.key] || 0) >= LATE_FAULT_PTS)
          .map((x) => ({ key: x.key, label: x.label, message: x.message, deduction: x.deduction, added: x.deduction - (prov[x.key] || 0) }));
        delete (this._prov || {})[r.index];
      }
      events.push(ev);
    }
    if (ctx.frozen && !this._viewWarned) {
      this._viewWarned = true;
      const w = this._viewWarning();
      if (w) { this.warnings.push(w); events.push({ type: "warning", text: w }); }
    }
    const variantKey = (ctx.variant || safe(() => ex.classifyVariant(ctx), null) || {}).key;
    if (!this._skipped || !ctx.frozen || this._skipKey !== `${ctx.view}|${variantKey}`) {
      this._skipKey = `${ctx.view}|${variantKey}`;
      this._skipped = safe(() => ex.skippedFor(ctx, variantKey), []);
    }

    // ---- ghost ------------------------------------------------------------
    let ghostLines = null;
    const progress = this.iso ? 0 : this.seg.progress;
    if (t > 10) {
      // rebuilt periodically while the clip statistics are still being learned,
      // then once more with the frozen segment lengths
      if (!this.ghost || (!ctx.frozen && t - this._ghostAt > 15) || (ctx.frozen && !this._ghostFrozen)) {
        this.ghost = safe(() => new GhostModel(ctx, ctx.side, ctx.facing, ex.ghostRootFor(ctx)), null);
        this._ghostAt = t;
        this._ghostFrozen = ctx.frozen;
      }
      if (this.ghost) ghostLines = safe(() => ex.ghostLines(ctx, this.ghost, t, progress), null);
    }

    // ---- live posture score of the open plank window ------------------------
    let liveScore = null;
    if (this.iso) {
      const h = this.hold;
      if (h.state === "HOLD" && h.winStart != null && spanS(ctx, h.winStart, t) >= 1.0) {
        if (this._liveScore == null || t % 5 === 0) {
          const w = new HoldWindow(0, h.winStart, t + 1);
          const variant = ctx.variant || ex.classifyVariant(ctx);
          this._liveScore = scoreUnit(ctx, ex.rulesFor(ctx, variant.key), w, { duration: spanS(ctx, w.start, w.end) }).score;
        }
        liveScore = this._liveScore;
      } else if (this.units.length) liveScore = this.units[this.units.length - 1].score;
    }

    return {
      t, time: f.time, phase, progress, liveScore,
      repCount: this.iso ? 0 : this.seg.count,
      viewMode: viewModeLabel(ctx.view, this._skipped.length > 0, !!ctx.viewLock), skipped: this._skipped,
      viewLocked: !!ctx.viewLock, gate, gateNote: gateNote(gate),
      yawDeg: ctx.yawDeg, has3d: ctx.has3d,
      holdTime: this.iso ? this.hold.holdTime(t) : 0,
      holding: this.iso ? this.hold.state === "HOLD" : false,
      speed: sp, metrics: mstate, segStatus, ghostLines,
      strobes: this.strobe.map((tr) => trail(tr, ctx.times, t, STROBE_S)),
      lumbarPts: ctx.lumbarPts || null,
      units: this.units, variant: ctx.variant, view: ctx.view, side: ctx.side, facing: ctx.facing,
      events,
    };
  }

  // ---- scoring --------------------------------------------------------------
  _retroSpeed(a, b) {
    // centered derivative of a 0.15 s moving-average track (matches Python's
    // savgol-smoothed gradient better than the causal live estimate)
    const ctx = this.ctx, ex = this.ex;
    const half = Math.max(1, Math.round(0.075 * ctx.fps));
    a = Math.max(0, a); b = Math.min(this.T, b);
    const sm = [];
    for (let i = a; i < b; i++) {
      let sx = 0, sy = 0, n = 0;
      for (let j = Math.max(a, i - half); j <= Math.min(b - 1, i + half); j++) {
        const p = this.track[j];
        if (G.ok(p)) { sx += p[0]; sy += p[1]; n++; }
      }
      sm.push(n ? [sx / n, sy / n] : [NaN, NaN]);
    }
    const k = 1 / ctx.calib.pxPerCm / 100;
    for (let i = a; i < b; i++) {
      const i0 = Math.max(a, i - 1), i1 = Math.min(b - 1, i + 1);
      const dt = ctx.times[i1] - ctx.times[i0];
      if (!(dt > 0)) continue;
      const p0 = sm[i0 - a], p1 = sm[i1 - a];
      const vx = (p1[0] - p0[0]) * k / dt, vy = -(p1[1] - p0[1]) * k / dt;
      const v = ex.velocityAxis === "vertical" ? Math.abs(vy) : Math.hypot(vx, vy);
      if (Number.isFinite(v)) this.ctx.series._speed[i] = v;
    }
  }

  _rules() {
    const ctx = this.ctx;
    ctx.variant = this.ex.classifyVariant(ctx);
    return this.ex.rulesFor(ctx, ctx.variant.key);
  }

  _scoreRep(rep, replace = false) {
    const ctx = this.ctx, ex = this.ex;
    this._retroSpeed(rep.start - 3, rep.end + 3);
    ctx.repTags[rep.index] = Object.fromEntries(ex.repTags.map((tg) => [tg.key, safe(() => tg.classify(ctx, rep), "")]));
    const rules = this._rules();
    const builtin = repBuiltinFeatures(ctx, rep, ctx.series._speed, this.track);
    const { score, rules: rr, features } = scoreUnit(ctx, rules, rep, builtin);
    const u = {
      kind: "rep", index: rep.index, start: rep.start, end: rep.end, turn: rep.turn,
      tStart: ctx.times[rep.start] - ctx.times[0], tEnd: (ctx.times[Math.min(rep.end, this.T - 1)]) - ctx.times[0],
      score, rules: rr, features, tags: ctx.repTags[rep.index],
      velocity: { con_mean: builtin.con_v_mean, con_peak: builtin.con_v_peak, ecc_mean: builtin.ecc_v_mean },
    };
    if (replace) this.units[rep.index - 1] = u; else this.units.push(u);
    return { type: "scored", unit: u };
  }

  _scoreWindow(w, replace = false) {
    const ctx = this.ctx;
    const rules = this._rules();
    const builtin = { duration: spanS(ctx, w.start, w.end) };
    const { score, rules: rr, features } = scoreUnit(ctx, rules, w, builtin);
    const u = { kind: "window", index: w.index, start: w.start, end: w.end, turn: w.turn,
      tStart: ctx.times[w.start] - ctx.times[0], tEnd: ctx.times[Math.min(w.end, this.T - 1)] - ctx.times[0],
      score, rules: rr, features, tags: {}, velocity: {} };
    if (replace) this.units[w.index - 1] = u; else this.units.push(u);
    return { type: "scored", unit: u };
  }

  /** Shown once when the set starts: which items this camera position cannot
   *  measure (計測対象外・減点なし), or that only 2D is available. */
  _viewWarning() {
    const ex = this.ex, ctx = this.ctx;
    const variantKey = (ctx.variant || safe(() => ex.classifyVariant(ctx), null) || {}).key;
    const skipped = safe(() => ex.skippedFor(ctx, variantKey), []);
    if (skipped.length) {
      const ref = ex.cameraAngle[0];
      return `${viewModeLabel(ctx.view, true, !!ctx.viewLock)}: 推奨アングル「${CAMERA_LABELS[ref] || ref}」でしか測れない次の項目は`
        + `計測対象外（減点なし）としました: ${skipped.map((x) => x.label).join("、")}`;
    }
    if (!ctx.has3d) return "3Dワールド座標が取得できないため、2D（画像平面）の角度計算にフォールバックしました。推奨アングル以外では角度の精度が低下します。";
    return null;
  }

  // ---- end of set -------------------------------------------------------------
  finish() {
    const ctx = this.ctx, ex = this.ex;
    const tLast = this.T - 1;
    if (tLast >= 0) {
      if (this.iso) {
        const r = this.hold.finish(tLast);
        for (const w of r.closed) this._scoreWindow(w);
        if (r.replaced) this._scoreWindow(r.replaced, true);
      } else {
        const rep = this.seg.finish(tLast);
        if (rep) this.pending.push(rep);
        while (this.pending.length) this._scoreRep(this.pending.shift());
      }
    }
    // final pass: variant decided on the whole set, every unit re-scored with it (as in Python)
    const rules = this._rules();
    if (this.iso) {
      if (this.hold.found) this.units = this.hold.windows.map((w) => (this._scoreWindow(w, true), this.units[w.index - 1]));
    } else {
      this.units = [];
      for (const r of ctx.reps) this._scoreRep(r);
    }
    if (this.iso && !this.hold.found) this.warnings.push("ホールド姿勢を検出できませんでした。");
    if (!this.iso && !ctx.reps.length) this.warnings.push("レップを検出できませんでした。撮影アングル・種目選択を確認してください。");
    const summary = buildSummary(ex, ctx, rules, this.units, this.hold);
    const skipped = safe(() => ex.skippedFor(ctx, ctx.variant?.key), []);
    Object.assign(summary, { view: ctx.view, cameraYawDeg: Number.isFinite(ctx.yawDeg) ? Math.round(ctx.yawDeg * 10) / 10 : null,
      angles3d: !!ctx.has3d, skipped, viewMode: viewModeLabel(ctx.view, skipped.length > 0, !!ctx.viewLock),
      viewLocked: !!ctx.viewLock, viewDetected: ctx.viewAuto });
    // the list of skipped items is final only now (variant decided on the whole set)
    this.warnings = this.warnings.filter((w) => !w.includes("計測対象外"));
    if (skipped.length) {
      const ref = ex.cameraAngle[0];
      this.warnings.push(`${summary.viewMode}: 推奨アングル「${CAMERA_LABELS[ref] || ref}」でしか測れない次の項目は`
        + `計測対象外（減点なし）としました: ${skipped.map((x) => x.label).join("、")}`);
    }
    return {
      exercise: ex.info(), variant: ctx.variant ? { key: ctx.variant.key, label: ctx.variant.label, labelJa: ctx.variant.labelJa } : null,
      setNumber: this.opts.setNumber || 1, view: ctx.view, side: ctx.side, facing: ctx.facing,
      frames: this.T, durationS: this.T ? ctx.times[this.T - 1] - ctx.times[0] : 0, fps: ctx.fps,
      calibration: { pxPerCm: ctx.calib.pxPerCm, method: ctx.calib.method, heightCm: ctx.calib.heightCm, note: ctx.calib.note },
      summary, units: this.units, warnings: this.warnings,
    };
  }
}

export function buildSummary(ex, ctx, rules, units, hold) {
  const iso = ex.mode === "isometric";
  const scores = units.map((u) => u.score);
  const r1 = (v) => (v == null || !Number.isFinite(v) ? null : Math.round(v * 10) / 10);
  const r3 = (v) => (v == null || !Number.isFinite(v) ? null : Math.round(v * 1000) / 1000);
  const s = {
    nUnits: units.length, unitWord: iso ? "区間" : "レップ",
    scoreAvg: scores.length ? r1(G.mean(scores)) : null,
    scoreMin: scores.length ? r1(Math.min(...scores)) : null,
    scoreMax: scores.length ? r1(Math.max(...scores)) : null,
    scores: scores.map(r1),
  };
  if (iso) {
    s.holdS = hold && hold.found ? r1(hold.holdTime(hold.end ?? ctx.T - 1)) : 0;
    if (scores.length >= 2) s.scoreDrop = r1(scores[0] - scores[scores.length - 1]);
  } else {
    const cm = units.map((u) => u.velocity.con_mean);
    s.velocityConMean = cm.map(r3);
    s.velocityConPeak = units.map((u) => r3(u.velocity.con_peak));
    s.velocityLossPct = r1(velocityLossPct(cm));
    const fin = cm.filter((v) => Number.isFinite(v));
    s.velocityBest = fin.length ? r3(Math.max(...fin)) : null;
    s.tempo = units.map((u) => ({ ecc: r1(u.features.ecc_time), con: r1(u.features.con_time) }));
  }
  const fb = summarizeFeedback(rules, units, s.unitWord);
  Object.assign(s, fb);
  const advice = [];
  for (const lp of fb.lostPoints.slice(0, 3)) if (lp.advice) advice.push(lp.advice);
  if (!iso) {
    const va = velocityAdvice(s.velocityLossPct || 0, units.length);
    if (va) advice.push(va);
  } else if ((s.scoreDrop || 0) >= 15) {
    advice.push(`後半でスコアが ${s.scoreDrop.toFixed(0)} 点低下しています。崩れ始める前の秒数を1セットの目安にし、質の高いホールドを複数セット行いましょう。`);
  } else if ((s.holdS || 0) > 0) {
    advice.push("フォームが最後まで安定しています。次は保持時間を 10〜15 秒延ばすか、片手/片脚プランクで負荷を上げましょう。");
  }
  const extra = safe(() => ex.advice(ctx, s), []) || [];
  advice.push(...extra.filter(Boolean));
  if (!fb.lostPoints.length && units.length) advice.unshift("全項目で基準をクリアしています。このフォームを維持したまま負荷を漸進的に上げましょう。");
  s.advice = advice;
  return s;
}

function trail(tr, times, t, seconds) {
  const out = [];
  const t0 = times[t] - seconds;
  for (let i = t; i >= 0 && times[i] >= t0; i--) if (G.ok(tr[i])) out.push([tr[i][0], tr[i][1], times[t] - times[i]]);
  return out.reverse();
}

function fmtMetric(fmt, v) {
  const m = /\{:(\+)?\.(\d+)f\}/.exec(fmt || "{:.0f}");
  if (!m) return String(Math.round(v));
  let s = v.toFixed(Number(m[2]));
  if (/^-0(\.0+)?$/.test(s)) s = s.slice(1);
  if (m[1] && !s.startsWith("-")) s = "+" + s;
  return s;
}

function safe(fn, dflt) {
  try { const v = fn(); return v === undefined ? dflt : v; } catch (e) { return dflt; }
}
