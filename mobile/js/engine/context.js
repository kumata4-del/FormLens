// Streaming analysis context - the live counterpart of formlens/core/context.py.
//
// Python metrics are vectorised over the whole clip; here every metric is a
// per-frame function `fn(c)` evaluated at the current frame `c.t` against the
// history recorded so far. Clip-level statistics that Python takes over the
// whole video (segment lengths, facing, view, back normal, calibration) are
// estimated online and frozen once the first rep / hold starts, so values are
// stable during the set.
import * as G from "./geometry.js";
import { KEY_JOINTS, PAIRED, lm } from "./landmarks.js";
import { lumbarCurvatureDeg, LumbarROI } from "./contour.js";

export const ANTHRO = { shank: 0.246, thigh: 0.245, trunk: 0.288, upper_arm: 0.186, forearm: 0.146 };
export const SEGMENT_JOINTS = {
  shank: ["knee", "ankle"], thigh: ["hip", "knee"], trunk: ["shoulder", "hip"],
  upper_arm: ["shoulder", "elbow"], forearm: ["elbow", "wrist"],
};
export const SEGMENT_LABELS_JA = { shank: "下腿", thigh: "大腿", trunk: "体幹", upper_arm: "上腕", forearm: "前腕" };
export const DEFAULT_HEIGHT_CM = 170;
const REFRESH_EVERY = 15;          // frames between online re-estimates
const MAX_STAT_FRAMES = 900;       // history used for clip statistics (~30 s)
const PRE_FREEZE_FRAMES = 120;     // recent window (~4 s) before the first rep to resist walk-in bias
// joints on the trunk / head line: a segment between two of them is measured
// between the left-right mid-points (the trunk axis), not along one flank
export const AXIAL = new Set(["ear", "eye", "mouth", "shoulder", "hip"]);
export const UP3 = [0, -1, 0];     // world axes: x right, y down, z away from the camera
export const SIDE_MAX_DEG = 25, OBLIQUE_MAX_DEG = 55;
const SIDE_LYING_MAX = 0.5;        // |lateral x up| below this: the shoulder line is stacked (lying on the side)
const MAX_UNSHORTEN = 2.5;         // largest foreshortening correction applied to a 2D segment length
export const viewFromYaw = (yaw, frontal = "front") => (yaw <= SIDE_MAX_DEG ? "side" : yaw <= OBLIQUE_MAX_DEG ? "oblique" : frontal);
// The camera position is detected once per set: it is frozen when the first rep
// starts. Before that it is kept calm: a boundary is crossed only by a margin
// (hysteresis) and a new position must be seen on two re-estimates in a row.
export const VIEW_DEADBAND_DEG = 3, VIEW_DEADBAND_RATIO = 0.03, VIEW_SWITCH_REFRESHES = 2;
export const MANUAL_VIEWS = ["front", "oblique", "side"];

export class LiveContext {
  constructor({ heightCm = null, reference = null, width = 0, height = 0, fpsHint = 30, view = null } = {}) {
    // camera position fixed by hand ("front" | "oblique" | "side"); null = detected
    this.viewLock = MANUAL_VIEWS.includes(view) ? view : null;
    this.viewAuto = null;            // detected camera position (kept calm, see _settleView)
    this._frontal = "front";         // "front" | "back": which way a frontal view faces
    this._viewCand = null;
    this._viewCandN = 0;
    this.heightCm = heightCm;
    this.reference = reference;      // {segment, cm} | {px, cm}
    this.width = width;
    this.height = height;
    this.fpsHint = fpsHint;
    this.xy = [];      // per frame: Array(33) of [x,y] px (filtered)
    this.vis = [];     // per frame: Float32Array(33)
    this.w = [];       // per frame: world landmarks Array(33) of [x,y,z] metres (filtered) or null
    this.times = [];   // seconds
    this.skip = [];    // per frame: true = camera handling (close-up / hips cut off): not used for clip statistics
    this.statsFrom = 0;   // clip statistics use frames from here on (moved past every camera-handling lock)
    this.masks = [];   // per frame: {data, width, height, scale} | null (only recent kept)
    this.t = -1;
    this.series = {};  // metric key -> number[] per frame
    this.phase = [];   // per frame phase string
    this.reps = [];    // completed Rep objects (see segmenter.js)
    this.repStarts = [];          // start frames used for baselines (completed + current)
    this.hold = null;  // isometric HoldState
    this.variant = null;
    this.repTags = {};
    this.view = "side";
    this.side = "left";
    this.facing = 1;
    this.calib = { pxPerCm: 3, method: "default_height", heightCm: heightCm || DEFAULT_HEIGHT_CM, note: "" };
    this.frozen = false;
    this.sideOverride = null;
    // 3D body axes (clip level, from the world landmarks)
    this.has3d = false;
    this.lat3 = null;        // unit vector athlete's right -> left
    this.fwd3 = null;        // horizontal axis of the sagittal plane ("forward")
    this.yawDeg = NaN;       // camera position: 0 = side view ... 90 = front / back
    this.pxPerM = NaN;       // image scale of the world landmarks
    this._seg = {};    // cached segment lengths
    this._cache = {};
    this._bhist = {};  // baseline histories
    this._clip = {};   // clip-median histories
    this._ema = {};
    this._fps = fpsHint;
    this._fpsT = -1;
    this._wMiss = 0;
    this._wLast = null;
    this._wLastTime = NaN;
    this.lumbarPts = null;
  }

  get T() { return this.xy.length; }
  get otherSide() { return this.side === "left" ? "right" : "left"; }
  get fps() {
    const n = this.times.length;
    if (n === this._fpsT) return this._fps;
    this._fpsT = n;
    if (n < 3) return (this._fps = this.fpsHint);
    const k = Math.min(n - 1, 60);
    const dts = [];
    for (let i = n - k; i < n; i++) dts.push(this.times[i] - this.times[i - 1]);
    const m = G.median(dts);
    return (this._fps = m > 0 ? 1 / m : this.fpsHint);
  }

  // ---- ingest ---------------------------------------------------------
  push(time, xy, vis, world = null, mask = null, skip = false) {
    // back from camera handling: whatever was cached on those frames is worthless
    if (!skip && this.T > 0 && this.skip[this.T - 1]) { this._seg = {}; this._cache = {}; }
    this.xy.push(xy);
    this.vis.push(vis);
    this.skip.push(!!skip);
    // hold the last world landmarks over brief dropouts (<= 0.5 s / 15 frames),
    // then fall back to null so 3D angles do not freeze forever on prolonged loss
    if (world) {
      this._wMiss = 0;
      this._wLast = world;
      this._wLastTime = time;
      this.w.push(world);
    } else if (this.has3d && this._wLast && this._wMiss < 15 && (!Number.isFinite(this._wLastTime) || time - this._wLastTime <= 0.5)) {
      this._wMiss++;
      this.w.push(this._wLast);
    } else {
      this._wMiss++;
      this.w.push(null);
    }
    this.times.push(time);
    this.masks.push(mask);
    this.lumbarPts = null;
    if (this.masks.length > 3) this.masks[this.masks.length - 4] = null; // keep memory bounded
    this.t = this.T - 1;
    this.phase.push("HOLD");
    if (!this.frozen && (this.t % REFRESH_EVERY === 0 || this.t < 10)) this.refreshClipStats();
  }

  freeze() {
    if (this.frozen) return;
    this.refreshClipStats(true);
    this.frozen = true;
  }

  /** Release a premature freeze (e.g. aborted walk-back motion before rep 1). */
  unfreeze() {
    if (!this.frozen) return;
    this.frozen = false;
    this.refreshClipStats(true);
  }

  /** Per-frame apparent body scale (px/m with 3D, or trunk px in 2D) used to drop
   *  close-up walk-in frames that are much nearer the camera than the active stance. */
  _frameScale(t) {
    const w = this.w[t];
    const vals = [];
    for (const seg of ["trunk", "thigh", "shank"]) {
      const [a, b] = SEGMENT_JOINTS[seg];
      for (const sd of ["left", "right"]) {
        const ia = lm(a, sd), ib = lm(b, sd);
        if (this.vis[t][ia] < 0.5 || this.vis[t][ib] < 0.5) continue;
        const lpx = G.dist(this._pt(t, ia), this._pt(t, ib));
        if (!Number.isFinite(lpx) || lpx <= 1) continue;
        if (w && G.ok3(w[ia]) && G.ok3(w[ib])) {
          const d3 = G.sub3(w[ib], w[ia]);
          const l3 = G.norm3(d3), lxy = Math.hypot(d3[0], d3[1]);
          if (lxy > 0.6 * l3 && lxy > 0.05) vals.push(lpx / lxy);
        } else if (seg === "trunk") {
          vals.push(lpx);
        }
      }
    }
    return vals.length ? G.median(vals) : NaN;
  }

  /** Drop earlier close-up walk-in frames whose apparent scale is > 1.3x recent stance. */
  _stableFrames(frames) {
    if (frames.length < 15) return frames;
    const sc = frames.map((t) => this._frameScale(t));
    const tail = sc.slice(-Math.min(45, frames.length)).filter(Number.isFinite);
    if (tail.length < 5) return frames;
    const ref = G.median(tail);
    if (!Number.isFinite(ref) || ref <= 0) return frames;
    const kept = [];
    for (let i = 0; i < frames.length; i++) {
      if (!Number.isFinite(sc[i]) || sc[i] <= 1.3 * ref) kept.push(frames[i]);
    }
    return kept.length >= Math.max(5, Math.floor(frames.length * 0.25)) ? kept : frames;
  }

  /** Re-estimate view / side / facing / calibration / segment lengths.
   *  settle: the set starts (or restarts) now - take the detected view at once. */
  refreshClipStats(settle = false) {
    this._seg = {};
    this._cache = {};
    const n = this.T;
    if (!n) return;
    const win = this.frozen ? MAX_STAT_FRAMES : PRE_FREEZE_FRAMES;
    const lo = Math.max(0, n - win, this.statsFrom);
    const rawFrames = [];
    for (let i = lo; i < n; i++) if (!this.skip[i]) rawFrames.push(i);
    // only camera handling so far (phone in the hand): keep the last estimate
    if (!rawFrames.length) return;
    const frames = this._stableFrames(rawFrames);
    this._lateralAxis(frames);
    this.view = this._settleView(this._detectView(frames), settle);
    this.side = this.sideOverride || this._chooseSide(frames);
    this.facing = this._estimateFacing(frames);
    this.calib = this._calibrate(frames);
    this._init3d(frames);
  }

  // ---- 3D body axes (world landmarks) ----------------------------------
  /** Lateral axis (athlete's right -> left): median of the shoulder and hip
   *  lines. Sets has3d / lat3 / yawDeg. Mirrors context.lateral_axis(). */
  _lateralAxis(frames) {
    const vx = [], vy = [], vz = [], sh = [];
    let okN = 0;
    for (const t of frames) {
      const w = this.w[t];
      if (!w) continue;
      const a = w[11], b = w[12], c = w[23], d = w[24];
      if (!(G.ok3(a) && G.ok3(b) && G.ok3(c) && G.ok3(d))) continue;
      okN++;
      sh.push(G.norm3(G.sub3(a, c)));
      const v = G.add3(G.sub3(a, b), G.sub3(c, d));
      const k = G.norm3(v);
      if (k > 0) { vx.push(v[0] / k); vy.push(v[1] / k); vz.push(v[2] / k); }
    }
    this.has3d = false; this.lat3 = null; this.yawDeg = NaN;
    if (!frames.length || okN / frames.length < 0.5 || !(G.median(sh) > 0.05)) return;
    const med = [G.median(vx), G.median(vy), G.median(vz)];
    const k = G.norm3(med);
    if (!(k > 1e-6)) return;
    this.lat3 = G.mul3(med, 1 / k);
    this.has3d = true;
    this.yawDeg = Math.acos(G.clamp(Math.abs(this.lat3[2]), 0, 1)) * G.DEG;
    // lying on the side the shoulder line is vertical and says nothing about the
    // camera position; the body's horizontal long axis does (across the picture
    // = facing the chest / back = 90, pointing at the camera = head / feet end = 0)
    if (G.norm3(G.cross3(this.lat3, UP3)) < SIDE_LYING_MAX) {
      const tx = [], tz = [];
      for (const t of frames) {
        const w = this.w[t];
        if (!w || !(G.ok3(w[11]) && G.ok3(w[12]) && G.ok3(w[23]) && G.ok3(w[24]))) continue;
        tx.push((w[11][0] + w[12][0] - w[23][0] - w[24][0]) / 2);
        tz.push((w[11][2] + w[12][2] - w[23][2] - w[24][2]) / 2);
      }
      const ax = [G.median(tx, 0), 0, G.median(tz, 0)], an = G.norm3(ax);
      if (an > 1e-6) this.yawDeg = Math.acos(G.clamp(Math.abs(ax[2] / an), 0, 1)) * G.DEG;
    }
  }

  /** Sagittal "forward" axis and the image scale of the world landmarks.
   *  Mirrors Context._init_3d(). */
  _init3d(frames) {
    this.fwd3 = null; this.pxPerM = NaN;
    if (!this.has3d) return;
    const lat = this.lat3;
    // forward = lateral x up; lying on the side (shoulder line vertical) the
    // body moves in the vertical plane through its long axis instead
    let f = G.cross3(lat, UP3);
    let n = G.norm3(f);
    if (n < SIDE_LYING_MAX) {
      const tx = [], tz = [];
      for (const t of frames) {
        if (!this.w[t]) continue;
        const v = this.vec3("hip", "shoulder", null, t);
        tx.push(v[0]); tz.push(v[2]);
      }
      f = [G.median(tx, 0), 0, G.median(tz, 0)];
      n = G.norm3(f);
      f = n > 1e-6 ? G.mul3(f, 1 / n) : [1, 0, 0];
    } else f = G.mul3(f, 1 / n);
    // when that axis shows in the image, the facing direction is read off the
    // picture (nose vs ears) - robust even if the model swaps left / right
    if (Math.abs(f[0]) >= 0.3 && f[0] * this.facing < 0) f = G.mul3(f, -1);
    this.fwd3 = f;
    // image scale: segments that are not foreshortened
    const r = [];
    const step = Math.max(1, Math.floor(frames.length / 200));
    for (let i = 0; i < frames.length; i += step) {
      const t = frames[i], w = this.w[t];
      if (!w) continue;
      for (const [a, b] of [["shoulder", "hip"], ["hip", "knee"], ["knee", "ankle"], ["shoulder", "elbow"], ["elbow", "wrist"]]) {
        for (const sd of ["left", "right"]) {
          const ia = lm(a, sd), ib = lm(b, sd);
          const d3 = G.sub3(w[ib], w[ia]);
          const l3 = G.norm3(d3), lxy = Math.hypot(d3[0], d3[1]);
          const lpx = G.dist(this._pt(t, ia), this._pt(t, ib));
          if (lxy > 0.7 * l3 && lxy > 0.05 && Number.isFinite(lpx)) r.push(lpx / lxy);
        }
      }
    }
    this.pxPerM = G.median(r, this.calib.pxPerCm * 100);
  }

  _pt(t, idx) { return this.xy[t][idx]; }
  /** First frame of the history that clip statistics may use. Before the set
   *  starts only the frames after the last camera handling count (the phone may
   *  stand elsewhere now); a running set keeps what it learned. */
  _statLo() {
    const lo = Math.max(0, this.T - MAX_STAT_FRAMES);
    return this.frozen ? lo : Math.max(lo, Math.min(this.statsFrom, this.T - 1));
  }

  /** 'side' | 'oblique' | 'front' | 'back': from the camera yaw (3D shoulder /
   *  hip lines) when world landmarks are available, else from the 2D shoulder
   *  width vs trunk length. Mirrors context.detect_view(). */
  _detectView(frames) {
    // hysteresis: the boundary next to the current view is moved away from it
    const prev = this.viewAuto;
    const pc = prev == null ? -1 : prev === "side" ? 0 : prev === "oblique" ? 1 : 2;
    const shift = (upTo, d) => (pc < 0 ? 0 : pc <= upTo ? d : -d);
    if (this.has3d) {
      const lat = this.lat3;
      let frontal;
      if (Math.abs(lat[0]) > 0.2) frontal = lat[0] > 0 ? "front" : "back";
      else frontal = G.median(frames.map((t) => this.vis[t][0])) >= 0.5 ? "front" : "back";
      this._frontal = frontal;
      const d = VIEW_DEADBAND_DEG;
      if (this.yawDeg <= SIDE_MAX_DEG + shift(0, d)) return "side";
      return this.yawDeg <= OBLIQUE_MAX_DEG + shift(1, d) ? "oblique" : frontal;
    }
    const w = [], tr = [], fv = [];
    for (const t of frames) {
      const ls = this._pt(t, 11), rs = this._pt(t, 12), lh = this._pt(t, 23), rh = this._pt(t, 24);
      w.push(G.dist(ls, rs));
      tr.push(G.dist(ls, lh), G.dist(rs, rh));
      fv.push(this.vis[t][0]);
    }
    const width = G.median(w), trunk = G.median(tr);
    this._frontal = G.median(fv) >= 0.5 ? "front" : "back";
    if (!Number.isFinite(width) || !(trunk > 0)) return "side";
    const r = width / trunk, d = VIEW_DEADBAND_RATIO;
    if (r < 0.3 + shift(0, d)) return "side";
    if (r < 0.55 + shift(1, d)) return "oblique";
    return this._frontal;
  }

  /** The view used for the set: the manual choice when there is one, otherwise
   *  the detected view - which changes only after VIEW_SWITCH_REFRESHES equal
   *  re-estimates in a row (at once when `settle`: the first rep starts). */
  _settleView(det, settle = false) {
    if (this.viewAuto == null || settle || det === this.viewAuto) {
      this.viewAuto = det; this._viewCand = null; this._viewCandN = 0;
    } else {
      this._viewCandN = det === this._viewCand ? this._viewCandN + 1 : 1;
      this._viewCand = det;
      if (this._viewCandN >= VIEW_SWITCH_REFRESHES) { this.viewAuto = det; this._viewCand = null; this._viewCandN = 0; }
    }
    if (this.viewLock) return this.viewLock === "front" ? this._frontal : this.viewLock;
    return this.viewAuto;
  }

  _chooseSide(frames) {
    const li = KEY_JOINTS.map((j) => PAIRED[j][0]);
    const ri = KEY_JOINTS.map((j) => PAIRED[j][1]);
    const zl = [], zr = [], vl = [], vr = [];
    for (const t of frames) {
      const w3 = this.w[t];
      if (w3) { li.forEach((i) => zl.push(w3[i][2])); ri.forEach((i) => zr.push(w3[i][2])); }
      li.forEach((i) => vl.push(this.vis[t][i]));
      ri.forEach((i) => vr.push(this.vis[t][i]));
    }
    const ml = G.median(zl), mr = G.median(zr);
    if (Number.isFinite(ml) && Number.isFinite(mr) && Math.abs(ml - mr) > 0.02) return ml < mr ? "left" : "right";
    return G.mean(vl, 0) >= G.mean(vr, 0) ? "left" : "right";
  }

  _estimateFacing(frames) {
    const d = [];
    for (const t of frames) {
      const nose = this._pt(t, 0), le = this._pt(t, 7), re = this._pt(t, 8);
      d.push(nose[0] - (le[0] + re[0]) / 2);
    }
    let v = G.median(d, 0);
    if (Math.abs(v) < 1e-3) {
      const toes = [];
      for (const t of frames) {
        toes.push((this._pt(t, 31)[0] + this._pt(t, 32)[0]) / 2 - (this._pt(t, 29)[0] + this._pt(t, 30)[0]) / 2);
      }
      v = G.median(toes, 1);
    }
    return v >= 0 ? 1 : -1;
  }

  /** Image scale of the world landmarks (px per metre) from the segments that
   *  are hardly foreshortened; NaN without any. Mirrors calibrator.world_scale_px_per_m(). */
  _worldScale(frames) {
    const r = [];
    const step = Math.max(1, Math.floor(frames.length / 200));
    for (let i = 0; i < frames.length; i += step) {
      const t = frames[i], w = this.w[t];
      if (!w) continue;
      for (const [a, b] of Object.values(SEGMENT_JOINTS)) {
        for (const sd of ["left", "right"]) {
          const ia = lm(a, sd), ib = lm(b, sd);
          if (this.vis[t][ia] < 0.5 || this.vis[t][ib] < 0.5 || !G.ok3(w[ia]) || !G.ok3(w[ib])) continue;
          const d3 = G.sub3(w[ib], w[ia]);
          const l3 = G.norm3(d3), lxy = Math.hypot(d3[0], d3[1]);
          const lpx = G.dist(this._pt(t, ia), this._pt(t, ib));
          if (lxy > 0.7 * l3 && lxy > 0.05 && Number.isFinite(lpx)) r.push(lpx / lxy);
        }
      }
    }
    return r.length ? G.median(r) : NaN;
  }

  /** Near-max segment lengths on the image scale (px). With 3D world landmarks
   *  each frame's 2D length is un-foreshortened by the part of the segment that
   *  points at the camera, so a horizontal / kneeling body filmed at an angle
   *  does not calibrate too short. Mirrors calibrator.segment_lengths_px(). */
  segmentLengthsPx(frames) {
    const out = {};
    const scale = this._worldScale(frames);
    for (const [seg, [a, b]] of Object.entries(SEGMENT_JOINTS)) {
      let L = [];
      for (const s of ["left", "right"]) {
        const ia = lm(a, s), ib = lm(b, s);
        const raw = [], ks = [], l3s = [];
        for (const t of frames) {
          if (this.vis[t][ia] < 0.5 || this.vis[t][ib] < 0.5) continue;
          const lpx = G.dist(this._pt(t, ia), this._pt(t, ib));
          const w = this.w[t];
          let k = NaN;
          if (w && G.ok3(w[ia]) && G.ok3(w[ib])) {
            const d3 = G.sub3(w[ib], w[ia]);
            k = G.norm3(d3) / Math.hypot(d3[0], d3[1]);
            l3s.push(G.norm3(d3));
          }
          raw.push(lpx); ks.push(k);
        }
        const anyW = ks.some((k) => !Number.isNaN(k));
        if (!anyW) { L = L.concat(raw); continue; }          // no 3D for this side: plain 2D
        const good = [];
        ks.forEach((k, i) => { if (Number.isFinite(k) && k <= MAX_UNSHORTEN) good.push(raw[i] * k); });
        if (good.length) L = L.concat(good);
        else if (l3s.length && Number.isFinite(scale)) L = L.concat(l3s.map((v) => v * scale));   // end-on throughout
        else if (ks.filter((k) => Number.isFinite(k) || k === Infinity).length) {
          L = L.concat(raw.map((v, i) => v * (ks[i] >= 1 ? Math.min(ks[i], MAX_UNSHORTEN) : 1)));
        } else L = L.concat(raw);
      }
      const v = G.percentile(L, 90);
      if (Number.isFinite(v) && v > 1) out[seg] = v;
    }
    return out;
  }

  _calibrate(frames) {
    const segPx = this.segmentLengthsPx(frames);
    const ref = this.reference;
    const h = this.heightCm || DEFAULT_HEIGHT_CM;
    if (ref && ref.px && ref.cm) {
      return { pxPerCm: ref.px / ref.cm, method: "reference_px", heightCm: h, note: `基準長 ${ref.cm}cm = ${ref.px}px`, segPx };
    }
    if (ref && ref.segment && ref.cm && segPx[ref.segment]) {
      return { pxPerCm: segPx[ref.segment] / ref.cm, method: "reference_segment", heightCm: h,
        note: `${SEGMENT_LABELS_JA[ref.segment]} ${ref.cm}cm 基準`, segPx };
    }
    let ests = ["shank", "thigh", "trunk"].filter((s) => segPx[s]).map((s) => segPx[s] / ANTHRO[s]);
    if (ests.length < 2) ests = ests.concat(["upper_arm", "forearm"].filter((s) => segPx[s]).map((s) => segPx[s] / ANTHRO[s]));
    if (!ests.length) {
      return { pxPerCm: (this.height || 640) * 0.8 / h, method: "frame", heightCm: h, note: "画面高さから概算", segPx };
    }
    return { pxPerCm: G.median(ests) / h, method: this.heightCm ? "height" : "default_height", heightCm: h,
      note: (this.heightCm ? `身長 ${h}cm 基準` : `身長未入力: 標準体格 ${h}cm を仮定`) + "・体節比から推定", segPx };
  }

  // ---- points (current frame unless t given) ---------------------------
  P(name, side = null, t = this.t) {
    if (name === "midfoot") return this.midfoot(side, t);
    if (name.startsWith("mid_") && PAIRED[name.slice(4)]) return this.mid(name.slice(4), t);
    if (PAIRED[name]) return this.xy[t][lm(name, side || this.side)];
    return this.xy[t][lm(name)];
  }
  mid(name, t = this.t) { return G.mid(this.P(name, "left", t), this.P(name, "right", t)); }
  midfoot(side = null, t = this.t) { return G.mid(this.P("heel", side, t), this.P("foot_index", side, t)); }
  /** History of a point: array of [x,y] for frames [a, b). */
  track(name, side = null, a = 0, b = this.T) {
    const out = [];
    for (let t = a; t < b; t++) out.push(this.P(name, side, t));
    return out;
  }
  vis_(name, side = null, t = this.t) {
    const i = PAIRED[name] ? lm(name, side || this.side) : lm(name);
    return this.vis[t][i];
  }

  // ---- 3D points (world landmarks, metres) ------------------------------
  /** True when frame t has usable 3D landmarks and the clip has 3D axes. */
  ok3d(t = this.t) { return this.has3d && !!this.fwd3 && !!this.w[t]; }
  W(name, side = null, t = this.t) {
    const w = this.w[t];
    if (name === "midfoot") return G.mid3(this.W("heel", side, t), this.W("foot_index", side, t));
    if (name.startsWith("mid_") && PAIRED[name.slice(4)]) return G.mid3(this.W(name.slice(4), "left", t), this.W(name.slice(4), "right", t));
    if (PAIRED[name]) return w[lm(name, side || this.side)];
    return w[lm(name)];
  }
  /** 3D segment a->b. Two trunk / head joints span the trunk axis (left-right
   *  mid-points); limb segments stay on their own side. */
  vec3(a, b, side = null, t = this.t) {
    if (AXIAL.has(a) && AXIAL.has(b)) return G.sub3(this.W("mid_" + b, null, t), this.W("mid_" + a, null, t));
    return G.sub3(this.W(b, side, t), this.W(a, side, t));
  }
  /** Unit vector out of the athlete's chest at frame t: normal to the trunk
   *  axis within the sagittal plane, signed once per clip by the face. */
  anterior3(t = this.t) {
    const at = (k) => G.unit3(G.cross3(this.lat3, this.vec3("hip", "shoulder", null, k)));
    if (!("ant3" in this._cache)) {
      const n = this.T, s = [], s2 = [];
      const lo = this._statLo(), step = Math.max(1, Math.floor((n - lo) / 200));
      for (let k = lo; k < n; k += step) {
        if (!this.w[k] || this.skip[k]) continue;
        const a = at(k);
        s.push(G.dot3(G.sub3(this.W("nose", null, k), this.W("mid_ear", null, k)), a));
        s2.push(G.dot3(G.sub3(this.W("mid_foot_index", null, k), this.W("mid_heel", null, k)), a));
      }
      let sgn = G.median(s, 0);
      if (Math.abs(sgn) < 1e-4) sgn = G.median(s2, 1);
      this._cache.ant3 = sgn >= 0 ? 1 : -1;
    }
    return G.mul3(at(t), this._cache.ant3);
  }

  // ---- scalars ----------------------------------------------------------
  /** Joint angle ABC (deg, 0..180): dot product of the 3D segments b->a and
   *  b->c from the world landmarks (2D image angle without them). */
  angle(a, b, c, side = null, t = this.t) {
    if (this.ok3d(t)) return G.angle3(this.vec3(b, a, side, t), this.vec3(b, c, side, t));
    return G.jointAngle(this.P(a, side, t), this.P(b, side, t), this.P(c, side, t));
  }
  /** Segment a->b from vertical-up within the sagittal plane, signed (+ toward
   *  where the athlete faces). 3D when available: independent of the camera position. */
  incline(a, b, side = null, t = this.t) {
    if (this.ok3d(t)) {
      const v = this.vec3(a, b, side, t);
      return Math.atan2(G.dot3(v, this.fwd3), G.dot3(v, UP3)) * G.DEG;
    }
    return G.inclineFromVertical(this.P(a, side, t), this.P(b, side, t), this.facing);
  }
  /** Segment a->b from straight down within the sagittal plane, signed (+ forward). */
  fromDown(a, b, side = null, t = this.t) {
    if (this.ok3d(t)) {
      const v = this.vec3(a, b, side, t);
      return Math.atan2(G.dot3(v, this.fwd3), -G.dot3(v, UP3)) * G.DEG;
    }
    const d = G.sub(this.P(b, side, t), this.P(a, side, t));
    return Math.atan2(d[0] * this.facing, d[1]) * G.DEG;
  }
  /** Unsigned deviation of segment a->b from the vertical (deg, 0..90). */
  offVertical(a, b, side = null, t = this.t) {
    if (this.ok3d(t)) {
      const v = this.vec3(a, b, side, t);
      return Math.acos(G.clamp(Math.abs(G.dot3(v, UP3)) / G.norm3(v), 0, 1)) * G.DEG;
    }
    const d = G.sub(this.P(b, side, t), this.P(a, side, t));
    return Math.atan2(Math.abs(d[0]), Math.abs(d[1])) * G.DEG;
  }
  /** Segment a->b above the horizontal (deg, -90..90; + = b higher than a),
   *  whatever its compass direction: thigh below parallel, forearm level, ... */
  elevation(a, b, side = null, t = this.t) {
    if (this.ok3d(t)) {
      const v = this.vec3(a, b, side, t);
      const up = G.dot3(v, UP3);
      return Math.atan2(up, Math.sqrt(Math.max(G.dot3(v, v) - up * up, 0)) + 1e-9) * G.DEG;
    }
    const d = G.sub(this.P(b, side, t), this.P(a, side, t));
    return Math.atan2(-d[1], Math.abs(d[0]) + 1e-6) * G.DEG;
  }
  /** Angle between the segments a->b and c->d (deg, 0..180), 3D when available. */
  angleBetween(a, b, c, d, side = null, t = this.t) {
    if (this.ok3d(t)) return G.angle3(this.vec3(a, b, side, t), this.vec3(c, d, side, t));
    const v1 = G.sub(this.P(b, side, t), this.P(a, side, t)), v2 = G.sub(this.P(d, side, t), this.P(c, side, t));
    const n = G.norm(v1) * G.norm(v2);
    return n > 0 ? Math.acos(G.clamp(G.dot(v1, v2) / n, -1, 1)) * G.DEG : NaN;
  }
  /** Height of joint b above joint a in cm (image y: the vertical is seen true
   *  to scale from every camera position around the athlete). */
  upCm(a, b, side = null, t = this.t) { return this.dyCm(this.P(a, side, t), this.P(b, side, t)); }
  /** World-landmark metres -> cm on the same scale as the image calibration. */
  mToCm(m) { return m * this.pxPerM / this.calib.pxPerCm; }
  /** Distance between two joints in cm (3D when available). */
  distCm(a, b, side = null, t = this.t) {
    if (this.ok3d(t)) return this.mToCm(G.norm3(this.vec3(a, b, side, t)));
    return this.cm(G.dist(this.P(a, side, t), this.P(b, side, t)));
  }
  /** Deviation of b from the straight a-c line (deg): + = b sags toward the
   *  front of the body, - = b rises toward the back. */
  lineDev(a, b, c, side = null, t = this.t) {
    let s;
    let dev;
    if (this.ok3d(t)) {
      const v1 = this.vec3(b, a, side, t), v2 = this.vec3(b, c, side, t);
      dev = 180 - G.angle3(v1, v2);
      const d = G.sub3(v2, v1);
      const tt = G.clamp(-G.dot3(v1, d) / Math.max(G.dot3(d, d), 1e-12), 0, 1);
      const proj = G.add3(v1, G.mul3(d, tt));         // foot of b on the a-c line, relative to b
      s = Math.sign(G.dot3(proj, this.anterior3(t)));
    } else {
      const pa = this.P(a, side, t), pb = this.P(b, side, t), pc = this.P(c, side, t);
      dev = 180 - G.jointAngle(pa, pb, pc);
      const ac = G.sub(pc, pa);
      const tt = G.clamp(G.dot(G.sub(pb, pa), ac) / Math.max(G.dot(ac, ac), 1e-9), 0, 1);
      const proj = G.add(pa, G.mul(ac, tt));
      s = Math.sign(G.dot(G.sub(pb, proj), this.backNormal(side, t)));
    }
    if (s === 0 || !Number.isFinite(s)) s = 1;
    return -s * dev;
  }
  /** Fore-aft offset of joint b from joint a in cm (+ = toward where the athlete
   *  faces). The image shows fore-aft * F.x + left-right * L.x: the offset is read
   *  off the image and the left-right part - known from the 3D landmarks - is
   *  taken out. Side-on this is exactly the image measurement; at an angle it
   *  removes the bias of a plain 2D reading. Metrics built on it declare
   *  views ["side", "oblique"] (from the front it is the camera's depth axis). */
  aheadCm(a, b, side = null, t = this.t) {
    const img = this.cm(this.P(b, side, t)[0] - this.P(a, side, t)[0]);
    if (!this.ok3d(t)) return img * this.facing;
    const d = G.sub3(this.W(b, side, t), this.W(a, side, t));
    const fx = this.fwd3[0];
    if (Math.abs(fx) < 0.35) return this.mToCm(G.dot3(d, this.fwd3));   // nearly head-on: only the depth estimate is left
    return (img - this.mToCm(G.dot3(d, this.lat3)) * this.lat3[0]) / fx;
  }
  /** Left-right offset of b from a in cm (+ = toward the athlete's left). */
  lateralCm(a, b, sideA = null, sideB = null, t = this.t) {
    if (this.ok3d(t)) return this.mToCm(G.dot3(G.sub3(this.W(b, sideB, t), this.W(a, sideA, t)), this.lat3));
    const sgn = this.view === "back" ? -1 : 1;
    return sgn * this.cm(this.P(b, sideB, t)[0] - this.P(a, sideA, t)[0]);
  }
  cm(px) { return px / this.calib.pxPerCm; }
  /** Horizontal offset b - a (points) in cm, + toward the facing direction. */
  dxCm(a, b) { return this.cm((b[0] - a[0]) * this.facing); }
  /** Vertical offset in cm, + when b is above a. */
  dyCm(a, b) { return this.cm(a[1] - b[1]); }

  /** p90 length of segment a-b over the history (px). */
  segLen(a, b, side = null) {
    const k = `${a}|${b}|${side || this.side}`;
    if (!(k in this._seg)) {
      const n = this.T, L = [];
      for (let t = this._statLo(); t < n; t++) if (!this.skip[t]) L.push(G.dist(this.P(a, side, t), this.P(b, side, t)));
      this._seg[k] = G.percentile(L, 90, 1);
    }
    return this._seg[k];
  }
  trunkLen() { return this.segLen("hip", "shoulder"); }
  /** True (not foreshortened) length of a-b on the image scale (px): median 3D
   *  length x pxPerM. Used by the ghost. */
  segLen3(a, b, side = null) {
    const k = `3|${a}|${b}|${side || this.side}`;
    if (!(k in this._seg)) {
      const n = this.T, L = [];
      const ia = PAIRED[a] ? lm(a, side || this.side) : lm(a), ib = PAIRED[b] ? lm(b, side || this.side) : lm(b);
      for (let t = this._statLo(); t < n; t++) {
        const w = this.w[t];
        if (w && !this.skip[t]) L.push(G.norm3(G.sub3(w[ia], w[ib])));
      }
      this._seg[k] = G.median(L, 0) * this.pxPerM;
    }
    return this._seg[k];
  }

  /** Unit normal to the trunk pointing to the athlete's back (current frame). */
  backNormal(side = null, t = this.t) {
    const key = `bn|${side || this.side}`;
    if (!(key in this._cache)) {
      // sign decided once from where the face points (clip median)
      const n = this.T, s = [];
      for (let k = this._statLo(); k < n; k++) {
        if (this.skip[k]) continue;
        const u = G.unit(G.sub(this.P("shoulder", side, k), this.P("hip", side, k)));
        const nrm = G.perp(u);
        const face = G.sub(this.P("nose", null, k), this.P("ear", side, k));
        s.push(G.dot(face, nrm));
      }
      let sgn = G.median(s, 0);
      if (Math.abs(sgn) < 1e-6) {
        const s2 = [];
        for (let k = this._statLo(); k < n; k++) {
          if (this.skip[k]) continue;
          const nrm = G.perp(G.unit(G.sub(this.P("shoulder", side, k), this.P("hip", side, k))));
          s2.push(G.dot(G.sub(this.P("foot_index", side, k), this.P("heel", side, k)), nrm));
        }
        sgn = G.median(s2, 1);
      }
      this._cache[key] = sgn > 0 ? -1 : 1;
    }
    const nrm = G.perp(G.unit(G.sub(this.P("shoulder", side, t), this.P("hip", side, t))));
    return G.mul(nrm, this._cache[key]);
  }
  /** Distance (cm) of a joint from the hip-shoulder line, + = posterior. */
  offsetFromTrunk(point, side = null) {
    if (this.ok3d()) return this.mToCm(-G.dot3(G.sub3(this.W(point, side), this.W("shoulder", side)), this.anterior3()));
    return this.cm(G.dot(G.sub(this.P(point, side), this.P("shoulder", side)), this.backNormal(side)));
  }

  // ---- online statistics helpers ---------------------------------------
  /** Record v for this frame under `key` and return the start-posture baseline
   *  (median over frames around every rep start; before the first rep, the
   *  recent still period). Mirrors Context.baseline(). */
  baseline(key, v) {
    const h = (this._bhist[key] ||= []);
    h[this.t] = v;
    const starts = this.repStarts;
    const vals = [];
    // frames of camera handling (phone in the hand) are never a start posture
    const use = (t) => { if (!this.skip[t]) vals.push(h[t]); };
    if (starts.length) {
      for (const s of starts) for (let t = Math.max(0, s - 3); t < Math.min(this.T, s + 2); t++) use(t);
    } else if (this.hold && this.hold.start != null) {
      const s = this.hold.start;
      for (let t = s; t < Math.min(this.T, s + Math.round(2 * this.fps)); t++) use(t);
    } else {
      const fps = this.fps;
      const a = Math.max(0, this.t - Math.round(2.0 * fps), Math.min(this.statsFrom, this.t)), b = Math.max(a + 1, this.t - Math.round(0.3 * fps));
      for (let t = a; t <= Math.min(b, this.t); t++) use(t);
    }
    return G.median(vals, G.isFiniteNum(v) ? v : 0);
  }
  relativeToBaseline(key, v) { return v - this.baseline(key, v); }

  /** Median of v over the clip (frozen with the clip statistics). */
  clipMedian(key, v) {
    const h = (this._clip[key] ||= { vals: [], value: NaN });
    if (!this.frozen || !Number.isFinite(h.value)) {
      if (Number.isFinite(v) && !this.skip[this.t]) h.vals.push(v);
      if (h.vals.length > MAX_STAT_FRAMES) h.vals.shift();
      if (this.t % 5 === 0 || !Number.isFinite(h.value)) h.value = G.median(h.vals);
    }
    return h.value;
  }

  /** Causal exponential smoothing (time constant window_s / 2). */
  ema(key, v, windowS = 0.2) {
    const e = this._ema[key];
    if (!Number.isFinite(v)) return e ? e.y : v;
    const now = this.times[this.t] ?? 0;
    if (!e || !Number.isFinite(e.y)) { this._ema[key] = { y: v, t: now }; return v; }
    const dt = Math.max(1e-3, now - e.t);
    const a = 1 - Math.exp(-dt / Math.max(1e-3, windowS / 2));
    e.y += a * (v - e.y);
    e.t = now;
    return e.y;
  }
  /** Forget a smoothed value (the next sample starts it afresh). */
  emaReset(key) { delete this._ema[key]; }

  // ---- contour ----------------------------------------------------------
  /** Lumbar arc angle (deg, + rounded) from the segmentation mask, or NaN. */
  lumbarCurve(roi = new LumbarROI(), side = null) {
    const m = this.masks[this.t];
    const key = `lumbar|${roi.sRange}|${roi.depth}|${roi.nRays}`;
    if (!m) { this.lumbarPts = null; this._cache[key + "|pts"] = null; return NaN; }
    const rad = 0.16 * this.trunkLen();
    const excl = [];
    for (const s of ["left", "right"]) {
      excl.push([this.P("shoulder", s), this.P("elbow", s), rad], [this.P("elbow", s), this.P("wrist", s), rad]);
    }
    const [deg, pts] = lumbarCurvatureDeg(m, this.P("hip", side), this.P("shoulder", side), this.backNormal(side), roi, excl);
    this.lumbarPts = pts;
    return this.ema(key, deg, 0.3);
  }

  // ---- reps -------------------------------------------------------------
  phaseAt(t) { return this.phase[t] || "HOLD"; }
  get seg() { return { phase: this.phase, reps: this.reps }; }
}

export { LumbarROI };
