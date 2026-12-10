"""scripts/generate_anatomy_nb3.py: the 70 form-guide images (34 exercises x start /
peak, one picture for each of the two holds), the requests it sends (1K opaque PNG,
style master, peak = multi-turn edit of its own start image), image normalisation,
skip / resume / retry logic, --only and the manifest the apps read. The API is
replaced by a fake transport - no key, no network."""
from __future__ import annotations

import base64
import importlib.util
import io
import json
import os
import sys
import urllib.error
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "generate_anatomy_nb3.py"
SPEC = json.loads((ROOT / "specs" / "exercises.json").read_text(encoding="utf-8"))
BG = (11, 13, 18)


@pytest.fixture(scope="module")
def gen():
    spec = importlib.util.spec_from_file_location("generate_anatomy_nb3", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def png(size=1024, *, backdrop=BG, mode="RGB", seed=0) -> bytes:
    """a grey figure with a red muscle on the dark background (seed: every image differs)"""
    im = Image.new(mode, (size, size) if isinstance(size, int) else size, backdrop)
    w, h = im.size
    d = ImageDraw.Draw(im)
    grey, red = ((140, 144, 152), (239, 68, 68)) if mode == "RGB" else ((140, 144, 152, 255), (239, 68, 68, 255))
    d.ellipse([0.3 * w, 0.2 * h, 0.7 * w, 0.8 * h], fill=grey)
    d.ellipse([(0.4 + 0.004 * (seed % 40)) * w, 0.4 * h, (0.6 + 0.004 * (seed % 40)) * w, 0.6 * h], fill=red)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def response(data: bytes, rid: str = "int-x") -> dict:
    """the documented Interactions layout"""
    return {"id": rid, "steps": [{"type": "thought", "content": []},
                                 {"type": "model_output", "content": [{"type": "image", "mime_type": "image/png", "data": base64.b64encode(data).decode()}]}]}


def text_of(payload: dict) -> str:
    return payload["input"][0]["text"]


def images_of(payload: dict) -> list[bytes]:
    return [base64.b64decode(x["data"]) for x in payload["input"] if x["type"] == "image"]


class Fake:
    """transport: answers with an image and a fresh interaction id; plans: {prompt fragment: [outcomes consumed per call]}"""

    def __init__(self, plans=None):
        self.plans, self.calls = plans or {}, []

    def __call__(self, payload):
        self.calls.append(payload)
        n = len(self.calls)
        for fragment, outcomes in self.plans.items():
            if fragment in text_of(payload) and outcomes:
                out = outcomes.pop(0)
                if isinstance(out, BaseException):
                    raise out
                return out
        return response(png(seed=n), f"int-{n}")


def run(gen, tmp_path, *argv, transport=None):
    assets = tmp_path / "anatomy"
    # the animations are built only in the tests about them (they would be encoded 36 times in a full run)
    anim = [] if any(a.startswith("--anim") for a in argv) else ["--anim-format", "none"]
    return gen.main(["--assets", str(assets), "--state", str(tmp_path / "state.json"), "--delay", "0", *anim, *argv], transport=transport), assets


def state_of(tmp_path) -> dict:
    return json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))["items"]


START = "START position of the "          # every prompt names its exercise this way
def of(name: str, kind: str) -> str:      # noqa: E302 - prompt fragment of one image
    if kind == "hold":                    # the single picture of an isometric exercise
        return f"Form guide image, HOLD position of the {name}."
    return ("Form guide image, " if kind == "start" else "Edit the attached image, which shows the ") + START + name + "."


HOLDS = sorted(k for k, v in SPEC["exercises"].items() if v.get("mode") == "isometric")


# ---------------------------------------------------------------------------
def test_items_are_a_start_and_a_peak_image_per_exercise(gen):
    items = gen.load_items()
    ids = [it.id for it in items]
    assert HOLDS == ["plank", "side_plank"]
    assert len(items) == 70 and len(set(ids)) == 70
    assert set(gen.POSES) == set(SPEC["exercises"]) and set(gen.MUSCLE_EN) == set(SPEC["muscles"])
    # the style master first, then the spec order; every start image right before its peak image
    assert ids[:4] == ["bench_press_start", "bench_press_peak", "squat_start", "squat_peak"] and gen.MASTER == "bench_press"
    assert {it.key for it in items} == set(SPEC["exercises"]) and gen.exercise_keys(items) == list(dict.fromkeys(it.key for it in items))
    for key in gen.exercise_keys(items):
        group = [(it.id, it.kind) for it in items if it.key == key]
        # an isometric exercise has nothing that moves: one picture, the hold
        assert group == ([(f"{key}_peak", "peak")] if key in HOLDS else [(f"{key}_start", "start"), (f"{key}_peak", "peak")]), key
        assert ids.index(group[-1][0]) - ids.index(group[0][0]) == len(group) - 1
    assert gen.pair_keys(items) == [k for k in gen.exercise_keys(items) if k not in HOLDS] and len(gen.pair_keys(items)) == 34
    for it in items:
        spec = SPEC["exercises"][it.key]
        assert it.path(Path("a")).as_posix() == f"a/{it.id}.png"
        assert "#0B0D12" in it.prompt and "#EF4444" in it.prompt and "No text" in it.prompt, it.id
        for m in spec["primary_muscles"]:                      # the target muscles of the shared spec
            assert gen.MUSCLE_EN[m] in it.prompt, (it.id, m)
        if it.kind == "start":
            assert it.styled and ("three-quarter view" in it.prompt or it.key == "deadlift") and "ecorche" in it.prompt
            assert "matte neutral grey" in it.prompt and "dark gunmetal" in it.prompt and "muscle fibres" in it.prompt and "Only the target muscles" in it.prompt
        elif it.key in HOLDS:                                 # drawn like a start picture: the text and the style master, no other picture
            assert it.mode == "hold" and it.styled and it.prompt.startswith("Form guide image, HOLD position of the ")
            for kept in ("ecorche", "under maximum tension", "front three-quarter view", "Only the target muscles"):
                assert kept in it.prompt, (it.id, kept)
            assert "attached image" not in it.prompt and "START position" not in it.prompt and "Compared with" not in it.prompt
        elif it.key in gen.RENDER_PEAK:                       # drawn as a new picture that takes figure, equipment and camera from the start picture
            assert it.mode == "render" and not it.styled and it.prompt.startswith("Form guide image, ") and "START position of the same exercise" in it.prompt
            for kept in ("ecorche", "under maximum tension", "Take from it the anatomical model", "the camera angle and distance", "but not the pose",
                         "equipment held in the hands moves with them"):
                assert kept in it.prompt, (it.id, kept)
        else:
            assert it.mode == "edit"
            for kept in ("Edit the attached image", "same person", "the same equipment", "the same camera position", "Change only the pose",
                         "reach this position completely", "clearly different from the attached image", "Intensify the red glow"):
                assert kept in it.prompt, (it.id, kept)
    by = {it.id: it for it in items}
    assert "BOTTOM" in by["squat_peak"].prompt and "PEAK-CONTRACTION" in by["curl_peak"].prompt and "HOLD" in by["plank_peak"].prompt
    assert by["squat_peak"].title == "スクワット ボトム姿勢" and by["plank_peak"].title == "プランク 保持姿勢"
    # target muscles on the back of the body are shown from behind - unless the front view is forced
    assert "rear three-quarter view" in by["pull_up_start"].prompt and "front three-quarter view" in by["squat_start"].prompt
    assert all("front three-quarter view" in it.prompt for it in gen.load_items(camera="front") if it.kind == "start")
    assert gen.load_items(master="squat")[0].id == "squat_start"


def test_request_is_1k_opaque_png(gen):
    assert gen.MODEL == "gemini-nano-banana-3" and gen.SIZE == 1024 and gen.BG == BG
    p = gen.build_payload("a prompt")
    assert p == {"model": "gemini-nano-banana-3", "input": [{"type": "text", "text": "a prompt"}],
                 "response_format": {"type": "image", "background": "opaque", "mime_type": "image/png", "aspect_ratio": "1:1", "image_size": "1K"}}
    ref = png(64)
    q = gen.build_payload("a prompt", [ref], model="other", previous="int-7")
    assert q["model"] == "other" and [x["type"] for x in q["input"]] == ["text", "image"] and images_of(q) == [ref]
    assert q["input"][1]["mime_type"] == "image/png" and q["previous_interaction_id"] == "int-7" and "store" not in q
    assert gen.build_payload("a prompt", store=False)["store"] is False


def test_normalise_forces_1024_opaque_rgb_on_the_dark_background(gen):
    im, notes = gen.normalise(png())
    assert im.size == (1024, 1024) and im.mode == "RGB" and notes == [] and im.getpixel((3, 3)) == BG
    im, notes = gen.normalise(png(512))
    assert im.size == (1024, 1024) and notes == ["resized from 512px"]
    im, notes = gen.normalise(png((800, 400)))
    assert im.size == (1024, 1024) and notes[0] == "padded to square" and im.getpixel((512, 40)) == BG
    # transparent although an opaque image was requested: flattened on the sheet colour
    im, notes = gen.normalise(png(1024, backdrop=(0, 0, 0, 0), mode="RGBA"))
    assert notes == ["flattened on #0B0D12"] and im.mode == "RGB" and im.getpixel((5, 5)) == BG and im.getpixel((512, 300)) == (140, 144, 152)
    with pytest.raises(gen.AssetError, match="not dark"):      # the model ignored the black background
        gen.normalise(png(backdrop=(255, 255, 255)))
    buf = io.BytesIO()
    Image.new("RGB", (1024, 1024), BG).save(buf, "PNG")
    with pytest.raises(gen.AssetError, match="empty"):
        gen.normalise(buf.getvalue())
    with pytest.raises(gen.AssetError):
        gen.normalise(b"not a png")


def test_only_two_exercises_master_first_and_each_peak_edits_its_start(gen, tmp_path):
    fake = Fake()
    code, assets = run(gen, tmp_path, "--only", "squat,bench_press", transport=fake)
    assert code == 0 and len(fake.calls) == 4
    master, master_peak, squat, squat_peak = fake.calls
    # 1: the style master - text only
    assert [x["type"] for x in master["input"]] == ["text"] and of("barbell bench press", "start") in text_of(master)
    assert "previous_interaction_id" not in master and "store" not in master
    files = {n: (assets / f"{n}.png").read_bytes() for n in ("bench_press_start", "bench_press_peak", "squat_start", "squat_peak")}
    # 2: its peak image - the start PNG attached, as the next turn of the interaction that drew it
    assert of("barbell bench press", "peak") in text_of(master_peak) and images_of(master_peak) == [files["bench_press_start"]]
    assert master_peak["previous_interaction_id"] == "int-1"
    # 3: another start image - the master attached as the style reference, a new interaction
    assert of("barbell back squat", "start") in text_of(squat) and text_of(squat).endswith(gen.STYLE_REF)
    assert images_of(squat) == [files["bench_press_start"]] and "previous_interaction_id" not in squat
    # 4: its peak image - an edit of the squat start image, not of the master
    assert of("barbell back squat", "peak") in text_of(squat_peak) and images_of(squat_peak) == [files["squat_start"]]
    assert squat_peak["previous_interaction_id"] == "int-3" and gen.STYLE_REF not in text_of(squat_peak)
    for payload in fake.calls:
        assert payload["response_format"] == {"type": "image", "background": "opaque", "mime_type": "image/png", "aspect_ratio": "1:1", "image_size": "1K"}

    for name in files:
        im = Image.open(assets / f"{name}.png")
        assert im.size == (1024, 1024) and im.mode == "RGB" and im.getpixel((0, 0)) == BG, name
    for key in ("bench_press", "squat"):                       # list thumbnail: a small copy of the peak image
        th = Image.open(assets / "thumb" / f"{key}.png")
        assert th.size == (192, 192) and th.mode == "RGB" and th.getpixel((2, 2)) == BG and th.getpixel((96, 96)) == (239, 68, 68)
    assert sorted(p.relative_to(assets).as_posix() for p in assets.rglob("*.png")) == sorted(
        [f"{n}.png" for n in files] + ["thumb/bench_press.png", "thumb/squat.png"])
    assert json.loads((assets / "manifest.json").read_text(encoding="utf-8")) == {"files": [
        "bench_press_start.png", "bench_press_peak.png", "squat_start.png", "squat_peak.png", "thumb/bench_press.png", "thumb/squat.png"]}
    st = state_of(tmp_path)
    assert {k: (v["status"], v["mode"], v["interaction"]) for k, v in st.items()} == {
        "bench_press_start": ("ok", "style master", "int-1"), "bench_press_peak": ("ok", "multi-turn edit", "int-2"),
        "squat_start": ("ok", "style reference", "int-3"), "squat_peak": ("ok", "multi-turn edit", "int-4")}

    # existing images are skipped: the same command again calls nothing
    idle = Fake()
    assert run(gen, tmp_path, "--only", "squat,bench_press", transport=idle)[0] == 0 and idle.calls == []
    # --force regenerates just the named exercise
    some = Fake()
    assert run(gen, tmp_path, "--force", "--only", "squat", transport=some)[0] == 0
    assert [text_of(c).split(".")[0] for c in some.calls] == ["Form guide image, START position of the barbell back squat",
                                                              "Edit the attached image, which shows the START position of the barbell back squat"]


def test_full_run_then_retry_failed(gen, tmp_path):
    fake = Fake({
        of("Romanian deadlift", "start"): [gen.ApiError("HTTP 400: blocked", status=400)],                   # refused: fails at once
        of("barbell biceps curl", "peak"): [response(b"junk")] * 3,                                          # unusable three times (1 + 2 retries)
        of("push-up", "start"): [gen.ApiError("HTTP 503: overloaded", status=503), response(png(512), "int-p")],   # passing failure: second attempt works
    })
    code, assets = run(gen, tmp_path, transport=fake)
    assert code == 1
    made = sorted(p.name for p in assets.glob("*.png"))
    # Romanian deadlift: no start image, so its peak image is not requested at all
    assert len(made) == 70 - 3 and not {"romanian_deadlift_start.png", "romanian_deadlift_peak.png", "curl_peak.png"} & set(made)
    assert len(fake.calls) == 70 - 1 + 2 + 1
    st = state_of(tmp_path)
    failed = {k: v["error"] for k, v in st.items() if v["status"] == "failed"}
    assert set(failed) == {"romanian_deadlift_start", "romanian_deadlift_peak", "curl_peak"}
    assert "blocked" in failed["romanian_deadlift_start"] and "romanian_deadlift_start.png is missing" in failed["romanian_deadlift_peak"]
    assert st["push_up_start"]["attempts"] == 2 and st["push_up_start"]["interaction"] == "int-p"
    manifest = json.loads((assets / "manifest.json").read_text(encoding="utf-8"))["files"]
    assert len(manifest) == 67 + 35 and "thumb/curl.png" in manifest and "thumb/romanian_deadlift.png" not in manifest
    # the curl thumbnail is its start image for now
    assert Image.open(assets / "thumb" / "curl.png").size == (192, 192)
    assert not any(f.startswith(f"{key}_start") for f in manifest for key in HOLDS) and "plank_peak.png" in manifest

    # --retry-failed: only the three failures, the start image before its peak image
    again = Fake()
    code, _ = run(gen, tmp_path, "--retry-failed", transport=again)
    assert code == 0 and [text_of(c).split(".")[0].split("START position of the ")[1] for c in again.calls] == [
        "Romanian deadlift", "Romanian deadlift", "barbell biceps curl"]
    assert len(json.loads((assets / "manifest.json").read_text(encoding="utf-8"))["files"]) == 70 + 36
    # everything exists now: nothing is requested
    idle = Fake()
    assert run(gen, tmp_path, transport=idle)[0] == 0 and idle.calls == []
    assert run(gen, tmp_path, "--retry-failed", transport=idle)[0] == 0 and idle.calls == []


def test_interrupted_run_goes_on_where_it_stopped(gen, tmp_path):
    fake = Fake({of("barbell back squat", "peak"): [KeyboardInterrupt()]})
    code, assets = run(gen, tmp_path, "--only", "squat,bench_press,curl", transport=fake)
    assert code == 130 and len(fake.calls) == 4
    assert sorted(p.name for p in assets.glob("*.png")) == ["bench_press_peak.png", "bench_press_start.png", "squat_start.png"]
    assert json.loads((assets / "manifest.json").read_text(encoding="utf-8"))["files"] == [
        "bench_press_start.png", "bench_press_peak.png", "squat_start.png", "thumb/bench_press.png", "thumb/squat.png"]
    rest = Fake()
    code, _ = run(gen, tmp_path, "--only", "squat,bench_press,curl", transport=rest)
    assert code == 0 and [text_of(c).split(".")[0].split("START position of the ")[1] for c in rest.calls] == [
        "barbell back squat", "barbell biceps curl", "barbell biceps curl"]
    # the squat peak image still continues the interaction of the earlier run
    assert rest.calls[0]["previous_interaction_id"] == "int-3" and images_of(rest.calls[0]) == [(assets / "squat_start.png").read_bytes()]


def test_peak_is_a_single_turn_edit_when_the_interaction_cannot_be_continued(gen, tmp_path):
    assert run(gen, tmp_path, "--only", "bench_press", transport=Fake())[0] == 0
    (tmp_path / "anatomy" / "bench_press_peak.png").unlink()
    # the stored interaction has expired: the same edit is sent again without it, the start image attached
    gone = Fake({of("barbell bench press", "peak"): [gen.ApiError("HTTP 404: interaction not found", status=404)]})
    code, assets = run(gen, tmp_path, "--only", "bench_press", transport=gone)
    assert code == 0 and len(gone.calls) == 2
    first, second = gone.calls
    assert first["previous_interaction_id"] == "int-1" and "previous_interaction_id" not in second
    assert images_of(first) == images_of(second) == [(assets / "bench_press_start.png").read_bytes()] and text_of(first) == text_of(second)
    assert state_of(tmp_path)["bench_press_peak"]["mode"] == "single-turn edit"

    # a start image replaced by hand is not the one the stored interaction drew
    (assets / "bench_press_peak.png").unlink()
    (assets / "bench_press_start.png").write_bytes(png(seed=33))
    manual = Fake()
    assert run(gen, tmp_path, "--only", "bench_press", transport=manual)[0] == 0 and len(manual.calls) == 1
    assert "previous_interaction_id" not in manual.calls[0] and images_of(manual.calls[0]) == [(assets / "bench_press_start.png").read_bytes()]

    # a model that cannot be reached at all still stops the run (not mistaken for an expired interaction)
    (assets / "bench_press_peak.png").unlink()
    dead = Fake({of("barbell bench press", "peak"): [gen.ApiError("HTTP 404: model not found", status=404)] * 2})
    assert run(gen, tmp_path, "--only", "bench_press", "--stateless", transport=dead)[0] == 2 and len(dead.calls) == 1


def test_stateless_never_continues_or_stores_an_interaction(gen, tmp_path):
    fake = Fake()
    code, _ = run(gen, tmp_path, "--only", "squat", "--stateless", transport=fake)
    assert code == 0 and len(fake.calls) == 3                 # the missing master, then the pair
    assert all(c["store"] is False and "previous_interaction_id" not in c for c in fake.calls)
    assert all("interaction" not in v for v in state_of(tmp_path).values())
    assert state_of(tmp_path)["squat_peak"]["mode"] == "single-turn edit"


def test_missing_master_is_generated_first_and_a_new_start_gets_a_new_peak(gen, tmp_path, capsys):
    fake = Fake()
    code, assets = run(gen, tmp_path, "--only", "curl", transport=fake)
    assert code == 0 and [text_of(c).split(".")[0].split("START position of the ")[1] for c in fake.calls] == [
        "barbell bench press", "barbell biceps curl", "barbell biceps curl"]
    assert "the style master bench_press_start.png does not exist yet" in capsys.readouterr().out
    assert not (assets / "bench_press_peak.png").exists() and images_of(fake.calls[1]) == [(assets / "bench_press_start.png").read_bytes()]
    # the start image is gone: both images of the pair are drawn again, so they stay one figure
    old_peak = (assets / "curl_peak.png").read_bytes()
    (assets / "curl_start.png").unlink()
    again = Fake()
    assert run(gen, tmp_path, "--only", "curl", transport=again)[0] == 0 and len(again.calls) == 2
    assert (assets / "curl_peak.png").read_bytes() != old_peak and images_of(again.calls[1]) == [(assets / "curl_start.png").read_bytes()]
    # an exercise that does not exist is refused before anything is sent
    with pytest.raises(SystemExit, match="unknown exercise sqat"):
        run(gen, tmp_path, "--only", "sqat,curl", transport=again)
    assert len(again.calls) == 2


def test_wrong_key_stops_the_run_at_once(gen, tmp_path, capsys):
    fake = Fake({of("barbell bench press", "start"): [gen.ApiError("HTTP 403: API key not valid", status=403)]})
    code, assets = run(gen, tmp_path, transport=fake)
    assert code == 2 and len(fake.calls) == 1
    assert "GEMINI_API_KEY" in capsys.readouterr().err
    assert json.loads((assets / "manifest.json").read_text(encoding="utf-8")) == {"files": []}


def test_no_key_no_call(gen, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(gen.nb3, "call_api", lambda *a, **k: pytest.fail("the API must not be called without a key"))
    code, assets = run(gen, tmp_path, "--only", "squat,bench_press")
    assert code == 2 and "GEMINI_API_KEY is not set" in capsys.readouterr().err and not assets.exists()


class _Ctx:
    def __init__(self, stream):
        self.stream = stream

    def __enter__(self):
        return self.stream

    def __exit__(self, *exc):
        return False


def test_key_comes_from_the_environment_only(gen, tmp_path, monkeypatch):
    seen = []

    def fake_urlopen(req, timeout=0):
        seen.append({"url": req.full_url, "headers": {k.lower(): v for k, v in req.header_items()}, "body": json.loads(req.data)})
        return _Ctx(io.BytesIO(json.dumps(response(png(seed=len(seen)), f"real-{len(seen)}")).encode()))

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
    monkeypatch.setattr(gen.nb3.urllib.request, "urlopen", fake_urlopen)
    code, assets = run(gen, tmp_path, "--only", "bench_press")
    assert code == 0 and (assets / "bench_press_start.png").exists() and (assets / "bench_press_peak.png").exists()
    for call in seen:
        assert call["url"] == "https://generativelanguage.googleapis.com/v1beta/interactions"
        assert call["headers"]["x-goog-api-key"] == "test-key-123" and call["headers"]["api-revision"] == gen.nb3.API_REVISION
        assert call["body"]["model"] == "gemini-nano-banana-3" and call["body"]["response_format"]["image_size"] == "1K"
    assert seen[1]["body"]["previous_interaction_id"] == "real-1"
    # the key is not written anywhere
    for p in tmp_path.rglob("*"):
        if p.is_file():
            assert b"test-key-123" not in p.read_bytes(), p


# what Google answers to a wrong key: HTTP 400 (not 401), the error object inside a list
INVALID_KEY_BODY = json.dumps([{"error": {
    "code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT",
    "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID", "domain": "googleapis.com"}]}}], indent=2)
NOT_A_KEY = ["ここにAPIキー", "AIza abc def", "<your-api-key>", "AIza\u200bSyAbc"]


@pytest.mark.parametrize("value", NOT_A_KEY)
def test_a_value_that_cannot_be_a_key_stops_before_any_call(gen, tmp_path, monkeypatch, capsys, value):
    # e.g. the placeholder of the instructions pasted as it is: it used to end in a traceback from http.client
    monkeypatch.setenv("GEMINI_API_KEY", value)
    monkeypatch.setattr(gen.nb3.urllib.request, "urlopen", lambda *a, **k: pytest.fail("nothing may be sent with such a value"))
    code, assets = run(gen, tmp_path, "--only", "squat,bench_press")
    out = capsys.readouterr()
    assert code == 2 and not assets.exists() and not (tmp_path / "state.json").exists()
    assert "GEMINI_API_KEY does not look like an API key" in out.err and "Traceback" not in out.err
    assert value not in out.err + out.out                # the value is never shown
    assert run(gen, tmp_path, "--dry-run")[0] == 0
    assert "GEMINI_API_KEY does not look like an API key" in capsys.readouterr().out


def test_a_key_google_rejects_stops_the_run_at_the_first_request(gen, tmp_path, monkeypatch, capsys):
    calls = []

    def refuse(req, timeout=0):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(INVALID_KEY_BODY.encode()))

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyWrongWrongWrongWrongWrongWrong0000")
    monkeypatch.setattr(gen.nb3.urllib.request, "urlopen", refuse)
    code, assets = run(gen, tmp_path)                    # all 70 images are asked for ...
    err = capsys.readouterr().err
    assert code == 2 and len(calls) == 1                 # ... and the run ends at the first answer (it used to go on through every exercise)
    assert "API key not valid" in err and "GEMINI_API_KEY" in err and "AIzaSyWrong" not in err and "Traceback" not in err
    assert [v["status"] for v in state_of(tmp_path).values()] == ["failed"]
    assert json.loads((assets / "manifest.json").read_text(encoding="utf-8")) == {"files": []}


def test_redo_draws_just_the_named_images_again(gen, tmp_path):
    assert run(gen, tmp_path, "--only", "squat,bench_press,curl", transport=Fake())[0] == 0
    assets = tmp_path / "anatomy"

    def pictures():
        return {p.name: p.read_bytes() for p in assets.glob("*.png")}

    def changed(before):
        after = pictures()
        return sorted(n for n in before if before[n] != after[n])

    # a peak image alone: one request per image, the edit of its own start image as a second turn of the interaction that drew it
    before, started = pictures(), state_of(tmp_path)["squat_start"]["interaction"]
    again = Fake()
    code, _ = run(gen, tmp_path, "--redo", "squat_peak,curl_peak.png", "--anim-format", "webp", "--anim-size", "96", transport=again)
    assert code == 0
    assert [text_of(c).split(".")[0] for c in again.calls] == ["Edit the attached image, which shows the START position of the barbell back squat",
                                                               "Edit the attached image, which shows the START position of the barbell biceps curl"]
    assert again.calls[0]["previous_interaction_id"] == started
    assert changed(before) == ["curl_peak.png", "squat_peak.png"]
    assert (assets / "anim" / "squat.webp").exists() and (assets / "anim" / "curl.webp").exists()      # the animations follow the new pictures
    # an exercise id: both images; a start image: its peak image comes along, so the pair stays one figure
    def fresh(*shots):                # pictures that differ from everything drawn so far (the plain Fake repeats its first ones)
        return Fake({of(name, kind): [response(png(seed=seed), f"int-r{seed}")] for name, kind, seed in shots})

    before, both = pictures(), fresh(("barbell biceps curl", "start", 11), ("barbell biceps curl", "peak", 12))
    assert run(gen, tmp_path, "--redo", "curl", transport=both)[0] == 0 and len(both.calls) == 2 and changed(before) == ["curl_peak.png", "curl_start.png"]
    before, pair = pictures(), fresh(("barbell back squat", "start", 13), ("barbell back squat", "peak", 14))
    assert run(gen, tmp_path, "--redo", "squat_start", transport=pair)[0] == 0 and changed(before) == ["squat_peak.png", "squat_start.png"]
    # together with --only: those exercises are completed as usual, the named image is drawn again
    (assets / "bench_press_peak.png").unlink()
    before, mixed = pictures(), fresh(("barbell bench press", "peak", 15), ("barbell biceps curl", "peak", 16))
    assert run(gen, tmp_path, "--only", "bench_press", "--redo", "curl_peak", transport=mixed)[0] == 0 and len(mixed.calls) == 2
    assert changed(before) == ["curl_peak.png"] and (assets / "bench_press_peak.png").exists()
    # nothing else is touched, and a typing mistake costs nothing
    idle = Fake()
    with pytest.raises(SystemExit, match="--redo: unknown image or exercise sqat_peak"):
        run(gen, tmp_path, "--redo", "sqat_peak", transport=idle)
    assert idle.calls == []


def test_peaks_the_model_does_not_reach_by_editing_are_drawn_as_new_pictures(gen, tmp_path):
    assert gen.RENDER_PEAK == {"deadlift", "lunge", "dips", "ab_rollout"}
    fake = Fake()
    code, assets = run(gen, tmp_path, "--only", "lunge,curl", transport=fake)
    assert code == 0 and len(fake.calls) == 5                                 # the style master, then the two exercises
    by = {text_of(c).split(".")[0]: c for c in fake.calls}
    render = next(c for c in fake.calls if "position of the dumbbell forward lunge" in text_of(c) and "START position of the dumbbell" not in text_of(c))
    assert text_of(render).startswith("Form guide image, BOTTOM")
    # one fresh request: the start picture is attached as the reference, the conversation that drew it is not continued
    assert "previous_interaction_id" not in render and [x["type"] for x in render["input"]] == ["text", "image"]
    assert base64.b64decode(render["input"][1]["data"]) == (assets / "lunge_start.png").read_bytes()
    assert "half-kneeling position" in text_of(render) and "the front knee forms a right angle (90 degrees)" in text_of(render)
    assert "the rear knee is lowered all the way until it touches the floor" in text_of(render).lower()
    assert "Edit the attached image" not in text_of(render)
    assert state_of(tmp_path)["lunge_peak"]["mode"] == "new render with the start image as reference"
    # every other exercise keeps the edit, as a second turn
    edit = by["Edit the attached image, which shows the START position of the barbell biceps curl"]
    assert edit["previous_interaction_id"] == state_of(tmp_path)["curl_start"]["interaction"]
    assert state_of(tmp_path)["curl_peak"]["mode"] == "multi-turn edit"
    assert (assets / "lunge_peak.png").exists() and (assets / "thumb" / "lunge.png").exists()


def test_a_hold_is_one_picture_drawn_from_the_style_master_and_never_animated(gen, tmp_path, capsys):
    args = ("--anim-format", "webp", "--anim-size", "96")
    fake = Fake()
    code, assets = run(gen, tmp_path, "--only", "plank,squat", *args, transport=fake)
    assert code == 0 and len(fake.calls) == 4                                 # the style master, the squat pair, the plank
    hold = fake.calls[-1]
    assert text_of(hold).startswith(of("forearm plank", "hold")) and text_of(hold).endswith(gen.STYLE_REF) and "under maximum tension" in text_of(hold)
    # like a start picture: the style master attached, a new interaction - no set-up picture it would be an edit of
    assert images_of(hold) == [(assets / "bench_press_start.png").read_bytes()] and "previous_interaction_id" not in hold
    assert state_of(tmp_path)["plank_peak"]["mode"] == "style reference"

    def listed():
        return json.loads((assets / "manifest.json").read_text(encoding="utf-8"))["files"]

    assert listed() == ["bench_press_start.png", "squat_start.png", "squat_peak.png", "plank_peak.png", "thumb/bench_press.png", "thumb/squat.png", "thumb/plank.png"]
    assert not (assets / "plank_start.png").exists() and sorted(p.name for p in (assets / "anim").iterdir()) == ["squat.webp"]
    assert "animations (webp): 1/34 pairs" in capsys.readouterr().out
    # left over from the time the plank had a set-up picture too: the picture is not listed, the animation goes
    (assets / "plank_start.png").write_bytes(png(seed=7))
    (assets / "anim" / "plank.webp").write_bytes(b"start <-> hold")
    idle = Fake()
    assert run(gen, tmp_path, "--only", "plank,squat", *args, transport=idle)[0] == 0 and idle.calls == []
    assert "plank_start.png" not in listed() and not (assets / "anim" / "plank.webp").exists() and (assets / "anim" / "squat.webp").exists()
    # --redo with the exercise id: its one picture, and still no animation
    before = (assets / "plank_peak.png").read_bytes()
    again = Fake({of("forearm plank", "hold"): [response(png(seed=21), "int-h")]})
    assert run(gen, tmp_path, "--redo", "plank", *args, transport=again)[0] == 0 and len(again.calls) == 1
    assert (assets / "plank_peak.png").read_bytes() != before and not (assets / "anim" / "plank.webp").exists()
    # a hold alone still waits for the style master
    (tmp_path / "solo").mkdir()
    solo = Fake()
    code, alone = run(gen, tmp_path / "solo", "--only", "side_plank", transport=solo)
    assert code == 0 and [text_of(c).split(".")[0] for c in solo.calls] == ["Form guide image, START position of the barbell bench press",
                                                                            "Form guide image, HOLD position of the side plank"]
    assert sorted(p.name for p in alone.glob("*.png")) == ["bench_press_start.png", "side_plank_peak.png"]


def test_the_deadlift_is_drawn_from_straight_behind_and_tall_movements_get_headroom(gen):
    by = {it.id: it for it in gen.load_items()}
    # the barbell lies level across the picture in both poses (a three-quarter view shows it running into the depth)
    assert "straight rear view" in by["deadlift_start"].prompt and "runs horizontally across the picture" in by["deadlift_start"].prompt
    front = {it.id: it for it in gen.load_items(camera="front")}
    assert "three-quarter" not in by["deadlift_start"].prompt and "front three-quarter view" in front["deadlift_start"].prompt
    assert set(gen.CAMERA) == {"front", "rear", "back"} and "front three-quarter view" in by["ab_rollout_start"].prompt
    # the start picture leaves room for what moves later - without it the model keeps the peak pose inside the old frame
    for key in ("pull_up", "shoulder_press", "deadlift", "ab_rollout"):
        assert "Framing for this exercise" in by[f"{key}_start"].prompt and "empty background" in by[f"{key}_start"].prompt, key
    # the peak prompts say how far the body moves, in words that compare the two pictures
    for key in ("lunge", "dips", "push_up", "pull_up", "shoulder_press", "hip_thrust", "deadlift", "ab_rollout", "row"):
        assert "Compared with" in by[f"{key}_peak"].prompt, key
    # ... and how deep: right angles at the bottom of the lunge and of the dip, a straight body at both ends of the other two
    assert by["lunge_peak"].prompt.count("right angle") == 2 and "elbows are bent to a right angle (90 degrees)" in by["dips_peak"].prompt
    assert "stands at full height" in by["deadlift_peak"].prompt and "knees locked" in by["deadlift_peak"].prompt
    assert "one long, almost horizontal line" in by["ab_rollout_peak"].prompt
    # a hold is described on its own - there is no other picture to compare it with
    assert "triangle of empty space between the waist and the floor" in by["side_plank_peak"].prompt
    assert "stands upright like a hammer" in by["hammer_curl_peak"].prompt and "never lying horizontally" in by["hammer_curl_peak"].prompt


def test_dry_run_calls_nothing_and_writes_nothing(gen, tmp_path, capsys):
    fake = Fake()
    code, assets = run(gen, tmp_path, "--dry-run", transport=fake)
    out = capsys.readouterr().out
    assert code == 0 and fake.calls == [] and not assets.exists() and not (tmp_path / "state.json").exists()
    assert out.count(".png") == 70 and "70 to generate, 0 already there" in out and "1K (1024x1024) 1:1 opaque PNG on #0B0D12" in out
    assert "70 images (34 exercises x start / peak, 2 holds x 1)" in out
    assert out.count("(style: bench_press_start)") == 33 + 2 and "(style master)" in out    # the other start pictures and the two holds
    assert out.count("(edit of ") == 30 and out.count("(new render, reference: ") == 4      # the four peaks of RENDER_PEAK
    code, _ = run(gen, tmp_path, "--dry-run", "--only", "squat,bench_press", transport=fake)
    out = capsys.readouterr().out
    assert code == 0 and "4 to generate" in out and out.count("  generate  ") == 4


def test_finalize_normalises_hand_made_images(gen, tmp_path):
    assets = tmp_path / "anatomy"
    assets.mkdir()
    (assets / "squat_start.png").write_bytes(png(640))                                     # wrong size
    (assets / "squat_peak.png").write_bytes(png(1024, backdrop=(0, 0, 0, 0), mode="RGBA"))    # transparent
    (assets / "curl_start.png").write_bytes(png(backdrop=(250, 250, 250)))                 # white background: not usable
    (assets / "plank_peak.png").write_bytes(b"broken")
    (assets / "not_an_exercise_start.png").write_bytes(png())
    code, _ = run(gen, tmp_path, "--finalize")
    assert code == 1                                           # the unusable files are reported
    for name in ("squat_start", "squat_peak"):
        im = Image.open(assets / f"{name}.png")
        assert im.size == (1024, 1024) and im.mode == "RGB" and im.getpixel((3, 3)) == BG
    assert json.loads((assets / "manifest.json").read_text(encoding="utf-8")) == {"files": ["squat_start.png", "squat_peak.png", "thumb/squat.png"]}
    assert (assets / "curl_start.rejected.png").exists() and (assets / "plank_peak.rejected.png").exists()
    assert not (assets / "thumb" / "curl.png").exists()


def frames_of(path) -> tuple[Image.Image, list[Image.Image], list[int]]:
    im = Image.open(io.BytesIO(Path(path).read_bytes()))      # from memory: an open GIF would lock the file on Windows
    frames, durations = [], []
    for i in range(im.n_frames):
        im.seek(i)
        im.load()
        frames.append(im.convert("RGB"))
        durations.append(im.info.get("duration"))
    return im, frames, durations


def redness(im: Image.Image, at=(0.68, 0.5)) -> float:
    """red minus green around a point that is grey in png(seed=3) and inside the red muscle in png(seed=30)"""
    x, y = round(at[0] * im.width), round(at[1] * im.height)
    box = im.crop((x - 2, y - 2, x + 3, y + 3))
    px = [box.getpixel((i, j)) for i in range(box.width) for j in range(box.height)]
    return sum(p[0] - p[1] for p in px) / len(px)


def test_finished_pairs_become_looping_animations(gen, tmp_path, capsys):
    # the squat's two pictures differ clearly: the red muscle moves
    fake = Fake({of("barbell back squat", "start"): [response(png(seed=3), "int-s")], of("barbell back squat", "peak"): [response(png(seed=30), "int-p")]})
    code, assets = run(gen, tmp_path, "--only", "squat,bench_press", "--anim-format", "both", "--anim-size", "160", transport=fake)
    assert code == 0 and len(fake.calls) == 4                       # made locally from the PNGs: no further request
    assert sorted(p.name for p in (assets / "anim").iterdir()) == ["bench_press.gif", "bench_press.webp", "squat.gif", "squat.webp"]
    assert "animations (webp + gif): 2/34 pairs" in capsys.readouterr().out
    for fmt in ("webp", "gif"):
        im, frames, durations = frames_of(assets / "anim" / f"squat.{fmt}")
        assert im.size == (160, 160) and im.n_frames == 20 and im.info.get("loop") == 0, fmt        # loops for ever
        # each pose is held, then cross-fades to the other one: 1.5 s per pose like the viewer of the app
        assert durations == [1050] + [50] * 9 + [1050] + [50] * 9 and sum(durations) == 2 * 1500, fmt
        red = [redness(f) for f in frames]
        assert red[0] < 25 and red[10] > 130, (fmt, red)             # frame 0 = start picture, frame 10 = peak picture
        assert all(a < b for a, b in zip(red[:10], red[1:11])), (fmt, red)                       # fading in ...
        assert all(a > b for a, b in zip(red[10:], red[11:])) and red[19] > red[0], (fmt, red)   # ... and back out
        assert abs(red[5] - red[15]) < 12 and 55 < red[5] < 115, (fmt, red)                      # half-way both times
        assert frames[0].getpixel((2, 2)) == pytest.approx(BG, abs=6), fmt                       # still on the sheet background
    # the app's list of pictures is not touched by them
    assert not any("anim" in f for f in json.loads((assets / "manifest.json").read_text(encoding="utf-8"))["files"])
    # a regenerated pair gets a new animation
    before, gif_before = (assets / "anim" / "squat.webp").read_bytes(), (assets / "anim" / "squat.gif").read_bytes()
    untouched = (assets / "anim" / "bench_press.gif").read_bytes()
    fake = Fake({of("barbell back squat", "peak"): [response(png(seed=12), "int-q")]})
    code, _ = run(gen, tmp_path, "--only", "squat", "--force", "--anim-format", "webp", "--anim-size", "160", transport=fake)
    assert code == 0 and len(fake.calls) == 2 and (assets / "anim" / "squat.webp").read_bytes() != before
    # ... in every format that exists, so that no file keeps showing the old picture
    assert (assets / "anim" / "squat.gif").read_bytes() != gif_before and (assets / "anim" / "bench_press.gif").read_bytes() == untouched


def test_an_animation_that_cannot_be_written_does_not_stop_the_run(gen, tmp_path, monkeypatch, capsys):
    # e.g. the old GIF is open in a viewer that locks it: the picture that has just been paid for is kept, the run goes on
    args = ("--only", "squat,bench_press", "--anim-format", "both", "--anim-size", "96")
    assert run(gen, tmp_path, *args, transport=Fake())[0] == 0
    assets = tmp_path / "anatomy"
    old_gif, old_peak = (assets / "anim" / "squat.gif").read_bytes(), (assets / "squat_peak.png").read_bytes()
    real = gen.write_animation

    def locked(key, assets_, fmt="webp", size=None):
        if (key, fmt) == ("squat", "gif"):
            raise PermissionError(13, "Permission denied")
        return real(key, assets_, fmt, size)

    monkeypatch.setattr(gen, "write_animation", locked)
    capsys.readouterr()
    fake = Fake()
    code, _ = run(gen, tmp_path, "--redo", "squat_peak,bench_press_peak", *args[2:], transport=fake)
    out = capsys.readouterr().out
    assert code == 0 and len(fake.calls) == 2 and "done: 2 generated, 0 failed" in out
    assert "anim/squat.gif: not written" in out and "--animate" in out
    assert (assets / "squat_peak.png").read_bytes() != old_peak and (assets / "anim" / "squat.gif").read_bytes() == old_gif
    assert state_of(tmp_path)["squat_peak"]["status"] == "ok"
    # once the file is free again, --animate brings it up to date
    monkeypatch.setattr(gen, "write_animation", real)
    assert run(gen, tmp_path, "--animate", *args[2:])[0] == 0 and (assets / "anim" / "squat.gif").read_bytes() != old_gif


def test_animate_needs_no_key_and_follows_the_pictures_on_disk(gen, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    fake = Fake()
    assets = tmp_path / "anatomy"
    (assets / "anim").mkdir(parents=True)
    (assets / "squat_start.png").write_bytes(png(seed=3))
    (assets / "squat_peak.png").write_bytes(png(seed=30))
    (assets / "curl_start.png").write_bytes(png(seed=5))             # half a pair: nothing to animate
    (assets / "anim" / "curl.webp").write_bytes(b"left over from an earlier pair")
    code, _ = run(gen, tmp_path, "--animate", transport=fake)        # animated WebP, 720 px unless told otherwise
    out = capsys.readouterr().out
    assert code == 0 and fake.calls == [] and "animations (webp): 1/34 pairs, 1 written" in out
    assert sorted(p.name for p in (assets / "anim").iterdir()) == ["squat.webp"]
    im, frames, _ = frames_of(assets / "anim" / "squat.webp")
    assert im.size == (720, 720) and im.n_frames == 20 and redness(frames[0]) < 25 and redness(frames[10]) > 130
    assert not (tmp_path / "state.json").exists()
    # GIF on request, smaller by default; the WebP stays
    code, _ = run(gen, tmp_path, "--animate", "--anim-format", "gif", transport=fake)
    assert code == 0 and fake.calls == [] and Image.open(assets / "anim" / "squat.gif").size == (480, 480)
    assert sorted(p.name for p in (assets / "anim").iterdir()) == ["squat.gif", "squat.webp"]
    with pytest.raises(SystemExit):
        run(gen, tmp_path, "--animate", "--anim-format", "none")
    with pytest.raises(SystemExit):
        run(gen, tmp_path, "--animate", "--anim-size", "5000")
    # --finalize (pictures added by hand) rebuilds them and drops the animation of a pair that is gone
    (assets / "squat_peak.png").unlink()
    code, _ = run(gen, tmp_path, "--finalize", "--anim-format", "both", "--anim-size", "96")
    assert code == 0 and not (assets / "anim" / "squat.webp").exists() and not (assets / "anim" / "squat.gif").exists()


def test_missing_and_outdated_animations_are_built_without_generating(gen, tmp_path, capsys):
    fake = Fake()
    assets = tmp_path / "anatomy"
    assets.mkdir()
    (assets / "squat_start.png").write_bytes(png(seed=3))
    (assets / "squat_peak.png").write_bytes(png(seed=30))
    args = ("--only", "squat", "--anim-format", "webp", "--anim-size", "96")
    code, _ = run(gen, tmp_path, *args, transport=fake)              # both pictures exist: nothing to generate
    out = capsys.readouterr().out
    anim = assets / "anim" / "squat.webp"
    assert code == 0 and fake.calls == [] and "nothing to generate" in out and "1 written" in out and anim.exists()
    stamp = anim.stat().st_mtime_ns
    code, _ = run(gen, tmp_path, *args, transport=fake)
    assert code == 0 and "0 written" in capsys.readouterr().out and anim.stat().st_mtime_ns == stamp      # up to date: left alone
    later = anim.stat().st_mtime + 60
    (assets / "squat_peak.png").write_bytes(png(seed=12))            # the picture was replaced by hand
    os.utime(assets / "squat_peak.png", (later, later))
    code, _ = run(gen, tmp_path, *args, transport=fake)
    assert code == 0 and "1 written" in capsys.readouterr().out and anim.stat().st_mtime_ns != stamp and fake.calls == []
    # without animations: none are written, the existing ones stay
    code, _ = run(gen, tmp_path, "--only", "squat", "--anim-format", "none", transport=fake)
    assert code == 0 and "animations" not in capsys.readouterr().out and anim.exists()
    code, _ = run(gen, tmp_path, "--dry-run", "--anim-format", "both", transport=fake)
    assert code == 0 and "also written as an animation (webp + gif)" in capsys.readouterr().out


def test_prompt_document_is_in_sync(gen):
    assert gen.main(["--check-prompts"]) == 0
    doc = (ROOT / "docs" / "ANATOMY_PROMPTS.md").read_text(encoding="utf-8")
    assert doc.count("```text") == 70 and "この 1 枚だけ・動きなし" in doc and "開始画像を参照に新規描画" in doc and "gemini-nano-banana-3" in doc and "--finalize" in doc and "--only squat,bench_press" in doc
    for it in gen.load_items():
        assert it.prompt in doc and f"mobile/assets/anatomy/{it.id}.png" in doc


def test_repo_anatomy_manifest_lists_only_existing_images():
    assets = ROOT / "mobile" / "assets" / "anatomy"
    files = json.loads((assets / "manifest.json").read_text(encoding="utf-8"))["files"]
    assert isinstance(files, list)
    for f in files:
        assert (assets / f).exists(), f"{f} is listed in assets/anatomy/manifest.json but missing"
