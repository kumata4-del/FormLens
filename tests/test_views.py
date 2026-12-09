"""Camera-position independence (3D world-coordinate engine).

Every exercise is analysed again with the *same* synthetic set filmed from other
camera positions (45 deg and 80 deg off its native view). Joint angles come
from the 3D world landmarks, so what can be measured must read the same; what
physically cannot be measured from that position (silhouette of the lower
back, fore-aft bar offset from the front, ...) must be skipped without a
deduction and reported, never scored from a biased 2D projection.
"""
import numpy as np
import pytest

from formlens import specs, synthetic
from formlens.analysis import VIEW_MODE_JA
from formlens.core.context import view_from_yaw

SC = synthetic.scenarios()
PRIMARY = sorted(k for k, sc in SC.items() if sc.exercise == k and sc.world3d)
YAWS = (45.0, 80.0)
TIMING = {"ecc_time", "con_time", "turn_time", "rep_time", "con_v_mean", "con_v_peak",
          "ecc_v_mean", "ecc_v_peak"}
CASES = [(k, y) for k in PRIMARY for y in YAWS]


def camera_yaw(sc, yaw: float) -> float:
    """True camera angle off the pure side view for scenario ``sc`` rotated by ``yaw``."""
    return abs(90.0 - yaw) if sc.frontal else yaw


def expected_view(sc, yaw: float, native: str) -> str:
    frontal = native if native in ("front", "back") else None
    v = view_from_yaw(camera_yaw(sc, yaw), frontal or "front")
    return v


def test_primary_scenarios_cover_every_exercise_in_3d():
    """All but the scenarios with a baked 2D projection are tested from every side."""
    two_d = sorted(k for k, sc in SC.items() if sc.exercise == k and not sc.world3d)
    assert len(PRIMARY) + len(two_d) == 36
    assert len(two_d) <= 2, two_d


@pytest.mark.parametrize("key", PRIMARY)
def test_native_view_uses_3d(key, analyzed_at):
    res = analyzed_at(key, 0.0)
    assert res.ctx.has3d and np.isfinite(res.ctx.yaw_deg)
    assert res.summary["angles_3d"] is True
    sc = SC[key]
    assert abs(res.ctx.yaw_deg - camera_yaw(sc, 0.0)) <= 6.0        # camera yaw estimated from shoulders / hips
    assert res.summary["view_mode"].startswith(VIEW_MODE_JA[res.ctx.view])


@pytest.mark.parametrize("key,yaw", CASES)
def test_same_set_from_another_camera_position(key, yaw, analyzed_at):
    sc = SC[key]
    base, res = analyzed_at(key, 0.0), analyzed_at(key, yaw)
    ex, s = res.exercise, res.summary

    # 1. the camera position is recognised
    assert abs(res.ctx.yaw_deg - camera_yaw(sc, yaw)) <= 6.0, res.ctx.yaw_deg
    view = res.ctx.view
    if view in ("front", "back"):
        assert expected_view(sc, yaw, view) == view
    else:
        assert view == view_from_yaw(camera_yaw(sc, yaw))

    # 2. the reps / the hold are counted the same, the variant is recognised the same
    assert len(res.units) == len(base.units), (len(res.units), len(base.units))
    assert res.variant.key == base.variant.key
    if res.is_isometric:
        assert abs(s["hold_s"] - base.summary["hold_s"]) <= 2.0

    # 3. what is not measurable from here is skipped and reported - nothing is scored as NaN
    skipped = {x["key"] for x in s["skipped"] if x["kind"] == "rule"}
    scored = {r.key for u in res.units for r in u.rules}
    assert not (skipped & scored)
    for u in res.units:
        for r in u.rules:
            assert np.isfinite(r.value), (key, yaw, u.index, r.key)
    assert s["view_mode"] == VIEW_MODE_JA[view] + ("（一部項目省略）" if s["skipped"] else "")
    if s["skipped"]:
        assert any("計測対象外" in w for w in res.warnings)
    declared = {r.key: r for r in ex.scoring_rules}
    for k in skipped:                       # skipped means declared as not measurable from this view
        assert not ex.rule_measurable(declared[k], view), k

    # 4. what is measured reads the same as from the recommended position
    timing = {r["key"] for r in specs.exercise(sc.exercise)["rules"] if r["feature"] in TIMING}
    for u0, u in zip(base.units, res.units):
        d0 = {r.key: r for r in u0.rules}
        for r in u.rules:
            if r.key in d0 and r.key not in timing:
                assert abs(r.deduction - d0[r.key].deduction) <= 4.0, (
                    key, yaw, u.index, r.key, d0[r.key].value_str, r.value_str)
        # skipping can only remove deductions
        assert u.score >= u0.score - 6.0, (key, yaw, u.index, u0.score, u.score)
        if not s["skipped"] and {r.key for r in u.rules} == set(d0):
            assert abs(u.score - u0.score) <= 6.0, (key, yaw, u.index, u0.score, u.score)

    # 5. injected faults that are still measurable are still found, on the same reps
    lost = {lp["key"]: {int(x) for x in lp["units"].split(", ")} for lp in s["lost_points"]}
    faults = {k: set(v) for k, v in sc.expect.get("faults", {}).items()}
    bad = set().union(*faults.values()) if faults else set()
    clean = set(sc.expect.get("clean", set(range(1, len(res.units) + 1)) - bad))
    for rule, reps in faults.items():       # (clean reps: covered by the deduction check above)
        if rule in scored:
            assert reps <= lost.get(rule, set()), (key, yaw, rule, lost)
    worst_clean = min(u.score for u in res.units if u.index in clean)
    assert worst_clean >= sc.expect.get("min_clean", 85) - 6, (key, yaw, worst_clean)

    # 6. the ghost follows the camera: drawn in this view too, on the athlete
    W, H = res.ctx.seq.width, res.ctx.seq.height
    frames = [t for u in res.units for t in range(u.start, u.end, 3)]
    drawn = 0
    for t in frames:
        lines = res.ghost_lines(t)
        if not lines:
            continue
        drawn += 1
        pts = np.array([p for ln in lines for p in ln[:2]], float)
        assert np.isfinite(pts).all(), (key, yaw, t)
        assert (pts[:, 0] > -0.5 * W).all() and (pts[:, 0] < 1.5 * W).all(), (key, yaw, t)
        assert (pts[:, 1] > -0.5 * H).all() and (pts[:, 1] < 1.5 * H).all(), (key, yaw, t)
    assert drawn >= 0.8 * len(frames), (key, yaw, drawn, len(frames))


@pytest.mark.parametrize("key", ["squat", "deadlift", "curl", "shoulder_press", "push_up"])
def test_3d_joint_angles_do_not_depend_on_the_camera(key, analyzed_at):
    """The core claim, on the raw series: knee / hip / elbow / trunk angles from
    the side, 45 deg and 80 deg agree within a few degrees frame by frame."""
    base = analyzed_at(key, 0.0)
    fr = np.concatenate([np.arange(u.start, u.end) for u in base.units])
    for yaw in YAWS:
        res = analyzed_at(key, yaw)
        for a, b, c in (("hip", "knee", "ankle"), ("shoulder", "hip", "knee"), ("shoulder", "elbow", "wrist")):
            d = np.abs(base.ctx.angle(a, b, c) - res.ctx.angle(a, b, c))[fr]
            assert np.nanpercentile(d, 95) <= 4.0, (key, yaw, (a, b, c), float(np.nanpercentile(d, 95)))
        d = np.abs(base.ctx.incline("hip", "shoulder") - res.ctx.incline("hip", "shoulder"))[fr]
        assert np.nanpercentile(d, 95) <= 4.0, (key, yaw, "trunk", float(np.nanpercentile(d, 95)))


def test_frontal_view_skips_what_only_a_side_view_can_measure(analyzed_at):
    """Squat from the front: the lumbar silhouette and the fore-aft bar offset are
    not measurable -> skipped without deduction, the label says so."""
    res = analyzed_at("squat", 85.0)
    s = res.summary
    assert res.ctx.view == "front"
    assert s["view_mode"] == "正面モード（一部項目省略）"
    skipped = {x["key"] for x in s["skipped"]}
    assert {"butt_wink", "bar_path"} <= skipped
    assert "low_back" not in res.ctx.series and "bar" not in res.ctx.series
    scored = {r.key for u in res.units for r in u.rules}
    assert {"depth", "torso", "ecc_tempo"} <= scored and not ({"butt_wink", "bar_path"} & scored)
    # the faults of reps 4-5 (butt wink, bar path) are invisible from here: no deduction for them
    assert min(u.score for u in res.units) >= 90
    side = analyzed_at("squat", 0.0)
    assert side.summary["view_mode"] == "側面モード" and not side.summary["skipped"]


@pytest.mark.parametrize("key", ["squat", "curl", "push_up"])
def test_2d_fallback_without_world_landmarks(key, analyzed_at):
    """No 3D landmarks -> the 2D image angles are used (and said so); in the
    recommended view the result is the same set of reps and nearly the same scores."""
    ref, res = analyzed_at(key, 0.0), analyzed_at(key, 0.0, False)
    assert not res.ctx.has3d and res.summary["angles_3d"] is False
    assert any("2D" in w for w in res.warnings)
    assert len(res.units) == len(ref.units)
    for a, b in zip(ref.units, res.units):
        assert abs(a.score - b.score) <= 6.0, (key, a.index, a.score, b.score)


def test_rep_needs_the_joint_to_move():
    """rep_angle witness: a vertical shift of the whole body (camera bump / a step)
    without knee flexion is not a squat rep."""
    from formlens.core.rep_segmenter import segment_reps
    fps, n = 30.0, 300
    t = np.arange(n) / fps
    exc = 25.0 * np.clip(np.sin(2 * np.pi * t / 4.0), 0, None)           # two "reps" of displacement
    flat = np.full(n, 172.0)
    bend = 172.0 - 90.0 * np.clip(np.sin(2 * np.pi * t / 4.0), 0, None)
    assert len(segment_reps(exc, fps, min_abs_rom=10).reps) >= 2
    assert len(segment_reps(exc, fps, min_abs_rom=10, witness=flat, witness_min=30).reps) == 0
    assert len(segment_reps(exc, fps, min_abs_rom=10, witness=bend, witness_min=30).reps) >= 2


# ---------------------------------------------------------------------------
# automatic exercise recognition from other camera positions
# ---------------------------------------------------------------------------
AUTO_YAWS = (20.0, 45.0, 80.0)
AUTO_CASES = [(k, y) for k, sc in sorted(SC.items()) if sc.world3d and sc.expect.get("auto", True) is not False
              for y in AUTO_YAWS]


@pytest.mark.parametrize("key,yaw", AUTO_CASES)
def test_auto_classification_from_another_camera_position(key, yaw):
    """Every exercise is judged from a virtual camera at its own recommended
    position (3D re-projection), so the set is recognised wherever it is filmed from."""
    from formlens.core.classifier import detect_exercise
    from formlens.core.calibrator import calibrate
    from formlens.core.context import Context

    sc, seq, _ = synthetic.make(key, yaw=yaw)
    ctx = Context(seq, calibrate(seq, sc.height_cm))
    got, scores, _ = detect_exercise(ctx)
    assert got in sc.expect.get("auto", [sc.exercise]), scores[:4]


def test_virtual_camera_recreates_the_native_picture():
    """A side-view squat filmed from the front, re-projected for a side camera,
    gives the picture features of the real side view (knee travel, hip travel)."""
    from formlens.core.classifier import compute_features, virtual_context
    from formlens.core.calibrator import calibrate
    from formlens.core.context import Context

    feats = {}
    for yaw in (0.0, 80.0):
        sc, seq, _ = synthetic.make("squat", yaw=yaw)
        ctx = Context(seq, calibrate(seq, sc.height_cm))
        feats[yaw] = compute_features(ctx if yaw == 0.0 else virtual_context(ctx, "side"))
    a, b = feats[0.0], feats[80.0]
    assert b.view == "side"
    for name in ("hip_motion", "hip_x_motion", "knee_x_motion", "wrist_x_motion", "trunk_incl", "knee_rng"):
        va, vb = getattr(a, name), getattr(b, name)
        assert abs(va - vb) <= max(0.25 * abs(va), 0.06 if "motion" in name else 4.0), (name, va, vb)
