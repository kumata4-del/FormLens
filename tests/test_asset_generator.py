"""scripts/generate_assets_nb3.py: the 45-item prompt table, the request it sends
(1K transparent PNG, style reference), image normalisation, skip / retry logic and
the asset manifest the app reads. The API is replaced by a fake transport - no key,
no network."""
from __future__ import annotations

import base64
import importlib.util
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "generate_assets_nb3.py"


@pytest.fixture(scope="module")
def gen():
    spec = importlib.util.spec_from_file_location("generate_assets_nb3", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def png(size=1024, *, backdrop=None, mode="RGBA", shape=(0.25, 0.25, 0.75, 0.75)) -> bytes:
    im = Image.new(mode, (size, size) if isinstance(size, int) else size, backdrop if backdrop is not None else (0, 0, 0, 0))
    w, h = im.size
    ImageDraw.Draw(im).ellipse([shape[0] * w, shape[1] * h, shape[2] * w, shape[3] * h], fill=(20, 184, 166, 255) if mode == "RGBA" else (20, 184, 166))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def response(data: bytes) -> dict:
    """the documented Interactions layout"""
    return {"id": "x", "steps": [{"type": "thought", "content": []},
                                 {"type": "model_output", "content": [{"type": "image", "mime_type": "image/png", "data": base64.b64encode(data).decode()}]}]}


def text_of(payload: dict) -> str:
    return payload["input"][-1]["text"]


class Fake:
    """transport: answers with an image; `plan(prompt_fragment)` -> list of outcomes consumed per call"""

    def __init__(self, gen, plans=None):
        self.gen, self.plans, self.calls = gen, plans or {}, []

    def __call__(self, payload):
        self.calls.append(payload)
        for fragment, outcomes in self.plans.items():
            if fragment in text_of(payload) and outcomes:
                out = outcomes.pop(0)
                if isinstance(out, Exception):
                    raise out
                return out
        return response(png())


def run(gen, tmp_path, *argv, transport=None):
    assets = tmp_path / "assets"
    return gen.main(["--assets", str(assets), "--state", str(tmp_path / "state.json"), "--delay", "0", *argv], transport=transport), assets


# ---------------------------------------------------------------------------
def test_items_cover_every_exercise_body_part_and_ui_image(gen):
    items = gen.load_items()
    specs = json.loads((ROOT / "specs" / "exercises.json").read_text(encoding="utf-8"))
    ids = [it.id for it in items]
    assert len(items) == 45 and len(set(ids)) == 45
    assert [i for i in ids if i.startswith("exercises/")] == ids[:36]
    assert {i.split("/")[1] for i in ids[:36]} == set(specs["exercises"]) == set(gen.POSES)
    assert ids[36:42] == [f"body_parts/{p}" for p in specs["body_parts"]]
    assert ids[42:] == ["ui/app-icon", "ui/empty-report", "ui/camera-ready"]
    assert ids[0] == "exercises/squat"                       # the style reference
    for it in items:
        assert "#14B8A6" in it.prompt and "transparent background" in it.prompt.lower() and "No text" in it.prompt, it.id
        assert it.path(Path("a")).as_posix() == f"a/{it.id}.png"
    assert "rear view" in next(it for it in items if it.id == "body_parts/back").prompt
    assert "#F59E0B" in next(it for it in items if it.id == "ui/empty-report").prompt


def test_request_is_1k_transparent_png_with_the_reference_first(gen):
    assert gen.MODEL == "gemini-nano-banana-3" and gen.SIZE == 1024
    p = gen.build_payload("a prompt")
    assert p == {"model": "gemini-nano-banana-3", "input": [{"type": "text", "text": "a prompt"}],
                 "response_format": {"type": "image", "background": "transparent", "mime_type": "image/png", "aspect_ratio": "1:1", "image_size": "1K"}}
    ref = png(64)
    q = gen.build_payload("a prompt", [ref], model="other")
    assert q["model"] == "other" and [x["type"] for x in q["input"]] == ["image", "text"]
    assert base64.b64decode(q["input"][0]["data"]) == ref and q["input"][0]["mime_type"] == "image/png"
    assert q["input"][1]["text"] == f"a prompt {gen.STYLE_REF}"


def test_extract_image_from_the_known_response_layouts(gen):
    data = png(32)
    assert gen.extract_image(response(data)) == data
    assert gen.extract_image({"output_image": {"mime_type": "image/png", "data": base64.b64encode(data).decode()}}) == data
    legacy = {"candidates": [{"content": {"parts": [{"text": "here"}, {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(data).decode()}}]}}]}
    assert gen.extract_image(legacy) == data
    with pytest.raises(gen.AssetError):
        gen.extract_image({"steps": [{"type": "model_output", "content": [{"type": "text", "text": "I cannot draw that"}]}]})


def test_normalise_forces_1024_rgba_transparent(gen):
    im, notes = gen.normalise(png())
    assert im.size == (1024, 1024) and im.mode == "RGBA" and notes == []
    im, notes = gen.normalise(png(512))
    assert im.size == (1024, 1024) and notes == ["resized from 512px"]
    im, notes = gen.normalise(png((800, 400)))
    assert im.size == (1024, 1024) and notes[0] == "padded to square" and im.getpixel((512, 40))[3] == 0
    # opaque although transparency was requested: a uniform backdrop is removed
    im, notes = gen.normalise(png(1024, backdrop=(255, 255, 255), mode="RGB"))
    assert "backdrop removed" in notes and im.getpixel((5, 5))[3] == 0 and im.getpixel((512, 512)) == (20, 184, 166, 255)
    noisy = Image.effect_noise((256, 256), 90).convert("RGB")
    buf = io.BytesIO()
    noisy.save(buf, "PNG")
    with pytest.raises(gen.AssetError):
        gen.normalise(buf.getvalue())
    with pytest.raises(gen.AssetError):
        gen.normalise(b"not a png")
    with pytest.raises(gen.AssetError):                      # fully transparent = nothing was drawn
        gen.normalise(_blank())


def _blank() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (1024, 1024), (0, 0, 0, 0)).save(buf, "PNG")
    return buf.getvalue()


def test_full_run_skip_existing_and_retry_failed(gen, tmp_path):
    fake = Fake(gen, {
        "Barbell deadlift": [gen.ApiError("HTTP 400: blocked", status=400)],                       # not transient: fails at once
        "Forearm plank": [response(b"junk")] * 3,                                                   # unusable three times (1 + 2 retries)
        "Push-up": [gen.ApiError("HTTP 503: overloaded", status=503), response(png(512))],           # transient: second attempt works
    })
    code, assets = run(gen, tmp_path, transport=fake)
    assert code == 1
    made = sorted(p.relative_to(assets).as_posix() for p in assets.rglob("*.png") if p.parent.name != "icons")
    assert len(made) == 43 and "exercises/deadlift.png" not in made and "exercises/plank.png" not in made
    assert len(fake.calls) == 45 + 2 + 1
    for p in assets.rglob("*.png"):
        if p.parent.name != "icons":
            im = Image.open(p)
            assert im.size == (1024, 1024) and im.mode == "RGBA" and im.getpixel((0, 0))[3] == 0, p
    # the first request has no reference; every later one carries the first image (body parts and UI also their group's first)
    assert [x["type"] for x in fake.calls[0]["input"]] == ["text"] and "Barbell back squat" in text_of(fake.calls[0])
    squat = (assets / "exercises" / "squat.png").read_bytes()
    for call in fake.calls[1:]:
        kinds = [x["type"] for x in call["input"]]
        assert kinds[0] == "image" and kinds[-1] == "text" and base64.b64decode(call["input"][0]["data"]) == squat
        assert text_of(call).endswith(gen.STYLE_REF)
    chest = next(c for c in fake.calls if "the pectoral muscles" in text_of(c))
    assert len(chest["input"]) == 3 and base64.b64decode(chest["input"][1]["data"]) == (assets / "body_parts" / "legs.png").read_bytes()

    manifest = json.loads((assets / "manifest.json").read_text(encoding="utf-8"))
    assert sorted(manifest["files"]) == made
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    failed = {k: v for k, v in state["items"].items() if v["status"] == "failed"}
    assert set(failed) == {"exercises/deadlift", "exercises/plank"} and "blocked" in failed["exercises/deadlift"]["error"]
    assert state["items"]["exercises/push_up"] == {"status": "ok", "at": state["items"]["exercises/push_up"]["at"], "attempts": 2}
    assert state["model"] == "gemini-nano-banana-3"

    # PWA icons composed from ui/app-icon.png: opaque, on the app background
    for name, size in (("icon-192.png", 192), ("icon-512.png", 512), ("apple-touch-icon.png", 180), ("maskable-512.png", 512)):
        icon = Image.open(assets / "icons" / name)
        assert icon.size == (size, size) and icon.mode == "RGB" and icon.getpixel((2, 2)) == (10, 14, 20), name
        assert icon.getpixel((size // 2, size // 2)) == (20, 184, 166)

    # --retry-failed: only the two failures, nothing else
    again = Fake(gen)
    code, _ = run(gen, tmp_path, "--retry-failed", transport=again)
    assert code == 0 and sorted(text_of(c).split(".")[0] for c in again.calls) == ["Exercise icon: Barbell deadlift", "Exercise icon: Forearm plank"]
    assert len(json.loads((assets / "manifest.json").read_text(encoding="utf-8"))["files"]) == 45
    # everything exists now: nothing is requested
    idle = Fake(gen)
    assert run(gen, tmp_path, transport=idle)[0] == 0 and idle.calls == []
    assert run(gen, tmp_path, "--retry-failed", transport=idle)[0] == 0 and idle.calls == []
    # --force with a filter regenerates just those
    some = Fake(gen)
    assert run(gen, tmp_path, "--force", "--only", "ui/*", transport=some)[0] == 0 and len(some.calls) == 3


def test_missing_images_are_generated_on_the_next_plain_run(gen, tmp_path):
    first = Fake(gen)
    assert run(gen, tmp_path, "--only", "exercises/squat", "--only", "body_parts/legs", transport=first)[0] == 0 and len(first.calls) == 2
    second = Fake(gen)
    code, assets = run(gen, tmp_path, "--only", "body_parts/*", transport=second)
    assert code == 0 and len(second.calls) == 5              # legs is already there
    assert not (assets / "icons").exists()                     # no app icon yet: the PWA icons are left alone


def test_later_images_wait_for_the_style_reference(gen, tmp_path):
    fake = Fake(gen)
    code, assets = run(gen, tmp_path, "--only", "exercises/lunge", transport=fake)
    assert code == 1 and fake.calls == [] and not (assets / "exercises" / "lunge.png").exists()
    code, _ = run(gen, tmp_path, "--only", "exercises/lunge", "--no-reference", transport=fake)
    assert code == 0 and [x["type"] for x in fake.calls[0]["input"]] == ["text"]


def test_wrong_key_stops_the_run_at_once(gen, tmp_path, capsys):
    fake = Fake(gen, {"Barbell back squat": [gen.ApiError("HTTP 403: API key not valid", status=403)]})
    code, assets = run(gen, tmp_path, transport=fake)
    assert code == 2 and len(fake.calls) == 1
    assert "GEMINI_API_KEY" in capsys.readouterr().err
    assert json.loads((assets / "manifest.json").read_text(encoding="utf-8")) == {"files": []}


def test_no_key_no_call(gen, tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(gen, "call_api", lambda *a, **k: pytest.fail("the API must not be called without a key"))
    code, assets = run(gen, tmp_path)
    assert code == 2 and "GEMINI_API_KEY is not set" in capsys.readouterr().err and not assets.exists()


def test_key_comes_from_the_environment_only(gen, tmp_path, monkeypatch):
    seen = {}

    def fake_urlopen(req, timeout=0):
        seen["url"], seen["headers"], seen["body"] = req.full_url, {k.lower(): v for k, v in req.header_items()}, json.loads(req.data)
        return io.BytesIO(json.dumps(response(png())).encode())

    monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
    monkeypatch.setattr(gen.urllib.request, "urlopen", lambda req, timeout=0: _Ctx(fake_urlopen(req, timeout)))
    code, assets = run(gen, tmp_path, "--only", "exercises/squat")
    assert code == 0 and (assets / "exercises" / "squat.png").exists()
    assert seen["url"] == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert seen["headers"]["x-goog-api-key"] == "test-key-123" and seen["headers"]["api-revision"] == gen.API_REVISION
    assert seen["body"]["model"] == "gemini-nano-banana-3" and seen["body"]["response_format"]["image_size"] == "1K"
    # the key is not written anywhere
    for p in tmp_path.rglob("*"):
        if p.is_file():
            assert b"test-key-123" not in p.read_bytes(), p


class _Ctx:
    def __init__(self, stream):
        self.stream = stream

    def __enter__(self):
        return self.stream

    def __exit__(self, *exc):
        return False


# what Google answers to a wrong key: HTTP 400 (not 401), the error object inside a list
INVALID_KEY_BODY = json.dumps([{"error": {
    "code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT",
    "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID", "domain": "googleapis.com"}]}}], indent=2)
NOT_A_KEY = ["ここにAPIキー", "AIza abc def", "<your-api-key>", "AIza\u200bSyAbc"]


@pytest.mark.parametrize("value", NOT_A_KEY)
def test_a_value_that_cannot_be_a_key_stops_before_any_call(gen, tmp_path, monkeypatch, capsys, value):
    # e.g. the placeholder of the instructions pasted as it is: it used to end in a traceback from http.client
    monkeypatch.setenv("GEMINI_API_KEY", value)
    monkeypatch.setattr(gen.urllib.request, "urlopen", lambda *a, **k: pytest.fail("nothing may be sent with such a value"))
    code, assets = run(gen, tmp_path, "--only", "exercises/squat")
    out = capsys.readouterr()
    assert code == 2 and not assets.exists() and not (tmp_path / "state.json").exists()
    assert "GEMINI_API_KEY does not look like an API key" in out.err and "Traceback" not in out.err
    assert value not in out.err + out.out                # the value is never shown
    assert run(gen, tmp_path, "--dry-run")[0] == 0
    assert "GEMINI_API_KEY does not look like an API key" in capsys.readouterr().out


def test_quotes_and_blanks_around_the_key_are_dropped(gen, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", ' "test-key-123" ')      # cmd.exe keeps the quotes of  set GEMINI_API_KEY="..."
    assert gen.read_key() == ("test-key-123", None) and gen.key_note() == ""
    monkeypatch.setenv("GEMINI_API_KEY", "  ")
    assert gen.read_key()[0] == "" and "is not set" in gen.read_key()[1] and gen.key_note() == " | GEMINI_API_KEY is not set"


def test_error_bodies_are_read_in_both_layouts(gen):
    assert gen.error_details(INVALID_KEY_BODY) == ("API key not valid. Please pass a valid API key.", "API_KEY_INVALID")
    assert gen.error_details('{"error": {"message": "quota", "status": "RESOURCE_EXHAUSTED"}}') == ("quota", "")
    assert gen.error_details("<html>bad gateway</html>") == ("<html>bad gateway</html>", "")
    expired = gen.ApiError("HTTP 400: API key expired. Please renew the API key.", status=400, reason="API_KEY_INVALID")
    assert expired.bad_key and expired.fatal and not expired.transient
    other = gen.ApiError("HTTP 400: Invalid value at 'input'", status=400)
    assert not other.bad_key and not other.fatal and not other.transient


def test_a_key_google_rejects_stops_the_run_at_the_first_request(gen, tmp_path, monkeypatch, capsys):
    calls = []

    def refuse(req, timeout=0):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(INVALID_KEY_BODY.encode()))

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyWrongWrongWrongWrongWrongWrong0000")
    monkeypatch.setattr(gen.urllib.request, "urlopen", refuse)
    code, assets = run(gen, tmp_path)                    # every image is asked for ...
    err = capsys.readouterr().err
    assert code == 2 and len(calls) == 1                 # ... and the run ends at the first answer
    assert "API key not valid" in err and "GEMINI_API_KEY" in err and "AIzaSyWrong" not in err and "Traceback" not in err
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))["items"]
    assert [v["status"] for v in state.values()] == ["failed"]
    assert json.loads((assets / "manifest.json").read_text(encoding="utf-8")) == {"files": []}


def test_dry_run_calls_nothing_and_writes_nothing(gen, tmp_path, capsys):
    fake = Fake(gen)
    code, assets = run(gen, tmp_path, "--dry-run", transport=fake)
    out = capsys.readouterr().out
    assert code == 0 and fake.calls == [] and not assets.exists() and not (tmp_path / "state.json").exists()
    assert out.count(".png") == 45 and "45 to generate, 0 already there" in out and "1K (1024x1024) 1:1 transparent PNG" in out


def test_finalize_normalises_hand_made_images(gen, tmp_path):
    assets = tmp_path / "assets"
    (assets / "exercises").mkdir(parents=True)
    (assets / "ui").mkdir()
    (assets / "exercises" / "squat.png").write_bytes(png(640, backdrop=(255, 255, 255), mode="RGB"))   # wrong size, white backdrop
    (assets / "ui" / "app-icon.png").write_bytes(png())
    (assets / "ui" / "camera-ready.png").write_bytes(b"broken")
    (assets / "exercises" / "not_an_exercise.png").write_bytes(png())
    code, _ = run(gen, tmp_path, "--finalize")
    assert code == 1                                           # one unusable file is reported
    im = Image.open(assets / "exercises" / "squat.png")
    assert im.size == (1024, 1024) and im.mode == "RGBA" and im.getpixel((3, 3))[3] == 0
    assert json.loads((assets / "manifest.json").read_text(encoding="utf-8")) == {"files": ["exercises/squat.png", "ui/app-icon.png"]}
    assert (assets / "icons" / "icon-512.png").exists() and (assets / "ui" / "camera-ready.rejected.png").exists()


def test_prompt_document_is_in_sync(gen):
    assert gen.main(["--check-prompts"]) == 0
    doc = (ROOT / "docs" / "ASSET_PROMPTS.md").read_text(encoding="utf-8")
    assert doc.count("### `") == 45 and "gemini-nano-banana-3" in doc and "--finalize" in doc
    for it in gen.load_items():
        assert it.prompt in doc and f"mobile/assets/{it.id}.png" in doc


def test_repo_manifest_lists_only_existing_images():
    assets = ROOT / "mobile" / "assets"
    files = json.loads((assets / "manifest.json").read_text(encoding="utf-8"))["files"]
    assert isinstance(files, list)
    for f in files:
        assert (assets / f).exists(), f"{f} is listed in assets/manifest.json but missing"
    art = (ROOT / "mobile" / "js" / "ui" / "art.js").read_text(encoding="utf-8")
    assert "manifest.json" in art and "pictogramSVG" in art and "bodyMapSVG" in art and "uiSVG" in art
