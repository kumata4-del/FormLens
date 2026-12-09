// Counting gate: decides per camera frame whether reps may be counted.
//
// It is deliberately lenient - a rack upright, a bench or a side-on camera hides
// half of the body all the time, and that must not stop the count:
//   - a required joint passes when EITHER its left or its right landmark is
//     confident (visibility >= 0.45) and inside the picture
//   - required are shoulder, hip and the joint that bends in the exercise (knee
//     for the lower body, elbow for the upper body). Ankles and wrists are not:
//     benches, plates and bars cover them
// A frame that misses a required joint only pauses the count (nothing is reset).
//
// Counting is LOCKED - the rep in progress is dropped and the start posture is
// learned afresh - only while the athlete is handling the phone:
//   - both hips are outside the picture or below visibility 0.4, or
//   - the shoulders span 55 % of the picture width or more (face close-up), or
//   - the person was not detected at all for a second (hand over the lens)
// The lock is confirmed over 3 consecutive frames (the count is already paused
// on the first one) and released after half a second of clear frames.
import { PAIRED } from "./landmarks.js";

export const GATE = {
  visOk: 0.45,         // a required joint counts as seen from this visibility
  hipLost: 0.4,        // both hips below this (or off screen): camera handling
  closeUp: 0.55,       // shoulder width / picture width: camera handling
  shoulderVis: 0.3,    // the shoulder width is only trusted from this visibility
  lockFrames: 3,       // consecutive frames that confirm the lock
  releaseS: 0.5,       // clear time before counting resumes
  gapS: 1.0,           // no detection for this long: locked as well
};

export const JOINT_JA = { shoulder: "肩", hip: "腰", knee: "膝", elbow: "肘", ankle: "足首", wrist: "手首" };
export const LOCK_JA = { closeup: "カメラに近すぎます", hips: "腰が映っていません", lost: "人物を見失いました" };

/** Joints that must be visible (one side is enough) to count this exercise. */
export function requiredJoints(ex) {
  if (Array.isArray(ex?.requiredJoints) && ex.requiredJoints.length) return [...ex.requiredJoints];
  const out = ["shoulder", "hip"];
  // the joints of the witness angle, without the extremities that gym equipment hides
  for (const j of ex?.repAngle?.joints || []) if (!out.includes(j) && j !== "ankle" && j !== "wrist") out.push(j);
  if (out.length < 3) out.push(ex?.bodyPart === "legs" || ex?.bodyPart === "core" ? "knee" : "elbow");
  return out;
}

const inFrame = (l) => l.x >= 0 && l.x <= 1 && l.y >= 0 && l.y <= 1;
const seen = (l, thr) => !!l && (l.visibility ?? 1) >= thr && inFrame(l);

/** State of a frame that passes (used when the gate is switched off). */
export const OPEN_GATE = Object.freeze({ ok: true, locked: false, camera: false, reason: "", missing: Object.freeze([]), shoulderRatio: 0, changed: "" });

export class CountGate {
  constructor(ex, opts = {}) {
    this.required = requiredJoints(ex);
    this.cfg = { ...GATE, ...opts };
    this.locked = false;
    this.reason = "";
    this._bad = 0;            // consecutive camera-handling frames
    this._clearSince = null;  // time of the first clear frame while locked
    this._last = null;        // time of the previous frame
  }

  /**
   * @param lms    Array(33) of {x, y, visibility} normalized to the picture
   * @param time   seconds
   * @param width  picture width px   @param height picture height px
   * @returns {ok, locked, camera, reason, missing, shoulderRatio, changed}
   *   ok       this frame may be counted
   *   locked   camera handling: counting is locked (rep in progress dropped)
   *   camera   this very frame looks like camera handling
   *   reason   "closeup" | "hips" | "lost" while camera / locked, else ""
   *   missing  required joints seen on neither side (pauses the count)
   *   changed  "lock" | "release" on the frame the lock state changes
   */
  update(lms, time, width = 1, height = 1) {
    const c = this.cfg;
    const ls = lms[11], rs = lms[12];
    const hipsLost = !seen(lms[23], c.hipLost) && !seen(lms[24], c.hipLost);
    let ratio = 0;
    if ((ls.visibility ?? 1) >= c.shoulderVis && (rs.visibility ?? 1) >= c.shoulderVis) {
      ratio = Math.hypot((ls.x - rs.x) * width, (ls.y - rs.y) * height) / Math.max(width, 1);
    }
    const closeUp = ratio >= c.closeUp;
    const gap = this._last != null && time - this._last > c.gapS;
    this._last = time;
    const camera = closeUp || hipsLost;
    const missing = this.required.filter((j) => !seen(lms[PAIRED[j][0]], c.visOk) && !seen(lms[PAIRED[j][1]], c.visOk));

    let changed = "";
    this._bad = camera ? this._bad + 1 : 0;
    if (!this.locked) {
      if (gap || this._bad >= c.lockFrames) {
        this.locked = true;
        this.reason = gap && !camera ? "lost" : closeUp ? "closeup" : "hips";
        this._clearSince = camera ? null : time;
        changed = "lock";
      }
    } else if (camera) {
      this._clearSince = null;
      this.reason = closeUp ? "closeup" : "hips";
    } else {
      if (this._clearSince == null) this._clearSince = time;
      if (time - this._clearSince >= c.releaseS) { this.locked = false; this.reason = ""; this._clearSince = null; changed = "release"; }
    }
    const reason = this.locked ? this.reason : camera ? (closeUp ? "closeup" : "hips") : "";
    return { ok: !this.locked && !camera && missing.length === 0, locked: this.locked, camera, reason, missing, shoulderRatio: ratio, changed };
  }
}

/** Short Japanese note for the HUD, or "" when the frame is counted. */
export function gateNote(gate) {
  if (!gate || gate.ok) return "";
  if (gate.locked || gate.camera) return `カメラ操作中 — カウント停止（${LOCK_JA[gate.reason] || "調整中"}）`;
  return `${gate.missing.map((j) => JOINT_JA[j] || j).join("・")}が映っていません — カウント一時停止`;
}
