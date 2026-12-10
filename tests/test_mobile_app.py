"""The PWA as a training log: log maths / storage / timer (Node, no browser) and the
whole app in a headless Chrome (four tabs, IndexedDB across a reload, set table,
rest timer, the AI camera writing a set into the table, history, backup)."""
from __future__ import annotations

import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MOBILE = ROOT / "mobile"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")


def _chrome() -> str | None:
    env = os.environ.get("FORMLENS_CHROME")
    if env:
        return env if Path(env).exists() else None
    for name in ("chrome", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    roots = [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    tails = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"]
    candidates = [Path(r) / t for r in roots if r for t in tails]
    candidates += [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    return next((str(p) for p in candidates if p.exists()), None)


# ---------------------------------------------------------------------------
# log maths, storage, timer
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def logic():
    out = subprocess.run([NODE, str(MOBILE / "tests" / "log.test.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


@pytest.mark.parametrize("case", [
    "e1rm_epley", "pct_table", "units", "dates", "calendar", "volume_summary", "pr_last_series",
    "weekly_parts_sessions", "csv", "row_from_result", "store_roundtrip", "store_prune", "timer",
])
def test_log_logic(logic, case):
    assert case in logic, f"case {case} did not run"
    assert logic[case] is None, logic[case]


def test_log_logic_has_no_unlisted_failures(logic):
    assert [k for k, v in logic.items() if v is not None] == []


# ---------------------------------------------------------------------------
# exercise list search / filter, form-guide viewer cycle
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def guide_logic():
    out = subprocess.run([NODE, str(MOBILE / "tests" / "guide.test.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


@pytest.mark.parametrize("case", [
    "fold", "list_is_complete", "filter_by_part", "search", "search_within_part", "part_short", "pose_label",
    "cycle_auto", "cycle_manual", "cycle_single_frame",
])
def test_guide_logic(guide_logic, case):
    assert case in guide_logic, f"case {case} did not run"
    assert guide_logic[case] is None, guide_logic[case]


def test_guide_logic_has_no_unlisted_failures(guide_logic):
    assert [k for k, v in guide_logic.items() if v is not None] == []


# ---------------------------------------------------------------------------
# static wiring
# ---------------------------------------------------------------------------
def _module_graph(entry: Path) -> set[Path]:
    """Every local module reachable from `entry` through static imports."""
    import re
    seen, todo = set(), [entry]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        for spec in re.findall(r'(?:from|import)\s+"(\.{1,2}/[^"]+)"', f.read_text(encoding="utf-8")):
            dep = (f.parent / spec).resolve()
            assert dep.exists(), f"{f.name} imports a missing module: {spec}"
            todo.append(dep)
    return seen


def test_shell_has_four_tabs_and_camera_overlay():
    html = (MOBILE / "index.html").read_text(encoding="utf-8")
    for tab in ("home", "record", "history", "settings"):
        assert f'data-tab="{tab}"' in html and f'id="view-{tab}"' in html
    for label in ("ホーム", "記録・撮影", "履歴・分析", "設定"):
        assert f"<span>{label}</span>" in html
    for el in ('id="capture"', 'id="timerDock"', 'id="sheet"', 'id="repFrame"', 'id="btnDemo"'):
        assert el in html
    for icon in ("assets/icons/icon-192.png", "assets/icons/icon-512.png", "assets/icons/apple-touch-icon.png"):
        assert icon in html and (MOBILE / icon).exists()


def test_service_worker_precaches_the_shell_modules():
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "sync_sw.py"), "--check"], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stdout + out.stderr
    sw = (MOBILE / "sw.js").read_text(encoding="utf-8")
    all_js = sorted(p for p in _module_graph(MOBILE / "js" / "app.js") if p.is_relative_to(MOBILE / "js"))
    assert len(all_js) >= 70
    for p in all_js:
        assert f'"./{p.relative_to(MOBILE).as_posix()}"' in sw, f"{p.relative_to(MOBILE).as_posix()} is not precached (the app would not start offline)"
    import re
    for path in re.findall(r'"\./([^"]+\.[a-z]+)"', sw):
        assert (MOBILE / path).exists(), f"sw.js precaches a missing file: {path}"


def test_manifest_icons_exist():
    man = json.loads((MOBILE / "manifest.json").read_text(encoding="utf-8"))
    assert man["background_color"].lower() == "#0a0e14" and man["display"] == "standalone"
    sizes = {i["sizes"] for i in man["icons"]}
    assert {"192x192", "512x512"} <= sizes and any(i.get("purpose") == "maskable" for i in man["icons"])
    for icon in man["icons"]:
        assert icon["src"].startswith("assets/icons/") and (MOBILE / icon["src"]).exists(), icon["src"]


def test_app_colours_follow_the_design_tokens():
    css = (MOBILE / "css" / "app.css").read_text(encoding="utf-8").lower()
    for token in ("--bg: #0a0e14", "--panel: #121821", "--teal: #14b8a6", "--amber: #f59e0b", "--text: #e2e8f0"):
        assert token in css, token


def test_pictograms_are_generated_for_every_exercise():
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "make_pictograms.py"), "--check"], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stdout + out.stderr
    specs = json.loads((ROOT / "specs" / "exercises.json").read_text(encoding="utf-8"))
    js = (MOBILE / "js" / "ui" / "pictograms.generated.js").read_text(encoding="utf-8")
    keys = list(specs["exercises"])
    assert len(keys) == 36
    for key in keys:
        assert f'"{key}":' in js, key


# ---------------------------------------------------------------------------
# the app in a browser
# ---------------------------------------------------------------------------
# generated images as the asset generator leaves them: five exist, one is listed but missing
ASSET_OVERLAY = ["exercises/squat.png", "exercises/curl.png", "exercises/deadlift.png", "body_parts/legs.png", "ui/camera-ready.png", "ui/empty-report.png"]
ASSET_MISSING = "exercises/deadlift.png"
# anatomy form guides as scripts/generate_anatomy_nb3.py leaves them part-way: a full pair with its
# thumbnail, a start picture alone, a pair whose peak picture is listed but missing, a
# listed-but-missing picture of an exercise that has nothing else (its icon is missing too), and
# a hold (isometric exercise) that is still listed with the set-up picture it used to have
ANATOMY_OVERLAY = ["squat_start.png", "squat_peak.png", "thumb/squat.png", "bench_press_start.png", "row_start.png", "row_peak.png", "deadlift_peak.png",
                   "side_plank_start.png", "side_plank_peak.png"]
ANATOMY_MISSING = ("row_peak.png", "deadlift_peak.png")


class _Server(http.server.SimpleHTTPRequestHandler):
    """mobile/ as a static site, with the generated-image overlay under assets/."""

    def log_message(self, *args):  # noqa: D401 - keep the test output clean
        pass

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        for prefix, files, missing in (("/assets/anatomy/", ANATOMY_OVERLAY, ANATOMY_MISSING), ("/assets/", ASSET_OVERLAY, (ASSET_MISSING,))):
            if path == prefix + "manifest.json":
                return self._send(200, "application/json", json.dumps({"files": files}).encode())
            rel = path.removeprefix(prefix)
            if path.startswith(prefix) and rel in files:
                if rel in missing:
                    return self._send(404, "text/plain", b"not found")
                return self._send(200, "image/png", (MOBILE / "assets" / "icons" / "icon-192.png").read_bytes())
        return super().do_GET()

    def _send(self, status, ctype, body):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def e2e():
    chrome = _chrome()
    if chrome is None:
        pytest.skip("Chrome / Chromium / Edge not found (set FORMLENS_CHROME)")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Server, directory=str(MOBILE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        cmd = [NODE, str(MOBILE / "tests" / "e2e_log.mjs"), f"http://127.0.0.1:{server.server_address[1]}/", chrome,
               os.environ.get("FORMLENS_E2E_SHOTS") or "-", "assets"]
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=600)
    finally:
        server.shutdown()
        server.server_close()
    assert out.stdout.strip(), out.stderr[-2000:]
    return json.loads(out.stdout)


E2E_CHECKS = [
    "four_tabs", "indexeddb", "home_dashboard", "dark_theme", "rm_calculator", "picker", "picker_search", "exercise_sheet", "guide_viewer",
    "guide_frames_fallback", "guide_hold_is_one_still_picture", "guide_how_to", "guide_from_workout", "set_row_e1rm", "inherit_step_copy",
    "kg_lbs", "timer_controls", "timer_done_signal", "capture_overlay", "capture_settings_view_and_countdown", "capture_settings_saved",
    "countdown_can_be_cancelled", "countdown_then_session", "demo_starts_without_countdown_or_manual_view", "timer_reset_on_start", "demo_finished",
    "camera_fills_row", "camera_next_row_and_timer", "back_on_workout", "stored_report", "isometric_demo_finished", "isometric_hold_logged",
    "asset_images_with_fallback", "asset_images_in_workout_and_camera", "asset_image_in_report", "last_record_copy", "history_trend",
    "history_balance_sessions", "day_sheet_report", "home_totals", "calendar_day_sheet", "persists_across_reload",
    "export_json_csv", "clear_all", "import_restores", "service_worker_precache", "offline_reload", "demo_link", "no_page_errors",
]


@pytest.mark.e2e
@pytest.mark.parametrize("name", E2E_CHECKS)
def test_app_in_browser(e2e, name):
    detail = next((f for f in e2e["failed"] if f.startswith(name) or f.startswith("aborted")), "")
    assert e2e["checks"].get(name) is True, detail or f"{name} did not run"


@pytest.mark.e2e
def test_app_in_browser_has_no_other_failures(e2e):
    assert e2e["failed"] == [] and e2e["ok"] is True
