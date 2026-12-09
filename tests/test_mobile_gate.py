"""Counting guards of the live (mobile) engine.

1. The lenient gate: a required joint (shoulder, hip and the joint that bends -
   no ankles, no wrists) passes when EITHER side is visible (>= 0.45) and inside
   the picture. A hidden joint pauses the count; nothing is reset.
2. Camera handling - both hips off screen / below 0.4, or shoulders spanning
   >= 55 % of the picture width - locks the count: the rep in progress is dropped,
   counted reps stay, the start posture is learned afresh.
3. Time guards: a rep shorter than 0.7 s is dropped; the turn (BOTTOM / TOP) and
   the return need 3 consecutive frames.
4. The camera position is detected calmly (hysteresis, frozen per set) and can be
   fixed by hand; the start countdown.

The hand-made cases run in Node (mobile/tests/gate.test.mjs); whole synthetic
sets are replayed through the LivePipeline in the variants a gym produces
(mobile/tests/gate_stream.mjs). Skipped when Node.js is missing.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from mobile_export import export

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "mobile" / "tests"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")

CASES = [
    "required_joints_shoulder_hip_and_the_bending_joint", "one_side_is_enough", "ankles_and_wrists_are_not_required",
    "hidden_joint_pauses_without_lock", "both_hips_lost_locks_after_three_frames", "close_up_locks_at_55_percent_of_the_width",
    "lock_is_released_after_half_a_second_of_clear_frames", "person_lost_for_a_second_locks",
    "rep_shorter_than_0_7_s_is_dropped", "spikes_between_real_reps_do_not_add_to_the_count",
    "turn_and_return_need_three_frames_in_a_row", "pause_keeps_the_rep_in_progress",
    "lock_drops_the_rep_in_progress_and_keeps_counted_reps", "lock_right_after_the_count_keeps_that_rep",
    "detected_view_needs_two_equal_estimates_to_change", "view_boundaries_have_a_hysteresis",
    "manual_view_overrides_the_detection", "countdown_three_two_one_go",
]


@pytest.fixture(scope="module")
def logic():
    out = subprocess.run([NODE, str(TESTS / "gate.test.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


@pytest.mark.parametrize("case", CASES)
def test_gate_logic(logic, case):
    assert case in logic, f"case {case} did not run"
    assert logic[case] is None, logic[case]


def test_gate_logic_has_no_unlisted_failures(logic):
    assert [k for k, v in logic.items() if v is not None] == []
    assert sorted(logic) == sorted(CASES)


# ---------------------------------------------------------------------------
# whole sets: squat / deadlift (lower body, side), bench press / curl (upper body;
# the curl starts with the concentric phase), side raise (filmed from the front)
# ---------------------------------------------------------------------------
SETS = ["squat", "deadlift", "bench_press", "curl", "side_raise"]


@pytest.fixture(scope="module")
def streams(tmp_path_factory):
    out = {}
    d = tmp_path_factory.mktemp("gate")
    for key in [*SETS, "plank"]:
        p = d / f"{key}.json"
        export(key, p)
        r = subprocess.run([NODE, str(TESTS / "gate_stream.mjs"), str(p)], capture_output=True, text=True,
                           encoding="utf-8", timeout=300)
        assert r.returncode == 0, r.stderr[-2000:]
        out[key] = json.loads(r.stdout)
    return out


def _same_scores(a: dict, b: dict, tol: float = 1.5) -> None:
    assert a["nUnits"] == b["nUnits"], (a["scores"], b["scores"])
    for x, y in zip(a["scores"], b["scores"]):
        assert abs(x - y) <= tol, (a["scores"], b["scores"])


@pytest.mark.parametrize("key", [*SETS, "plank"])
def test_clean_footage_is_never_paused_or_locked(streams, key):
    """The gate must not cost a single frame of an unobstructed set."""
    v = streams[key]
    plain = v["plain"]
    assert plain["errors"] == 0, plain.get("lastError")
    assert plain["nUnits"] > 0
    assert plain["notOk"] == 0 and plain["locks"] == 0 and plain["rejected"] == 0
    _same_scores(plain, v["no_gate"], tol=0.0)


@pytest.mark.parametrize("key", [*SETS, "plank"])
@pytest.mark.parametrize("side", ["right_side_and_feet_hidden", "left_side_and_feet_hidden"])
def test_one_visible_side_without_feet_counts_every_rep(streams, key, side):
    """Side-on filming hides the far side, a bench hides the feet: same count, same scores."""
    v = streams[key]
    r = v[side]
    assert r["errors"] == 0, r.get("lastError")
    assert r["notOk"] == 0, r["notes"]
    assert r["drops"] == 0
    _same_scores(r, v["plain"])
    if key == "plank":
        assert abs(r["holdS"] - v["plain"]["holdS"]) <= 0.5


@pytest.mark.parametrize("key", SETS)
def test_briefly_hidden_joint_pauses_but_does_not_lose_the_rep(streams, key):
    v = streams[key]
    r = v["joint_hidden_briefly"]
    assert r["paused"] == 12 and r["locked"] == 0 and r["locks"] == 0
    assert any("一時停止" in n for n in r["notes"])
    assert r["drops"] == 0 and r["countedWhileLocked"] == 0
    _same_scores(r, v["plain"])


@pytest.mark.parametrize("key", SETS)
def test_camera_handling_between_reps_adds_no_rep(streams, key):
    v = streams[key]
    r = v["handling_between_reps"]
    assert r["errors"] == 0, r.get("lastError")
    assert r["locks"] == 1 and r["releases"] == 1 and r["locked"] >= 45       # 1.5 s of close-up + the release time
    assert any("カメラ操作中" in n for n in r["notes"])
    assert r["drops"] == 0 and r["countedWhileLocked"] == 0
    assert r["view"] == v["plain"]["view"]
    _same_scores(r, v["plain"])


def test_without_the_gate_camera_handling_is_miscounted(streams):
    """What the lock is for: the same footage fools the unguarded counter."""
    wrong = [k for k in SETS if streams[k]["handling_between_reps_no_gate"]["nUnits"] != streams[k]["plain"]["nUnits"]]
    assert len(wrong) >= 3, wrong
    # a close-up before the set poisons the detected camera position without the gate
    poisoned = [k for k in SETS if (streams[k]["handling_before_and_after_no_gate"]["view"] != streams[k]["plain"]["view"]
                                   or streams[k]["handling_before_and_after_no_gate"]["nUnits"] != streams[k]["plain"]["nUnits"])]
    assert len(poisoned) >= 3, poisoned


@pytest.mark.parametrize("key", SETS)
def test_camera_handling_during_a_rep_drops_only_that_rep(streams, key):
    v = streams[key]
    r = v["handling_mid_rep"]
    assert r["errors"] == 0, r.get("lastError")
    assert r["locks"] == 1 and r["drops"] == 0 and r["countedWhileLocked"] == 0
    assert r["nUnits"] == v["plain"]["nUnits"] - 1
    assert r["lastCount"] == r["nUnits"]


@pytest.mark.parametrize("key", [*SETS, "plank"])
def test_close_up_before_and_after_the_set_changes_nothing(streams, key):
    """Start pressed with the phone in the hand, phone picked up again to stop."""
    v = streams[key]
    r = v["handling_before_and_after"]
    assert r["errors"] == 0, r.get("lastError")
    assert r["locks"] == 2 and r["drops"] == 0 and r["countedWhileLocked"] == 0
    assert r["view"] == v["plain"]["view"] and r["viewMode"] == v["plain"]["viewMode"]
    _same_scores(r, v["plain"])
    if key == "plank":
        assert abs(r["holdS"] - v["plain"]["holdS"]) <= 0.5


@pytest.mark.parametrize("key", SETS)
def test_rep_in_fast_motion_is_noise(streams, key):
    v = streams[key]
    fast, normal, plain = v["fast_replay"], v["normal_replay"], v["plain"]
    assert fast["fastS"] < 0.7
    assert fast["nUnits"] == plain["nUnits"] and fast["lastCount"] == plain["nUnits"]      # dropped ...
    assert fast["rejected"] == 1
    assert normal["nUnits"] == plain["nUnits"] + 1 and normal["rejected"] == 0             # ... the same rep at real speed counts


@pytest.mark.parametrize("key", SETS)
def test_camera_position_fixed_by_hand(streams, key):
    v = streams[key]
    plain = v["plain"]
    auto, front, side = v["manual_auto"], v["manual_front"], v["manual_side"]
    assert auto["view"] == plain["view"] and auto["viewLocked"] is False and "手動" not in auto["viewMode"]
    assert front["view"] in ("front", "back") and front["viewLocked"] is True
    assert side["view"] == "side" and side["viewLocked"] is True
    for r in (front, side):
        assert r["viewMode"].startswith({"front": "正面", "back": "背面", "side": "側面"}[r["view"]]) and "手動" in r["viewMode"]
        assert r["viewDetected"] == plain["view"]                    # the detection is still reported
        assert len(r["viewModes"]) == 1                              # one mode from the first to the last frame
        assert r["nUnits"] == plain["nUnits"]                        # the count does not depend on the mode
