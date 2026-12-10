"""Local web UI (FastAPI + a single HTML page).

    python -m formlens serve            # http://127.0.0.1:8000
"""
from __future__ import annotations

import math
import os
import re
import shutil
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

import anyio
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from ..exercises import REGISTRY, list_exercises

RUNS = Path(os.environ.get("FORMLENS_RUNS", Path.cwd() / "runs"))
STATIC = Path(__file__).parent / "static"
# anatomy form-guide pictures made by scripts/generate_anatomy_nb3.py (the folder the mobile PWA uses too)
ANATOMY = Path(os.environ.get("FORMLENS_ANATOMY", Path(__file__).resolve().parents[2] / "mobile" / "assets" / "anatomy"))
ALLOWED = {"hud.mp4", "report.html", "report.pdf", "analysis.json"}
ALLOWED_SEGMENTS = frozenset({"shank", "thigh", "trunk", "upper_arm", "forearm"})
MAX_UPLOAD_BYTES = int(os.environ.get("FORMLENS_MAX_UPLOAD_MB", "500")) * 1024 * 1024
UPLOAD_CHUNK_SIZE = 1 << 20
MAX_PENDING_JOBS = int(os.environ.get("FORMLENS_MAX_PENDING_JOBS", "8"))
MAX_JOBS_RETAINED = int(os.environ.get("FORMLENS_MAX_JOBS", "50"))
JOB_TTL_S = float(os.environ.get("FORMLENS_JOB_TTL_S", "21600"))
REPORT_CSP = (
    "default-src 'self' 'unsafe-inline' data:; "
    "script-src 'none'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"
)

app = FastAPI(title="FormLens", docs_url=None, redoc_url=None)
_pool = ThreadPoolExecutor(max_workers=1)
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def _set(job_id: str, **kw) -> None:
    with _lock:
        if job_id in _jobs:
            _jobs[job_id].update(kw)


def _prune_jobs_locked(now: float, *, keep_id: Optional[str] = None) -> list[str]:
    stale: list[str] = []
    finished: list[tuple[float, str]] = []
    for jid, j in list(_jobs.items()):
        if jid == keep_id or j.get("status") not in ("done", "error"):
            continue
        created = float(j.get("created_at", now))
        if now - created > JOB_TTL_S:
            stale.append(jid)
        else:
            finished.append((created, jid))
    if len(finished) > MAX_JOBS_RETAINED:
        finished.sort()
        stale.extend(jid for _, jid in finished[:len(finished) - MAX_JOBS_RETAINED])
    for jid in stale:
        _jobs.pop(jid, None)
    return stale


def _cleanup_job_dirs(job_ids: list[str]) -> None:
    for jid in job_ids:
        shutil.rmtree(RUNS / jid, ignore_errors=True)


def _safe_error_message(exc: Exception) -> str:
    if isinstance(exc, OSError):
        if "cannot open video" in str(exc).lower():
            return "動画ファイルを開けませんでした"
        return "動画ファイルの処理中にエラーが発生しました"
    if isinstance(exc, ValueError):
        raw = str(exc).strip()
        if "video contains no frames" in raw.lower():
            return "動画にフレームが含まれていません"
        if "人物をほとんど検出できませんでした" in raw:
            return raw
        if raw and len(raw) <= 120 and not re.search(r"([A-Za-z]:\\|/(?:tmp|var|home|usr|etc|Users)/|\n)", raw):
            return raw
        return "入力データの解析に失敗しました"
    return "解析中にエラーが発生しました"


def _work(job_id: str, video: Optional[str], params: dict) -> None:
    from .. import synthetic
    from ..pipeline import run

    out = RUNS / job_id
    try:
        _set(job_id, status="running", message="pose")
        prog = lambda p, m: _set(job_id, progress=round(p, 3), message=m)
        if params.get("demo"):
            sc, seq, render = synthetic.make(params["demo"])
            paths = run(seq=seq, frames=lambda: (render(i) for i in range(seq.T)), out_dir=str(out),
                        exercise=params["exercise"], height_cm=params["height_cm"] or sc.height_cm,
                        set_number=params["set_number"], pdf=params["pdf"], ghost=params["ghost"],
                        progress=prog)
        else:
            paths = run(video=video, out_dir=str(out), exercise=params["exercise"],
                        height_cm=params["height_cm"], reference=params["reference"],
                        set_number=params["set_number"], pdf=params["pdf"], ghost=params["ghost"],
                        progress=prog, cache_pose=False)
        res = paths["result"]
        files = {k: f"/files/{job_id}/{Path(v).name}" for k, v in paths.items()
                 if k in ("video", "html", "pdf", "json") and v}
        _set(job_id, status="done", progress=1.0, message="done", files=files,
             result=res.to_dict(), elapsed_s=paths.get("elapsed_s"))
    except (ValueError, IOError) as e:
        traceback.print_exc()
        msg = _safe_error_message(e)
        _set(job_id, status="error", message=msg, error=msg)
    except Exception:  # mask unexpected internal errors from UI
        traceback.print_exc()
        msg = "解析中にエラーが発生しました"
        _set(job_id, status="error", message=msg, error=msg)
    finally:
        if video:
            try:
                Path(video).unlink(missing_ok=True)
            except OSError:
                pass
        with _lock:
            stale_ids = _prune_jobs_locked(time.time(), keep_id=job_id)
        _cleanup_job_dirs(stale_ids)


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/api/exercises")
def exercises() -> list:
    return list_exercises()


def _anatomy_names() -> list[str]:
    """Every picture the exercise guide may ask for (nothing else under ANATOMY is served).
    An isometric exercise has one picture, its hold: nothing moves, so there is no start picture."""
    return [name for key, ex in REGISTRY.items()
            for name in (*(() if ex.mode == "isometric" else (f"{key}_start.png",)), f"{key}_peak.png", f"thumb/{key}.png")]


@app.get("/api/anatomy")
def anatomy() -> dict:
    """The form-guide pictures that have been generated so far."""
    return {"files": sorted(name for name in _anatomy_names() if (ANATOMY / name).is_file())}


@app.get("/assets/anatomy/{name:path}")
def anatomy_file(name: str):
    if name not in _anatomy_names():
        raise HTTPException(404)
    path = ANATOMY / name
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/png",
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=3600"})


@app.post("/api/analyze")
async def analyze(file: Optional[UploadFile] = File(None), exercise: str = Form("auto"),
                  height_cm: Optional[float] = Form(None), ref_segment: str = Form(""),
                  ref_cm: Optional[float] = Form(None), set_number: int = Form(1),
                  pdf: bool = Form(True), ghost: bool = Form(True), demo: str = Form("")) -> dict:
    ex = (exercise or "auto").strip() or "auto"
    if ex != "auto" and ex not in REGISTRY:
        raise HTTPException(400, "不明な種目です")

    demo_key = (demo or "").strip()
    if demo_key:
        from .. import synthetic
        if demo_key not in synthetic.scenarios():
            raise HTTPException(400, "不明なデモシナリオです")
    elif file is None or not file.filename:
        raise HTTPException(400, "動画ファイルを選択してください")

    if height_cm is not None and (not math.isfinite(height_cm) or not (50.0 <= height_cm <= 260.0)):
        raise HTTPException(400, "身長は 50〜260 cm の範囲で指定してください")

    seg = (ref_segment or "").strip()
    if seg and seg not in ALLOWED_SEGMENTS:
        raise HTTPException(400, "基準長の部位が不正です")
    if ref_cm is not None and (not math.isfinite(ref_cm) or not (5.0 <= ref_cm <= 250.0)):
        raise HTTPException(400, "基準長の実測長は 5〜250 cm の範囲で指定してください")
    if bool(seg) != (ref_cm is not None):
        raise HTTPException(400, "基準長の部位と実測長は両方指定してください")

    now = time.time()
    with _lock:
        stale_ids = _prune_jobs_locked(now)
        pending = sum(1 for j in _jobs.values() if j.get("status") in ("queued", "running"))
        if pending >= MAX_PENDING_JOBS:
            raise HTTPException(429, "解析キューがいっぱいです。しばらく待ってから再試行してください")
    if stale_ids:
        await anyio.to_thread.run_sync(_cleanup_job_dirs, stale_ids)

    job_id = uuid.uuid4().hex[:12]
    out = RUNS / job_id
    video: Optional[str] = None
    registered = False
    try:
        await anyio.to_thread.run_sync(lambda: out.mkdir(parents=True, exist_ok=True))
        if not demo_key:
            assert file is not None and file.filename
            name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(file.filename).name) or "input.mp4"
            video_path = out / f"input_{name}"
            video = str(video_path)
            total = 0
            fh = await anyio.to_thread.run_sync(open, video_path, "wb")
            try:
                while True:
                    chunk = await file.read(UPLOAD_CHUNK_SIZE)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES:
                        raise HTTPException(413, "動画ファイルが大きすぎます")
                    await anyio.to_thread.run_sync(fh.write, chunk)
            finally:
                await anyio.to_thread.run_sync(fh.close)
                await file.close()

        reference = f"{seg}:{ref_cm}" if seg and ref_cm is not None else None
        params = {"exercise": ex, "height_cm": height_cm,
                  "reference": reference, "set_number": max(1, set_number), "pdf": pdf,
                  "ghost": ghost, "demo": demo_key}
        with _lock:
            pending = sum(1 for j in _jobs.values() if j.get("status") in ("queued", "running"))
            if pending >= MAX_PENDING_JOBS:
                raise HTTPException(429, "解析キューがいっぱいです。しばらく待ってから再試行してください")
            _jobs[job_id] = {
                "id": job_id,
                "status": "queued",
                "progress": 0.0,
                "message": "queued",
                "created_at": time.time(),
            }
            registered = True
        _pool.submit(_work, job_id, video, params)
    except Exception:
        if registered:
            with _lock:
                _jobs.pop(job_id, None)
        await anyio.to_thread.run_sync(shutil.rmtree, out, True)
        raise
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def job(job_id: str) -> dict:
    with _lock:
        if job_id not in _jobs:
            raise HTTPException(404, "job not found")
        return dict(_jobs[job_id])


@app.get("/files/{job_id}/{name}")
def files(job_id: str, name: str):
    if not re.fullmatch(r"[0-9a-f]{12}", job_id) or name not in ALLOWED:
        raise HTTPException(404)
    path = RUNS / job_id / name
    if not path.exists():
        raise HTTPException(404)
    headers = {"X-Content-Type-Options": "nosniff"}
    if name == "report.html":
        headers["Content-Security-Policy"] = REPORT_CSP
    return FileResponse(path, headers=headers)
