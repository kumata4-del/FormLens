"""Mobile (JS) engine: camera-position independence and the live rep state machine.

Counterpart of tests/test_views.py for the PWA: every primary scenario is
streamed through the live pipeline as filmed from 45 deg and 80 deg off its
native view, with the 3D world landmarks MediaPipe would deliver, and must
agree with the Python engine on the same stream. Skipped when Node.js is missing.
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

TIMING = {"ecc_time", "con_time", "turn_time", "rep_time", "con_v_mean", "con_v_peak",
          "ecc_v_mean", "ecc_v_peak"}
SC = synthetic.scenarios()
PRIMARY = sorted(k for k, sc in SC.items() if sc.exercise == k and sc.world3d)
CASES = [(k, y) for k in PRIMARY for y in (45.0, 80.0)]


def _run(key: str, tmp_path: Path, **over) -> dict:
    stream = tmp_path / f"{key}.json"
    export(key, stream, masks=True, **over)
    out = subprocess.run([NODE, str(RUNNER), str(stream)], capture_output=True, text=True,
                         encoding="utf-8", timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


# Faults that by their nature happen after REP + 1 is shown (the rep is counted on
# the way back, at 85 % of the range): slamming the knees into the lockout at the
# very end of a leg press, leaning back past the body line at the top of a back
# extension. The provisional score cannot contain them; the engine reports them
# as ``late`` faults when the exact rep end is known.
END_OF_REP_FAULTS = {"leg_press": {"lockout"}, "back_extension": {"over_ext", "arch"}}


def _check_live_counting(r: dict, exp: dict) -> None:
    """READY -> away -> turn -> back -> counted: no regression, never taken back,
    REP + 1 shown before the exact rep end is known."""
    live = r["live"]
    if exp["holdS"] is not None:
        return
    assert live["phaseRegress"] == 0, live
    assert live["countDrops"] == 0 and live["countMax"] == exp["nUnits"], live
    assert live["reps"] == exp["nUnits"]
    assert len(live["countFrames"]) == len(r["repEnds"]) == exp["nUnits"]
    for shown, end in zip(live["countFrames"], r["repEnds"]):
        assert shown <= end + 3, (live["countFrames"], r["repEnds"])       # counted on the way back, not after a settle delay
    assert live["provisional"] == exp["nUnits"]                           # each rep scored when counted ...
    late_ok = END_OF_REP_FAULTS.get(r["key"], set())
    for i, sc in enumerate(r["scores"], start=1):                          # ... and the refinement barely moves it,
        # except for a fault that happens after the count (see END_OF_REP_FAULTS):
        # the engine must then report it with the refinement (app: alert + voice)
        late = sum(v for k, v in live["lateFaults"].get(str(i), {}).items() if k in late_ok)
        assert abs(live["provScores"][str(i)] - (sc + late)) <= 8.0, (live["provScores"], r["scores"], live["lateFaults"])


@pytest.mark.parametrize("key,yaw", CASES)
def test_js_engine_from_another_camera_position(key, yaw, tmp_path):
    r = _run(key, tmp_path, yaw=yaw)
    exp = r["expected"]
    assert r["live"]["errors"] == 0, r["live"].get("lastError")
    assert r["has3d"] is True and exp["has3d"] is True
    assert r["view"] == exp["view"]
    assert abs(r["yawDeg"] - exp["yawDeg"]) <= 3.0
    assert r["viewMode"] == exp["viewMode"]
    assert sorted(r["skipped"]) == sorted(exp["skipped"])
    assert r["ruleKeys"] == exp["ruleKeys"]
    assert r["nUnits"] == exp["nUnits"]
    assert r["variant"] == exp["variant"]
    for js, py in zip(r["scores"], exp["scores"]):
        assert abs(js - py) <= 6.0, (r["scores"], exp["scores"])
    timing = {x["key"] for x in specs.exercise(SC[key].exercise)["rules"] if x["feature"] in TIMING}
    # the same faults on the same reps; a rep whose deduction is marginal in one
    # engine (within the 6-point score tolerance) may be listed by only one of them
    units = lambda v: {int(x) for x in v.split(", ")} if v else set()
    for k in (set(r["lost"]) | set(exp["lost"])) - timing:
        a, b = units(r["lost"].get(k, "")), units(exp["lost"].get(k, ""))
        marginal = {i for i in a ^ b if abs(r["scores"][i - 1] - exp["scores"][i - 1]) <= 3.0
                    and min(r["scores"][i - 1], exp["scores"][i - 1]) >= 90.0}
        assert a ^ b <= marginal, (k, r["lost"], exp["lost"])
    for k, frac in r["metricFiniteFrac"].items():
        assert frac >= 0.9, (k, frac)
    # the ghost is projected for this camera position and stays on the athlete
    assert r["live"]["ghostFrames"] >= 0.5 * r["live"]["frames"], r["live"]
    assert r["live"]["ghostBad"] == 0, r["live"]
    assert r["live"]["viewModes"][-1] == exp["viewMode"]                  # what the HUD shows
    if exp["holdS"] is not None:
        assert abs(r["holdS"] - exp["holdS"]) <= 1.0
    _check_live_counting(r, exp)


@pytest.mark.parametrize("key", PRIMARY)
def test_js_live_counting_in_the_native_view(key, tmp_path):
    r = _run(key, tmp_path)
    assert r["live"]["errors"] == 0, r["live"].get("lastError")
    assert r["has3d"] is True
    _check_live_counting(r, r["expected"])


@pytest.mark.parametrize("key", ["squat", "curl", "push_up"])
def test_js_2d_fallback_without_world_landmarks(key, tmp_path):
    r = _run(key, tmp_path, world3d=False)
    exp = r["expected"]
    assert r["live"]["errors"] == 0, r["live"].get("lastError")
    assert r["has3d"] is False and exp["has3d"] is False
    assert any("2D" in w for w in r["warnings"])
    assert r["nUnits"] == exp["nUnits"] and r["view"] == exp["view"]
    for js, py in zip(r["scores"], exp["scores"]):
        assert abs(js - py) <= 6.0, (r["scores"], exp["scores"])


@pytest.fixture(scope="module")
def seg():
    out = subprocess.run([NODE, str(ROOT / "mobile" / "tests" / "segmenter.test.mjs")], capture_output=True,
                         text=True, encoding="utf-8", timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


def test_bottom_noise_does_not_bring_ecc_back(seg):
    c = seg["bottom_noise"]
    assert c["order"] == ["HOLD", "ECC", "BTM", "CON", "HOLD"]     # READY -> ECC -> BOTTOM -> CON -> counted
    assert c["regress"] == 0 and c["final"] == 1 and c["drops"] == 0 and len(c["reps"]) == 1


def test_rep_is_counted_at_85_percent_return(seg):
    c = seg["count_at_85"]
    assert c["final"] == 1 and len(c["countedAt"]) == 1
    assert 0 <= c["lagFrames"] <= 4          # REP + 1 within ~0.13 s of crossing 85 % (causal smoothing only)
    assert c["doneAt"] and c["refinedAfterS"] <= 1.1      # exact segmentation follows although the start level is never reached
    assert c["order"][-1] == "HOLD"


def test_rep_is_counted_when_the_joint_angle_is_back_at_ready(seg):
    c = seg["ready_angle"]
    assert c["with"]["final"] == 1 and c["without"]["final"] == 0
    assert 0 <= c["with"]["countedAt"][0] - c["readyFrame"] <= 4     # knee >= 155 deg -> counted at once


def test_displacement_without_joint_movement_is_not_a_rep(seg):
    c = seg["witness"]
    assert c["straight"]["final"] == 0 and c["straight"]["nReps"] == 0
    assert c["bending"]["final"] == 1 and c["bending"]["nReps"] == 1


def test_real_second_descent_is_ecc_again_and_five_reps_count_up(seg):
    assert seg["two_stage_descent"]["order"] == ["HOLD", "ECC", "BTM", "ECC", "BTM", "CON", "HOLD"]
    assert seg["two_stage_descent"]["final"] == 1
    c = seg["five_reps"]
    assert c["final"] == 5 and c["drops"] == 0 and c["regress"] == 0
    assert all(a <= b for a, b in zip(c["countedAt"], c["ends"]))
