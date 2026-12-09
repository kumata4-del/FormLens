"""Automated QA guards for Phase 2 (P1 + P2):
- PC Web API hardening: upload size limit, upfront parameter validation, queue cap,
  job TTL pruning, upload cleanup, error sanitization, and response security headers
- PC Web UI resilience: fetch/poll error handling & video reset
- Tooling hygiene: yaw_audit non-zero exit on errors / non-declared drift
- PC Engine guards: svg_lines all-negative domain, Rule.evaluate(tolerance=0),
  PoseTracker refine() max_gap & 3D world visibility gating
- Mobile PWA guards: CSV formula neutralization, Store rollback on put failure,
  non-square contour scaleX/scaleY, and viewport zoom accessibility
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from formlens.core.landmarks import N_LANDMARKS, PoseSequence
from formlens.core.pose_tracker import refine
from formlens.exercises.base import Rule
from formlens.render.report_generator import svg_lines
from formlens.web import app as webapp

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


def _load_yaw_audit():
    spec = importlib.util.spec_from_file_location("yaw_audit_mod", ROOT / "tools" / "yaw_audit.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 1. PC Web API & UI Hardening
# ---------------------------------------------------------------------------

def test_web_api_oversized_upload_returns_413_and_leaves_no_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "RUNS", tmp_path)
    monkeypatch.setattr(webapp, "MAX_UPLOAD_BYTES", 1024)
    monkeypatch.setattr(webapp, "_jobs", {})
    c = TestClient(webapp.app)

    r = c.post(
        "/api/analyze",
        data={"exercise": "squat"},
        files={"file": ("big.mp4", b"x" * 2048, "video/mp4")},
    )
    assert r.status_code == 413
    assert list(tmp_path.iterdir()) == []
    assert webapp._jobs == {}


@pytest.mark.parametrize(
    "data",
    [
        {"exercise": "squat", "demo": "squat", "ref_segment": "px:100", "ref_cm": "45"},
        {"exercise": "squat", "demo": "squat", "height_cm": "-10"},
        {"exercise": "squat", "demo": "squat", "height_cm": "300"},
        {"exercise": "squat", "demo": "squat", "ref_segment": "shank", "ref_cm": "0"},
        {"exercise": "squat", "demo": "squat", "ref_segment": "shank", "ref_cm": "-5"},
        {"exercise": "squat", "demo": "squat", "ref_segment": "shank"},
        {"exercise": "squat", "demo": "squat", "ref_cm": "42"},
        {"exercise": "invalid_ex", "demo": "squat"},
        {"exercise": "squat", "demo": "no_such_demo"},
    ],
)
def test_web_api_invalid_params_return_400_and_create_no_dir(tmp_path, monkeypatch, data):
    monkeypatch.setattr(webapp, "RUNS", tmp_path)
    monkeypatch.setattr(webapp, "_jobs", {})
    c = TestClient(webapp.app)

    r = c.post("/api/analyze", data=data)
    assert r.status_code == 400, (data, r.status_code, r.text)
    assert list(tmp_path.iterdir()) == []


def test_web_api_queue_cap_returns_429_and_creates_no_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "RUNS", tmp_path)
    monkeypatch.setattr(webapp, "MAX_PENDING_JOBS", 2)
    monkeypatch.setattr(
        webapp,
        "_jobs",
        {
            "aaaaaaaaaaaa": {"id": "aaaaaaaaaaaa", "status": "queued", "created_at": time.time()},
            "bbbbbbbbbbbb": {"id": "bbbbbbbbbbbb", "status": "running", "created_at": time.time()},
        },
    )
    c = TestClient(webapp.app)

    r = c.post("/api/analyze", data={"exercise": "squat", "demo": "squat"})
    assert r.status_code == 429
    assert list(tmp_path.iterdir()) == []


def test_web_api_job_ttl_prunes_old_jobs_and_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "RUNS", tmp_path)
    monkeypatch.setattr(webapp, "JOB_TTL_S", 60.0)
    old_id = "111111111111"
    fresh_id = "222222222222"
    (tmp_path / old_id).mkdir()
    (tmp_path / old_id / "report.html").write_text("old", encoding="utf-8")
    (tmp_path / fresh_id).mkdir()
    (tmp_path / fresh_id / "report.html").write_text("fresh", encoding="utf-8")

    now = time.time()
    jobs = {
        old_id: {"id": old_id, "status": "done", "created_at": now - 120.0},
        fresh_id: {"id": fresh_id, "status": "done", "created_at": now - 10.0},
    }
    monkeypatch.setattr(webapp, "_jobs", jobs)
    with webapp._lock:
        stale = webapp._prune_jobs_locked(now)
    webapp._cleanup_job_dirs(stale)

    assert old_id in stale
    assert old_id not in webapp._jobs
    assert not (tmp_path / old_id).exists()
    assert fresh_id in webapp._jobs
    assert (tmp_path / fresh_id).exists()


def test_web_api_files_security_headers(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "RUNS", tmp_path)
    jid = "abcdef012345"
    job_dir = tmp_path / jid
    job_dir.mkdir()
    (job_dir / "report.html").write_text("<!doctype html><html><body>ok</body></html>", encoding="utf-8")
    (job_dir / "analysis.json").write_text("{}", encoding="utf-8")

    c = TestClient(webapp.app)
    r_html = c.get(f"/files/{jid}/report.html")
    assert r_html.status_code == 200
    assert r_html.headers.get("x-content-type-options") == "nosniff"
    csp = r_html.headers.get("content-security-policy", "")
    assert "script-src 'none'" in csp
    assert "object-src 'none'" in csp
    assert "base-uri 'none'" in csp

    r_json = c.get(f"/files/{jid}/analysis.json")
    assert r_json.status_code == 200
    assert r_json.headers.get("x-content-type-options") == "nosniff"


def test_web_api_work_masks_unexpected_error_and_deletes_input_video(tmp_path, monkeypatch):
    import formlens.pipeline as pipeline_mod

    monkeypatch.setattr(webapp, "RUNS", tmp_path)
    jid = "deadbeef1234"
    job_dir = tmp_path / jid
    job_dir.mkdir()
    vid = job_dir / "input_clip.mp4"
    vid.write_bytes(b"fake-video-bytes")

    monkeypatch.setattr(
        webapp,
        "_jobs",
        {jid: {"id": jid, "status": "queued", "progress": 0.0, "message": "queued", "created_at": time.time()}},
    )

    def boom(**kwargs):
        raise RuntimeError(r"internal secret path C:\Users\secret\db.sqlite")

    monkeypatch.setattr(pipeline_mod, "run", boom)
    webapp._work(
        jid,
        str(vid),
        {"exercise": "squat", "height_cm": None, "reference": None, "set_number": 1,
         "pdf": False, "ghost": False, "demo": ""},
    )

    assert not vid.exists(), "uploaded input_* video must be deleted in finally"
    j = webapp._jobs[jid]
    assert j["status"] == "error"
    assert j["error"] == "解析中にエラーが発生しました"
    assert "secret" not in j["error"] and "secret" not in j["message"]


def test_web_api_ui_has_error_handling_and_video_reset():
    html = (ROOT / "formlens" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    assert "parseError" in html
    assert "resetButtons" in html
    assert 'vid.removeAttribute("src")' in html
    assert "r.status === 404" in html


# ---------------------------------------------------------------------------
# 2. Tooling Hygiene: yaw_audit.py
# ---------------------------------------------------------------------------

def test_yaw_audit_exit_codes(monkeypatch):
    mod = _load_yaw_audit()
    # Clean scenario with only declared view-restricted absences exits 0
    assert mod.main(["squat", "--yaws", "45,80"]) == 0

    # Exception during yaw run exits 1
    orig_analyze = mod.analyze_sequence
    calls = {"n": 0}

    def fail_on_yaw(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise RuntimeError("boom")
        return orig_analyze(*args, **kwargs)

    monkeypatch.setattr(mod, "analyze_sequence", fail_on_yaw)
    assert mod.main(["incline_curl", "--yaws", "45"]) == 1

    # Unexpected non-declared metric drift exits 1
    calls["n"] = 0

    def drift_on_yaw(*args, **kwargs):
        calls["n"] += 1
        res = orig_analyze(*args, **kwargs)
        if calls["n"] >= 2:
            first_key = res.metrics[0].key
            res.ctx.series[first_key] = res.ctx.series[first_key] + 25.0
        return res

    monkeypatch.setattr(mod, "analyze_sequence", drift_on_yaw)
    assert mod.main(["incline_curl", "--yaws", "45"]) == 1


# ---------------------------------------------------------------------------
# 3. PC Engine Guards (report_generator, base.Rule, pose_tracker.refine)
# ---------------------------------------------------------------------------

def test_pc_svg_lines_all_negative_values():
    svg = svg_lines({"back": ([-12.0, -9.5, -8.0], "c-teal")}, ["R1", "R2", "R3"])
    assert svg.startswith("<svg")
    assert "<polyline" in svg or "<path" in svg
    assert "nan" not in svg.lower() and "inf" not in svg.lower()
    m = re.search(r'<polyline[^>]*points="([^"]+)"', svg)
    assert m, svg
    coords = [float(v) for pair in m.group(1).split() for v in pair.split(",")]
    assert len(coords) == 6
    assert all(np.isfinite(c) for c in coords)

    # Constant negative series must also never divide by zero
    svg_const = svg_lines({"back": ([-5.0, -5.0], "c-teal")}, ["R1", "R2"])
    assert svg_const.startswith("<svg")
    assert "nan" not in svg_const.lower() and "inf" not in svg_const.lower()


def test_pc_rule_evaluate_zero_tolerance():
    rule = Rule(
        key="depth",
        label="深さ",
        feature="knee@min",
        good=(0.0, 90.0),
        tolerance=0.0,
        max_deduction=20.0,
    )
    assert rule.evaluate(50.0) == (0.0, "")
    ded_hi, side_hi = rule.evaluate(95.0)
    assert side_hi == "high"
    assert ded_hi == pytest.approx(20.0)
    ded_lo, side_lo = rule.evaluate(-1.0)
    assert side_lo == "low"
    assert ded_lo == pytest.approx(20.0)


def test_pc_pose_refine_enforces_max_gap_and_gates_world_visibility():
    T, fps = 120, 30.0
    xy = np.full((T, N_LANDMARKS, 2), 200.0, dtype=np.float32)
    vis = np.ones((T, N_LANDMARKS), dtype=np.float32)
    world = np.full((T, N_LANDMARKS, 3), 0.2, dtype=np.float32)
    # Give shoulders/hips/knees/ankles distinct sane coordinates so facing/feet math works
    for t in range(T):
        xy[t, 0] = [220.0, 100.0]    # nose (MIRROR[0] == 0: no contralateral fill)
        xy[t, 7:9] = [200.0, 100.0]  # ears
        xy[t, 11:13] = [200.0, 200.0]
        xy[t, 23:25] = [200.0, 350.0]
        xy[t, 25:27] = [200.0, 480.0]
        xy[t, 27:29] = [200.0, 600.0]

    # Short 4-frame gap (0.13s <= 0.4s) on nose: should be interpolated & world gated
    vis[10:14, 0] = 0.1
    xy[10:14, 0] = np.nan
    world[10:14, 0] = 999.0  # low-vis 3D outlier that must be gated out

    # Long 60-frame gap (2.0s > 0.4s) on nose: interior must stay NaN (not bridged)
    vis[30:90, 0] = 0.0
    xy[30:90, 0] = np.nan
    world[30:90, 0] = 999.0  # low-vis 3D outlier that must be gated out

    seq = PoseSequence(xy=xy, vis=vis, fps=fps, width=480, height=640, world=world)
    out = refine(seq, min_visibility=0.5, max_gap_s=0.4)

    # Short gap filled & smoothed cleanly
    assert np.isfinite(out.xy[10:14, 0]).all()
    assert np.all(np.abs(out.world[10:14, 0] - 0.2) < 1.0), f"short low-vis world outlier leaked: {out.world[10:14, 0]}"

    # Long 60-frame gap interior remains NaN instead of being bridged
    assert np.isnan(out.xy[35:85, 0]).all(), f"60-frame gap was bridged: {out.xy[55:65, 0]}"
    assert np.isnan(out.world[35:85, 0]).all() or np.all(np.abs(out.world[35:85, 0]) < 10.0), (
        f"low-vis world outlier leaked in long gap: {out.world[55:65, 0]}"
    )


# ---------------------------------------------------------------------------
# 4. Mobile PWA Guards (CSV injection, Store rollback, contour scaleX/Y, viewport)
# ---------------------------------------------------------------------------

def test_mobile_csv_neutralizes_formula_injection():
    js = """
    import { toCSV } from "./mobile/js/data/stats.js";
    const sets = [
      {
        id: "s1", date: "2026-12-01", exercise: "squat", order: 0,
        weightKg: 100, reps: 5, holdS: null, score: 92, bestVel: 0.75,
        assisted: false, source: "manual", demo: false,
        memo: "=cmd|'/C calc'!A0",
      },
      {
        id: "s2", date: "2026-12-01", exercise: "squat", order: 1,
        weightKg: 82.5, reps: 8, holdS: null, score: 85, bestVel: 0.62,
        assisted: false, source: "manual", demo: false,
        memo: "+SUM(A1:A2)",
      },
    ];
    const csv = toCSV(sets, () => ({ nameJa: "スクワット", bodyPartJa: "脚" }));
    const lines = csv.trim().split(/\\r?\\n/);
    console.log(JSON.stringify({ lines }));
    """
    res = _run_node_eval(js)
    lines = res["lines"]
    assert len(lines) == 3
    row1 = lines[1].split(",")
    row2 = lines[2].split(",")

    # Numeric columns must remain clean unquoted numbers
    assert row1[5] == "100"
    assert row1[6] == "5"
    assert row1[10] == "92"
    assert row1[11] == "0.75"
    assert row2[5] == "82.5"
    assert row2[6] == "8"

    # Formula-leading memo must be neutralized (must not begin raw with = or +)
    memo1 = row1[14].strip('"')
    memo2 = row2[14].strip('"')
    assert not memo1.startswith("="), f"un-neutralized formula cell: {row1[14]}"
    assert "cmd|'/C calc'!A0" in memo1
    assert not memo2.startswith("+"), f"un-neutralized formula cell: {row2[14]}"
    assert "SUM(A1:A2)" in memo2


def test_mobile_store_rollback_on_backend_put_failure():
    js = """
    import { Store, MemoryBackend } from "./mobile/js/data/store.js";
    const backend = new MemoryBackend();
    const store = await new Store(backend).init();
    const s1 = await store.addSet({ date: "2026-12-01", exercise: "squat", weightKg: 80, reps: 5 });
    await store.set("settings", { unit: "kg" });

    backend.put = async () => {
      const err = new Error("Quota exceeded");
      err.name = "QuotaExceededError";
      throw err;
    };

    let addFailed = false;
    try { await store.addSet({ date: "2026-12-01", exercise: "squat", weightKg: 90, reps: 5 }); }
    catch { addFailed = true; }

    let updFailed = false;
    try { await store.updateSet(s1.id, { reps: 99 }); }
    catch { updFailed = true; }

    let kvFailed = false;
    try { await store.set("settings", { unit: "lbs" }); }
    catch { kvFailed = true; }

    console.log(JSON.stringify({
      addFailed,
      updFailed,
      kvFailed,
      setCount: store.sets.length,
      firstReps: store.sets[0]?.reps,
      unit: store.get("settings")?.unit,
    }));
    """
    res = _run_node_eval(js)
    assert res["addFailed"] is True
    assert res["updFailed"] is True
    assert res["kvFailed"] is True
    assert res["setCount"] == 1
    assert res["firstReps"] == 5
    assert res["unit"] == "kg"


def test_mobile_contour_accepts_separate_scale_x_and_scale_y():
    js = """
    import { lumbarCurvatureDeg } from "./mobile/js/engine/contour.js";

    const W = 480, H = 640;
    const mw = 160, mh = 160;
    const scaleX = mw / W;
    const scaleY = mh / H;
    const hip = [240, 440];
    const shoulder = [240, 200];
    const backNormal = [-1, 0];

    function makeMask(bulgePx) {
      const data = new Float32Array(mw * mh);
      for (let my = 0; my < mh; my++) {
        const iy = my / scaleY;
        if (iy < 180 || iy > 460) continue;
        const s = Math.max(0, Math.min(1, (440 - iy) / 240));
        const backX = 200 - bulgePx * Math.sin(Math.PI * s);
        for (let mx = 0; mx < mw; mx++) {
          const ix = mx / scaleX;
          if (ix >= backX && ix <= 280) data[my * mw + mx] = 1.0;
        }
      }
      return { data, width: mw, height: mh, scaleX, scaleY };
    }

    const [flatDeg, flatEdge] = lumbarCurvatureDeg(makeMask(0), hip, shoulder, backNormal);
    const [roundDeg, roundEdge] = lumbarCurvatureDeg(makeMask(20), hip, shoulder, backNormal);
    console.log(JSON.stringify({
      flatDeg,
      flatEdgeCount: flatEdge ? flatEdge.length : 0,
      flatMeanX: flatEdge ? flatEdge.reduce((a, p) => a + p[0], 0) / flatEdge.length : null,
      roundDeg,
      roundEdgeCount: roundEdge ? roundEdge.length : 0,
    }));
    """
    res = _run_node_eval(js)
    assert res["flatEdgeCount"] >= 6
    assert abs(res["flatDeg"]) < 3.0
    assert abs(res["flatMeanX"] - 200.0) < 4.0
    assert res["roundEdgeCount"] >= 6
    assert res["roundDeg"] > 10.0


def test_mobile_index_allows_pinch_zoom():
    html = (MOBILE / "index.html").read_text(encoding="utf-8")
    assert "user-scalable=no" not in html
