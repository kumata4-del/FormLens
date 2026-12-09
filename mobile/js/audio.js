// Audio feedback: Web Audio beeps + optional Japanese speech (Web Speech API).
// mode: "off" | "beep" | "voice" (beep + spoken count / fault names)

export class Feedback {
  constructor() {
    this.mode = "beep";
    this.ac = null;
    this.lastSpeak = 0;
    this.lastAlert = {};
    this.voice = null;
    this._unlocked = false;
    this._speechUnlocked = false;
    this._speakTimer = null;
  }

  _resume() {
    if (this.ac && (this.ac.state === "suspended" || this.ac.state === "interrupted")) {
      try { this.ac.resume()?.catch?.(() => {}); } catch (e) { /* ignore */ }
    }
  }

  /** Must be called from a user gesture (iOS unlocks audio only then). */
  unlock() {
    try {
      const created = !this.ac;
      this.ac = this.ac || new (window.AudioContext || window.webkitAudioContext)();
      const needsResume = this.ac.state === "suspended" || this.ac.state === "interrupted";
      if (needsResume) this._resume();
      // silent blip once (or when resuming after iOS interruption/suspension)
      if (!this._unlocked || created || needsResume) {
        this._unlocked = true;
        this._tone(440, 0.01, 0.0001);
      }
    } catch (e) { this.ac = null; this._unlocked = false; }
    try {
      if ("speechSynthesis" in window && !this._speechUnlocked) {
        this._speechUnlocked = true;
        const pick = () => {
          const vs = speechSynthesis.getVoices();
          this.voice = vs.find((v) => /^ja/i.test(v.lang)) || null;
        };
        pick();
        speechSynthesis.onvoiceschanged = pick;
        speechSynthesis.speak(new SpeechSynthesisUtterance(""));
      }
    } catch (e) { /* no speech */ }
  }

  _tone(freq, dur, gain = 0.25, type = "sine", when = 0) {
    if (!this.ac) return;
    this._resume();
    const t0 = this.ac.currentTime + when;
    const o = this.ac.createOscillator(), g = this.ac.createGain();
    o.type = type;
    o.frequency.setValueAtTime(freq, t0);
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(gain, t0 + 0.01);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    o.connect(g).connect(this.ac.destination);
    o.start(t0);
    o.stop(t0 + dur + 0.02);
  }

  speak(text, force = false) {
    if (this.mode !== "voice" || !("speechSynthesis" in window)) return;
    const now = performance.now();
    if (!force && now - this.lastSpeak < 1200) return;
    this.lastSpeak = now;
    try {
      if (this._speakTimer != null) { clearTimeout(this._speakTimer); this._speakTimer = null; }
      const doSpeak = () => {
        this._speakTimer = null;
        try {
          const u = new SpeechSynthesisUtterance(text);
          u.lang = "ja-JP";
          if (this.voice) u.voice = this.voice;
          u.rate = 1.15;
          speechSynthesis.speak(u);
        } catch (e) { /* ignore */ }
      };
      if (speechSynthesis.speaking || speechSynthesis.pending) {
        speechSynthesis.cancel();
        this._speakTimer = setTimeout(doSpeak, 30);
      } else {
        doSpeak();
      }
    } catch (e) { /* ignore */ }
  }

  /** Light "ding" for a completed rep; pitch encodes quality. */
  rep(score, count) {
    if (this.mode === "off") return;
    if (score >= 90) { this._tone(1320, 0.12, 0.22); this._tone(1760, 0.16, 0.18, "sine", 0.1); }
    else if (score >= 70) this._tone(990, 0.16, 0.2);
    else { this._tone(520, 0.12, 0.25, "triangle"); this._tone(440, 0.16, 0.25, "triangle", 0.12); }
    if (this.mode === "voice") this.speak(score >= 90 ? `${count}` : `${count}、${Math.round(score)}点`, true);
  }

  /** Start countdown: one beep per second ... */
  tick() { if (this.mode !== "off") this._tone(660, 0.12, 0.3); }
  /** ... and a long high one when the analysis starts. */
  go() { if (this.mode !== "off") this._tone(1320, 0.5, 0.35); }

  /** Short "tick" when a rep is counted (before it is scored). */
  count() { if (this.mode !== "off") this._tone(880, 0.06, 0.12); }

  /** Form breakdown warning (throttled per key). */
  alert(key, label) {
    if (this.mode === "off") return;
    const now = performance.now();
    if (now - (this.lastAlert[key] || 0) < 2500) return;
    this.lastAlert[key] = now;
    this._tone(220, 0.18, 0.35, "square");
    this._tone(180, 0.22, 0.35, "square", 0.2);
    this.speak(label);
  }

  windowDone(score) {
    if (this.mode === "off") return;
    this._tone(score >= 80 ? 1200 : 600, 0.15, 0.2);
    if (this.mode === "voice") this.speak(`${Math.round(score)}点`, true);
  }
}
