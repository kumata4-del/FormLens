// Rest (interval) timer. Time is taken from the wall clock, so a throttled or
// backgrounded tab still finishes on time; the state survives a reload.

export class IntervalTimer {
  /** now: () => ms. onDone fires once per run when the countdown reaches zero. */
  constructor({ now = () => Date.now(), onDone = () => {} } = {}) {
    this.now = now; this.onDone = onDone;
    this.duration = 120;       // seconds of the current / next run
    this.endAt = null;         // running: wall-clock end (ms)
    this.left = null;          // paused: remaining ms
  }
  get running() { return this.endAt != null; }
  get paused() { return this.endAt == null && this.left != null; }
  get active() { return this.running || this.paused; }
  /** remaining milliseconds (the full duration while idle) */
  remainingMs() { return this.running ? Math.max(0, this.endAt - this.now()) : this.left ?? this.duration * 1000; }
  /** 0..1 elapsed share of the run */
  progress() { return this.active ? 1 - this.remainingMs() / (this.duration * 1000) : 0; }
  start(seconds = this.duration) {
    this.duration = Math.max(1, Math.round(seconds));
    this.left = null;
    this.endAt = this.now() + this.duration * 1000;
  }
  pause() { if (this.running) { this.left = this.remainingMs(); this.endAt = null; } }
  resume() { if (this.paused) { this.endAt = this.now() + this.left; this.left = null; } }
  toggle() { if (this.running) this.pause(); else if (this.paused) this.resume(); else this.start(); }
  reset() { this.endAt = null; this.left = null; }
  add(seconds) {
    if (this.running) this.endAt = Math.max(this.now(), this.endAt + seconds * 1000);
    else if (this.paused) this.left = Math.max(0, this.left + seconds * 1000);
  }
  /** call regularly; returns true on the tick that completes the run */
  tick() {
    if (!this.running || this.now() < this.endAt) return false;
    this.reset();
    this.onDone();
    return true;
  }
  toJSON() { return { duration: this.duration, endAt: this.endAt, left: this.left }; }
  restore(j) {
    if (!j || typeof j !== "object") return;
    if (j.duration > 0) this.duration = Math.round(j.duration);
    this.left = j.left > 0 ? j.left : null;
    // a run that ended while the app was closed is simply over (no late beep)
    this.endAt = j.endAt > this.now() ? j.endAt : null;
  }
}

export const fmtClock = (ms) => { const s = Math.ceil(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
