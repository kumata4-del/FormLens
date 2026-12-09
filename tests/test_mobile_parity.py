"""Parity between the Python engine and the mobile (browser) JS engine.

Each synthetic scenario is exported as the *raw* landmark stream a phone would
get from MediaPipe and streamed frame-by-frame through the JS live pipeline
(mobile/tests/run_stream.mjs, the same code path as the PWA). The live result
must agree with the offline Python analysis. Skipped when Node.js is missing.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from formlens import specs, synthetic

from mobile_export import export

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "mobile" / "tests" / "run_stream.mjs"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")

# tempo / velocity rules sit on phase-boundary timing: a 1-2 frame difference
# between the live (causal filter) and offline segmentation can flip a
# marginal rep, so those rules are not compared unit by unit.
TIMING_FEATURES = {"ecc_time", "con_time", "turn_time", "rep_time", "con_v_mean", "con_v_peak",
                   "ecc_v_mean", "ecc_v_peak"}
SC = synthetic.scenarios()


def _timing_rules(exercise: str) -> set:
    return {r["key"] for r in specs.exercise(exercise)["rules"] if r["feature"] in TIMING_FEATURES}


def _run(key: str, tmp_path: Path) -> dict:
    stream = tmp_path / f"{key}.json"
    export(key, stream, masks=True)
    out = subprocess.run([NODE, str(RUNNER), str(stream)], capture_output=True, text=True,
                         encoding="utf-8", timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


@pytest.mark.parametrize("key", sorted(SC))
def test_js_engine_matches_python(key, tmp_path):
    r = _run(key, tmp_path)
    exp = r["expected"]
    timing = _timing_rules(SC[key].exercise)
    assert r["live"]["errors"] == 0, r["live"].get("lastError")
    assert r["nUnits"] == exp["nUnits"]
    assert r["variant"] == exp["variant"]
    assert r["view"] == exp["view"]
    for js, py in zip(r["scores"], exp["scores"]):
        assert abs(js - py) <= 6.0, (r["scores"], exp["scores"])
    js_lost = {k: set(v) for k, v in r["lost"].items()}
    py_lost = {k: set(v) for k, v in exp["lost"].items()}
    for k in set(js_lost) | set(py_lost):
        if k in timing:
            continue
        assert js_lost.get(k) == py_lost.get(k), (k, r["lost"], exp["lost"])
    # every metric shown on the HUD must be computable live
    for k, frac in r["metricFiniteFrac"].items():
        assert frac >= 0.9, (k, frac)
    # the ideal-movement ghost is drawn live for every exercise and stays on the athlete
    ghost_views = (specs.exercise(SC[key].exercise).get("ghost") or {}).get("views", ["side", "oblique"])
    if r["view"] in ghost_views:
        assert r["live"]["ghostFrames"] >= 0.5 * r["live"]["frames"], r["live"]
    assert r["live"]["ghostBad"] == 0, r["live"]
    if exp["holdS"] is not None:
        assert abs(r["holdS"] - exp["holdS"]) <= 1.0
    else:
        assert r["live"]["reps"] == exp["nUnits"]
