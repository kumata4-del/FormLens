// Exercise guide logic without a DOM: the search / body-part filter of the
// exercise list and the start <-> peak cycle of the form-guide viewer
// (a hold - plank, side plank - is a single still picture).

export const ALL = "all";

/** search key: width, case and kana folded ("すくわっと" finds スクワット), separators dropped */
export function fold(text) {
  return String(text ?? "").normalize("NFKC").toLowerCase()
    .replace(/[ぁ-ゖ]/g, (ch) => String.fromCharCode(ch.charCodeAt(0) + 0x60))
    .replace(/[\s・\-_/()]/g, "");
}

const haystacks = new WeakMap();
/** everything an exercise can be found by: names, key, body part, target muscles, variations */
function haystack(e) {
  let h = haystacks.get(e);
  if (h == null) {
    h = [e.nameJa, e.name, e.key, e.bodyPartJa, ...(e.musclesJa || []), ...(e.variants || [])].map(fold).join("\n");
    haystacks.set(e, h);
  }
  return h;
}

/** exercises of one body part (ALL = every part) that contain every word of the query */
export function filterExercises(list, { part = ALL, query = "" } = {}) {
  const words = String(query ?? "").normalize("NFKC").split(/\s+/).map(fold).filter(Boolean);
  return list.filter((e) => (part === ALL || e.bodyPart === part) && words.every((w) => haystack(e).includes(w)));
}

/** pill label of a body part: "脚・臀部" -> "脚" */
export const partShort = (label) => String(label ?? "").split("・")[0];

/** the poses the form guide shows, in order. An isometric exercise has nothing that moves: just the hold, no switching */
export const guidePoses = (ex = {}) => (ex.mode === "isometric" ? ["peak"] : ["start", "peak"]);

/** what a frame of the form guide shows. pose: "start" | "peak" */
export function poseLabel(pose, ex = {}) {
  if (pose === "start") return { en: "START", ja: "開始姿勢" };
  if (ex.mode === "isometric") return { en: "HOLD", ja: "保持姿勢" };
  // the turning point of a rep: the bottom of a lift that starts by lowering, the top of one that starts by lifting
  return (ex.firstPhase || "eccentric") === "eccentric" ? { en: "BOTTOM", ja: "ボトム姿勢" } : { en: "PEAK", ja: "最大収縮姿勢" };
}

export const POSE_PERIOD_MS = 1500;      // each pose stays this long before the cross-fade

/** Which frame of the form guide is shown. Auto-play switches every `periodMs`;
 *  a manual step (the < > arrows) stops it so the pose can be studied. */
export class PoseCycle {
  constructor(n, { periodMs = POSE_PERIOD_MS, playing = true, now = 0 } = {}) {
    this.n = Math.max(0, n | 0);
    this.index = 0;
    this.periodMs = periodMs;
    this.playing = playing && this.n > 1;
    this._next = now + periodMs;
  }

  /** call with the clock; -> true when the frame changed */
  tick(now) {
    if (!this.playing || now < this._next) return false;
    this.index = (this.index + 1) % this.n;
    this._next = now + this.periodMs;      // one step however late the clock is (tab was in the background)
    return true;
  }

  /** dir +1 / -1: next / previous frame, wrapping around */
  step(dir) {
    if (this.n < 2) return false;
    this.index = (this.index + (dir < 0 ? -1 : 1) + this.n) % this.n;
    this.playing = false;
    return true;
  }

  /** pause <-> play; -> playing */
  toggle(now) {
    if (this.n < 2) return false;
    this.playing = !this.playing;
    this._next = now + this.periodMs;
    return this.playing;
  }
}
