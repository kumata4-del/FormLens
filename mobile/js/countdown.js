// Start countdown of a filmed set: the athlete presses "start", puts the phone
// down and walks into the rack - nothing is analysed (or recorded) until the
// countdown is over, so that walk can never be counted as a rep.
export const COUNTDOWN_CHOICES = [3, 5, 10];

export class Countdown {
  /** @param seconds length  @param now ms clock (performance.now()) */
  constructor(seconds, now) {
    this.seconds = seconds;
    this.endAt = now + seconds * 1000;
    this.shown = null;     // number on screen
    this.done = false;
  }

  /**
   * @returns {remaining, tick, go}
   *   remaining  whole seconds to show (seconds .. 1), 0 once it is over
   *   tick       a new number appeared on this call (beep)
   *   go         true exactly once: the countdown just ended (start the set)
   */
  step(now) {
    const left = this.endAt - now;
    if (left <= 0) {
      const go = !this.done;
      this.done = true;
      this.shown = 0;
      return { remaining: 0, tick: false, go };
    }
    const remaining = Math.ceil(left / 1000);
    const tick = remaining !== this.shown;
    this.shown = remaining;
    return { remaining, tick, go: false };
  }
}
