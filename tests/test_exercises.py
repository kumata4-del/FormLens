"""All 36 exercises on synthetic landmarks: segmentation, auto classification,
variants, scoring and fault detection. The expectations live next to each
scenario (``Scenario.expect``) so a new exercise is covered by adding its scenario."""
import numpy as np
import pytest

from formlens import synthetic
from formlens.analysis import analyze_sequence
from formlens.exercises import REGISTRY, BaseExercise, list_exercises

SC = synthetic.scenarios()
ALL = list(SC)                                             # every scenario (incl. variant scenarios)
PRIMARY = [k for k, sc in SC.items() if sc.exercise == k]  # one per exercise


def test_registry_has_all_36_and_each_has_a_primary_scenario():
    assert len(REGISTRY) == 36
    assert set(PRIMARY) == set(REGISTRY)
    assert {sc.exercise for sc in SC.values()} == set(REGISTRY)
    assert {e["key"] for e in list_exercises()} == set(REGISTRY)
    iso = {k for k, c in REGISTRY.items() if c.mode == "isometric"}
    assert iso == {"plank", "side_plank"}
    assert all(SC[k].isometric_s > 0 for k in iso)


@pytest.mark.parametrize("key", sorted(REGISTRY))
def test_plugin_declarations(key):
    ex = REGISTRY[key]
    assert issubclass(ex, BaseExercise)
    assert ex.name and ex.name_ja and ex.body_part and ex.camera_angle
    assert ex.mode in ("rep_based", "isometric")
    assert ex.tracked_metrics and ex.scoring_rules and ex.variants
    keys = {m.key for m in ex.tracked_metrics} | {c.key for c in ex.contour_checks}
    for r in ex.scoring_rules:   # rules must reference declared metrics
        if isinstance(r.feature, str) and "@" in r.feature:
            assert r.feature.split("@")[0] in keys, (key, r.key)
        assert r.max_deduction > 0 and r.tolerance > 0


@pytest.mark.parametrize("key", ALL)
def test_manual_analysis(key, analyzed):
    sc = SC[key]
    res = analyzed(key)
    assert res.exercise.key == sc.exercise
    assert not [w for w in res.warnings if "計算できません" in w], res.warnings
    if res.is_isometric:
        assert res.ctx.hold.found
        assert len(res.units) >= 4
        assert abs(res.summary["hold_s"] - sc.isometric_s) <= 2.0
    else:
        assert len(res.units) == sc.reps
        for u in res.units:
            assert u.velocity["con_mean"] > 0
            assert u.features["ecc_time"] > 0.3 and u.features["con_time"] > 0.3
    for u in res.units:
        assert 0 <= u.score <= 100
        assert u.rules
        for r in u.rules:      # every scoring rule is measurable on every rep / window
            assert np.isfinite(r.value), (key, u.index, r.key)
    s = res.summary
    assert s["good_points"] or s["lost_points"]
    assert s["advice"]
    # HUD inputs exist for every frame
    contour = {c.key for c in res.exercise.contour_checks}   # silhouette: only where the back edge is visible
    for m in res.metrics:
        assert len(res.ctx.series[m.key]) == res.T
        assert len(res.status[m.key]) == res.T
        if m.key not in contour:
            assert np.isfinite(res.ctx.series[m.key]).mean() > 0.9, (key, m.key)


def _scores(res):
    return [u.score for u in res.units]


def _lost(res):
    return {lp["key"]: lp for lp in res.summary["lost_points"]}


@pytest.mark.parametrize("key", ALL)
def test_scenario_expectations(key, analyzed):
    """Variant, injected faults (flagged on exactly the faulty reps, with
    numeric evidence) and clean-rep scores declared by each scenario."""
    sc, res = SC[key], analyzed(key)
    exp = sc.expect
    if "variant" in exp:
        assert res.variant.key == exp["variant"]
    faults = {k: set(v) for k, v in exp.get("faults", {}).items()}
    bad = set().union(*faults.values()) if faults else set()
    clean = set(exp.get("clean", set(range(1, len(res.units) + 1)) - bad))
    lost = _lost(res)
    for rule, reps in faults.items():
        assert rule in lost, (rule, res.summary["lost_points"])
        flagged = {int(x) for x in lost[rule]["units"].split(", ")}
        assert reps <= flagged, (rule, flagged)
        assert not (flagged & clean), (rule, flagged)
        assert lost[rule]["evidence"]  # numeric evidence text
    score = {u.index: u.score for u in res.units}
    assert clean, "scenario needs clean reps"
    assert min(score[i] for i in clean) >= exp.get("min_clean", 85), score
    if bad:
        assert min(score[i] for i in clean) > max(score[i] for i in bad), score


@pytest.mark.parametrize("key", ALL)
def test_auto_classification(key, analyzed):
    sc = SC[key]
    ok = sc.expect.get("auto", [sc.exercise])
    if ok is False:
        pytest.skip("not distinguishable from landmarks; manual selection only")
    res = analyzed(key, "auto")
    assert res.exercise.key in ok, res.detection["candidates"][:5]


def test_new_exercises_have_injected_faults():
    """Each of the 22 added exercises proves its scoring on at least one injected fault."""
    old = {"squat", "bulgarian_squat", "bench_press", "dumbbell_press", "push_up", "dips", "pull_up",
           "lat_pulldown", "row", "shoulder_press", "side_raise", "curl", "triceps_pressdown", "plank"}
    for key in set(REGISTRY) - old:
        assert any(sc.expect.get("faults") for sc in SC.values() if sc.exercise == key), key


def test_plank_form_breakdown_over_time(analyzed):
    res = analyzed("plank")
    sc = _scores(res)
    assert sc[0] >= 90 and sc[-1] <= 70
    assert res.summary["score_drop"] >= 20
    assert "sag" in _lost(res)


def test_velocity_loss_with_fatigue(analyzed):
    res = analyzed("squat")
    assert res.summary["velocity_loss_pct"] > 15
    v = res.summary["velocity_con_mean"]
    assert v[0] > v[-1]


@pytest.mark.parametrize("key", [k for k in ALL if SC[k].isometric_s <= 0 and SC[k].slowdown == 0
                                 and SC[k].expect.get("steady", True)])
def test_no_false_velocity_loss_or_tempo_jitter(key, analyzed):
    """Identical synthetic reps (no fatigue) -> no velocity loss, and the
    phase boundaries must not jump around inside a lockout plateau.
    Scenarios whose faults change the rep tempo opt out with expect["steady"]=False."""
    res = analyzed(key)
    assert res.summary["velocity_loss_pct"] < 10
    con = [u.features["con_time"] for u in res.units]
    assert max(con) - min(con) < 0.2, con


def test_push_press_variant(make):
    sc, _, _ = make("shoulder_press")

    def dip_drive(r, p, pose, far):     # knee dip & drive in the first half of the press
        k = np.sin(np.pi * min(1.0, p * 2.0)) if p < 0.5 else 0.0
        pose["shank"] += 22 * k
        pose["thigh"] -= 22 * k
        return None
    sc2, seq, _ = synthetic.make("shoulder_press", fault=dip_drive)
    res = analyze_sequence(seq, "shoulder_press", height_cm=sc2.height_cm)
    assert res.variant.key == "push_press"


def test_seated_row_variant():
    sc = synthetic.Scenario(
        "row", root="hip", anchor=(0.45, 0.6), size=(640, 560), px_per_cm=2.6,
        pose_a=dict(thigh=-90, shank=10, trunk=-2, neck=2, upper_arm=95, forearm=90),
        pose_b=dict(thigh=-90, shank=10, trunk=-2, neck=2, upper_arm=205, forearm=100))
    seq, _ = synthetic.generate(sc)
    res = analyze_sequence(seq, "row", height_cm=175)
    assert res.variant.key == "seated"
    assert len(res.units) == 5


@pytest.mark.parametrize("key", sorted(PRIMARY))
def test_ghost_follows_every_exercise(key, analyzed):
    """Every exercise draws its ideal-movement ghost in its recommended view."""
    res = analyzed(key)
    assert res.ghost is not None
    W, H = res.ctx.seq.width, res.ctx.seq.height
    frames = [t for u in res.units for t in range(u.start, u.end, 2)]
    drawn = 0
    for t in frames:
        lines = res.ghost_lines(t)
        if not lines:
            continue
        drawn += 1
        pts = np.array([p for ln in lines for p in ln[:2]], float)
        assert np.isfinite(pts).all(), (key, t)
        assert len(lines) >= 3
        # the ghost stays around the athlete, not somewhere off screen
        assert (pts[:, 0] > -0.5 * W).all() and (pts[:, 0] < 1.5 * W).all(), (key, t)
        assert (pts[:, 1] > -0.5 * H).all() and (pts[:, 1] < 1.5 * H).all(), (key, t)
    assert drawn >= 0.8 * len(frames), (key, drawn, len(frames))
