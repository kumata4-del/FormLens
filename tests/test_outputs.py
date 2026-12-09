"""HUD video export, report generation, pipeline, CLI, web API and the
plugin template from docs/ADD_EXERCISE.md."""
import json
import re
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from formlens import synthetic
from formlens.analysis import analyze_sequence
from formlens.pipeline import run
from formlens.render.hud_renderer import HUDRenderer, find_ffmpeg
from formlens.render.report_generator import build_html, generate_report, pdf_fallback_pillow, variant_badge

ROOT = Path(__file__).resolve().parents[1]


def _short(key, reps=2):
    sc, seq, render = synthetic.make(key, reps=reps) if key != "plank" else \
        synthetic.make(key, isometric_s=11.0)
    return sc, seq, render


def _frame_count(path):
    cap = cv2.VideoCapture(str(path))
    n = 0
    while cap.read()[0]:
        n += 1
    cap.release()
    return n


@pytest.mark.parametrize("key", ["squat", "plank", "side_raise"])
def test_hud_video_export(tmp_path, key):
    sc, seq, render = _short(key)
    res = analyze_sequence(seq, key, height_cm=sc.height_cm)
    u = res.units[0]
    out = HUDRenderer(res).render((render(i) for i in range(seq.T)), tmp_path / "hud.mp4",
                                  capture={u.turn: "turn"})
    p = Path(out["path"])
    assert p.exists() and p.stat().st_size > 10_000
    assert _frame_count(p) == seq.T
    if find_ffmpeg():
        assert out["encoder"] == "ffmpeg/libx264"
    img = cv2.imdecode(np.frombuffer(out["captures"]["turn"], np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[:2] == (seq.height, seq.width)


def _colour_px(img, bgr):
    return int(np.all(np.abs(img.astype(int) - np.array(bgr)) < 30, axis=2).sum())


@pytest.mark.parametrize("key,metric", [("push_up", "hip_line"), ("plank", "hip_line")])
def test_hud_draws_status_colours(key, metric):
    from formlens.render.hud_renderer import AMBER, MAGENTA
    sc, seq, render = synthetic.make(key)
    res = analyze_sequence(seq, key, height_cm=sc.height_cm)
    st = res.status[metric]
    hud = HUDRenderer(res)
    for want, colour in (("bad", MAGENTA), ("warn", AMBER)):
        frames = [t for t in range(res.T) if st[t] == want]
        assert frames, f"{key}: no '{want}' frame for {metric}"
        t = frames[len(frames) // 2]
        assert _colour_px(hud.draw(render(t), t), colour) > 50, (key, want, t)


@pytest.mark.parametrize("key", ["squat", "plank"])
def test_pipeline_end_to_end(tmp_path, key):
    sc, seq, render = _short(key)
    paths = run(seq=seq, frames=lambda: (render(i) for i in range(seq.T)),
                out_dir=str(tmp_path), exercise="auto", height_cm=sc.height_cm)
    for k in ("video", "html", "pdf", "json"):
        assert paths[k] and Path(paths[k]).exists(), k
    data = json.loads(Path(paths["json"]).read_text(encoding="utf-8"))
    assert data["exercise"]["key"] == key
    assert data["summary"]["n_units"] == len(data["units"])
    html = Path(paths["html"]).read_text(encoding="utf-8")
    for s in ("Good Points", "Lost Points", "次セットへのアドバイス", "data:image/jpeg;base64", 'class="card hero',
              'href="hud.mp4"', 'href="analysis.json"'):
        assert s in html
    assert Path(paths["pdf"]).read_bytes()[:4] == b"%PDF"


def test_report_contents_numeric_evidence(analyzed):
    res = analyzed("squat")
    html = build_html(res, {})
    assert "速度低下率" in html and "バットウィンク" in html
    assert re.search(r"#4: \+\d+°", html)          # numeric evidence per rep
    body = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    assert body.count("<tr>") == len(res.units)


def _cut(seq, n):
    """the first n frames of a sequence"""
    import dataclasses
    T = seq.xy.shape[0]
    kw = {}
    for f in dataclasses.fields(seq):
        v = getattr(seq, f.name)
        kw[f.name] = v[:n] if (hasattr(v, "shape") or isinstance(v, list)) and len(v) == T else v
    return type(seq)(**kw)


def test_report_is_dark_on_screen_and_light_in_print(analyzed):
    html = build_html(analyzed("squat"), {})
    css = html.split("<style>", 1)[1].split("</style>", 1)[0]
    screen, printed = css.rsplit("@media print {", 1)
    assert "--bg: #0A0E14" in screen and "--card: #121821" in screen and "color-scheme: dark" in screen
    assert "--bg: #fff" in printed and "color-scheme: light" in printed
    assert ".topbar, .actbar" in printed and "display: none" in printed       # chrome is screen only
    assert "border-left" not in css                                            # no bar-style headings
    assert "scrollbar-width: thin" in screen
    # hero score first, then exactly three mini KPIs
    assert html.index('class="card hero') < html.index('class="minis"')
    assert html.count('class="card mini') == 3
    assert 'class="ring"' in html and "tabular-nums" in css
    # fixed action bar; the next-set link (set number + 1) appears only when served by the web UI
    assert 'class="actbar"' in html and 'data-act="print"' in html
    assert re.search(r'<a class="btn pri" data-web hidden href="/\?set=2&amp;exercise=squat">', html)


def test_report_shows_the_variation_only_when_it_adds_something(analyzed):
    assert variant_badge("バーベルベンチプレス", "バーベルベンチプレス") == ""
    assert variant_badge("ルーマニアンデッドリフト（RDL）", "ルーマニアンデッドリフト") == ""
    assert variant_badge("サイドプランク", "サイドプランク（肘つき）") == "肘つき"
    assert variant_badge("デッドリフト", "スモウデッドリフト") == "スモウデッドリフト"
    bench = build_html(analyzed("bench_press"), {})
    assert "<h1>バーベルベンチプレス</h1>" in bench and "pill var" not in bench
    squat = build_html(analyzed("squat"), {})
    assert re.search(r'<h1>スクワット<span class="pill var">[^<]+</span></h1>', squat)
    # date / set / body part / camera mode are separate badges, not one joined line
    pills = re.findall(r'<span class="pill[^"]*">', squat.split('class="pills"', 1)[1].split("</section>", 1)[0])
    assert len(pills) >= 5


def test_report_empty_and_single_rep_states(make):
    sc, seq, _ = make("squat")
    none = analyze_sequence(_cut(seq, 20), "squat", height_cm=sc.height_cm)
    assert not none.units
    html = build_html(none, {}).split("</style>", 1)[1]
    assert "有効なレップが検出されませんでした" in html and 'class="card empty"' in html
    for gone in ("<table", 'class="chart"', 'class="card hero', "Good Points", 'class="note"'):
        assert gone not in html, gone
    one = analyze_sequence(_cut(seq, 115), "squat", height_cm=sc.height_cm)
    assert len(one.units) == 1
    html = build_html(one, {})
    assert 'class="chart"' not in html                    # charts need two or more reps
    assert html.count("<tr>") == 2 and "2レップ以上" not in html
    assert ">—<" in html.split("速度低下率", 1)[1][:80]      # a single rep has no velocity loss


def test_report_folds_items_the_camera_cannot_measure(analyzed_at):
    res = analyzed_at("squat", 85.0)
    assert res.summary["skipped"]
    html = build_html(res, {})
    fold = html.split('<details class="skip">', 1)[1].split("</details>", 1)[0]
    assert "計測対象外の項目（減点なし）" in fold and all(x["label"] in fold for x in res.summary["skipped"])
    assert "<details class=\"skip\" open" not in html and 'class="pill cut"' in html
    assert 'class="note"' not in html                     # the same fact is not repeated as a warning


def test_pdf_fallback_without_browser(tmp_path, analyzed):
    res = analyzed("plank")
    p = tmp_path / "fallback.pdf"
    assert pdf_fallback_pillow(res, p, {})
    assert p.read_bytes()[:4] == b"%PDF"


def test_generate_report_html_only(tmp_path, analyzed):
    out = generate_report(analyzed("curl"), tmp_path, pdf=False)
    assert Path(out["html"]).exists() and out["pdf"] is None
    assert "hud.mp4" not in Path(out["html"]).read_text(encoding="utf-8")     # no link without a video


def test_report_stylesheet_is_shared_with_the_pwa():
    import subprocess
    import sys
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "sync_report_css.py"), "--check"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def test_cli_list_and_demo(tmp_path, capsys):
    from formlens.cli import main
    assert main(["list"]) == 0
    txt = capsys.readouterr().out
    assert "plank" in txt and "squat" in txt
    assert main(["list", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) >= 14


def test_web_api_demo_job(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import formlens.web.app as webapp
    monkeypatch.setattr(webapp, "RUNS", tmp_path)
    c = TestClient(webapp.app)
    assert "FORM" in c.get("/").text
    assert len(c.get("/api/exercises").json()) >= 14
    r = c.post("/api/analyze", data={"exercise": "dips", "demo": "dips", "pdf": "false"})
    jid = r.json()["job_id"]
    for _ in range(240):
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("done", "error"):
            break
        time.sleep(0.5)
    assert j["status"] == "done", j
    assert j["result"]["exercise"]["key"] == "dips"
    assert c.get(j["files"]["video"]).status_code == 200
    assert c.get(j["files"]["html"]).status_code == 200
    assert c.get(f"/files/{jid}/../../etc").status_code == 404
    assert c.post("/api/analyze", data={"exercise": "auto"}).status_code == 400


def test_add_exercise_template_from_docs():
    """The template in docs/ADD_EXERCISE.md must register and analyse as-is."""
    md = (ROOT / "docs" / "ADD_EXERCISE.md").read_text(encoding="utf-8")
    code = re.search(r"```python\n# formlens/exercises/legs_calf_raise\.py\n(.*?)```", md, re.S).group(1)
    ns = {"__name__": "formlens.exercises.legs_calf_raise"}
    exec(compile(code, "legs_calf_raise.py", "exec"), ns)
    from formlens.exercises import REGISTRY, get_exercise
    assert "calf_raise" in REGISTRY
    ex = get_exercise("calf_raise")
    assert ex.body_part == "legs"
    # a calf raise: toes stay on the floor, everything else rises 6 cm
    pose = dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=180, forearm=180)
    sc = synthetic.Scenario("calf_raise", pose_a=pose, pose_b=pose, root="toe", anchor=(0.45, 0.92),
                            size=(480, 760), px_per_cm=2.6, reps=4, away_s=0.8, back_s=1.4,
                            concentric_first=True)

    def lift(n, p, H, f):
        for k in n:
            if k != "toe":
                n[k] = n[k] - np.array([0, 6 * 2.6 * p])
    sc.post = lift
    try:
        # good reps: 1 s squeeze at the top -> no deductions
        sc.turn_s = 1.0
        seq, _ = synthetic.generate(sc)
        res = analyze_sequence(seq, "calf_raise", height_cm=175)
        assert len(res.units) == 4
        assert np.mean([u.features["rom_cm"] for u in res.units]) == pytest.approx(6, abs=1.0)
        assert not res.summary["lost_points"], res.summary["lost_points"]
        assert all(u.score == 100 for u in res.units)
        # bouncing reps without a pause -> the template's "pause" rule fires
        sc.turn_s = 0.05
        seq, _ = synthetic.generate(sc)
        res = analyze_sequence(seq, "calf_raise", height_cm=175)
        assert len(res.units) == 4
        assert "pause" in {lp["key"] for lp in res.summary["lost_points"]}
        assert all(0 <= u.score < 100 for u in res.units)
    finally:
        REGISTRY.pop("calf_raise", None)
