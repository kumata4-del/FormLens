"""Write the synthetic demo streams the PWA can replay without a camera.

    python tools/make_mobile_demos.py            # mobile/demo/<exercise>.json for every exercise
    python tools/make_mobile_demos.py squat ...  # only these

One demo per exercise (its primary synthetic scenario, the same raw landmark
stream the parity tests feed to the JS engine). To keep 36 demos small the
landmarks are quantised and delta-encoded (decoded by mobile/js/demo.js):

    first: [x0, y0, v0, wx0, wy0, wz0, x1, ...]   x, y in 1/10000 of the frame, v in 1/100,
                                                  world x, y, z (3D, hip-centred) in mm
    d:     per following frame, the difference to the previous frame

``--views`` also writes mobile/demo/views/<exercise>@oblique.json / @front.json for
a few exercises: the same set filmed 45 deg / 85 deg off the side, to show the
camera-angle handling (3D angles, skipped items, rotated ghost) in the app.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from formlens import synthetic  # noqa: E402

OUT = ROOT / "mobile" / "demo"
SCALE = (10000, 100, 1000)   # xy, visibility, z


VIEW_YAW = {"oblique": 45.0, "front": 85.0}
VIEW_DEMOS = ("squat", "deadlift", "curl", "shoulder_press", "push_up")


def build(key: str, fps: float = 30.0, seed: int = 0, yaw: float = 0.0) -> dict:
    sc = synthetic.scenarios()[key]
    sc.yaw = yaw
    raw, _ = synthetic.generate(sc, fps=fps, seed=seed, refined=False)
    W, H = raw.width, raw.height
    has_world = raw.world is not None
    q = np.zeros((raw.T, raw.xy.shape[1], 6), dtype=np.int64)
    q[..., 0] = np.rint(raw.xy[..., 0] / W * SCALE[0])
    q[..., 1] = np.rint(raw.xy[..., 1] / H * SCALE[0])
    q[..., 2] = np.rint(raw.vis * SCALE[1])
    if has_world:
        q[..., 3:6] = np.rint(raw.world * SCALE[2])
    flat = q.reshape(raw.T, -1)
    return {"v": 3, "key": sc.exercise, "fps": fps, "width": W, "height": H, "heightCm": sc.height_cm,
            "stride": 6, "world": bool(has_world), "yaw": yaw,
            "scale": list(SCALE), "first": flat[0].tolist(), "d": np.diff(flat, axis=0).tolist()}


def main(argv: list[str]) -> int:
    views = "--views" in argv
    argv = [a for a in argv if not a.startswith("--")]
    keys = argv or sorted(synthetic.primary_scenarios())
    OUT.mkdir(parents=True, exist_ok=True)
    total = 0
    for k in keys:
        text = json.dumps(build(k), separators=(",", ":"))
        (OUT / f"{k}.json").write_text(text, encoding="utf-8", newline="\n")
        total += len(text)
        print(f"{k:28s} {len(text) / 1024:7.0f} KB")
    n = len(keys)
    if views or not argv:
        (OUT / "views").mkdir(exist_ok=True)
        for k in (x for x in VIEW_DEMOS if x in keys):
            for name, yaw in VIEW_YAW.items():
                text = json.dumps(build(k, yaw=yaw), separators=(",", ":"))
                (OUT / "views" / f"{k}@{name}.json").write_text(text, encoding="utf-8", newline="\n")
                total += len(text)
                n += 1
                print(f"{k + '@' + name:28s} {len(text) / 1024:7.0f} KB")
    print(f"{n} demos, {total / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
