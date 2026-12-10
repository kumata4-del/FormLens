"""The exercise guide of the PC version: the guide fields in /api/exercises, the
anatomy form-guide pictures (/api/anatomy, /assets/anatomy/...), and the page itself
in a headless Chrome (list with round thumbnails, search, black guide dialog with
the start <-> peak viewer, HOW TO and the select button)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import formlens.web.app as webapp
from formlens import specs
from test_mobile_app import _chrome

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
SPEC = specs.load()


def _picture(path: Path, size: int, red: tuple[int, int]) -> None:
    """A stand-in for a generated picture: black, a grey figure, one red patch."""
    im = Image.new("RGB", (size, size), (11, 13, 18))
    d = ImageDraw.Draw(im)
    u = size / 16
    d.ellipse([7 * u, 2 * u, 9 * u, 4 * u], fill=(150, 154, 162))
    d.rounded_rectangle([6 * u, 4.4 * u, 10 * u, 10 * u], radius=u, fill=(128, 132, 140))
    d.rectangle([6.3 * u, 10 * u, 7.8 * u, 14.5 * u], fill=(118, 122, 130))
    d.rectangle([8.2 * u, 10 * u, 9.7 * u, 14.5 * u], fill=(118, 122, 130))
    d.ellipse([red[0] * u, red[1] * u, (red[0] + 1.6) * u, (red[1] + 2.6) * u], fill=(239, 68, 68))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)


@pytest.fixture()
def pictures(tmp_path, monkeypatch):
    """squat: start, peak and thumbnail; bench_press: start only; plank (a hold): its one picture and a
    set-up picture left from earlier; plus files that must never be served."""
    _picture(tmp_path / "squat_start.png", 256, (6.2, 10.2))
    _picture(tmp_path / "squat_peak.png", 256, (8.2, 10.2))
    _picture(tmp_path / "thumb" / "squat.png", 96, (8.2, 10.2))
    _picture(tmp_path / "bench_press_start.png", 256, (7.2, 5.0))
    _picture(tmp_path / "plank_peak.png", 256, (7.2, 6.4))
    _picture(tmp_path / "plank_start.png", 256, (7.2, 5.0))        # a hold has no start picture: not listed, not served
    (tmp_path / "manifest.json").write_text('{"files": []}', encoding="utf-8")
    (tmp_path / "notes.txt").write_text("private", encoding="utf-8")
    _picture(tmp_path / "unknown_start.png", 64, (7, 5))           # not an exercise
    _picture(tmp_path / "thumb" / "squat_start.png", 64, (7, 5))   # not a name the guide uses
    (tmp_path.parent / "outside.png").write_bytes(b"outside")
    monkeypatch.setattr(webapp, "ANATOMY", tmp_path)
    return tmp_path


def test_exercise_api_has_the_guide_fields():
    rows = TestClient(webapp.app).get("/api/exercises").json()
    assert len(rows) == 36
    for row in rows:
        sp = SPEC["exercises"][row["key"]]
        assert row["primary_muscles"] == sp["primary_muscles"]
        assert row["muscles_ja"] == [SPEC["muscles"][m] for m in sp["primary_muscles"]]
        assert row["how_to"] == sp["how_to"]
        assert row["first_phase"] in ("eccentric", "concentric")
    squat = next(r for r in rows if r["key"] == "squat")
    assert squat["muscles_ja"] == ["大腿四頭筋", "大臀筋"] and squat["first_phase"] == "eccentric"
    assert next(r for r in rows if r["key"] == "curl")["first_phase"] == "concentric"


def test_anatomy_api_lists_only_the_generated_guide_pictures(pictures):
    c = TestClient(webapp.app)
    assert c.get("/api/anatomy").json() == {"files": ["bench_press_start.png", "plank_peak.png", "squat_peak.png", "squat_start.png", "thumb/squat.png"]}
    for name in ("squat_start.png", "squat_peak.png", "thumb/squat.png", "bench_press_start.png", "plank_peak.png"):
        r = c.get(f"/assets/anatomy/{name}")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png", name
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.content == (pictures / name).read_bytes()


@pytest.mark.parametrize("name", [
    "bench_press_peak.png",            # a guide picture that has not been generated yet
    "plank_start.png",                 # on disk, but an isometric exercise is shown as its hold picture alone
    "manifest.json", "notes.txt", "unknown_start.png", "thumb/squat_start.png", "squat_start.PNG", "squat_start.png/",
    "../outside.png", "thumb/../../outside.png", "%2e%2e/outside.png", "..%2foutside.png", "thumb/..%5c..%5coutside.png",
    "", "thumb", "thumb/",
])
def test_anatomy_files_outside_the_guide_are_not_served(pictures, name):
    r = TestClient(webapp.app).get(f"/assets/anatomy/{name}")
    assert r.status_code == 404, r.status_code
    assert b"outside" not in r.content and b"private" not in r.content


def test_anatomy_api_without_pictures(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "ANATOMY", tmp_path / "nothing-here")
    c = TestClient(webapp.app)
    assert c.get("/api/anatomy").json() == {"files": []}
    assert c.get("/assets/anatomy/squat_start.png").status_code == 404


def test_anatomy_folder_is_shared_with_the_mobile_app():
    # one generator run (scripts/generate_anatomy_nb3.py) feeds the PWA and the PC page
    shared = ROOT / "mobile" / "assets" / "anatomy"
    assert os.environ.get("FORMLENS_ANATOMY") or webapp.ANATOMY == shared
    assert (shared / "manifest.json").is_file()
    generator = (ROOT / "scripts" / "generate_anatomy_nb3.py").read_text(encoding="utf-8")
    assert 'ANATOMY = MOBILE / "assets" / "anatomy"' in generator or '"mobile" / "assets" / "anatomy"' in generator
    listed = set(webapp._anatomy_names())
    holds = sorted(k for k, v in SPEC["exercises"].items() if v.get("mode") == "isometric")
    assert holds == ["plank", "side_plank"]
    assert len(listed) == 36 * 3 - len(holds) and {"squat_start.png", "squat_peak.png", "thumb/squat.png", "plank_peak.png", "thumb/plank.png"} <= listed
    assert not {f"{k}_start.png" for k in holds} & listed


def test_page_has_the_guide_markup():
    html = (ROOT / "formlens" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    for part in ('<dialog class="guide" id="guide"', 'id="gclose" aria-label="閉じる"', "HOW TO", "フォームのポイント・呼吸・NG例", "この種目を選択する",
                 'fetch("/api/anatomy")', "/assets/anatomy/", "POSE_MS = 1500", "--anat:#0b0d12", "--red:#ef4444", '["all", "All"]',
                 "前の姿勢", "次の姿勢", "一時停止", "prefers-reduced-motion"):
        assert part in html, part
    assert "three" not in html.lower().replace("threshold", "")      # pictures only, no 3D runtime


# ---------------------------------------------------------------------------
# the page in a headless Chrome
# ---------------------------------------------------------------------------
@pytest.fixture()
def browser(pictures):
    import uvicorn

    chrome = _chrome()
    if NODE is None or chrome is None:
        pytest.skip("Node.js or Chrome / Chromium / Edge not found (set FORMLENS_CHROME)")
    server = uvicorn.Server(uvicorn.Config(webapp.app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started, "the web app did not start"
        port = server.servers[0].sockets[0].getsockname()[1]
        cmd = [NODE, str(ROOT / "tests" / "web_guide_e2e.mjs"), f"http://127.0.0.1:{port}/", chrome, os.environ.get("FORMLENS_E2E_SHOTS") or "-"]
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=300)
    finally:
        server.should_exit = True
        thread.join(15)
    assert out.stdout.strip(), out.stderr[-2000:]
    return json.loads(out.stdout)


WEB_CHECKS = [
    "page_ready", "list_thumbnails_and_pills", "list_search", "guide_frames_fallback", "guide_hold_is_one_still_picture", "guide_dialog", "guide_viewer",
    "guide_how_to",
    "guide_selects_exercise", "guide_bottom_sheet_when_narrow", "no_page_errors",
]


@pytest.mark.e2e
def test_page_in_browser(browser):
    missing = [name for name in WEB_CHECKS if browser["checks"].get(name) is not True]
    assert missing == [] and browser["failed"] == [] and browser["ok"] is True, "\n".join(browser["failed"]) or f"did not run: {missing}"
    assert browser["errors"] == []
