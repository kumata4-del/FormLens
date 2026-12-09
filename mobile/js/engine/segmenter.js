// Streaming rep / hold segmentation (live counterpart of formlens/core/rep_segmenter.py).
//
// Rep-based: a causal state machine detects each rep with low latency
//     READY (IDLE) -> away (ECC) -> turn (BOTTOM / TOP) -> back (CON) -> counted
// from two signals: the exercise's primary excursion (relative vertical travel
// of the hip / wrist in cm, or a joint angle) and a 3D joint angle that
// witnesses the movement (spec `rep_angle`).
//   - the turn is latched: jitter after BOTTOM cannot bring ECC back; only a
//     further descent beyond a hysteresis (15 % of the ROM / the noise band) does
//   - the rep is counted - REP + 1 and a score at once - as soon as 85 % of the
//     ROM is recovered or the joint angle is back at "ready" (e.g. knee >= 155 deg)
//   - when the tail of the return is in, the exact phase boundaries are computed
//     retroactively on the recorded history with the same per-peak algorithm as
//     the Python segmenter (5 % departure thresholds, turnaround band 3 % of ROM,
//     jitter band 4 sigma, velocity < 8 % of peak, 0.15 s gap bridging) and the
//     provisional score is refined. A counted rep is never taken back.
// Guards against sensor noise (a jittering landmark must not add a rep):
//   - the turn (BOTTOM / TOP) and the return to the start posture are accepted
//     only after the condition held on 3 consecutive frames (~100 ms)
//   - a rep that took less than 0.7 s from leaving the start posture to coming
//     back is physically impossible: it is dropped and never counted
//   - pause(): a frame that may not be counted (a required joint is hidden) -
//     nothing moves, nothing is reset
//   - lock(): the athlete is handling the camera - the rep in progress is dropped
//     and the start posture is learned afresh when counting resumes
import * as G from "./geometry.js";

export const MIN_REP_S = 0.7;        // shortest possible rep (away start -> back at the start posture)
export const CONFIRM_FRAMES = 3;     // consecutive frames that confirm a turn / a return ...
export const CONFIRM_S = 0.1;        // ... and at least this long at high frame rates

export const HOLD = "HOLD", ECC = "ECC", BTM = "BTM", CON = "CON", PEAK = "PEAK";

export class Rep {
  constructor({ index, start, turn, end, firstPhase, phases, rom }) {
    Object.assign(this, { index, start, turn, end, firstPhase, phases, rom, complete: true });
  }
  frames() { return range(this.start, this.end); }
  phaseFrames(name) { const p = this.phases[name]; return p ? range(p[0], p[1]) : []; }
  phaseDuration(name, ctx) { const p = this.phases[name]; return p ? spanS(ctx, p[0], p[1]) : 0; }
  duration(ctx) { return spanS(ctx, this.start, this.end); }
}

export function range(a, b) { const out = []; for (let i = a; i < b; i++) out.push(i); return out; }
/** Duration of frames [a, b) in seconds from timestamps (robust to dropped frames). */
export function spanS(ctx, a, b) {
  if (b <= a) return 0;
  const T = ctx.times.length;
  if (b < T) return ctx.times[b] - ctx.times[a];
  return ctx.times[T - 1] - ctx.times[a] + (b - T + 1) / ctx.fps;
}

/** Quadratic Savitzky-Golay smoothing of x[a:b] (non-causal, history only),
 *  same window rule as formlens geometry.smooth_1d (round(window_s*fps)|1).
 *  NaNs are linearly interpolated; the window shrinks symmetrically at the edges. */
export function savgol(x, a, b, fps, windowS = 0.2) {
  const n = b - a;
  const y = new Float64Array(n);
  let last = NaN;
  for (let i = 0; i < n; i++) { const v = x[a + i]; y[i] = Number.isFinite(v) ? v : NaN; }
  // linear interpolation over NaN gaps, edge hold
  let prev = -1;
  for (let i = 0; i < n; i++) {
    if (!Number.isFinite(y[i])) continue;
    if (prev < 0) for (let k = 0; k < i; k++) y[k] = y[i];
    else for (let k = prev + 1; k < i; k++) y[k] = y[prev] + (y[i] - y[prev]) * (k - prev) / (i - prev);
    prev = i; last = y[i];
  }
  if (prev < 0) return y;
  for (let k = prev + 1; k < n; k++) y[k] = last;
  const win = Math.max(Math.round(windowS * fps) | 1, 5);
  const M = (win - 1) / 2;
  const out = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    const m = Math.min(M, i, n - 1 - i);
    if (m < 2) { out[i] = y[i]; continue; }
    const den = (2 * m - 1) * (2 * m + 1) * (2 * m + 3);
    const c0 = 3 * (3 * m * m + 3 * m - 1);
    let acc = 0;
    for (let k = -m; k <= m; k++) acc += (c0 - 15 * k * k) / den * y[i + k];
    out[i] = acc;
  }
  return out;
}

export class RepSegmenter {
  constructor(ex, ctx) {
    this.ex = ex;
    this.ctx = ctx;
    this.raw = [];       // excursion per frame
    this.es = [];        // causal smoothed excursion
    this.ang = [];       // 3D joint angle that witnesses the rep (NaN without spec rep_angle)
    this.as = [];        // causal smoothed witness
    this.idle = [];      // recent idle values of es
    this.idleAng = [];   // recent idle values of the witness
    this.state = "IDLE";
    this.prevEnd = 0;
    this.peakV = -Infinity; this.peakI = -1;
    this.minV = Infinity; this.minI = -1;
    this.rest = 0;
    this.angRest = NaN;  // witness at the start posture
    this.noise = 0;
    this.restVals = [];  // smoothed excursion at rest (set-wide, for the jitter band)
    this.progress = 0;
    this.provStart = null;
    this.turned = false; // turnaround (BOTTOM / TOP) latched for the current rep
    this.latchV = NaN;   // excursion at which it was latched
    this.counted = null; // {at} once the current rep has been counted live
    this.live = null;    // provisional Rep of the counted rep (until the exact segmentation)
    this.justCounted = null;   // set for one frame: provisional Rep counted at this frame
    this.awayName = ex.firstPhase === "eccentric" ? ECC : CON;
    this.backName = ex.firstPhase === "eccentric" ? CON : ECC;
    this.turnName = ex.firstPhase === "eccentric" ? BTM : PEAK;
    this.minRepS = Math.max(MIN_REP_S, ex.minRepS || 0);
    this.rejected = 0;   // movements dropped by the 0.7 s guard
    this.locked = false; // counting locked (camera handling)
    this._n = {};        // consecutive-frame counters of the confirmations
  }

  /** Frames a turn / return condition must hold in a row (3 at <= 30 fps, ~100 ms above). */
  _need() { return Math.max(CONFIRM_FRAMES, Math.round(CONFIRM_S * this.ctx.fps)); }
  /** True once `cond` has held on _need() consecutive counted frames. */
  _held(key, cond) {
    const n = cond ? (this._n[key] || 0) + 1 : 0;
    this._n[key] = n;
    return n >= this._need();
  }

  get roms() { return this.ctx.reps.map((r) => r.rom); }
  /** Reps shown to the athlete: completed + the one counted on its way back. */
  get count() { return this.ctx.reps.length + (this.counted ? 1 : 0); }
  minRomEff() {
    let m = this.ex.minRom;
    if (!(m > 0)) m = this.ex.excursionUnit === "deg" ? 15 : Math.max(4, 0.1 * this.ctx.cm(this.ctx.trunkLen()));
    const r = this.roms;
    if (r.length) m = Math.max(m, this.ex.minRomFrac * G.median(r));
    return m;
  }
  romRef() {
    const r = this.roms;
    return r.length ? G.median(r) : Math.max(this.minRomEff() * 2, this.peakV - this.rest);
  }

  /** Range of the witness angle over frames [a, b] (NaN when it is not tracked). */
  _angRange(a, b) {
    let lo = Infinity, hi = -Infinity, n = 0;
    for (let i = Math.max(0, a); i <= b; i++) {
      const v = this.as[i];
      if (!Number.isFinite(v)) continue;
      n++;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    return n >= 3 ? hi - lo : NaN;
  }
  /** The joint really moved: angular range >= rep_angle.min_rom (true when the
   *  exercise declares no witness or it could not be tracked). */
  _witnessOk(a, b) {
    const ra = this.ex.repAngle;
    if (!ra || !(ra.minRom > 0)) return true;
    const r = this._angRange(a, b);
    return !Number.isFinite(r) || r >= ra.minRom;
  }
  /** Back at the start posture: 85 % of the ROM recovered, or - once at least
   *  half of it is - the joint angle is back at "ready" (explicit rep_angle.ready,
   *  e.g. knee >= 155 deg, or within 15 % of the angular ROM of its rest value). */
  _returnedEnough(t, es, rom) {
    const rec = this.peakV - es;
    if (rec >= 0.85 * rom) return true;
    const ra = this.ex.repAngle, a = this.as[t], a0 = this.angRest;
    if (!ra || !Number.isFinite(a) || !Number.isFinite(a0) || rec < 0.5 * rom) return false;
    if (ra.ready != null) return a0 >= ra.ready ? a >= ra.ready : a <= ra.ready;
    let far = 0;
    for (let i = this.provStart ?? this.prevEnd; i <= t; i++) {
      const d = Math.abs(this.as[i] - a0);
      if (d > far) far = d;
    }
    return far >= ra.minRom && Math.abs(a - a0) <= 0.15 * far;
  }

  /** Feed the excursion (and the 3D joint-angle witness) of the current frame.
   *  Returns a completed Rep or null; `justCounted` holds the provisional Rep
   *  on the frame the rep is counted (before its exact end is known). */
  update(t, e, ang = NaN) {
    const ctx = this.ctx;
    this.raw[t] = e;
    const es = ctx.ema("_seg_es", e, 0.12);
    this.es[t] = es;
    this.ang[t] = ang;
    this.as[t] = ctx.ema("_seg_ang", ang, 0.12);
    this.justCounted = null;
    this.locked = false;
    const fps = ctx.fps;
    let done = null;

    if (this.state === "IDLE") {
      if (Number.isFinite(es)) {
        this.idle.push(es);
        if (this.idle.length > Math.round(3 * fps)) this.idle.shift();
      }
      if (Number.isFinite(this.as[t])) {
        this.idleAng.push(this.as[t]);
        if (this.idleAng.length > Math.round(1.0 * fps)) this.idleAng.shift();
      }
      const recent = this.idle.slice(-Math.round(1.0 * fps));
      this.rest = G.median(recent, Number.isFinite(es) ? es : 0);
      this.angRest = G.median(this.idleAng);
      const idleMed = G.median(this.idle);
      const dev = this.idle.map((v) => Math.abs(v - idleMed));
      this.noise = 4 * 1.4826 * G.median(dev, 0);
      const mr = this.minRomEff();
      if (Number.isFinite(es) && es - this.rest >= 0.5 * mr) {
        this.state = "AWAY";
        this.peakV = es; this.peakI = t;
        this.turned = false; this.latchV = NaN;
        let s = t;
        const thr = this.rest + 0.15 * (es - this.rest);
        while (s > this.prevEnd && this.es[s - 1] > thr) s--;
        this.provStart = s;
        ctx.repStarts = [...ctx.reps.map((r) => r.start), s];
        ctx.freeze();
      }
    } else if (this.state === "AWAY") {
      if (es > this.peakV) { this.peakV = es; this.peakI = t; }
      const rom = this.peakV - this.rest;
      const mr = this.minRomEff();
      const hyst = Math.max(0.15 * rom, this.noise);
      if (this.turned && es > this.latchV + hyst) this.turned = false;   // a real further descent, not jitter
      if (rom >= mr && !this.turned) {
        const ref = this.romRef();
        const v = t > 0 ? this.es[t] - this.es[t - 1] : 0;
        const dt = Math.max(1e-3, (t > 0 ? ctx.times[t] - ctx.times[t - 1] : 0) || (1 / fps));
        const rate = Math.abs(v) / (dt * 30);
        // BOTTOM / TOP: standing still near the full range for 3 frames in a row
        if (this._held("turn", (es - this.rest) / Math.max(ref, 1e-6) > 0.9 && rate < 0.02 * ref)) { this.turned = true; this.latchV = this.peakV; }
      } else this._n.turn = 0;
      // on the way back: 3 frames in a row below the turn (one noisy frame is not a turn)
      if (this._held("back", rom >= mr && this.peakV - es > Math.max(0.12 * rom, this.noise))) {
        this.state = "BACK"; this.minV = es; this.minI = t;
        this._n = {};
        if (!this.turned) { this.turned = true; this.latchV = this.peakV; }
      } else if (rom < mr && es - this.rest < 0.25 * mr) {
        this._reset();   // aborted partial movement
        if (ctx.reps.length === 0) ctx.unfreeze();
      }
    } else if (this.state === "BACK") {
      const rom = this.peakV - this.rest;
      if (es > this.peakV && !this.counted) {
        // deeper than the turn again: back to the turnaround (shown as BOTTOM /
        // TOP, never as a fresh ECC unless it exceeds the hysteresis in AWAY)
        this.state = "AWAY"; this.peakV = es; this.peakI = t;
        this._n = {};
      } else {
        if (es < this.minV) { this.minV = es; this.minI = t; }
        // back at the start posture: accepted after 3 frames in a row
        const returned = this._held("settle", es <= this.rest + Math.max(0.08 * rom, this.noise));
        const reRising = this.peakV - this.minV >= 0.5 * rom && es - this.minV > Math.max(0.15 * rom, this.noise);
        const timeout = spanS(ctx, this.peakI, t) > 10;
        const back = this._held("ret", !this.counted && this._returnedEnough(t, es, rom));
        if (back && !reRising) this._count(t);
        if (reRising) done = this._complete(t, this.minI);
        else if (returned || timeout) { this.state = "SETTLE"; this.settleFrom = t; }
        // counted but hovering above the rest level: do not wait for the next rep
        else if (this.counted && spanS(ctx, this.counted.at, t) >= 1.0) done = this._complete(t, this.minI);
      }
    } else if (this.state === "SETTLE") {
      // let the slow tail of the return finish (the last few % of ROM take a
      // noticeable time with eased movements) before the exact segmentation
      if (es < this.minV) { this.minV = es; this.minI = t; }
      const rom = this.peakV - this.rest;
      if (!this.counted) this._count(t);
      if (es - this.minV > Math.max(0.15 * rom, this.noise)) done = this._complete(t, this.minI);
      else if (spanS(ctx, this.settleFrom, t) >= 0.35) done = this._complete(t, t);
    }
    this._livePhase(t, es);
    return done;
  }

  /** A frame that may not be counted (a required joint is hidden): the state
   *  machine stands still - no transition, no count, nothing reset. The gap is
   *  bridged by interpolation when the rep is segmented. */
  pause(t) {
    const prev = t > 0 ? this.es[t - 1] : NaN;
    this.raw[t] = NaN; this.ang[t] = NaN;
    this.es[t] = prev;
    this.as[t] = t > 0 ? this.as[t - 1] : NaN;
    this.justCounted = null;
    if (Number.isFinite(prev) && !this.locked) this._livePhase(t, prev);
    return null;
  }

  /** Camera handling (close-up, hips out of the picture, person lost): counting
   *  is locked. The rep in progress is dropped - one that was already counted is
   *  kept and closed at the last frame before the lock - and the start posture
   *  is learned afresh from the frames after the lock.
   *  Returns the rep closed by the lock, or null. */
  lock(t) {
    const ctx = this.ctx;
    let done = null;
    if (!this.locked) {
      this.locked = true;
      if (this.counted && t > 0) done = this._complete(t - 1, Math.min(this.minI >= 0 ? this.minI : t - 1, t - 1));
      else {
        this._reset();
        if (ctx.reps.length === 0) ctx.unfreeze();
      }
    }
    this.raw[t] = NaN; this.es[t] = NaN; this.ang[t] = NaN; this.as[t] = NaN;
    this.justCounted = null;
    this.prevEnd = t + 1;                 // the next rep is searched after the lock only
    this.idle = []; this.idleAng = [];
    ctx.emaReset("_seg_es"); ctx.emaReset("_seg_ang");
    this.progress = 0;
    return done;
  }

  /** Count the rep now (REP + 1) with a provisional segmentation up to frame t. */
  _count(t) {
    const rep = this._segment(t, t, false);
    if (!rep) return;
    // faster than humanly possible so far: not counted (yet). A real rep passes
    // a few frames later; a noise spike never does and is dropped in _complete
    if (spanS(this.ctx, rep.start, rep.end) < this.minRepS) return;
    rep.provisional = true;
    this.counted = { at: t };
    this.live = rep;
    this.justCounted = rep;
  }

  _reset() {
    this.state = "IDLE";
    this.peakV = -Infinity; this.peakI = -1; this.minV = Infinity; this.minI = -1;
    this.provStart = null;
    this.turned = false; this.latchV = NaN;
    this.counted = null; this.live = null;
    this._n = {};
    this.ctx.repStarts = this.ctx.reps.map((r) => r.start);
  }

  /** Phase shown live: READY (HOLD) -> away -> turn -> back. After the turn is
   *  latched, jitter cannot bring the away phase back; a counted rep is READY. */
  _livePhase(t, es) {
    const ctx = this.ctx;
    let ph = HOLD, prog = 0;
    if (this.state === "AWAY") {
      prog = G.clamp((es - this.rest) / Math.max(this.romRef(), 1e-6), 0, 1);
      ph = this.turned ? this.turnName : this.awayName;
    } else if (this.state === "BACK" || this.state === "SETTLE") {
      prog = G.clamp((es - this.rest) / Math.max(this.peakV - this.rest, 1e-6), 0, 1);
      ph = this.counted ? HOLD : this.backName;
    }
    ctx.phase[t] = ph;
    this.progress = prog;
  }

  /** Exact segmentation of the rep around the current peak on the recorded
   *  history [prevEnd, tNow] (same per-peak algorithm as the Python segmenter).
   *  commit=false: a pure preview used for the live count. */
  _segment(tNow, endGuess, commit) {
    const ctx = this.ctx;
    const fps = ctx.fps;
    const w0 = this.prevEnd, w1 = tNow + 1;
    const half = Math.max(1, Math.round(0.1 * fps));
    const e = savgol(this.raw, w0, w1, fps, 0.2);
    const E = (i) => e[i - w0];
    let p = this.peakI;
    for (let i = Math.max(w0, this.peakI - half); i <= Math.min(endGuess, this.peakI + half); i++) if (E(i) > E(p)) p = i;
    let preLo = w0;
    for (let i = w0; i <= p; i++) if (E(i) < E(preLo)) preLo = i;
    let postLo = p;
    for (let i = p; i <= endGuess; i++) if (E(i) < E(postLo)) postLo = i;
    const basePre = E(preLo), basePost = E(postLo);
    const rom = E(p) - Math.min(basePre, basePost);
    const mr = this.minRomEff();
    if (!(rom >= mr) || E(p) - basePost < 0.5 * rom) return null;
    // tracking jitter measured at rest (as in Python: frames within 8 % of the
    // ROM above the rest level, robust MAD pooled over the whole set). The
    // causal idle estimate is not used here: right after a rep it still
    // contains the settling tail and overstates the jitter.
    const restVals = commit ? this.restVals : this.restVals.slice();
    for (let i = w0; i <= p; i++) if (E(i) <= basePre + 0.08 * rom) restVals.push(E(i) - basePre);
    if (restVals.length > 600) restVals.splice(0, restVals.length - 600);
    let noiseBand = 0;
    if (restVals.length > 5) {
      const m = G.median(restVals);
      noiseBand = 4 * 1.4826 * G.median(restVals.map((v) => Math.abs(v - m)));
    }
    const thrPre = basePre + 0.05 * (E(p) - basePre);
    const thrPost = basePost + 0.05 * (E(p) - basePost);
    let s = p;
    while (s > preLo && E(s - 1) > thrPre) s--;
    let end = p;
    while (end < postLo && E(end) > thrPost) end++;
    end = Math.max(end, p + 1);
    // the joint must really have moved (3D angle witness, as in Python)
    if (!this._witnessOk(s, Math.min(end, tNow))) return null;
    // turnaround: velocity ~ 0 near the max excursion
    const v = [];
    for (let i = s; i <= end; i++) {
      const a = Math.max(s, i - 1), b = Math.min(end, i + 1);
      v.push(b > a ? (E(b) - E(a)) / (b - a) * fps : 0);
    }
    const vmax = Math.max(...v.map(Math.abs), 0);
    const near = E(p) - 0.03 * rom;
    const noisy = noiseBand > 0.03 * rom;
    const jitter = noisy ? E(p) - Math.min(noiseBand, 0.25 * rom) : Infinity;
    const atTurn = (i) => (Math.abs(v[i - s]) < 0.08 * vmax && E(i) >= near) || E(i) >= jitter;
    const gap = Math.max(1, Math.round(0.15 * fps));
    let ts = p, te = p;
    for (;;) {
      let nx = null;
      for (let i = ts - 1; i >= Math.max(s, ts - 1 - gap); i--) if (atTurn(i)) { nx = i; break; }
      if (nx == null) break;
      ts = nx;
    }
    for (;;) {
      let nx = null;
      for (let i = te + 1; i <= Math.min(end - 1, te + 1 + gap); i++) if (atTurn(i)) { nx = i; break; }
      if (nx == null) break;
      te = nx;
    }
    const phases = { [this.awayName]: [s, ts], [this.turnName]: [ts, te + 1], [this.backName]: [te + 1, end] };
    return new Rep({ index: ctx.reps.length + 1, start: s, turn: p, end, firstPhase: this.ex.firstPhase, phases, rom });
  }

  /** Retroactive exact segmentation of the rep ending around `endGuess`. A rep
   *  that was already counted live is never taken back. */
  _complete(tNow, endGuess) {
    const ctx = this.ctx;
    const w0 = this.prevEnd;
    const live = this.counted ? this.live : null;
    let rep = this._segment(tNow, endGuess, true) || live;
    // time guard: away and back in less than 0.7 s is sensor noise, not a rep
    if (rep && !live && spanS(ctx, rep.start, rep.end) < this.minRepS) { rep = null; this.rejected++; }
    this._reset();
    if (!rep) {
      if (ctx.reps.length === 0) ctx.unfreeze();
      return null;
    }
    rep.provisional = false;
    rep.wasCounted = !!live;
    for (let i = w0; i < Math.min(rep.start, ctx.T); i++) ctx.phase[i] = HOLD;
    for (const [name, [a, b]] of Object.entries(rep.phases)) for (let i = a; i < Math.min(b, ctx.T); i++) ctx.phase[i] = name;
    for (let i = rep.end; i <= tNow; i++) ctx.phase[i] = HOLD;
    ctx.reps.push(rep);
    ctx.repStarts = ctx.reps.map((r) => r.start);
    this.prevEnd = rep.end;
    // frames after the rep end are idle again
    this.idle = [];
    for (let i = rep.end; i <= tNow; i++) if (Number.isFinite(this.es[i])) this.idle.push(this.es[i]);
    return rep;
  }

  /** Close a rep that is still returning when the session stops. */
  finish(tLast) {
    if (this.state === "SETTLE" || this.counted) return this._complete(tLast, tLast);
    if (this.state === "BACK") {
      const rom = this.peakV - this.rest;
      if (this.peakV - this.es[tLast] >= 0.5 * rom) return this._complete(tLast, tLast);
    }
    this._reset();
    return null;
  }
}

// ---------------------------------------------------------------------------
// Isometric
// ---------------------------------------------------------------------------

export class HoldWindow {
  constructor(index, start, end) { Object.assign(this, { index, start, end }); }
  frames() { return range(this.start, this.end); }
  phaseFrames() { return this.frames(); }
  get turn() { return Math.floor((this.start + this.end) / 2); }
}

export class HoldTracker {
  constructor(ex, ctx, { debounceS = 0.5, minHoldS = 2.0, minLastWindowS = 1.5 } = {}) {
    Object.assign(this, { ex, ctx, debounceS, minHoldS, minLastWindowS });
    this.state = "SETUP";
    this.runStart = null; this.lastTrue = null;
    this.start = null; this.end = null;
    this.windows = [];
    this.winStart = null;
  }
  get found() { return this.start != null && (this.end ?? this.ctx.T) > this.start; }
  holdTime(t = this.ctx.T - 1) {
    if (this.start == null || t < this.start) return 0;
    const e = this.end != null ? Math.min(t, this.end) : t;
    return spanS(this.ctx, this.start, e);
  }

  /** -> {closed: HoldWindow[], replaced: HoldWindow|null} */
  update(t, holding) {
    const ctx = this.ctx;
    const out = { closed: [], replaced: null };
    const now = ctx.times[t];
    if (holding) {
      if (this.lastTrue == null || now - ctx.times[this.lastTrue] > this.debounceS) this.runStart = t;
      this.lastTrue = t;
    }
    if (this.state === "SETUP") {
      if (this.runStart != null && this.lastTrue === t && spanS(ctx, this.runStart, t) >= this.minHoldS) {
        this.state = HOLD;
        this.start = this.runStart;
        this.winStart = this.start;
        ctx.hold = this;
        ctx.freeze();
        for (let i = this.start; i <= t; i++) ctx.phase[i] = HOLD;
      } else ctx.phase[t] = "SETUP";
    }
    if (this.state === HOLD) {
      ctx.phase[t] = HOLD;
      if (now - ctx.times[this.lastTrue] > this.debounceS) {
        this.end = this.lastTrue + 1;
        for (let i = this.end; i <= t; i++) ctx.phase[i] = "END";
        this.state = "END";
        Object.assign(out, this._closeLast());
      } else if (now - ctx.times[this.winStart] >= this.ex.windowS) {
        const w = new HoldWindow(this.windows.length + 1, this.winStart, t);
        this.windows.push(w);
        this.winStart = t;
        out.closed.push(w);
      }
    } else if (this.state === "END") ctx.phase[t] = "END";
    return out;
  }

  _closeLast() {
    const out = { closed: [], replaced: null };
    const z = this.end;
    if (this.winStart == null || z <= this.winStart) return out;
    if (spanS(this.ctx, this.winStart, z) < this.minLastWindowS && this.windows.length) {
      const last = this.windows[this.windows.length - 1];
      last.end = z;
      out.replaced = last;
    } else {
      const w = new HoldWindow(this.windows.length + 1, this.winStart, z);
      this.windows.push(w);
      out.closed.push(w);
    }
    this.winStart = null;
    return out;
  }

  finish(tLast) {
    if (this.state === HOLD) {
      this.end = Math.min(tLast + 1, (this.lastTrue ?? tLast) + 1);
      this.state = "END";
      return this._closeLast();
    }
    return { closed: [], replaced: null };
  }
}
