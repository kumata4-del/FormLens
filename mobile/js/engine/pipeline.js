// Shared live pipeline (browser app and Node tests use the same path):
// MediaPipe normalized landmarks -> pixels -> visibility gating -> One Euro
// filter -> LiveAnalyzer. The image landmarks (2D px) position everything that
// is drawn; the metric world landmarks (3D, metres) carry the joint angles.
import { LandmarkFilter, WorldFilter } from "./oneeuro.js";
import { LiveAnalyzer } from "./engine.js";
import { CountGate } from "./gate.js";

const HOLD_LOW_VIS_S = 0.5;   // keep the last confident position this long
const CORE_WORLD_IDX = new Set([11, 12, 23, 24]);   // left/right shoulders and hips

export class LivePipeline {
  /** opts: {heightCm, reference, setNumber, filter: {minCutoff, beta, dCutoff},
   *         view: "front" | "oblique" | "side" (camera position fixed by hand; default: detected),
   *         gate: false switches the counting gate off} */
  constructor(exercise, opts = {}) {
    this.exercise = exercise;
    this.opts = opts;
    this.analyzer = null;
    this.filter = new LandmarkFilter(33, opts.filter || undefined);
    this.worldFilter = new WorldFilter(33);
    this.lastGood = new Array(33).fill(null);   // [x, y, time]
    this.size = null;
    this.gate = opts.gate === false ? null : new CountGate(exercise);
  }

  /**
   * @param lms    Array(33) of {x, y, z?, visibility?} normalized to the image (MediaPipe output)
   * @param time   seconds
   * @param width  image width px   @param height image height px
   * @param world  optional Array(33) of {x,y,z} world landmarks (metres, hip-centred)
   * @param mask   optional {data: Float32Array 0..1, width, height} person mask
   * @returns HUD state from LiveAnalyzer.push (or null when no person)
   */
  process(lms, time, width, height, world = null, mask = null) {
    if (!lms || lms.length < 33) return null;
    // on the raw landmarks: the position hold below must not hide a lost joint
    const gate = this.gate ? this.gate.update(lms, time, width, height) : null;
    if (!this.analyzer) {
      this.size = [width, height];
      this.analyzer = new LiveAnalyzer(this.exercise, { ...this.opts, width, height });
    }
    const raw = [], vis = [];
    for (let i = 0; i < 33; i++) {
      const l = lms[i];
      const v = l.visibility ?? 1;
      let p = [l.x * width, l.y * height];
      const lg = this.lastGood[i];
      if (v >= 0.3) this.lastGood[i] = [p[0], p[1], time];
      else if (lg && time - lg[2] <= HOLD_LOW_VIS_S) p = [lg[0], lg[1]];
      raw.push(p);
      vis.push(v);
    }
    const xy = this.filter.filter(raw, time);
    const scaleX = mask ? mask.width / width : 0;
    const scaleY = mask ? mask.height / height : 0;
    const m = mask ? { ...mask, scale: scaleX, scaleX, scaleY } : null;
    return this.analyzer.push({ time, xy, vis, world: this._world(world, time), mask: m, gate });
  }

  /** World landmarks {x,y,z} (metres) -> filtered Array<[x,y,z]>, or null when
   *  the model gave none or core shoulder/hip joints are non-finite. */
  _world(world, time) {
    if (!world || world.length < 33) return null;
    const raw = new Array(33);
    for (let i = 0; i < 33; i++) {
      const w = world[i];
      if (w && Number.isFinite(w.x) && Number.isFinite(w.y) && Number.isFinite(w.z)) {
        raw[i] = [w.x, w.y, w.z];
      } else {
        if (CORE_WORLD_IDX.has(i)) return null;
        raw[i] = [NaN, NaN, NaN];
      }
    }
    return this.worldFilter.filter(raw, time);
  }

  finish() { return this.analyzer ? this.analyzer.finish() : null; }
}
