"""Unit tests for the core engine (segmentation, calibration, contour, ghost)."""
import numpy as np
import pytest

from formlens.core.calibrator import ReferenceLength, calibrate, velocity_loss_pct
from formlens.core.contour import lumbar_curvature_deg
from formlens.core.ghost_model import GhostModel, interp_keyframes
from formlens.core.landmarks import PoseSequence
from formlens.core.pose_tracker import refine
from formlens.core.rep_segmenter import segment_isometric, segment_reps


def test_segment_reps_eccentric_first():
    fps = 30
    t = np.arange(0, 12, 1 / fps)
    # 5 reps: 0.6 s rest + 2 s rep, excursion 0..40 cm
    exc = np.zeros_like(t)
    for k in range(5):
        s = 0.6 + k * 2.2
        m = (t >= s) & (t < s + 2.0)
        exc[m] = 20 * (1 - np.cos(2 * np.pi * (t[m] - s) / 2.0))
    exc += np.random.default_rng(0).normal(0, 0.3, exc.shape)
    seg = segment_reps(exc, fps, "eccentric", min_abs_rom=10)
    assert len(seg.reps) == 5
    for r in seg.reps:
        assert r.start < r.turn < r.end
        e0, e1 = r.phases["ECC"]
        b0, b1 = r.phases["BTM"]
        c0, c1 = r.phases["CON"]
        assert e0 < e1 <= b0 < b1 <= c0 < c1
        assert 0.6 < r.phase_duration("ECC", fps) < 1.1
    assert set(seg.phase) >= {"HOLD", "ECC", "BTM", "CON"}
    assert seg.progress.max() == pytest.approx(1.0, abs=1e-6)


def test_segment_reps_concentric_first_and_partial_last():
    fps = 30
    t = np.arange(0, 7.4, 1 / fps)
    exc = np.clip(np.sin(2 * np.pi * t / 2.0 - np.pi / 2) + 1, 0, None) * 15
    seg = segment_reps(exc, fps, "concentric", min_abs_rom=5)
    assert all("PEAK" in r.phases and "CON" in r.phases for r in seg.reps)
    # 3 complete reps; the 4th is cut by the clip end and must be dropped
    assert len(seg.reps) == 3


def test_segment_reps_short_rom_pause_survives_jitter():
    """6 cm ROM with ~0.15 cm low-frequency tracking wobble: a 1 s pause at the
    top must still be measured as a pause (calf raise, partial reps)."""
    from formlens.core.geometry import smooth_1d
    fps = 30
    ease = lambda n: 0.5 - 0.5 * np.cos(np.pi * np.arange(n) / n)
    one = np.r_[np.zeros(20), 6 * ease(24), np.full(30, 6.0), 6 * (1 - ease(42)), np.zeros(20)]
    clean = np.tile(one, 4)
    wobble = smooth_1d(np.random.default_rng(3).normal(0, 0.45, clean.size), fps, 0.3)
    seg = segment_reps(clean + wobble, fps, "concentric", min_abs_rom=2)
    assert len(seg.reps) == 4
    turns = [r.phase_duration("PEAK", fps) for r in seg.reps]
    assert min(turns) > 0.6, turns


def test_segment_reps_ignores_small_noise():
    seg = segment_reps(np.random.default_rng(1).normal(0, 0.5, 300), 30, min_abs_rom=8)
    assert seg.reps == []


def test_segment_isometric_windows():
    fps = 30
    hold = np.r_[np.zeros(45), np.ones(int(22 * fps)), np.zeros(20)].astype(bool)
    hold[300:305] = False      # brief dropout is debounced
    h = segment_isometric(hold, fps, window_s=5)
    assert h.found
    assert abs((h.hold_end - h.hold_start) / fps - 22) < 0.1
    assert [round(w.end - w.start) for w in h.windows] == [150, 150, 150, 150, 60]  # 5+5+5+5+2 s
    assert h.hold_time(h.hold_end + 10, fps) == pytest.approx(22, abs=0.1)
    # a remainder shorter than min_last_window_s (1 s < 1.5 s) is merged into the last window
    h2 = segment_isometric(np.r_[np.zeros(30), np.ones(21 * fps)].astype(bool), fps, window_s=5)
    assert [round((w.end - w.start) / fps) for w in h2.windows] == [5, 5, 5, 6]


def test_calibration_height_and_reference(make):
    sc, seq, _ = make("squat")
    c = calibrate(seq, height_cm=sc.height_cm)
    assert c.px_per_cm == pytest.approx(sc.px_per_cm, rel=0.05)
    c2 = calibrate(seq, reference=ReferenceLength.parse("shank:43"))
    assert c2.method == "reference_segment"
    assert c2.px_per_cm == pytest.approx(0.246 * sc.height_cm * sc.px_per_cm / 43, rel=0.05)
    c3 = calibrate(seq, reference=ReferenceLength.parse("px:300:100"))
    assert c3.px_per_cm == pytest.approx(3.0)
    c4 = calibrate(seq)
    assert c4.method == "default_height" and c4.height_cm == 170


def test_velocity_loss():
    assert velocity_loss_pct([1.0, 0.95, 0.9, 0.7]) == pytest.approx(30.0)
    assert velocity_loss_pct([0.5]) == 0.0


def _trunk_mask(bulge_px: float):
    import cv2
    m = np.zeros((400, 300), np.uint8)
    hip, sh = np.array([150.0, 300.0]), np.array([150.0, 100.0])
    ss = np.linspace(0, 1, 40)
    back = [hip + (sh - hip) * s + np.array([-40 - bulge_px * max(0, np.sin(np.pi * (s - 0.05) / 0.55)) * (s < 0.6), 0])
            for s in ss]
    front = [hip + (sh - hip) * s + np.array([40, 0]) for s in ss[::-1]]
    cv2.fillPoly(m, [np.round(np.array(back + front)).astype(np.int32)], 255)
    return m, hip, sh


def test_lumbar_contour_sign_and_arm_exclusion():
    nb = np.array([-1.0, 0.0])      # back faces screen-left
    flat, hip, sh = _trunk_mask(0)
    round_, _, _ = _trunk_mask(12)
    arch, _, _ = _trunk_mask(-12)
    a0, _ = lumbar_curvature_deg(flat, 1.0, hip, sh, nb)
    a1, pts = lumbar_curvature_deg(round_, 1.0, hip, sh, nb)
    a2, _ = lumbar_curvature_deg(arch, 1.0, hip, sh, nb)
    assert abs(a0) < 3
    assert a1 > 15 and a2 < -15
    assert pts is not None and len(pts) >= 6
    # an arm lying along the back edge must not be mistaken for rounding
    import cv2
    with_arm = flat.copy()
    cv2.line(with_arm, (100, 180), (85, 260), 255, 26)
    bad, _ = lumbar_curvature_deg(with_arm, 1.0, hip, sh, nb)
    good, _ = lumbar_curvature_deg(with_arm, 1.0, hip, sh, nb,
                                   exclude=[((100, 180), (85, 260), 20)])
    assert abs(bad) > abs(good) or not np.isfinite(good)
    assert not np.isfinite(good) or abs(good) < 6


def test_refine_fills_occlusion_and_cropped_feet(make):
    sc, seq, _ = make("squat")
    raw = seq.copy()
    raw.vis[40:60, 25] = 0.1                     # left knee occluded by a plate
    raw.xy[40:60, 25] = np.nan
    raw.vis[:, 31] = 0.05                        # left toes cropped for the whole clip
    out = refine(raw)
    assert np.isfinite(out.xy[40:60, 25]).all()
    assert out.imputed[45, 25]
    assert np.isfinite(out.xy[:, 31]).all() and out.imputed[:, 31].all()
    toe_err = np.nanmedian(np.linalg.norm(out.xy[:, 31] - seq.xy[:, 31], axis=1))
    assert toe_err < 0.06 * sc.height_cm * sc.px_per_cm


def test_ghost_proportions_follow_athlete(make):
    sc, seq, _ = make("squat")
    g = GhostModel(seq, "left", 1.0, "ankle")
    assert g.lengths["thigh"] == pytest.approx(0.245 * sc.height_cm * sc.px_per_cm, rel=0.06)
    pose = g.pose(100, interp_keyframes([(0, {"shank": 0, "thigh": 0, "trunk": 0}),
                                         (1, {"shank": 30, "thigh": -80, "trunk": 40})], 0.0))
    # standing ideal: knee/hip/shoulder stacked above the ankle
    assert abs(pose["hip"][0] - pose["ankle"][0]) < 2
    assert np.allclose(pose["ankle"], seq.xy[100, 27], atol=1e-3)


def test_posesequence_roundtrip(tmp_path, make):
    _, seq, _ = make("plank")
    p = tmp_path / "pose.npz"
    seq.save(p)
    back = PoseSequence.load(p)
    assert back.T == seq.T and np.allclose(back.xy, seq.xy, equal_nan=True)
    assert back.masks.shape == seq.masks.shape
