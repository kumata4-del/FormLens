"""One-call pipeline: video (or PoseSequence) -> HUD MP4 + HTML/PDF report + JSON."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Iterable, Optional

from .analysis import AnalysisResult, analyze_sequence, analyze_video
from .core.calibrator import ReferenceLength
from .core.landmarks import PoseSequence
from .render.hud_renderer import HUDRenderer, iter_video_frames
from .render.report_generator import generate_report, key_frame_captures

ProgressFn = Optional[Callable[[float, str], None]]


def run(video: str | None = None, out_dir: str = "output", exercise: str = "auto",
        height_cm: float | None = None, reference: ReferenceLength | str | None = None,
        set_number: int = 1, seq: PoseSequence | None = None,
        frames: Iterable | Callable[[], Iterable] | None = None, render_video: bool = True,
        report: bool = True, pdf: bool = True, ghost: bool = True, model: str = "heavy",
        progress: ProgressFn = None, cache_pose: bool = True) -> dict:
    """Analyse a set and write all deliverables into ``out_dir``.

    Either ``video`` (path) or ``seq`` (+ optional ``frames``) must be given.
    Returns a dict of output paths plus the AnalysisResult under "result".
    """
    t0 = time.time()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    if isinstance(reference, str) and reference:
        reference = ReferenceLength.parse(reference)
    prog = progress or (lambda p, m: None)

    if seq is None:
        if not video:
            raise ValueError("video or seq is required")
        res: AnalysisResult = analyze_video(
            video, exercise, height_cm, reference or None, set_number, model,
            progress=lambda p, m: prog(p * 0.6, m),
            pose_cache=str(out / "pose.npz") if cache_pose else None)
    else:
        res = analyze_sequence(seq, exercise, height_cm, reference or None, set_number)
    prog(0.62, "analysis done")
    res.save_json(out / "analysis.json")
    paths = {"result": res, "json": str(out / "analysis.json"), "video": None,
             "html": None, "pdf": None}

    captures, meta = key_frame_captures(res)
    shots: dict = {}
    if render_video:
        if frames is None and video:
            src = iter_video_frames(video)
        elif callable(frames):
            src = frames()
        else:
            src = frames
        if src is not None:
            r = HUDRenderer(res, ghost=ghost).render(
                src, out / "hud.mp4", audio_src=video, capture=captures,
                progress=lambda p, m: prog(0.62 + 0.3 * p, m))
            paths["video"] = r["path"]
            paths["encoder"] = r["encoder"]
            shots = r["captures"]
    elif captures and (frames is not None or video):
        shots = _grab_frames(res, video, frames, captures, ghost)
    shots.update(meta)
    if report:
        prog(0.93, "report")
        rep = generate_report(res, out, shots, pdf=pdf,
                              video_name=Path(video).name if video else res.seq.meta.get("source", ""),
                              links={"video": Path(paths["video"]).name if paths["video"] else None,
                                     "json": "analysis.json"})
        paths.update(html=rep["html"], pdf=rep["pdf"], pdf_engine=rep["pdf_engine"])
    paths["elapsed_s"] = round(time.time() - t0, 1)
    prog(1.0, "done")
    return paths


def _grab_frames(res, video, frames, wanted: dict, ghost: bool) -> dict:
    import cv2

    hud = HUDRenderer(res, ghost=ghost)
    src = iter_video_frames(video) if (frames is None and video) else (frames() if callable(frames) else frames)
    shots = {}
    last = max(wanted)
    for t, fr in enumerate(src):
        if t in wanted:
            ok, buf = cv2.imencode(".jpg", hud.draw(fr.copy(), t), [cv2.IMWRITE_JPEG_QUALITY, 85])
            if ok:
                shots[wanted[t]] = buf.tobytes()
        if t >= last:
            break
    return shots
