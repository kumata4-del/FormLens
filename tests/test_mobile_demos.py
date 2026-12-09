"""The PWA ships one synthetic demo per exercise (mobile/demo/<key>.json, written by
tools/make_mobile_demos.py). Every demo must replay through the app's own module
graph (index.js -> exercise -> live pipeline) and produce a scored set."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from formlens import specs, synthetic

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SC = synthetic.primary_scenarios()

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")


@pytest.fixture(scope="module")
def demos():
    out = subprocess.run([NODE, str(ROOT / "mobile" / "tests" / "run_demos.mjs")], capture_output=True,
                         text=True, encoding="utf-8", timeout=600)
    assert out.returncode == 0, out.stderr[-2000:]
    data = json.loads(out.stdout)
    data["@views"] = data.get("@views", {})
    return data


@pytest.fixture(scope="module")
def view_demos(demos):
    return demos["@views"]


def test_every_exercise_has_a_demo(demos):
    keys = set(demos) - {"@views"}
    assert keys == set(specs.load()["exercises"])
    assert not [k for k in keys if demos[k].get("missing")]
    files = {p.stem for p in (ROOT / "mobile" / "demo").glob("*.json")}
    assert files == keys                             # no stale demo files either


@pytest.mark.parametrize("key", sorted(SC))
def test_demo_replays_in_the_live_pipeline(key, demos):
    r, sc = demos[key], SC[key]
    assert r["key"] == key
    assert r["errors"] == 0, r.get("lastError")
    assert r["ghostFrames"] >= 0.5 * r["frames"], r
    if sc.isometric_s > 0:
        assert abs(r["holdS"] - sc.isometric_s) <= 2.0
        assert r["units"] >= 4
    else:
        assert r["units"] == sc.reps == r["reps"]
    assert all(0 <= s <= 100 for s in r["scores"])


VIEW_DEMOS = sorted(p.stem for p in (ROOT / "mobile" / "demo" / "views").glob("*.json"))


def test_other_camera_positions_have_demos():
    """?demo=<key>&view=oblique|front: the same set filmed from another position."""
    assert {n.split("@")[1] for n in VIEW_DEMOS} == {"oblique", "front"}
    assert "squat@front" in VIEW_DEMOS and "squat@oblique" in VIEW_DEMOS


@pytest.mark.parametrize("name", VIEW_DEMOS)
def test_view_demo_replays_with_the_same_count(name, demos, view_demos):
    key, view = name.split("@")
    r, native, sc = view_demos[name], demos[key], SC[key]
    assert r["errors"] == 0, r.get("lastError")
    assert r["has3d"] is True
    assert r["view"] == view
    assert r["units"] == sc.reps == r["reps"] == native["units"]      # counted the same from every side
    assert r["ghostFrames"] >= 0.5 * r["frames"], r
    label = {"oblique": "斜めモード", "front": "正面モード"}[view]
    assert r["viewMode"].startswith(label)
    assert ("一部項目省略" in r["viewMode"]) == bool(r["skipped"])
    # what cannot be measured from there is left out, never deducted
    assert not set(r["skipped"]) & set(r["lost"])


def test_frontal_squat_demo_shows_the_reduced_mode(view_demos):
    r = view_demos["squat@front"]
    assert r["viewMode"] == "正面モード（一部項目省略）"
    assert r["skipped"]
