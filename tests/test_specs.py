"""specs/exercises.json is the single source of truth for both engines.

Checks that
  * the spec is valid and the generated PWA module is in sync with it,
  * the Python registry and the JS registry (mobile/) are both built from it and
    end up with *identical* declarations (thresholds, deductions, messages...),
  * every exercise has measuring code in both engines,
  * legacy inline declarations in exercise files do not contradict the spec.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from formlens import specs
from formlens.exercises import BODY_PARTS, REGISTRY
from formlens.exercises.base import CAMERA_LABELS, BaseExercise

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SPEC = specs.load()
KEYS = sorted(SPEC["exercises"])

EXPECTED_KEYS = {
    "legs": {"squat", "bulgarian_squat", "deadlift", "romanian_deadlift", "hip_thrust", "lunge", "leg_press"},
    "chest": {"bench_press", "dumbbell_press", "push_up", "dips", "incline_press", "chest_fly", "chest_machine"},
    "back": {"pull_up", "lat_pulldown", "row", "face_pull", "straight_arm_pulldown", "back_extension"},
    "shoulders": {"shoulder_press", "side_raise", "rear_raise", "front_raise", "upright_row"},
    "arms": {"curl", "triceps_pressdown", "hammer_curl", "incline_curl", "overhead_triceps_extension",
             "lying_triceps_extension"},
    "core": {"plank", "hanging_leg_raise", "ab_rollout", "side_plank", "cable_crunch"},
}

M_DEF = {"unit": "°", "good": None, "warn": None, "phases": None, "segments": [], "fmt": "{:.0f}",
         "hud": True, "views": None, "label_ja": ""}
R_DEF = {"unit": "°", "fmt": "{:.0f}", "good_msg": "", "low_msg": "", "high_msg": "", "advice_low": "",
         "advice_high": "", "variants": None, "views": None}
C_DEF = {"key": "low_back", "label": "LOW BACK", "label_ja": "腰部の丸まり/反り", "relative": True,
         "good": [-8, 8], "warn": [-15, 15], "phases": None, "segments": ["trunk"], "views": ["side"],
         "roi": {"s_range": [0.12, 0.55], "depth": 0.45, "n_rays": 12}}
RA_DEF = {"ready": None, "sides": None}
E_DEF = {"first_phase": "eccentric", "min_rom_frac": 0.35, "min_rep_s": 0.7, "min_rom": 0.0,
         "velocity_point": "wrist", "velocity_axis": "vertical", "window_s": 5.0, "excursion_unit": "cm"}


def _num(x):
    """ints and floats compare equal across JSON / Python / JS."""
    if isinstance(x, bool) or x is None or isinstance(x, str):
        return x
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, (list, tuple)):
        return [_num(v) for v in x]
    if isinstance(x, dict):
        return {k: _num(v) for k, v in x.items()}
    return x


def canon(e: dict) -> dict:
    """Canonical (defaults filled) form of a spec-layout exercise entry."""
    g = e.get("ghost") or {}
    out = {k: e[k] for k in ("name", "name_ja", "body_part", "order", "mode", "camera_angle", "description_ja")}
    out.update({k: e.get(k, d) for k, d in E_DEF.items()})
    out["variants"] = [{"key": v["key"], "label": v["label"], "label_ja": v["label_ja"],
                        "default": bool(v.get("default", False))} for v in e.get("variants", [])]
    out["rep_tags"] = [dict(t) for t in e.get("rep_tags", [])]
    out["metrics"] = [{**M_DEF, **m} for m in e.get("metrics", [])]
    out["contour_checks"] = [{**C_DEF, **c, "roi": {**C_DEF["roi"], **(c.get("roi") or {})}}
                             for c in e.get("contour_checks", [])]
    out["rules"] = [{**R_DEF, **r} for r in e.get("rules", [])]
    out["ghost"] = {"root": g.get("root", "ankle"), "views": g.get("views", ["side", "oblique"]),
                    "both_sides": bool(g.get("both_sides", True)), "keyframes": g.get("keyframes", [])}
    out["rep_angle"] = {**RA_DEF, **e["rep_angle"]} if e.get("rep_angle") else None
    return _num(out)


def _py_metric(m):
    return {"key": m.key, "label": m.label, "label_ja": m.label_ja, "unit": m.unit, "good": m.good, "warn": m.warn,
            "phases": m.phases, "segments": m.segments, "fmt": m.fmt, "hud": m.hud, "views": m.views}


def _py_rule(r):
    return {"key": r.key, "label": r.label, "feature": "fn" if callable(r.feature) else r.feature, "good": r.good,
            "tolerance": r.tolerance, "max_deduction": r.max_deduction, "unit": r.unit, "fmt": r.fmt,
            "good_msg": r.good_msg, "low_msg": r.low_msg, "high_msg": r.high_msg, "advice_low": r.advice_low,
            "advice_high": r.advice_high, "variants": r.variants, "views": r.views}


def py_entry(cls) -> dict:
    return {
        "name": cls.name, "name_ja": cls.name_ja, "body_part": cls.body_part, "order": cls.order, "mode": cls.mode,
        "camera_angle": cls.camera_angle, "description_ja": cls.description_ja, "first_phase": cls.first_phase,
        "min_rom_frac": cls.min_rom_frac, "min_rep_s": cls.min_rep_s, "min_rom": cls.min_rom,
        "velocity_point": cls.velocity_point, "velocity_axis": cls.velocity_axis, "window_s": cls.window_s,
        "excursion_unit": cls.excursion_unit,
        "variants": [{"key": v.key, "label": v.label, "label_ja": v.label_ja, "default": v.when is None}
                     for v in cls.variants],
        "rep_tags": [{"key": t.key, "label_ja": t.label_ja} for t in cls.rep_tags],
        "metrics": [_py_metric(m) for m in cls.tracked_metrics],
        "contour_checks": [{"key": c.key, "label": c.label, "label_ja": c.label_ja, "relative": c.relative,
                            "good": c.good, "warn": c.warn, "phases": c.phases, "segments": c.segments,
                            "views": c.views,
                            "roi": {"s_range": c.roi.s_range, "depth": c.roi.depth, "n_rays": c.roi.n_rays}}
                           for c in cls.contour_checks],
        "rules": [_py_rule(r) for r in cls.scoring_rules],
        "ghost": {"root": cls.ghost_root, "views": cls.ghost_views, "both_sides": cls.ghost_both_sides,
                  "keyframes": [[p, a] for p, a in cls.ghost_keyframes]},
        "rep_angle": cls.rep_angle,
    }


@pytest.fixture(scope="module")
def js_registry():
    if NODE is None:
        pytest.skip("Node.js not installed")
    cmd = [NODE, str(ROOT / "mobile" / "tests" / "dump_registry.mjs")]
    if os.environ.get("FORMLENS_DEV_TOLERANT"):   # exercises under development: not in index.js yet
        cmd.append("--all")
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert out.returncode == 0, out.stderr[-3000:]
    return json.loads(out.stdout)


def test_spec_is_valid_and_generated_module_in_sync():
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "sync_specs.py"), "--check"],
                         capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr + out.stdout


def test_spec_lists_all_36_exercises():
    by_part = {}
    for k, e in SPEC["exercises"].items():
        by_part.setdefault(e["body_part"], set()).add(k)
    assert by_part == EXPECTED_KEYS
    assert len(SPEC["exercises"]) == 36
    assert {k for k, e in SPEC["exercises"].items() if e["mode"] == "isometric"} == {"plank", "side_plank"}
    assert list(SPEC["body_parts"]) == list(EXPECTED_KEYS)


def test_python_registry_is_built_from_spec():
    assert set(REGISTRY) == set(KEYS)
    assert BODY_PARTS == SPEC["body_parts"] and CAMERA_LABELS == SPEC["camera_labels"]


@pytest.mark.parametrize("key", KEYS)
def test_python_declarations_equal_spec(key):
    assert canon(py_entry(REGISTRY[key])) == canon(SPEC["exercises"][key])


@pytest.mark.parametrize("key", KEYS)
def test_python_has_measuring_code(key):
    cls = REGISTRY[key]
    sig = cls.holding if cls.mode == "isometric" else cls.excursion
    assert sig is not (BaseExercise.holding if cls.mode == "isometric" else BaseExercise.excursion)
    for m in cls.tracked_metrics:
        assert callable(m.fn)
    for v in cls.variants:
        assert v.when is None or callable(v.when)


def test_js_registry_is_built_from_spec(js_registry):
    assert set(js_registry["exercises"]) == set(KEYS)
    assert js_registry["body_parts"] == SPEC["body_parts"]
    assert js_registry["camera_labels"] == SPEC["camera_labels"]


def test_every_exercise_names_its_target_muscles_and_how_to():
    # read by the exercise guide (mobile sheet, PC dialog) and by scripts/generate_anatomy_nb3.py
    muscles = SPEC["muscles"]
    assert specs.muscles() == muscles and len(muscles) >= 15
    assert all(k == k.lower() and v.strip() for k, v in muscles.items())
    used = set()
    for key in KEYS:
        sp, cls = SPEC["exercises"][key], REGISTRY[key]
        names = sp["primary_muscles"]
        assert 1 <= len(names) <= 3 and len(set(names)) == len(names) and set(names) <= set(muscles), key
        how = sp["how_to"]
        assert set(how) == {"points", "breathing", "ng"}, key
        assert len(how["points"]) == 3 and len(how["ng"]) == 3 and how["breathing"].strip(), key
        assert all(isinstance(t, str) and 4 <= len(t.strip()) <= 60 for t in how["points"] + how["ng"] + [how["breathing"]]), key
        info = cls.info()
        assert info["primary_muscles"] == names and info["muscles_ja"] == [muscles[m] for m in names], key
        assert info["how_to"] == how and info["first_phase"] == cls.first_phase, key
        used |= set(names)
    assert used == set(muscles)          # no muscle name without an exercise


def test_js_guide_fields_equal_spec(js_registry):
    assert js_registry["muscles"] == SPEC["muscles"]
    for key in KEYS:
        js, sp = js_registry["exercises"][key], SPEC["exercises"][key]
        assert js["primary_muscles"] == sp["primary_muscles"], key
        assert js["muscles_ja"] == [SPEC["muscles"][m] for m in sp["primary_muscles"]], key
        assert js["how_to"] == sp["how_to"], key


@pytest.mark.parametrize("key", KEYS)
def test_js_declarations_equal_spec_and_python(key, js_registry):
    js = js_registry["exercises"][key]
    assert canon(js) == canon(SPEC["exercises"][key])
    assert canon(js) == canon(py_entry(REGISTRY[key]))
    assert js["has"]["holding" if js["mode"] == "isometric" else "excursion"]


def _subset_equal(inline: dict, spec_item: dict, defaults: dict, skip=()):
    a = _num({**defaults, **inline})
    b = _num({**defaults, **spec_item})
    return {k: (a.get(k), b.get(k)) for k in b if k not in skip and a.get(k) != b.get(k)}


@pytest.mark.parametrize("key", KEYS)
def test_inline_declarations_do_not_contradict_spec(key, js_registry):
    """Exercises written before the shared spec still carry inline numbers;
    they are ignored at run time but must not disagree with the spec."""
    spec = SPEC["exercises"][key]
    sm = {m["key"]: m for m in spec["metrics"]}
    sr = {r["key"]: r for r in spec["rules"]}
    inline = getattr(REGISTRY[key], "_inline", None) or {"metrics": {}, "rules": {}}
    # ("views" is exempt: the inline declarations predate the camera-position handling)
    for k, m in inline["metrics"].items():
        assert not _subset_equal(_py_metric(m), sm[k], M_DEF, skip=("views",)), (key, k)
    for k, r in inline["rules"].items():
        assert not _subset_equal(_py_rule(r), sr[k], R_DEF, skip=("views",)), (key, k)
    js = js_registry["exercises"][key].get("inline") or {"metrics": [], "rules": []}
    for m in js["metrics"]:
        assert not _subset_equal(m, sm[m["key"]], M_DEF, skip=("views",)), ("js", key, m["key"])
    for r in js["rules"]:
        assert not _subset_equal(r, sr[r["key"]], R_DEF, skip=("views",)), ("js", key, r["key"])


def test_mobile_index_imports_every_exercise_module():
    """Browsers cannot list a directory: index.js must import each exercise file."""
    d = ROOT / "mobile" / "js" / "exercises"
    index = (d / "index.js").read_text(encoding="utf-8")
    skip = {"base.js", "common.js", "press.js", "index.js", "specs.generated.js"}
    missing = [f.name for f in sorted(d.glob("*.js")) if f.name not in skip and f'import "./{f.name}";' not in index]
    assert not missing, missing
