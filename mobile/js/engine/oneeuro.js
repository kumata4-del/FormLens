// One Euro Filter (Casiez, Roussel & Vogel, CHI 2012).
// Causal, needs no future frames: heavy smoothing when the joint is still,
// low lag when it moves fast. Parameters: minCutoff (Hz) controls jitter at
// rest, beta controls lag during fast motion.

class LowPass {
  constructor() { this.y = null; }
  filter(x, alpha) {
    this.y = this.y == null ? x : alpha * x + (1 - alpha) * this.y;
    return this.y;
  }
  reset() { this.y = null; }
}

const alphaFor = (cutoff, dt) => {
  const tau = 1 / (2 * Math.PI * cutoff);
  return 1 / (1 + tau / dt);
};

export class OneEuroFilter {
  constructor({ minCutoff = 1.0, beta = 0.007, dCutoff = 1.0 } = {}) {
    this.minCutoff = minCutoff;
    this.beta = beta;
    this.dCutoff = dCutoff;
    this.x = new LowPass();
    this.dx = new LowPass();
    this.tPrev = null;
    this.xPrev = null;
  }

  /** @param {number} value  @param {number} t seconds */
  filter(value, t) {
    if (!Number.isFinite(value)) return value;
    if (this.tPrev == null || t <= this.tPrev) {
      this.tPrev = t;
      this.xPrev = value;
      this.dx.filter(0, 1);
      return this.x.filter(value, 1);
    }
    const dt = Math.min(t - this.tPrev, 0.5);
    const dxRaw = (value - this.xPrev) / dt;
    const edx = this.dx.filter(dxRaw, alphaFor(this.dCutoff, dt));
    const cutoff = this.minCutoff + this.beta * Math.abs(edx);
    const out = this.x.filter(value, alphaFor(cutoff, dt));
    this.tPrev = t;
    this.xPrev = value;
    return out;
  }

  reset() { this.x.reset(); this.dx.reset(); this.tPrev = null; this.xPrev = null; }
}

/** One filter per landmark coordinate. Pixel-space defaults are tuned for
 *  ~30 fps phone video at 480-1080 px: jitter < 0.5 px at rest, ~1 frame lag
 *  at 1 m/s bar speed. */
export class LandmarkFilter {
  constructor(n = 33, opts = { minCutoff: 1.2, beta: 0.04, dCutoff: 1.0 }) {
    this.fx = Array.from({ length: n }, () => new OneEuroFilter(opts));
    this.fy = Array.from({ length: n }, () => new OneEuroFilter(opts));
  }
  /** xy: Array<[x,y]> in px (NaN allowed). Returns filtered copy. */
  filter(xy, t) {
    return xy.map((p, i) => [this.fx[i].filter(p[0], t), this.fy[i].filter(p[1], t)]);
  }
  reset() { this.fx.forEach((f) => f.reset()); this.fy.forEach((f) => f.reset()); }
}

/** One filter per world-landmark coordinate (metres, hip-centred). The speed
 *  term is in m/s, so beta is ~ px-per-metre times the pixel beta; depth (z)
 *  is the noisiest axis of a monocular estimate and gets a lower cutoff. */
export class WorldFilter {
  constructor(n = 33, opts = { minCutoff: 1.2, beta: 16, dCutoff: 1.0 }, zOpts = { minCutoff: 0.8, beta: 10, dCutoff: 1.0 }) {
    this.f = Array.from({ length: n }, () => [new OneEuroFilter(opts), new OneEuroFilter(opts), new OneEuroFilter(zOpts)]);
  }
  /** w: Array<[x,y,z]> metres (NaN allowed). Returns filtered copy. */
  filter(w, t) {
    return w.map((p, i) => [this.f[i][0].filter(p[0], t), this.f[i][1].filter(p[1], t), this.f[i][2].filter(p[2], t)]);
  }
  reset() { this.f.forEach((a) => a.forEach((f) => f.reset())); }
}
