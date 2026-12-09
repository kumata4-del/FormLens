"""Repetition / phase segmentation.

Dynamic mode
    The exercise supplies a 1D *excursion* signal: 0 at the start position and
    growing as the athlete moves away from it (e.g. hip drop in a squat, chin
    rise in a pull-up). Turnarounds are excursion peaks (= zero crossings of
    its velocity). Each rep is split into
        away phase   -> ECC (eccentric-first lifts) or CON (concentric-first)
        turnaround   -> BTM / PEAK  (near-zero velocity at maximum excursion)
        return phase -> CON or ECC
    Frames outside reps are HOLD.

Isometric mode (plank)
    No reps. The longest debounced run of "holding" frames is the hold; it is
    split into fixed windows (default 5 s) which are scored individually.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.signal import find_peaks

from .geometry import smooth_1d

HOLD, ECC, BTM, CON, PEAK = "HOLD", "ECC", "BTM", "CON", "PEAK"


@dataclass
class Rep:
    index: int
    start: int
    turn: int
    end: int
    first_phase: str                 # "eccentric" | "concentric"
    phases: dict = field(default_factory=dict)   # name -> (s, e) inclusive-exclusive
    rom: float = 0.0                 # excursion range (signal units)
    complete: bool = True

    def frames(self) -> np.ndarray:
        return np.arange(self.start, self.end)

    def phase_frames(self, name: str) -> np.ndarray:
        s, e = self.phases.get(name, (0, 0))
        return np.arange(s, e)

    def phase_duration(self, name: str, fps: float) -> float:
        s, e = self.phases.get(name, (0, 0))
        return max(0, e - s) / fps

    @property
    def ecc(self) -> tuple[int, int]:
        return self.phases.get(ECC, (self.start, self.start))

    @property
    def con(self) -> tuple[int, int]:
        return self.phases.get(CON, (self.end, self.end))

    def to_dict(self, fps: float) -> dict:
        return {"index": self.index, "start": self.start, "turn": self.turn, "end": self.end,
                "t_start": round(self.start / fps, 3), "t_end": round(self.end / fps, 3),
                "phases": {k: [int(a), int(b)] for k, (a, b) in self.phases.items()},
                "complete": self.complete}


@dataclass
class Segmentation:
    reps: list
    phase: np.ndarray               # (T,) phase label per frame
    progress: np.ndarray            # (T,) 0..1 excursion progress within rep
    rep_id: np.ndarray              # (T,) rep index (1-based) or 0
    excursion: np.ndarray           # smoothed signal used


def segment_reps(excursion: np.ndarray, fps: float, first_phase: str = "eccentric",
                 min_rom_frac: float = 0.35, min_rep_s: float = 0.7,
                 turn_vel_frac: float = 0.08, depart_frac: float = 0.05,
                 min_abs_rom: float = 0.0, witness: np.ndarray | None = None,
                 witness_min: float = 0.0) -> Segmentation:
    """``witness`` (optional): a second signal - the 3D joint angle of the
    movement - that must change by at least ``witness_min`` inside a rep. A
    displacement without the joint actually bending (camera bump, a step, the
    whole body shifting in the picture) is not counted."""
    T = len(excursion)
    wit = None
    if witness is not None and witness_min > 0:
        wit = smooth_1d(np.asarray(witness, dtype=np.float64), fps, 0.2)
    e = smooth_1d(excursion, fps, 0.2)
    phase = np.full(T, HOLD, dtype=object)
    progress = np.zeros(T)
    rep_id = np.zeros(T, dtype=int)
    lo, hi = np.percentile(e, 2), np.percentile(e, 98)
    rng = hi - lo
    if not np.isfinite(rng) or rng <= max(1e-9, min_abs_rom):
        return Segmentation([], phase, progress, rep_id, e)
    # tracking jitter of the signal, measured while the athlete stands still
    # at the start position (robust MAD). Within ~4 sigma of the peak, motion
    # is indistinguishable from jitter -> counts as the pause at the turn.
    # Matters for short-ROM movements (calf raise, partials) where jitter is
    # several % of the ROM; negligible for squats / presses.
    rest = e[e <= lo + 0.08 * rng]
    sigma = 1.4826 * float(np.median(np.abs(rest - np.median(rest)))) if rest.size > 5 else 0.0
    noise_band = 4.0 * sigma

    peaks, _ = find_peaks(e, prominence=min_rom_frac * rng,
                          distance=max(1, int(min_rep_s * fps * 0.8)))
    peaks = [p for p in peaks if e[p] >= lo + 0.4 * rng]
    away = ECC if first_phase == "eccentric" else CON
    back = CON if first_phase == "eccentric" else ECC
    turn_name = BTM if first_phase == "eccentric" else PEAK

    reps: list[Rep] = []
    prev_end = 0
    for k, p in enumerate(peaks):
        nxt = peaks[k + 1] if k + 1 < len(peaks) else T
        # baseline before & after this peak
        pre_lo_i = prev_end + int(np.argmin(e[prev_end:p + 1]))
        post_lo_i = p + int(np.argmin(e[p:nxt])) if nxt > p else T - 1
        base_pre, base_post = e[pre_lo_i], e[post_lo_i]
        rom = e[p] - min(base_pre, base_post)
        if rom < max(min_rom_frac * rng, min_abs_rom):
            continue
        thr_pre = base_pre + depart_frac * (e[p] - base_pre)
        thr_post = base_post + depart_frac * (e[p] - base_post)
        s = p
        while s > pre_lo_i and e[s - 1] > thr_pre:
            s -= 1
        end = p
        while end < post_lo_i and e[end] > thr_post:
            end += 1
        if (e[p] - base_pre) < 0.5 * rom or (e[p] - base_post) < 0.5 * rom:
            continue  # clip started mid-rep or ended before return: incomplete rep
        end = max(end, p + 1)
        if wit is not None:
            w = wit[s:end + 1]
            w = w[np.isfinite(w)]
            if w.size >= 3 and (w.max() - w.min()) < witness_min:
                continue
        # turnaround region (velocity ~ 0 near max excursion)
        v = np.gradient(e[s:end + 1]) * fps
        vmax = np.max(np.abs(v)) if v.size else 0.0
        near = e[p] - 0.03 * rom
        noisy = noise_band > 0.03 * rom   # jitter exceeds the normal turnaround band
        jitter = e[p] - min(noise_band, 0.25 * rom) if noisy else np.inf

        def at_turn(i: int) -> bool:
            return ((abs(v[i - s]) < turn_vel_frac * vmax and e[i] >= near)
                    or e[i] >= jitter)
        # bridge short excursions of tracking jitter (velocity flickering
        # around zero during a lockout / pause); a monotonic approach never
        # returns below the threshold, so this only joins genuinely still frames
        gap = max(1, int(0.15 * fps))
        ts, te = p, p
        while True:
            nxt_i = next((i for i in range(ts - 1, max(s, ts - 1 - gap) - 1, -1) if at_turn(i)), None)
            if nxt_i is None:
                break
            ts = nxt_i
        while True:
            nxt_i = next((i for i in range(te + 1, min(end - 1, te + 1 + gap) + 1) if at_turn(i)), None)
            if nxt_i is None:
                break
            te = nxt_i
        rep = Rep(index=len(reps) + 1, start=s, turn=p, end=end, first_phase=first_phase,
                  phases={away: (s, ts), turn_name: (ts, te + 1), back: (te + 1, end)},
                  rom=float(rom), complete=True)
        reps.append(rep)
        phase[s:ts] = away
        phase[ts:te + 1] = turn_name
        phase[te + 1:end] = back
        rep_id[s:end] = rep.index
        seg = e[s:end]
        base = np.where(np.arange(s, end) <= p, base_pre, base_post)
        denom = np.maximum(e[p] - base, 1e-9)
        progress[s:end] = np.clip((seg - base) / denom, 0, 1)
        prev_end = end
    return Segmentation(reps, phase, progress, rep_id, e)


# ---------------------------------------------------------------------------
# Isometric
# ---------------------------------------------------------------------------

@dataclass
class HoldWindow:
    index: int
    start: int
    end: int

    def frames(self) -> np.ndarray:
        return np.arange(self.start, self.end)

    def phase_frames(self, name: str) -> np.ndarray:
        return self.frames()

    @property
    def turn(self) -> int:
        return (self.start + self.end) // 2

    def to_dict(self, fps: float) -> dict:
        return {"index": self.index, "start": self.start, "end": self.end,
                "t_start": round(self.start / fps, 2), "t_end": round(self.end / fps, 2)}


@dataclass
class HoldSegmentation:
    hold_start: int
    hold_end: int
    windows: list
    phase: np.ndarray
    window_id: np.ndarray

    @property
    def found(self) -> bool:
        return self.hold_end > self.hold_start

    def hold_time(self, t: int, fps: float) -> float:
        if not self.found or t < self.hold_start:
            return 0.0
        return (min(t, self.hold_end) - self.hold_start) / fps


def _close_gaps(b: np.ndarray, gap: int) -> np.ndarray:
    b = b.copy()
    idx = np.flatnonzero(b)
    if idx.size < 2:
        return b
    for a, c in zip(idx[:-1], idx[1:]):
        if 1 < c - a <= gap + 1:
            b[a:c] = True
    return b


def segment_isometric(holding: np.ndarray, fps: float, window_s: float = 5.0,
                      debounce_s: float = 0.5, min_hold_s: float = 2.0,
                      min_last_window_s: float = 1.5) -> HoldSegmentation:
    T = len(holding)
    b = _close_gaps(np.asarray(holding, bool), int(debounce_s * fps))
    phase = np.full(T, "SETUP", dtype=object)
    wid = np.zeros(T, dtype=int)
    best = (0, 0)
    i = 0
    while i < T:
        if b[i]:
            j = i
            while j < T and b[j]:
                j += 1
            if j - i > best[1] - best[0]:
                best = (i, j)
            i = j
        else:
            i += 1
    s, e = best
    if (e - s) < min_hold_s * fps:
        return HoldSegmentation(0, 0, [], phase, wid)
    phase[s:e] = HOLD
    phase[e:] = "END"
    step = max(1, int(round(window_s * fps)))
    windows = []
    for k, a in enumerate(range(s, e, step)):
        z = min(a + step, e)
        if (z - a) < min_last_window_s * fps and windows:
            windows[-1].end = z
            wid[a:z] = windows[-1].index
            continue
        windows.append(HoldWindow(len(windows) + 1, a, z))
        wid[a:z] = len(windows)
    return HoldSegmentation(s, e, windows, phase, wid)
