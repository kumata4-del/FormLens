"""Layer 1 automated QA gates for Phase 1 (P0) fixes:
- Security: mobile report XSS, iframe sandbox, import validation, PC report tag escaping
- Packaging & caching: packaged specs fallback, pose.npz fingerprint validation, mask cap
- Walk-in resilience: close-up frontal walk-in before side-view squats (PC + Mobile)
- Performance: mobile IDLE/live frame processing benchmark
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from formlens import analysis, specs, synthetic
from formlens.core.landmarks import PoseSequence
from formlens.core.pose_tracker import PoseTracker
from formlens.render.report_generator import generate_report

ROOT = Path(__file__).resolve().parents[1]
MOBILE = ROOT / "mobile"
NODE = shutil.which("node")


def _run_node_eval(js_code: str) -> dict:
    if not NODE:
        pytest.skip("Node.js not found")
    out = subprocess.run(
        [NODE, "--input-type=module", "-e", js_code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    return json.loads(out.stdout)


def _write_mobile_stream(seq: PoseSequence, path: Path, exercise: str, height_cm: float = 175.0) -> None:
    W, H = seq.width, seq.height
    frames = []
    for t in range(seq.T):
        xy = seq.xy[t]
        fr = {
            "t": round(t / float(seq.fps), 4),
            "lm": [[round(float(x) / W, 5), round(float(y) / H, 5), round(float(seq.vis[t, i]), 3)]
                   for i, (x, y) in enumerate(xy)],
        }
        if seq.world is not None:
            fr["w"] = [[round(float(v), 4) for v in p] for p in seq.world[t]]
        frames.append(fr)
    data = {
        "key": exercise,
        "scenario": exercise,
        "fps": float(seq.fps),
        "width": int(W),
        "height": int(H),
        "heightCm": float(height_cm),
        "frames": frames,
        "mask": None,
        "expected": {},
    }
    path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. Security (XSS & import sanitization)
# ---------------------------------------------------------------------------

def test_mobile_report_escapes_unit_index_and_iframe_is_sandboxed():
    html_shell = (MOBILE / "index.html").read_text(encoding="utf-8")
    assert 'id="repFrame"' in html_shell
    assert 'sandbox="allow-same-origin allow-modals"' in html_shell
    assert "allow-scripts" not in html_shell

    payload = '<img src=x onerror="alert(1)">'
    js = f"""
    import {{ buildReportHTML }} from "./mobile/js/report.js";
    const html = buildReportHTML({{
      exercise: {{ key: "squat", nameJa: "スクワット", bodyPart: "legs", bodyPartJa: "脚", mode: "rep", cameraJa: "側面" }},
      summary: {{ scoreAvg: 88, scoreMax: 88, scoreMin: 88, goodPoints: [], lostPoints: [], advice: [], skipped: [] }},
      units: [{{ index: {json.dumps(payload)}, score: 88, rules: [], features: {{}}, velocity: {{}} }}],
      setNumber: 1, view: "side",
    }}, {{ embed: true }});
    console.log(JSON.stringify({{
      hasRawTag: html.includes("<img src=x"),
      hasEscaped: html.includes("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;"),
      hasScript: html.includes("<script"),
    }}));
    """
    res = _run_node_eval(js)
    assert not res["hasRawTag"]
    assert res["hasEscaped"]
    assert not res["hasScript"]


def test_mobile_import_rejects_malformed_reports_and_sanitizes_settings():
    js = """
    import { Store, MemoryBackend, cleanReport } from "./mobile/js/data/store.js";
    const store = await new Store(new MemoryBackend()).init();
    const bad = {
      app: "formlens", version: 1,
      sets: [{ id: "s1", date: "2026-12-01", exercise: "squat", reps: 5, weightKg: 60 }],
      reports: [
        { id: "r_bad_1", result: "not-an-object" },
        { id: "r_bad_2", result: { units: "bad", summary: {} } },
        { id: "r_bad_3", result: { units: [] } },
        { id: "r_ok", setId: "s1", result: { exercise: { key: "squat" }, summary: { scoreAvg: 90 }, units: [] } },
      ],
      kv: [{ key: "settings", value: { unit: "stones", model: "evil", rec: "bad", sound: "loud", timerSec: -50 } }],
    };
    const r = await store.importAll(bad, { mode: "replace" });
    console.log(JSON.stringify({
      importedReports: r.reports,
      okClean: !!cleanReport(bad.reports[3]),
      badClean: !!cleanReport(bad.reports[0]),
      storedOk: !!(await store.getReport("r_ok")),
      storedBad: !!(await store.getReport("r_bad_1")),
    }));
    """
    res = _run_node_eval(js)
    assert res["importedReports"] == 1
    assert res["okClean"] is True
    assert res["badClean"] is False
    assert res["storedOk"] is True
    assert res["storedBad"] is False


def test_pc_report_escapes_unit_tags(tmp_path):
    _, seq, _ = synthetic.make("squat")
    res = analysis.analyze_sequence(seq, exercise="squat", height_cm=175)
    assert res.units
    res.units[0].tags["xss"] = "<script>alert(1)</script>"
    rep = generate_report(res, tmp_path, {}, pdf=False)
    html = Path(rep["html"]).read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


# ---------------------------------------------------------------------------
# 2. Mask memory cap, pose cache validation, and wheel spec packaging
# ---------------------------------------------------------------------------

def test_portrait_mask_dims_capped_by_longest_edge():
    tr = PoseTracker()
    assert tr.mask_max_dim == 256
    scale, mw, mh = tr.mask_dims(1080, 1920)
    assert max(mw, mh) == 256
    assert mw == 144 and mh == 256
    assert abs(scale - (256 / 1920)) < 1e-6
    # Landscape 1920x1080 also capped at 256 on longest edge
    _, lw, lh = tr.mask_dims(1920, 1080)
    assert lw == 256 and lh == 144


def test_need_masks_skips_non_contour_exercises():
    assert analysis._need_masks("squat") is True
    assert analysis._need_masks("auto") is True
    assert analysis._need_masks("curl") is False
    assert analysis._need_masks("side_raise") is False


def test_pose_cache_invalidates_on_video_or_model_change(tmp_path, monkeypatch):
    _, seq_orig, _ = synthetic.make("curl")
    vid = tmp_path / "clip.mp4"
    vid.write_bytes(b"0" * 1024)
    cache = tmp_path / "pose.npz"

    calls = []

    def fake_extract(self, video_path, progress=None, max_frames=None):
        calls.append((str(video_path), self.model, self.with_masks))
        out = seq_orig.copy()
        out.masks = None if not self.with_masks else np.zeros((out.T, 16, 16), np.uint8)
        out.meta["model"] = f"pose_landmarker_{self.model}"
        return out

    monkeypatch.setattr(PoseTracker, "extract", fake_extract)

    # First run: miss -> extracts without masks for curl, writes cache
    analysis.analyze_video(vid, exercise="curl", model="heavy", pose_cache=str(cache))
    assert len(calls) == 1 and calls[-1][2] is False
    assert cache.exists()

    # Second run with identical video/model/exercise: cache hit!
    analysis.analyze_video(vid, exercise="curl", model="heavy", pose_cache=str(cache))
    assert len(calls) == 1

    # Model change -> cache miss!
    analysis.analyze_video(vid, exercise="curl", model="full", pose_cache=str(cache))
    assert len(calls) == 2 and calls[-1][1] == "full"

    # Switching to contour exercise when cached pose has no masks -> cache miss!
    analysis.analyze_video(vid, exercise="squat", model="full", pose_cache=str(cache))
    assert len(calls) == 3 and calls[-1][2] is True

    # Different video content/size at same path -> cache miss!
    vid.write_bytes(b"1" * 2048)
    analysis.analyze_video(vid, exercise="squat", model="full", pose_cache=str(cache))
    assert len(calls) == 4


def test_packaged_spec_matches_and_loads_without_repo_root(monkeypatch, tmp_path):
    assert specs.PKG_SPEC.exists()
    repo_data = json.loads((ROOT / "specs" / "exercises.json").read_text(encoding="utf-8"))
    pkg_data = json.loads(specs.PKG_SPEC.read_text(encoding="utf-8"))
    assert repo_data == pkg_data

    # Simulate wheel install where repo-level SPEC_DIR does not exist
    monkeypatch.delenv("FORMLENS_SPECS", raising=False)
    monkeypatch.setattr(specs, "SPEC_DIR", tmp_path / "nonexistent_specs")
    specs.load.cache_clear()
    try:
        loaded = specs.load()
        assert len(loaded["exercises"]) == 36
    finally:
        specs.load.cache_clear()

    # If neither repo nor packaged spec exists, raise FileNotFoundError (never silent {})
    monkeypatch.setattr(specs, "SPEC_DIR", tmp_path / "missing1")
    monkeypatch.setattr(specs, "PKG_SPEC", tmp_path / "missing2" / "exercises.json")
    specs.load.cache_clear()
    try:
        with pytest.raises(FileNotFoundError):
            specs.load()
    finally:
        specs.load.cache_clear()


# ---------------------------------------------------------------------------
# 3. Walk-in 3D view & calibration resilience (PC + Mobile) & Perf gate
# ---------------------------------------------------------------------------

def _make_walkin_squat() -> tuple[PoseSequence, PoseSequence]:
    """Prepend 3s of close-up (1.8x) front-facing walk-back frames + aborted dip
    and 2s side-view settle to a standard side-view squat scenario."""
    _, side_seq, _ = synthetic.make("squat", yaw=0.0)
    _, front_seq, _ = synthetic.make("squat", yaw=82.0)

    n_walk = int(3.0 * side_seq.fps)     # 3s close-up frontal walk-in
    n_settle = int(2.0 * side_seq.fps)   # 2s standing in side view before rep 1
    cx, cy = side_seq.width / 2.0, side_seq.height / 2.0

    # Close-up front-facing segment (1.8x apparent size around frame centre)
    walk_xy = np.repeat(front_seq.xy[:1], n_walk, axis=0).copy()
    walk_xy[..., 0] = cx + (walk_xy[..., 0] - cx) * 1.8
    walk_xy[..., 1] = cy + (walk_xy[..., 1] - cy) * 1.8
    # Small aborted knee/hip dip mid-walk-in to test premature freeze recovery
    t_mid = n_walk // 2
    bump = np.exp(-0.5 * ((np.arange(n_walk) - t_mid) / 6.0) ** 2)[:, None]
    walk_xy[:, 23:25, 1] += bump * 55.0
    walk_xy[:, 11:13, 1] += bump * 55.0

    walk_vis = np.repeat(front_seq.vis[:1], n_walk, axis=0).copy()
    walk_w = np.repeat(front_seq.world[:1], n_walk, axis=0).copy()
    walk_imp = np.zeros((n_walk, 33), dtype=bool)

    settle_xy = np.repeat(side_seq.xy[:1], n_settle, axis=0).copy()
    settle_vis = np.repeat(side_seq.vis[:1], n_settle, axis=0).copy()
    settle_w = np.repeat(side_seq.world[:1], n_settle, axis=0).copy()
    settle_imp = np.zeros((n_settle, 33), dtype=bool)

    combined = PoseSequence(
        xy=np.concatenate([walk_xy, settle_xy, side_seq.xy], axis=0),
        vis=np.concatenate([walk_vis, settle_vis, side_seq.vis], axis=0),
        fps=side_seq.fps,
        width=side_seq.width,
        height=side_seq.height,
        world=np.concatenate([walk_w, settle_w, side_seq.world], axis=0),
        masks=None,
        imputed=np.concatenate([walk_imp, settle_imp, side_seq.imputed], axis=0),
    )
    return side_seq, combined


def test_walkin_resilience_pc():
    base_seq, walkin_seq = _make_walkin_squat()
    base_res = analysis.analyze_sequence(base_seq, exercise="squat", height_cm=175)
    walk_res = analysis.analyze_sequence(walkin_seq, exercise="squat", height_cm=175)

    assert walk_res.ctx.view == "side", f"walk-in poisoned PC view: {walk_res.ctx.view}"
    assert len(walk_res.units) == len(base_res.units)
    ppc_err = abs(walk_res.calib.px_per_cm - base_res.calib.px_per_cm) / base_res.calib.px_per_cm
    assert ppc_err < 0.15, f"walk-in biased PC calibration by {ppc_err:.1%}"


def test_walkin_resilience_mobile(tmp_path):
    if not NODE:
        pytest.skip("Node.js not found")
    base_seq, walkin_seq = _make_walkin_squat()
    base_res = analysis.analyze_sequence(base_seq, exercise="squat", height_cm=175)

    p = tmp_path / "walkin.json"
    _write_mobile_stream(walkin_seq, p, exercise="squat", height_cm=175)
    out = subprocess.run(
        [NODE, str(MOBILE / "tests" / "run_stream.mjs"), str(p)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    mob = json.loads(out.stdout)
    assert mob["view"] == "side", f"walk-in poisoned mobile view: {mob['view']}"
    assert mob["nUnits"] == len(base_res.units)
    ppc_err = abs(mob["pxPerCm"] - base_res.calib.px_per_cm) / base_res.calib.px_per_cm
    assert ppc_err < 0.15, f"walk-in biased mobile calibration by {ppc_err:.1%}"


def test_mobile_live_pipeline_frame_budget(tmp_path):
    """60s (1,800 frames) of live IDLE+rep processing must average well under 5ms/frame."""
    if not NODE:
        pytest.skip("Node.js not found")
    _, seq, _ = synthetic.make("squat")
    reps = max(1, int(np.ceil(1800 / seq.T)))
    big = PoseSequence(
        xy=np.tile(seq.xy, (reps, 1, 1))[:1800],
        vis=np.tile(seq.vis, (reps, 1))[:1800],
        fps=seq.fps, width=seq.width, height=seq.height,
        world=np.tile(seq.world, (reps, 1, 1))[:1800],
        masks=None,
        imputed=np.zeros((1800, 33), dtype=bool),
    )
    p = tmp_path / "bench.json"
    _write_mobile_stream(big, p, exercise="squat", height_cm=175)
    js = f"""
    import {{ readFileSync }} from "node:fs";
    import {{ performance }} from "node:perf_hooks";
    import {{ getExercise }} from "./mobile/js/exercises/index.js";
    import {{ LivePipeline }} from "./mobile/js/engine/pipeline.js";
    const data = JSON.parse(readFileSync({json.dumps(str(p))}, "utf8"));
    const pipe = new LivePipeline(getExercise("squat"), {{ heightCm: 175, width: data.width, height: data.height, fpsHint: data.fps }});
    const dts = [];
    for (const f of data.frames) {{
      const lm = f.lm.map(([x, y, v]) => ({{ x, y, z: 0, visibility: v }}));
      const w = f.w ? f.w.map(([x, y, z]) => ({{ x, y, z }})) : null;
      const t0 = performance.now();
      pipe.process(lm, f.t, data.width, data.height, w, null);
      dts.push(performance.now() - t0);
    }}
    dts.sort((a, b) => a - b);
    const med = dts[Math.floor(dts.length / 2)];
    const p95 = dts[Math.floor(dts.length * 0.95)];
    console.log(JSON.stringify({{ n: dts.length, medianMs: med, p95Ms: p95 }}));
    """
    res = _run_node_eval(js)
    assert res["n"] == 1800
    assert res["medianMs"] < 5.0, f"median frame time too slow: {res}"
