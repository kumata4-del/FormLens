"""The PWA's set report (mobile/js/report.js): dark sports UI on screen, light in
print, hero score + three mini KPIs, no duplicated variation name, clean empty /
single-rep states, folded list of the items the camera position cannot measure."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js not installed")


@pytest.fixture(scope="module")
def reports():
    out = subprocess.run([NODE, str(ROOT / "mobile" / "tests" / "run_report.mjs")], capture_output=True,
                         text=True, encoding="utf-8", timeout=600)
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout)


def test_uses_the_shared_stylesheet(reports):
    css = (ROOT / "formlens" / "render" / "report.css").read_text(encoding="utf-8").replace("\r\n", "\n")
    html = reports["squat"]["embed"]
    assert css in html
    screen, printed = css.rsplit("@media print {", 1)
    assert "--bg: #0A0E14" in screen and "color-scheme: dark" in screen
    assert "--bg: #fff" in printed and "color-scheme: light" in printed
    assert "border-left" not in css


def test_hero_score_and_three_mini_kpis(reports):
    html = reports["squat"]["embed"]
    assert html.index('class="card hero') < html.index('class="minis"')
    assert html.count('class="card mini') == 3
    for label in ("総合スコア", "レップ数", "速度低下率", "ベスト速度"):
        assert label in html
    assert html.count('class="chart') == 2 and html.count('<li class="tone-') >= reports["squat"]["units"]
    plank = reports["plank"]["embed"]
    for label in ("保持時間", "スコア低下", "評価区間"):
        assert label in plank
    assert plank.count('class="chart') == 1


def test_header_badges_and_variation(reports):
    assert reports["@badge"] == {"same": "", "contained": "", "paren": "肘つき", "other": "スモウデッドリフト"}
    assert reports["@tone"] == ["tone-good", "tone-warn", "tone-bad", "tone-none"]
    bench = reports["bench_press"]
    assert bench["variant"] == bench["name"]                       # the case that used to print [name] twice
    assert "<h1>バーベルベンチプレス</h1>" in bench["embed"] and "pill var" not in bench["embed"]
    squat = reports["squat"]["embed"]
    assert re.search(r'<h1>スクワット<span class="pill var">[^<]+</span></h1>', squat)
    head = squat.split('class="pills"', 1)[1].split("</section>", 1)[0]
    assert len(re.findall(r'<span class="pill[^"]*">', head)) >= 5 and "・" not in re.sub(r"<[^>]+>", "", head).replace("脚・臀部", "")


def test_good_and_lost_points_are_contrasted(reports):
    html = reports["squat"]["embed"]
    assert 'class="card good tone-good"' in html and 'class="card lost tone-bad"' in html
    assert 'class="losts"' in html and re.search(r'<span class="ded">−\d+\.\d<small>', html)
    clean = reports["squat_front"]["embed"]                        # nothing lost: the card steps back
    assert 'class="card lost tone-bad zero"' in clean and "減点項目はありません" in clean


def test_items_not_measurable_are_folded_away(reports):
    r = reports["squat_front"]
    assert r["skipped"] >= 1
    fold = r["embed"].split('<details class="skip">', 1)[1].split("</details>", 1)[0]
    assert "計測対象外の項目（減点なし）" in fold and fold.count('class="chip"') == r["skipped"]
    assert 'class="pill cut">一部項目省略' in r["embed"] and 'class="note"' not in r["embed"]
    assert "<details" not in reports["squat"]["embed"]


def test_empty_and_single_rep_states(reports):
    none = reports["squat_none"]
    assert none["units"] == 0 and none["frames"] > 0
    html = none["embed"].split("</style>", 1)[1]
    assert "有効なレップが検出されませんでした" in html and 'data-act="retake"' in html
    for gone in ('class="chart', 'class="reps"', 'class="card hero', "Good Points", 'class="note"', 'data-act="next"',
                 'data-act="print"'):
        assert gone not in html, gone
    one = reports["squat_one"]
    assert one["units"] == 1
    html = one["embed"]
    assert 'class="chart' not in html and "2レップ以上" not in html
    assert html.count('<li class="tone-') >= 1 and 'class="card hero' in html
    assert ">—<" in html.split("速度低下率", 1)[1][:80]


def test_fixed_action_bar(reports):
    html = reports["squat"]["embed"]
    bar = html.split('<nav class="actbar"', 1)[1].split("</nav>", 1)[0]
    assert [m for m in re.findall(r'data-act="(\w+)"', bar)] == ["video", "print", "next"]
    assert "動画を保存" in bar and "PDF / 印刷" in bar and "次のセットへ" in bar and "セット 3" in bar
    assert "<script" not in html                                   # the app wires the embedded report
    assert 'data-act="video" disabled' in reports["plank"]["embed"]   # no recording: disabled, not hidden
    saved = reports["squat"]["saved"]                              # the downloaded copy prints by itself
    bar = saved.split('<nav class="actbar"', 1)[1].split("</nav>", 1)[0]
    assert re.findall(r'data-act="(\w+)"', bar) == ["print"] and "window.print()" in saved
    assert 'data-act="close"' not in saved and "set2.mp4" in saved


def test_app_shell_wires_the_report():
    # the report's controls are wired by the camera overlay (live set and re-opened stored set)
    app = (ROOT / "mobile" / "js" / "capture.js").read_text(encoding="utf-8")
    for act in ("close", "next", "retake", "print", "video", "html", "json"):
        assert f'"{act}"' in app, act
    assert "showStoredReport" in app
    sw = (ROOT / "mobile" / "sw.js").read_text(encoding="utf-8")
    assert "./js/report_css.js" in sw
    index = (ROOT / "mobile" / "index.html").read_text(encoding="utf-8")
    assert 'id="repFrame"' in index and "report-actions" not in index
