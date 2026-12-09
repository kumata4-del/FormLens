"""Which metrics / rule values depend on where the camera stands?

    python tools/yaw_audit.py [scenario filter ...] [--yaws 45,80]

Every matching synthetic scenario is analysed in its native view and again as
filmed from the given camera yaws (degrees off the native view). Printed per
scenario: detected view / rep count per yaw, then every metric whose series
differs from the native one (p90 of the absolute difference over the reps:
> 4 deg or > 1.5 cm), metrics that are absent (declared not measurable in that
view) or NaN, and every rule whose deduction differs by more than 3 points.
An empty list means the exercise reads the same from that camera position.
"""
from __future__ import annotations

import sys
import warnings
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
warnings.filterwarnings("ignore")

from formlens import synthetic  # noqa: E402
from formlens.analysis import analyze_sequence  # noqa: E402


def main(argv: list[str]) -> int:
    yaws = (45.0, 80.0)
    if "--yaws" in argv:
        i = argv.index("--yaws")
        yaws = tuple(float(x) for x in argv[i + 1].split(","))
        argv = argv[:i] + argv[i + 2:]
    only = [a for a in argv if not a.startswith("-")]
    failures = 0
    for k, sc in synthetic.scenarios().items():
        if only and not any(o in k for o in only):
            continue
        if not sc.world3d:
            print(f"{k:34s} (2D only: world3d=False)")
            continue
        try:
            _, seq0, _ = synthetic.make(k)
            r0 = analyze_sequence(seq0, sc.exercise, height_cm=sc.height_cm)
        except Exception as e:      # noqa: BLE001
            print(f"{k:34s} ERR {e!r:.60}")
            failures += 1
            continue
        line = f"{k:34s} {r0.ctx.view:7s} n={len(r0.units)}"
        bad: dict = {}
        fr = (np.concatenate([np.arange(u.start, u.end) for u in r0.units]) if r0.units
              else np.arange(r0.ctx.T))
        for yaw in yaws:
            try:
                _, seq, _ = synthetic.make(k, yaw=yaw)
                r = analyze_sequence(seq, sc.exercise, height_cm=sc.height_cm)
            except Exception as e:      # noqa: BLE001
                line += f" | {yaw:g}: ERR {e!r:.60}"
                failures += 1
                continue
            skipped_keys = {x["key"] for x in r.summary["skipped"]}
            sk = ",".join(x["key"] for x in r.summary["skipped"])
            line += f" | {yaw:g}:{r.ctx.view} n={len(r.units)} yaw={r.ctx.yaw_deg:.0f}" + (f" skip[{sk}]" if sk else "")
            for m in r0.metrics:
                a, b = r0.ctx.series.get(m.key), r.ctx.series.get(m.key)
                if b is None:
                    declared = (m.views is not None and r.ctx.view not in m.views) or (m.key in skipped_keys)
                    bad.setdefault(m.key, []).append(f"{yaw:g}:absent")
                    if not declared:
                        failures += 1
                    continue
                d = np.abs(a[fr] - b[fr])
                d = d[np.isfinite(d)]
                if not d.size:
                    if np.isfinite(a[fr]).mean() > 0.5:
                        bad.setdefault(m.key, []).append(f"{yaw:g}:nan")
                        failures += 1
                    continue
                v = float(np.percentile(d, 90))
                if v > (4.0 if m.unit in ("°", "deg", "") else 1.5):
                    bad.setdefault(m.key, []).append(f"{yaw:g}:{v:.0f}{m.unit}")
                    failures += 1
            if len(r.units) == len(r0.units):
                for u0, u in zip(r0.units, r.units):
                    for q0 in u0.rules:
                        q = next((x for x in u.rules if x.key == q0.key), None)
                        if q is not None and abs(q.deduction - q0.deduction) > 3:
                            bad.setdefault("rule:" + q0.key, []).append(
                                f"{yaw:g}:r{u0.index} {q0.value_str}->{q.value_str} ({q0.deduction:.0f}->{q.deduction:.0f}pt)")
                            failures += 1
            else:
                bad.setdefault("units", []).append(f"{yaw:g}:n={len(r.units)}!=n0={len(r0.units)}")
                failures += 1
        print(line)
        for mk, v in bad.items():
            print(f"      {mk:22s} {'  '.join(v[:6])}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
