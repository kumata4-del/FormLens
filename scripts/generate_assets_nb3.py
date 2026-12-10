#!/usr/bin/env python3
"""Generate the FORMLENS artwork with Nano Banana 3 (`gemini-nano-banana-3`).

45 images, always 1K (1024 x 1024) transparent PNG:

    36 exercise icons     mobile/assets/exercises/<exercise id>.png
     6 muscle maps        mobile/assets/body_parts/<body part>.png
     3 UI images          mobile/assets/ui/app-icon.png, empty-report.png, camera-ready.png

and, derived from ui/app-icon.png, the PWA icons in mobile/assets/icons/
(icon-192.png, icon-512.png, apple-touch-icon.png, maskable-512.png).

    set GEMINI_API_KEY=...            (PowerShell: $env:GEMINI_API_KEY = "...")
    python scripts/generate_assets_nb3.py              # everything that is missing
    python scripts/generate_assets_nb3.py --dry-run    # list the 45 items, call nothing
    python scripts/generate_assets_nb3.py --retry-failed
    python scripts/generate_assets_nb3.py --only "body_parts/*" --force
    python scripts/generate_assets_nb3.py --finalize   # after adding images by hand

* The API key is read from the environment variable GEMINI_API_KEY only.
* The first image (exercises/squat.png) is the style reference: it is sent along
  with every later request so that the whole set shares one look.
* Images that already exist are skipped (--force regenerates them).
* Failures are recorded in scripts/.generate_assets_state.json; --retry-failed
  runs only those.
* mobile/assets/manifest.json lists what exists. The app shows an image only when
  it is listed there and falls back to inline SVG otherwise, so a partly
  generated set never breaks the UI.

The same prompts are written to docs/ASSET_PROMPTS.md (--write-prompts) for
generating by hand in the Gemini app / AI Studio.

Only the standard library and Pillow are used.
"""
from __future__ import annotations

import argparse
import base64
import fnmatch
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "specs" / "exercises.json"
ASSETS = ROOT / "mobile" / "assets"
STATE = ROOT / "scripts" / ".generate_assets_state.json"
PROMPTS_MD = ROOT / "docs" / "ASSET_PROMPTS.md"

MODEL = "gemini-nano-banana-3"
# Interactions API (the documented path of the model); transparency is response_format.background
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
API_REVISION = "2026-05-20"
IMAGE_SIZE = "1K"          # fixed: every asset is 1K ...
SIZE = 1024                # ... = 1024 x 1024 px
ASPECT = "1:1"
BG = (10, 14, 20)          # #0A0E14, the app background (PWA icons are opaque)

# ---------------------------------------------------------------------------
# prompts
# ---------------------------------------------------------------------------
STYLE = (
    "Style: flat vector pictogram for a dark sports-tracking app (Apple Fitness / WHOOP / Oura feel). "
    "One faceless, gender-neutral athletic figure built from smooth rounded shapes with clean, even outlines in off-white #E2E8F0. "
    "Exactly one accent colour, teal #14B8A6. No gradients, no texture, no 3D, no photo-realism. "
    "Fully transparent background (alpha channel): no backdrop, no floor, no shadow, no frame, no glow outside the subject. "
    "No text, letters, numbers, logos or watermark. "
    "Subject centred, filling about 80% of the square canvas with even padding; shapes stay readable at 48 px."
)
STYLE_REF = "Match the attached reference image exactly: same line weight, proportions of the figure, colours and level of detail."

# exercise id -> (English name, key pose, camera view)
POSES: dict[str, tuple[str, str, str]] = {
    "squat": ("Barbell back squat", "at the bottom of the squat, thighs parallel to the floor, barbell across the upper back, chest up", "side view"),
    "bulgarian_squat": ("Bulgarian split squat", "front knee bent to 90 degrees, rear foot resting on a low bench behind, a dumbbell in each hand", "side view"),
    "deadlift": ("Barbell deadlift", "barbell just off the floor at mid-shin, hips hinged, flat back, arms straight", "side view"),
    "romanian_deadlift": ("Romanian deadlift", "deep hip hinge with almost straight legs, flat back, barbell hanging just below the knees", "side view"),
    "hip_thrust": ("Barbell hip thrust", "upper back on a bench, hips fully extended so shoulders, hips and knees form a straight line, barbell across the hips", "side view"),
    "lunge": ("Lunge", "long stride, both knees bent to 90 degrees, rear knee just above the floor, torso upright, dumbbells at the sides", "side view"),
    "leg_press": ("Leg press", "seated reclined in a 45-degree leg press machine, knees bent deeply, feet on the sled plate", "side view"),
    "bench_press": ("Barbell bench press", "lying on a flat bench, barbell lowered to the chest, forearms vertical, feet on the floor", "side view"),
    "dumbbell_press": ("Dumbbell bench press", "lying on a flat bench, a dumbbell in each hand beside the chest, elbows bent, forearms vertical", "side view"),
    "push_up": ("Push-up", "low position of a push-up, body in one straight line from head to heels, elbows bent, chest near the floor", "side view"),
    "dips": ("Parallel-bar dips", "supporting the body on parallel bars, elbows bent to 90 degrees, torso leaning slightly forward, knees bent", "side view"),
    "incline_press": ("Incline bench press", "lying on a 30-degree incline bench, barbell lowered to the upper chest, forearms vertical", "side view"),
    "chest_fly": ("Dumbbell chest fly", "lying on a flat bench, arms opened wide to the sides with slightly bent elbows, a dumbbell in each hand", "front three-quarter view"),
    "chest_machine": ("Pec-deck machine fly", "seated upright in a pec-deck machine, arms closing the two handles in front of the chest", "front three-quarter view"),
    "pull_up": ("Pull-up", "hanging from a straight bar, pulled up so the chin is above the bar, elbows down and back, legs straight", "rear view"),
    "lat_pulldown": ("Lat pulldown", "seated at a lat pulldown machine, wide bar pulled down to the upper chest, slight backward lean", "rear three-quarter view"),
    "row": ("Bent-over barbell row", "torso hinged forward to about 45 degrees, flat back, barbell pulled to the lower ribs, elbows behind the body", "side view"),
    "face_pull": ("Cable face pull", "standing, pulling a rope attachment from a high cable pulley toward the face, elbows high and flared", "side view"),
    "straight_arm_pulldown": ("Straight-arm cable pulldown", "standing with a slight forward lean, arms straight, pressing a cable bar from head height down to the thighs", "side view"),
    "back_extension": ("Back extension", "on a 45-degree hyperextension bench, body in one straight line at the top, arms crossed on the chest", "side view"),
    "shoulder_press": ("Overhead press", "standing, barbell pressed overhead with arms locked out, bar over the middle of the foot", "side view"),
    "side_raise": ("Dumbbell lateral raise", "standing, both arms raised out to the sides at shoulder height forming a T, a dumbbell in each hand", "front view"),
    "front_raise": ("Dumbbell front raise", "standing, one arm raised straight forward to shoulder height holding a dumbbell, the other at the side", "side view"),
    "rear_raise": ("Bent-over rear delt raise", "torso hinged forward nearly horizontal, both arms raised out to the sides like wings, a dumbbell in each hand", "front three-quarter view"),
    "upright_row": ("Upright row", "standing, barbell pulled up along the body to chest height, elbows high above the wrists", "front view"),
    "curl": ("Barbell biceps curl", "standing upright, elbows pinned to the sides, barbell curled halfway up with forearms horizontal", "side view"),
    "triceps_pressdown": ("Triceps cable pressdown", "standing at a high cable pulley, elbows pinned to the sides, a straight bar pressed down to full arm extension", "side view"),
    "hammer_curl": ("Hammer curl", "standing upright, a dumbbell in each hand with palms facing each other, one forearm curled up", "side view"),
    "incline_curl": ("Incline dumbbell curl", "reclined on a 60-degree incline bench, arms hanging straight down behind the torso, one dumbbell curled up", "side view"),
    "overhead_triceps_extension": ("Overhead triceps extension", "standing, upper arms vertical beside the head, a single dumbbell lowered behind the head with elbows bent", "side view"),
    "lying_triceps_extension": ("Lying triceps extension (skull crusher)", "lying on a flat bench, upper arms vertical, an EZ-bar lowered toward the forehead with elbows bent", "side view"),
    "plank": ("Forearm plank", "holding a plank on forearms and toes, body in one straight line from head to heels", "side view"),
    "side_plank": ("Side plank", "holding a side plank on one forearm, body in one straight diagonal line, free hand on the hip", "front view"),
    "hanging_leg_raise": ("Hanging leg raise", "hanging from a pull-up bar with straight arms, straight legs raised forward to horizontal", "side view"),
    "ab_rollout": ("Ab wheel rollout", "kneeling, arms stretched far forward holding an ab wheel on the floor, body long and low", "side view"),
    "cable_crunch": ("Kneeling cable crunch", "kneeling under a high cable pulley, rope held beside the head, spine curled forward so the elbows approach the knees", "side view"),
}

# body part -> (view, highlighted muscles)
MUSCLES: dict[str, tuple[str, str]] = {
    "legs": ("front view", "the quadriceps, hamstrings, glutes and calves (both legs and the hips)"),
    "chest": ("front view", "the pectoral muscles (both sides of the chest)"),
    "back": ("rear view", "the latissimus dorsi, trapezius, rhomboids and spinal erectors (the whole back)"),
    "shoulders": ("front view", "the deltoids (both shoulder caps)"),
    "arms": ("front view", "the biceps, triceps and forearms (both arms)"),
    "core": ("front view", "the rectus abdominis and obliques (the abdominal wall)"),
}

UI: dict[str, tuple[str, str]] = {
    "app-icon": ("アプリアイコン（PWA アイコンの元絵）",
                 "App icon glyph for FORMLENS, an AI form-analysis training log: a bold camera-lens ring in teal #14B8A6 with an off-white "
                 "#E2E8F0 figure at the bottom of a barbell squat inside the ring, the barbell crossing the ring like a horizon. "
                 "Simple, geometric, heavy strokes, readable at 48 px. The glyph fills about 70% of the canvas."),
    "empty-report": ("空状態イラスト（レップが 0 件のセットレポート）",
                     "Empty-state illustration, 'no reps were detected': four off-white corner brackets of a camera viewfinder; a standing figure "
                     "that is only half inside the frame, cut off at one edge; in the lower right a small round badge with an exclamation mark "
                     "in amber #F59E0B (the only place amber is used). Calm and friendly, not alarming."),
    "camera-ready": ("カメラ待機イラスト（撮影開始前）",
                     "Ready-to-record illustration: on the left a smartphone standing upright on a small tripod, its lens a teal #14B8A6 ring; "
                     "dotted teal sight lines from the lens toward a full-body standing figure on the right, about three body lengths away, "
                     "the whole figure inside the camera's view; a short ground line under the figure only."),
}


@dataclass(frozen=True)
class Item:
    id: str            # "exercises/squat"
    group: str         # exercises | body_parts | ui
    title: str         # Japanese label (docs / log)
    prompt: str

    def path(self, assets: Path = ASSETS) -> Path:
        return assets / f"{self.id}.png"


def load_items(specs_path: Path = SPECS) -> list[Item]:
    """The 45 assets in generation order (the first one is the style reference)."""
    specs = json.loads(specs_path.read_text(encoding="utf-8"))
    parts = specs["body_parts"]
    order = list(parts)
    exercises = sorted(specs["exercises"].items(), key=lambda kv: (order.index(kv[1]["body_part"]), kv[1].get("order", 0)))
    missing = [k for k, _ in exercises if k not in POSES]
    if missing:
        raise SystemExit(f"POSES has no entry for: {', '.join(missing)} (add the pose to scripts/generate_assets_nb3.py)")
    items = []
    for key, spec in exercises:
        name, pose, view = POSES[key]
        items.append(Item(f"exercises/{key}", "exercises", f"{spec['name_ja']}（{parts[spec['body_part']]}）",
                          f"Exercise icon: {name}. The figure is shown {pose}. Camera: {view}. "
                          f"The equipment (bar, dumbbells, cable handle, bench or machine) is drawn in teal #14B8A6, the figure in off-white. {STYLE}"))
    for part in order:
        view, muscles = MUSCLES[part]
        items.append(Item(f"body_parts/{part}", "body_parts", f"{parts[part]}の筋肉ハイライトマップ",
                          f"Muscle map, {view}: a standing human figure in a relaxed anatomical pose, arms slightly away from the body, drawn as a "
                          f"muted slate-grey silhouette (#475569) with thin off-white lines separating the muscle groups. Only {muscles} are filled "
                          f"with solid teal #14B8A6; every other muscle stays grey. The full figure from head to feet is visible. {STYLE}"))
    for name, (title, prompt) in UI.items():
        items.append(Item(f"ui/{name}", "ui", title, f"{prompt} {STYLE}"))
    return items


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, message: str, *, status: int | None = None, retry_after: float | None = None, reason: str = ""):
        super().__init__(message)
        self.status, self.retry_after, self.reason = status, retry_after, reason

    @property
    def bad_key(self) -> bool:    # a wrong or expired key is answered with HTTP 400 / API_KEY_INVALID, not with 401
        return self.reason == "API_KEY_INVALID" or "api key not valid" in str(self).lower()

    @property
    def fatal(self) -> bool:      # wrong key / no access to the model: stop the whole run
        return self.status in (401, 403, 404) or self.bad_key

    @property
    def transient(self) -> bool:  # worth another try
        return self.status is None or self.status in (408, 409, 429) or self.status >= 500


class AssetError(Exception):
    """The model answered, but the image cannot be used (not a PNG, not transparent ...)."""


def build_payload(prompt: str, references: list[bytes] = (), model: str = MODEL) -> dict:
    """Request body: 1K, 1:1, transparent PNG; reference images first, then the text."""
    parts = [{"type": "image", "mime_type": "image/png", "data": base64.b64encode(r).decode("ascii")} for r in references]
    text = f"{prompt} {STYLE_REF}" if references else prompt
    return {
        "model": model,
        "input": [*parts, {"type": "text", "text": text}],
        "response_format": {"type": "image", "background": "transparent", "mime_type": "image/png",
                            "aspect_ratio": ASPECT, "image_size": IMAGE_SIZE},
    }


def extract_image(response: dict) -> bytes:
    """The generated image of a response: steps[type=model_output].content[type=image].data.
    Other layouts (output_image, generateContent's inlineData) are accepted too."""
    def images(node):
        if isinstance(node, dict):
            data = node.get("data")
            if isinstance(data, str) and len(data) > 64 and (node.get("type") == "image" or "mime_type" in node or "mimeType" in node):
                yield data
            for v in node.values():
                yield from images(v)
        elif isinstance(node, list):
            for v in node:
                yield from images(v)

    steps = [s for s in response.get("steps", []) if isinstance(s, dict) and s.get("type") == "model_output"]
    found = next(images(steps), None) or next(images(response), None)
    if not found:
        reason = json.dumps(response, ensure_ascii=False)[:300]
        raise AssetError(f"the response contains no image: {reason}")
    try:
        return base64.b64decode(found, validate=False)
    except Exception as e:  # noqa: BLE001
        raise AssetError(f"image data is not base64: {e}") from e


def error_details(body: str) -> tuple[str, str]:
    """(message, reason) of an API error body - {"error": {...}}, or the same inside a list."""
    try:
        err = json.loads(body)
        err = (err[0] if isinstance(err, list) else err)["error"]
        reason = next((d["reason"] for d in err.get("details") or [] if isinstance(d, dict) and isinstance(d.get("reason"), str)), "")
        return str(err["message"]), reason
    except Exception:  # noqa: BLE001
        return body[:300], ""


def key_problem(key: str) -> str | None:
    """Why this value cannot be an API key (None when it may be one). The value itself is never shown."""
    if not key:
        return "GEMINI_API_KEY is not set. Set the environment variable and run again (the key is never written to a file)."
    if not key.isascii() or not key.isprintable() or any(c in key for c in " \"'<>"):
        return ("GEMINI_API_KEY does not look like an API key: it has characters a key never contains "
                "(non-ASCII text, spaces, quotes or brackets).\n"
                "Was the placeholder of the instructions pasted instead of the key itself? Nothing was sent to the API.\n"
                "GEMINI_API_KEY の値が API キーではありません（日本語・空白・引用符などが含まれています）。"
                "Google AI Studio で発行したキーの文字列そのものを設定して、同じコマンドをもう一度実行してください。")
    return None


def read_key() -> tuple[str, str | None]:
    """(key, problem) from the environment; quotes kept by `set GEMINI_API_KEY="..."` in cmd.exe are dropped."""
    key = os.environ.get("GEMINI_API_KEY", "").strip().strip("\"'").strip()
    return key, key_problem(key)


def key_note() -> str:
    key, problem = read_key()
    return "" if not problem else " | GEMINI_API_KEY is not set" if not key else " | GEMINI_API_KEY does not look like an API key"


def stop_message(e: ApiError, model: str) -> str:
    if e.bad_key:
        return (f"stopped: {e}\n"
                "Google did not accept the value of GEMINI_API_KEY (wrong, incomplete or expired key) - this request generated nothing.\n"
                "Set the variable to the key from Google AI Studio and run the same command again.\n"
                "GEMINI_API_KEY の値が Google に拒否されました。Google AI Studio で発行したキーを設定し直して、同じコマンドをもう一度実行してください。")
    return f"stopped: {e}\n(check GEMINI_API_KEY, billing - the model has no free tier - and the model id {model})"


def call_api(payload: dict, key: str, *, endpoint: str = ENDPOINT, timeout: float = 180.0) -> dict:
    req = urllib.request.Request(endpoint, data=json.dumps(payload).encode("utf-8"), method="POST", headers={
        "x-goog-api-key": key, "Content-Type": "application/json", "Api-Revision": API_REVISION, "User-Agent": "asset-generator/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed https endpoint
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg, reason = error_details(e.read().decode("utf-8", "replace"))
        retry = e.headers.get("Retry-After") if e.headers else None
        raise ApiError(f"HTTP {e.code}: {msg}", status=e.code, reason=reason,
                       retry_after=float(retry) if retry and retry.isdigit() else None) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(f"network error: {getattr(e, 'reason', e)}") from None
    except json.JSONDecodeError as e:
        raise ApiError(f"the API did not return JSON: {e}") from None


# ---------------------------------------------------------------------------
# images
# ---------------------------------------------------------------------------
def normalise(data: bytes):
    """Any returned image -> 1024 x 1024 RGBA with a transparent background.
    Returns (image, notes). Raises AssetError when it cannot be made transparent."""
    from PIL import Image, ImageDraw

    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as e:  # noqa: BLE001
        raise AssetError(f"not an image: {e}") from e
    notes = []
    im = im.convert("RGBA")
    if im.getextrema()[3][0] == 255:
        # opaque although transparency was requested: key out a uniform backdrop from the corners
        w, h = im.size
        corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
        px = [im.getpixel(c)[:3] for c in corners]
        if max(max(abs(a - b) for a, b in zip(p, px[0])) for p in px) > 24:
            raise AssetError("the image has no transparent background (and no uniform backdrop to remove)")
        for c in corners:
            ImageDraw.floodfill(im, c, (0, 0, 0, 0), thresh=48)
        alpha = im.getchannel("A")
        if alpha.histogram()[0] < 0.05 * w * h:
            raise AssetError("the image has no transparent background")
        notes.append("backdrop removed")
    if im.width != im.height:
        side = max(im.size)
        sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        im = sq
        notes.append("padded to square")
    if im.size != (SIZE, SIZE):
        notes.append(f"resized from {im.width}px")
        im = im.resize((SIZE, SIZE), Image.LANCZOS)
    if im.getbbox() is None:
        raise AssetError("the image is empty")
    return im, notes


def save_png(im, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    im.save(tmp, "PNG", optimize=True)
    tmp.replace(path)


def compose_icons(assets: Path = ASSETS) -> list[Path]:
    """PWA icons from ui/app-icon.png (opaque, on the app background). Returns the files written."""
    from PIL import Image

    src = assets / "ui" / "app-icon.png"
    if not src.exists():
        return []
    glyph = Image.open(src).convert("RGBA")
    box = glyph.getbbox()
    if box:
        glyph = glyph.crop(box)
    out = []
    # (file, size, share of the canvas the glyph may take) - maskable keeps to the inner safe zone
    for name, size, share in (("icon-192.png", 192, 0.72), ("icon-512.png", 512, 0.72), ("apple-touch-icon.png", 180, 0.70), ("maskable-512.png", 512, 0.56)):
        canvas = Image.new("RGBA", (size, size), (*BG, 255))
        scale = size * share / max(glyph.size)
        g = glyph.resize((max(1, round(glyph.width * scale)), max(1, round(glyph.height * scale))), Image.LANCZOS)
        canvas.alpha_composite(g, ((size - g.width) // 2, (size - g.height) // 2))
        path = assets / "icons" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        canvas.convert("RGB").save(path, "PNG", optimize=True)
        out.append(path)
    return out


def write_manifest(items: list[Item], assets: Path = ASSETS) -> list[str]:
    """assets/manifest.json: the images the app may show (everything else is drawn as SVG)."""
    files = [f"{it.id}.png" for it in items if it.path(assets).exists()]
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "manifest.json").write_text(json.dumps({"files": files}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return files


# ---------------------------------------------------------------------------
# state (which items failed)
# ---------------------------------------------------------------------------
def read_state(path: Path = STATE) -> dict:
    try:
        st = json.loads(path.read_text(encoding="utf-8"))
        return st if isinstance(st.get("items"), dict) else {"items": {}}
    except (OSError, ValueError):
        return {"items": {}}


def write_state(state: dict, path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------
Transport = Callable[[dict], dict]


def select(items: list[Item], *, only: list[str], retry_failed: bool, force: bool, state: dict, assets: Path) -> tuple[list[Item], list[Item]]:
    """-> (to generate, skipped because the file exists)"""
    chosen = [it for it in items if not only or any(fnmatch.fnmatch(it.id, pat) for pat in only)]
    if retry_failed:
        failed = {k for k, v in state["items"].items() if v.get("status") == "failed"}
        chosen = [it for it in chosen if it.id in failed]
        return chosen, []
    todo = [it for it in chosen if force or not it.path(assets).exists()]
    return todo, [it for it in chosen if it not in todo]


def generate(items: list[Item], todo: list[Item], transport: Transport, *, assets: Path = ASSETS, state: dict, state_path: Path = STATE,
             model: str = MODEL, retries: int = 2, delay: float = 2.0, use_reference: bool = True,
             log: Callable[[str], None] = print, sleep: Callable[[float], None] = time.sleep) -> tuple[list[str], list[str]]:
    """Generate `todo` in the order of `items`. Returns (ok ids, failed ids)."""
    anchor = items[0]                                              # the style reference of the whole set
    group_first = {}
    for it in items:
        group_first.setdefault(it.group, it)
    todo_ids = {it.id for it in todo}
    ok, failed = [], []

    def record(it: Item, status: str, **extra):
        state["model"] = model
        state["items"][it.id] = {"status": status, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **extra}
        write_state(state, state_path)

    for n, it in enumerate([i for i in items if i.id in todo_ids], 1):
        refs = []
        if use_reference and it is not anchor:
            # the first image fixes the style; a group's first image fixes the layout of that group
            for ref in dict.fromkeys([anchor, group_first[it.group]]):
                if ref is not it and ref.path(assets).exists():
                    refs.append(ref.path(assets).read_bytes())
            if not anchor.path(assets).exists():
                failed.append(it.id)
                record(it, "failed", error=f"style reference {anchor.id}.png is missing (generate it first)")
                log(f"[{n}/{len(todo)}] {it.id}: skipped - the style reference {anchor.id}.png does not exist")
                continue
        payload = build_payload(it.prompt, refs, model)
        error = ""
        for attempt in range(1, retries + 2):
            try:
                im, notes = normalise(extract_image(transport(payload)))
                save_png(im, it.path(assets))
                ok.append(it.id)
                record(it, "ok", attempts=attempt)
                log(f"[{n}/{len(todo)}] {it.id}: ok{' (' + ', '.join(notes) + ')' if notes else ''}")
                error = ""
                break
            except ApiError as e:
                error = str(e)
                if e.fatal:
                    record(it, "failed", error=error, attempts=attempt)
                    raise
                if not e.transient or attempt > retries:
                    break
                wait = e.retry_after or delay * 2 ** attempt
                log(f"[{n}/{len(todo)}] {it.id}: {error} - retrying in {wait:.0f}s")
                sleep(wait)
            except AssetError as e:
                error = str(e)
                if attempt > retries:
                    break
                log(f"[{n}/{len(todo)}] {it.id}: {error} - trying again")
        if error:
            failed.append(it.id)
            record(it, "failed", error=error, attempts=attempt)
            log(f"[{n}/{len(todo)}] {it.id}: FAILED - {error}")
        elif delay and n < len(todo):
            sleep(delay)
    return ok, failed


def prompts_markdown(items: list[Item]) -> str:
    """docs/ASSET_PROMPTS.md: the same prompts for generating by hand."""
    groups = [("exercises", "種目アイコン（36 点）", "種目選択カード・記録画面のヘッダー"),
              ("body_parts", "筋肉ハイライトマップ（6 点）", "部位タブ・セットレポートのヘッダー横"),
              ("ui", "UI 素材（3 点）", "PWA アイコンの元絵・空状態・カメラ待機画面")]
    out = [
        "# アセット生成プロンプト一覧（Nano Banana 3）",
        "",
        "<!-- AUTO-GENERATED by `python scripts/generate_assets_nb3.py --write-prompts` - do not edit by hand. -->",
        "",
        f"FORMLENS のアートワーク {len(items)} 点（種目 36 + 部位 6 + UI 3）のプロンプトです。",
        "`scripts/generate_assets_nb3.py` が API に送るものと同じ内容なので、Gemini アプリや AI Studio で手動生成するときにそのまま使えます。",
        "",
        "## 一括生成（推奨）",
        "",
        "```",
        "set GEMINI_API_KEY=...                         （PowerShell: $env:GEMINI_API_KEY = \"...\"）",
        "python scripts/generate_assets_nb3.py --dry-run   # 生成対象の確認（API は呼びません）",
        "python scripts/generate_assets_nb3.py             # 未生成のものだけ生成",
        "python scripts/generate_assets_nb3.py --retry-failed",
        "```",
        "",
        f"- モデル: `{MODEL}`（Interactions API）／出力: **{IMAGE_SIZE}（{SIZE}×{SIZE}）・{ASPECT}・透過 PNG 固定**",
        f"- 1 枚目（`{items[0].id}.png`）をスタイル参照画像として以降すべてのリクエストに添付し、線の太さ・配色・人物の比率を揃えます。",
        "- 生成済みのファイルはスキップ（`--force` で再生成）、失敗分は `--retry-failed` でそれだけを再実行します。",
        "- Nano Banana 3 は有料枠のみ（1K 画像 1 枚あたり約 $0.034、45 枚で約 $1.5。料金は変わることがあります）。",
        "",
        "## 手動で生成する場合",
        "",
        f"1. 最初に `{items[0].id}`（スクワット）を生成し、気に入った 1 枚を **スタイル参照画像** として決めます。",
        "2. 2 枚目以降は、その画像を添付して各プロンプトの末尾に次の一文を足します。",
        f"   > {STYLE_REF}",
        f"3. 設定は **{ASPECT}・{IMAGE_SIZE}・背景透過（transparent）・PNG**。下表の「保存先」のファイル名で保存します。",
        "4. 最後に次を実行すると、サイズ・透過の正規化、PWA アイコンの合成、`mobile/assets/manifest.json` の更新をまとめて行います（API キー不要）。",
        "",
        "   ```",
        "   python scripts/generate_assets_nb3.py --finalize",
        "   ```",
        "",
        "画像が 1 枚も無くても、一部だけでもアプリは崩れません（`manifest.json` に載っていない画像はインライン SVG で描画されます）。",
        "",
        "## 共通スタイル",
        "",
        "すべてのプロンプトの末尾に含まれています。",
        "",
        f"> {STYLE}",
        "",
        "配色: ライン `#E2E8F0` ／ アクセント `#14B8A6` ／ 注意 `#F59E0B`（空状態イラストのみ）／ アプリ背景 `#0A0E14`（PWA アイコンの下地）。",
        "",
    ]
    for group, title, where in groups:
        mine = [it for it in items if it.group == group]
        out += [f"## {title}", "", f"使用箇所: {where}", ""]
        for it in mine:
            out += [f"### `{it.id}` — {it.title}", "", f"保存先: `mobile/assets/{it.id}.png`", "", "```text", it.prompt, "```", ""]
    out += [
        "## PWA アイコン（自動合成）",
        "",
        "`ui/app-icon.png` から、アプリ背景色 `#0A0E14` の上に合成して次のファイルを作ります（`manifest.json` と `<head>` にリンク済み）。",
        "",
        "| ファイル | サイズ | 用途 |",
        "| --- | --- | --- |",
        "| `mobile/assets/icons/icon-192.png` | 192×192 | manifest / favicon |",
        "| `mobile/assets/icons/icon-512.png` | 512×512 | manifest / favicon |",
        "| `mobile/assets/icons/apple-touch-icon.png` | 180×180 | iOS ホーム画面 |",
        "| `mobile/assets/icons/maskable-512.png` | 512×512 | Android マスカブル（セーフゾーン内に縮小） |",
        "",
    ]
    return "\n".join(out)


def main(argv: list[str] | None = None, transport: Transport | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate the FORMLENS artwork (45 transparent 1K PNGs) with Nano Banana 3.")
    ap.add_argument("--dry-run", action="store_true", help="list what would be generated; no API call, nothing written")
    ap.add_argument("--only", action="append", default=[], metavar="PATTERN", help='ids to generate, e.g. "exercises/squat" or "body_parts/*" (repeatable)')
    ap.add_argument("--force", action="store_true", help="regenerate images that already exist")
    ap.add_argument("--retry-failed", action="store_true", help="only the items that failed in the previous run")
    ap.add_argument("--retries", type=int, default=2, help="extra attempts per image (default 2)")
    ap.add_argument("--delay", type=float, default=2.0, help="pause between requests in seconds (default 2)")
    ap.add_argument("--model", default=os.environ.get("FORMLENS_IMAGE_MODEL", MODEL), help=f"model id (default {MODEL})")
    ap.add_argument("--no-reference", action="store_true", help="do not attach the first image as the style reference")
    ap.add_argument("--finalize", action="store_true", help="no generation: normalise the images on disk, compose the PWA icons, rewrite the manifest")
    ap.add_argument("--write-prompts", action="store_true", help=f"write {PROMPTS_MD.relative_to(ROOT).as_posix()} and exit")
    ap.add_argument("--check-prompts", action="store_true", help="exit 1 when docs/ASSET_PROMPTS.md is out of date")
    ap.add_argument("--assets", type=Path, default=ASSETS, help="output directory (default mobile/assets)")
    ap.add_argument("--state", type=Path, default=STATE, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):      # a console that cannot print Japanese must not stop the run
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    items = load_items()
    assets: Path = args.assets

    if args.write_prompts or args.check_prompts:
        text = prompts_markdown(items)
        if args.check_prompts:
            current = PROMPTS_MD.read_text(encoding="utf-8").replace("\r\n", "\n") if PROMPTS_MD.exists() else ""
            if current != text:
                print(f"{PROMPTS_MD.relative_to(ROOT).as_posix()} is out of date: run python scripts/generate_assets_nb3.py --write-prompts")
                return 1
            print("prompts up to date")
            return 0
        PROMPTS_MD.parent.mkdir(parents=True, exist_ok=True)
        PROMPTS_MD.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {PROMPTS_MD.relative_to(ROOT).as_posix()} ({len(items)} prompts)")
        return 0

    if args.finalize:
        bad = 0
        for it in items:
            p = it.path(assets)
            if not p.exists():
                continue
            try:
                im, notes = normalise(p.read_bytes())
                if notes:
                    save_png(im, p)
                    print(f"{it.id}: {', '.join(notes)}")
            except AssetError as e:
                bad += 1
                print(f"{it.id}: UNUSABLE - {e} (left out of the manifest)")
                p.rename(p.with_suffix(".rejected.png"))
        icons = compose_icons(assets)
        files = write_manifest(items, assets)
        print(f"manifest: {len(files)}/{len(items)} images" + (f", PWA icons: {len(icons)}" if icons else ", PWA icons unchanged (no ui/app-icon.png)"))
        return 1 if bad else 0

    state = read_state(args.state)
    todo, skipped = select(items, only=args.only, retry_failed=args.retry_failed, force=args.force, state=state, assets=assets)

    if args.dry_run:
        todo_ids = {it.id for it in todo}
        print(f"model {args.model} | {IMAGE_SIZE} ({SIZE}x{SIZE}) {ASPECT} transparent PNG | {len(items)} assets")
        for it in items:
            mark = "generate" if it.id in todo_ids else "exists  " if it.path(assets).exists() else "-       "
            ref = "" if it is items[0] or args.no_reference else f"  (ref: {items[0].id})"
            print(f"  {mark}  {it.id + '.png':46s} {it.title}{ref}")
        print(f"{len(todo)} to generate, {len(skipped)} already there" + key_note())
        return 0

    if not todo:
        print("nothing to generate" + (" (no failed items recorded)" if args.retry_failed else f" ({len(skipped)} images already exist; use --force to regenerate)"))
        files = write_manifest(items, assets)
        compose_icons(assets)
        print(f"manifest: {len(files)}/{len(items)} images")
        return 0

    if transport is None:
        key, problem = read_key()
        if problem:                       # before anything is sent: no request, no traceback, the value is not shown
            print(problem, file=sys.stderr)
            return 2

        def transport(payload: dict) -> dict:
            return call_api(payload, key)

    print(f"generating {len(todo)} image(s) with {args.model} ({IMAGE_SIZE}, transparent PNG); {len(skipped)} already there")
    try:
        ok, failed = generate(items, todo, transport, assets=assets, state=state, state_path=args.state, model=args.model,
                              retries=max(0, args.retries), delay=max(0.0, args.delay), use_reference=not args.no_reference)
    except ApiError as e:
        print(stop_message(e, args.model), file=sys.stderr)
        write_manifest(items, assets)
        return 2
    icons = compose_icons(assets)
    files = write_manifest(items, assets)
    print(f"done: {len(ok)} generated, {len(failed)} failed, manifest {len(files)}/{len(items)}" + (f", {len(icons)} PWA icons composed" if icons else ""))
    if failed:
        print("failed: " + ", ".join(failed) + "\nrun again with --retry-failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
