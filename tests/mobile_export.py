"""Export synthetic landmark streams for the mobile (JS) engine parity tests.

The stream is the *raw* synthetic detector output (noisy, not refined), i.e.
what MediaPipe would hand to the browser; the reference results come from the
Python engine on the same scenario.

    python tests/mobile_export.py squat out.json [--masks] [--yaw 45] [--no-world]

``w`` holds the metric 3D world landmarks [x, y, z] (metres, hip-centred) per
frame, as MediaPipe's ``worldLandmarks``; it is omitted for scenarios without
3D (``world3d=False``) so the JS engine takes its 2D fallback path too.
"""
from __future__ import annotations

import json
import sys

import numpy as np

from formlens import synthetic
from formlens.analysis import analyze_sequence


def _rle(m: np.ndarray) -> list:
    """Row-major run-length encoding [value, count, value, count, ...] (uint8)."""
    f = m.reshape(-1)
    idx = np.flatnonzero(np.diff(f.astype(np.int16))) + 1
    starts = np.r_[0, idx]
    counts = np.diff(np.r_[starts, f.size])
    out = np.empty(2 * starts.size, dtype=np.int64)
    out[0::2] = f[starts]
    out[1::2] = counts
    return out.tolist()


def export(key: str, path, fps: float = 30.0, seed: int = 0, masks: bool = False, **overrides) -> dict:
    sc, ref_seq, _ = synthetic.make(key, fps=fps, seed=seed, **overrides)
    raw, _ = synthetic.generate(sc, fps=fps, seed=seed, refined=False)
    res = analyze_sequence(ref_seq, sc.exercise, height_cm=sc.height_cm)
    s = res.summary
    W, H = raw.width, raw.height
    frames = []
    for t in range(raw.T):
        xy = raw.xy[t]
        frames.append({
            "t": round(t / fps, 4),
            "lm": [[round(float(x) / W, 5), round(float(y) / H, 5), round(float(raw.vis[t, i]), 3)]
                   for i, (x, y) in enumerate(xy)],
        })
        if raw.world is not None:
            frames[-1]["w"] = [[round(float(v), 4) for v in p] for p in raw.world[t]]
        if masks and raw.masks is not None:
            frames[-1]["m"] = _rle(raw.masks[t])
    data = {
        "key": sc.exercise, "scenario": key, "fps": fps, "width": W, "height": H, "heightCm": sc.height_cm,
        "frames": frames,
        "mask": ({"width": int(raw.masks.shape[2]), "height": int(raw.masks.shape[1])}
                 if masks and raw.masks is not None else None),
        "expected": {
            "nUnits": len(res.units),
            "scores": [round(u.score, 1) for u in res.units],
            "lost": {lp["key"]: lp["units"] for lp in s["lost_points"]},
            "variant": res.variant.key,
            "view": res.ctx.view,
            "yawDeg": None if not np.isfinite(res.ctx.yaw_deg) else round(float(res.ctx.yaw_deg), 1),
            "has3d": bool(res.ctx.has3d),
            "viewMode": s.get("view_mode"),
            "skipped": [x["key"] for x in s.get("skipped", [])],
            "ruleKeys": sorted({r.key for u in res.units for r in u.rules}),
            "holdS": s.get("hold_s"),
            "velocityLossPct": s.get("velocity_loss_pct"),
        },
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    return data["expected"]


if __name__ == "__main__":
    kw = {}
    if "--yaw" in sys.argv:
        kw["yaw"] = float(sys.argv[sys.argv.index("--yaw") + 1])
    if "--no-world" in sys.argv:
        kw["world3d"] = False
    print(json.dumps(export(sys.argv[1], sys.argv[2], masks="--masks" in sys.argv, **kw), ensure_ascii=False))
