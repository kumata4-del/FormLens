"""HUD overlay video renderer (OpenCV drawing + FFmpeg H.264 encoding).

Layers per frame
    ghost skeleton (white, athlete-proportional ideal)  ->  status-coloured
    skeleton (teal / amber / magenta)  ->  orange strobe trail of the bar /
    wrist  ->  lumbar contour samples  ->  header, left data panel, right
    status panel and the bottom chart recorder.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Iterable, Optional

import cv2
import numpy as np

from ..core.landmarks import SKELETON

# BGR
TEAL = (180, 205, 0)
AMBER = (0, 176, 255)
MAGENTA = (200, 40, 255)
ORANGE = (0, 140, 255)
WHITE = (255, 255, 255)
GREY = (150, 150, 150)
DIM = (95, 95, 95)
PANEL = (18, 18, 22)
STATUS_COLOR = {"good": TEAL, "warn": AMBER, "bad": MAGENTA, "": TEAL}
SEVERITY = {"": 0, "good": 1, "warn": 2, "bad": 3}
PHASE_COLOR = {"ECC": (255, 190, 70), "CON": TEAL, "BTM": WHITE, "PEAK": WHITE,
               "HOLD": GREY, "SETUP": DIM, "END": DIM}
PHASE_LABEL = {"BTM": "BOTTOM", "PEAK": "TOP"}
FONT = cv2.FONT_HERSHEY_SIMPLEX
FONT_B = cv2.FONT_HERSHEY_DUPLEX


def find_ffmpeg() -> Optional[str]:
    env = os.environ.get("FORMLENS_FFMPEG")
    if env and Path(env).exists():
        return env
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg  # type: ignore
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def iter_video_frames(path) -> Iterable[np.ndarray]:
    cap = cv2.VideoCapture(str(path))
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            yield frame
    finally:
        cap.release()


class _Writer:
    """FFmpeg rawvideo pipe -> H.264 MP4 (falls back to OpenCV mp4v)."""

    def __init__(self, path: Path, W: int, H: int, fps: float, audio_src: Optional[str] = None):
        self.path = Path(path)
        self.proc = None
        self.cv = None
        self._stderr_file = None
        self._failed = False
        ff = find_ffmpeg()
        if ff:
            cmd = [ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
                   "-s", f"{W}x{H}", "-r", f"{fps:.6f}", "-i", "-"]
            if audio_src and Path(audio_src).exists():
                cmd += ["-i", str(audio_src), "-map", "0:v:0", "-map", "1:a:0?", "-c:a", "aac",
                        "-shortest"]
            cmd += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(self.path)]
            self._stderr_file = tempfile.TemporaryFile(mode="w+b")
            try:
                self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=self._stderr_file)
            except Exception:
                self._stderr_file.close()
                self._stderr_file = None
                raise
            self.encoder = "ffmpeg/libx264"
        else:
            self.cv = cv2.VideoWriter(str(self.path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (W, H))
            self.encoder = "opencv/mp4v"

    def _read_stderr(self) -> str:
        if self._stderr_file is None:
            return ""
        try:
            self._stderr_file.flush()
            self._stderr_file.seek(0)
            return self._stderr_file.read().decode(errors="ignore")
        except Exception:
            return ""

    def write(self, frame: np.ndarray) -> None:
        if self.proc:
            try:
                self.proc.stdin.write(memoryview(np.ascontiguousarray(frame)))
            except (BrokenPipeError, OSError) as exc:
                self._failed = True
                if self.proc.poll() is None:
                    try:
                        self.proc.wait(timeout=5)
                    except Exception:
                        pass
                err = self._read_stderr()
                raise RuntimeError(f"ffmpeg failed: {err[-800:] or exc}") from exc
        else:
            self.cv.write(frame)

    def close(self) -> None:
        if self.proc:
            try:
                if self.proc.stdin and not self.proc.stdin.closed:
                    try:
                        self.proc.stdin.close()
                    except (BrokenPipeError, OSError):
                        pass
                rc = self.proc.wait()
                if rc != 0 and not self._failed:
                    err = self._read_stderr()
                    raise RuntimeError(f"ffmpeg failed: {err[-800:]}")
            finally:
                if self._stderr_file is not None:
                    try:
                        self._stderr_file.close()
                    except Exception:
                        pass
                    self._stderr_file = None
                self.proc = None
        elif self.cv:
            self.cv.release()
            self.cv = None


def _blend_rect(img, x0, y0, x1, y1, color=PANEL, alpha=0.62):
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1, y1 = min(img.shape[1], int(x1)), min(img.shape[0], int(y1))
    if x1 <= x0 or y1 <= y0:
        return
    roi = img[y0:y1, x0:x1]
    over = np.empty_like(roi)
    over[:] = color
    cv2.addWeighted(over, alpha, roi, 1 - alpha, 0, dst=roi)


def _text(img, s, org, scale, color=WHITE, thick=1, font=FONT, anchor="l", outline=True):
    (w, h), _ = cv2.getTextSize(s, font, scale, thick)
    x, y = org
    if anchor == "r":
        x -= w
    elif anchor == "c":
        x -= w // 2
    if outline:
        cv2.putText(img, s, (int(x), int(y)), font, scale, (0, 0, 0), thick + 2, cv2.LINE_AA)
    cv2.putText(img, s, (int(x), int(y)), font, scale, color, thick, cv2.LINE_AA)
    return w, h


def _fmt_time(sec: float) -> str:
    m = int(sec // 60)
    return f"{m:02d}:{sec - 60 * m:04.1f}"


class HUDRenderer:
    def __init__(self, result, ghost: bool = True, strobe_s: float = 2.5, max_metrics: int = 6):
        self.r = result
        self.ghost_on = ghost
        self.strobe_s = strobe_s
        seq = result.seq
        self.W, self.H = seq.width, seq.height
        self.u = min(self.W, self.H) / 720.0
        self.hud_metrics = [m for m in result.metrics if m.hud][:max_metrics]
        self.metric_segments = [(m.key, set(m.segments)) for m in result.metrics if m.segments]
        land = self.W >= self.H
        self.header_h = int(max(46, 70 * self.u))
        self.chart_h = int(self.H * (0.2 if land else 0.13))
        self.pad = int(10 * self.u) + 4
        self._chart = self._build_chart()
        # pre-sorted skeleton edges (far side drawn first)
        ctx = result.ctx
        frontal = ctx.view in ("front", "back")
        self._skeleton_order = [
            (a, b, seg, side is not None and side != ctx.side and not frontal)
            for a, b, seg, side in sorted(
                SKELETON, key=lambda e: 0 if (e[3] and e[3] != ctx.side and not frontal) else 1
            )
        ]
        # precomputed per-frame live_bad mask (0.3 s trailing window, stride 3)
        T = result.T
        any_bad = np.zeros(T, dtype=bool)
        for m in result.metrics:
            st = result.status.get(m.key)
            if st is not None:
                any_bad |= (st == "bad")
        live_bad = np.zeros(T, dtype=bool)
        if T > 0 and any_bad.any():
            win = int(0.3 * result.fps)
            for k in range(0, win, 3):
                if k == 0:
                    live_bad |= any_bad
                else:
                    if k < T:
                        live_bad[k:] |= any_bad[:-k]
                    if any_bad[0]:
                        live_bad[:min(k, T)] = True
        self._live_bad = live_bad
        # summary text needs
        self.unit_scores = {u.index: u.score for u in result.units}
        self.n_units = len(result.units)
        self.has_lumbar = "low_back" in result.ctx.series and np.isfinite(
            result.ctx.series["low_back"]).any()
        self._mode = self._build_mode_label()

    # ------------------------------------------------------------------
    def render(self, frames: Iterable[np.ndarray], out_path, audio_src: Optional[str] = None,
               capture: Optional[dict] = None, progress: Optional[Callable] = None) -> dict:
        """Render the HUD for every frame and encode to MP4.
        capture: {frame_index: name} -> returns {name: jpeg bytes}."""
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        writer = _Writer(out_path, self.W, self.H, self.r.fps, audio_src)
        shots = {}
        T = self.r.T
        try:
            for t, frame in enumerate(frames):
                if t >= T:
                    break
                if frame.shape[1] != self.W or frame.shape[0] != self.H:
                    frame = cv2.resize(frame, (self.W, self.H))
                img = self.draw(frame.copy(), t)
                writer.write(img)
                if capture and t in capture:
                    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    if ok:
                        shots[capture[t]] = buf.tobytes()
                if progress and t % 15 == 0:
                    progress(t / max(T, 1), f"render {t}/{T}")
        finally:
            writer.close()
        return {"path": str(out_path), "encoder": writer.encoder, "captures": shots}

    # ------------------------------------------------------------------
    def draw(self, img: np.ndarray, t: int) -> np.ndarray:
        r = self.r
        if self.ghost_on:
            self._draw_ghost(img, t)
        self._draw_skeleton(img, t)
        if not r.is_isometric:
            self._draw_strobe(img, t)
        if self.has_lumbar:
            self._draw_lumbar(img, t)
        self._draw_header(img, t)
        self._draw_mode(img)
        self._draw_left(img, t)
        self._draw_right(img, t)
        self._draw_chart(img, t)
        return img

    # ---- body layers ----------------------------------------------------
    def _draw_ghost(self, img, t):
        lines = self.r.ghost_lines(t)
        if not lines:
            return
        th = max(2, int(4 * self.u))
        pad = th + 4
        valid_lines = []
        valid_joints = []
        xs, ys = [], []
        for p, q in lines:
            pf = np.isfinite(p).all()
            qf = np.isfinite(q).all()
            if pf and qf:
                pi = (int(p[0]), int(p[1]))
                qi = (int(q[0]), int(q[1]))
                valid_lines.append((pi, qi))
                valid_joints.append(qi)
                xs.extend((pi[0], qi[0]))
                ys.extend((pi[1], qi[1]))
            elif qf:
                qi = (int(q[0]), int(q[1]))
                valid_joints.append(qi)
                xs.append(qi[0])
                ys.append(qi[1])
        if not xs:
            return
        H, W = img.shape[:2]
        x0 = max(0, min(xs) - pad)
        y0 = max(0, min(ys) - pad)
        x1 = min(W, max(xs) + pad + 1)
        y1 = min(H, max(ys) + pad + 1)
        if x1 <= x0 or y1 <= y0:
            return
        roi = img[y0:y1, x0:x1]
        over = roi.copy()
        for (px, py), (qx, qy) in valid_lines:
            cv2.line(over, (px - x0, py - y0), (qx - x0, qy - y0), WHITE, th, cv2.LINE_AA)
        for qx, qy in valid_joints:
            cv2.circle(over, (qx - x0, qy - y0), th + 1, WHITE, -1, cv2.LINE_AA)
        cv2.addWeighted(over, 0.5, roi, 0.5, 0, dst=roi)

    def _segment_status(self, t) -> dict:
        st = {}
        for key, segs in self.metric_segments:
            s = self.r.status[key][t] or ""
            for seg in segs:
                if SEVERITY[s] > SEVERITY.get(st.get(seg, ""), 0):
                    st[seg] = s
        return st

    def _draw_skeleton(self, img, t):
        xy = self.r.seq.xy[t]
        st = self._segment_status(t)
        th = max(2, int(5 * self.u))
        for a, b, seg, far in self._skeleton_order:
            p, q = xy[a], xy[b]
            if not (np.isfinite(p).all() and np.isfinite(q).all()):
                continue
            col = STATUS_COLOR.get(st.get(seg, ""), TEAL)
            if far:
                col = tuple(int(c * 0.5) for c in col)
            cv2.line(img, tuple(np.int32(p)), tuple(np.int32(q)), col,
                     th - 2 if far else th, cv2.LINE_AA)
        for i in (11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28):
            p = xy[i]
            if np.isfinite(p).all():
                cv2.circle(img, tuple(np.int32(p)), th, WHITE, -1, cv2.LINE_AA)
                cv2.circle(img, tuple(np.int32(p)), th, (40, 40, 40), 1, cv2.LINE_AA)

    def _draw_strobe(self, img, t):
        for tr in self.r.strobe_tracks:
            self._draw_trail(img, t, tr)

    def _draw_trail(self, img, t, tr):
        n = int(self.strobe_s * self.r.fps)
        step = max(1, int(self.r.fps / 15))
        idx = list(range(max(0, t - n), t + 1, step))
        rad = max(2, int(4 * self.u))
        for k, i in enumerate(idx):
            p = tr[i]
            if not np.isfinite(p).all():
                continue
            a = 0.25 + 0.75 * (k + 1) / len(idx)
            col = tuple(int(c * a) for c in ORANGE)
            cv2.circle(img, tuple(np.int32(p)), rad, col, -1, cv2.LINE_AA)
        p = tr[t]
        if np.isfinite(p).all():
            cv2.circle(img, tuple(np.int32(p)), rad + 3, ORANGE, 2, cv2.LINE_AA)

    def _draw_lumbar(self, img, t):
        pts = self.r.ctx.lumbar_points(t)
        if pts is None:
            return
        s = self.r.status.get("low_back")
        col = STATUS_COLOR.get(s[t] if s is not None else "", TEAL)
        for p in pts:
            cv2.circle(img, tuple(np.int32(p)), max(2, int(3 * self.u)), col, -1, cv2.LINE_AA)

    # ---- panels -----------------------------------------------------
    def _current_unit(self, t) -> int:
        done = [u for u in self.r.units if u.end <= t]
        return len(done)

    def _draw_header(self, img, t):
        r, u = self.r, self.u
        H = self.header_h
        _blend_rect(img, 0, 0, self.W, H, alpha=0.7)
        cv2.line(img, (0, H), (self.W, H), TEAL, max(1, int(2 * u)))
        pad = self.pad
        big, small = 0.62 * u + 0.1, 0.42 * u + 0.08
        title = r.variant.label or r.exercise.name
        _text(img, title, (pad, int(H * 0.45)), big, WHITE, max(1, int(1.6 * u)), FONT_B)
        phase = str(r.phase[t])
        pc = PHASE_COLOR.get(phase, GREY)
        label = PHASE_LABEL.get(phase, phase)
        (pw, ph), _ = cv2.getTextSize(label, FONT_B, small, 1)
        x, y = pad, int(H * 0.62)
        cv2.rectangle(img, (x, y), (x + pw + 12, y + ph + 10), pc, -1, cv2.LINE_AA)
        cv2.putText(img, label, (x + 6, y + ph + 4), FONT_B, small, (20, 20, 20), 1, cv2.LINE_AA)
        if r.is_isometric:
            val = f"HOLD {r.hold_time(t):5.1f}s"
        else:
            v = r.speed[t]
            val = f"{v:4.2f} m/s" if np.isfinite(v) else "-- m/s"
        _text(img, val, (x + pw + 24, y + ph + 4), small * 1.15, ORANGE, max(1, int(1.4 * u)), FONT_B)
        # right block
        done = self._current_unit(t)
        word = "SEG" if r.is_isometric else "REP"
        cur = min(done + (0 if done == self.n_units else 1), self.n_units) if self.n_units else 0
        _text(img, f"{word} {cur} / {self.n_units}", (self.W - pad, int(H * 0.45)), big, WHITE,
              max(1, int(1.6 * u)), FONT_B, "r")
        _text(img, f"SET {r.set_number}   {_fmt_time(t / r.fps)}", (self.W - pad, int(H * 0.85)),
              small, GREY, 1, FONT, "r")

    def _build_mode_label(self):
        """Small camera-mode label under the header, e.g. 「正面モード（一部項目省略）」.
        Shown when the view is not a plain side view or items are skipped.
        Japanese needs a TrueType font (Pillow); without one an ASCII label is used."""
        s = self.r.summary
        view, skipped = s.get("view", self.r.ctx.view), bool(s.get("skipped"))
        if view == "side" and not skipped:
            return None
        text = s.get("view_mode") or view
        px = int(max(13, 17 * self.u))
        try:
            from PIL import Image, ImageDraw, ImageFont

            from .report_generator import _find_font
            fp = _find_font()
            if not fp:
                raise OSError("no CJK font")
            font = ImageFont.truetype(fp, px)
            l, t_, r_, b = font.getbbox(text)
            w, h = r_ - l + 2 * px // 2, b - t_ + px // 2
            im = Image.new("L", (w, h), 0)
            ImageDraw.Draw(im).text((px // 2 - l, px // 4 - t_), text, font=font, fill=255)
            return {"alpha": np.asarray(im, np.float32) / 255.0, "w": w, "h": h}
        except Exception:
            en = {"side": "SIDE", "oblique": "OBLIQUE", "front": "FRONT", "back": "BACK"}.get(view, view)
            return {"text": f"{en} VIEW" + (" (SOME ITEMS SKIPPED)" if skipped else "")}

    def _draw_mode(self, img):
        m = self._mode
        if not m:
            return
        # directly under the metric list (where the skipped items would have been)
        y0 = self.header_h + self.pad
        if self.hud_metrics:
            y0 += (int(34 * self.u) + 8) * len(self.hud_metrics) + int(12 * self.u) + max(3, int(5 * self.u))
        if "alpha" in m:
            w, h = min(m["w"], self.W - 4), m["h"]
            x0 = self.pad
            if y0 + h >= self.H:
                return
            _blend_rect(img, x0, y0, x0 + w, y0 + h, alpha=0.6)
            a = m["alpha"][:, :w, None]
            roi = img[y0:y0 + h, x0:x0 + w].astype(np.float32)
            col = np.array(AMBER if self.r.summary.get("skipped") else GREY, np.float32)
            img[y0:y0 + h, x0:x0 + w] = (roi * (1 - a) + col * a).astype(np.uint8)
        else:
            _text(img, m["text"], (self.pad, y0 + int(16 * self.u) + 4), 0.38 * self.u + 0.08,
                  AMBER if self.r.summary.get("skipped") else GREY, 1, FONT, "l")

    def _draw_left(self, img, t):
        u = self.u
        if not self.hud_metrics:
            return
        row_h = int(34 * u) + 8
        w = int(max(150, 210 * u))
        x0, y0 = self.pad, self.header_h + self.pad
        h = row_h * len(self.hud_metrics) + int(12 * u)
        _blend_rect(img, x0, y0, x0 + w, y0 + h)
        cv2.line(img, (x0, y0), (x0, y0 + h), TEAL, max(2, int(3 * u)))
        for i, m in enumerate(self.hud_metrics):
            y = y0 + int(8 * u) + row_h * i + int(row_h * 0.65)
            v = self.r.ctx.series[m.key][t]
            s = self.r.status[m.key][t] or ""
            col = STATUS_COLOR[s] if s else WHITE
            _text(img, m.label, (x0 + int(12 * u), y), 0.4 * u + 0.08, GREY, 1)
            sv = "--" if not np.isfinite(v) else m.fmt.format(v)
            deg = m.unit == "°" and sv != "--"
            if m.unit not in ("°", "") and sv != "--":
                sv += " " + m.unit
            xr = x0 + w - int(28 * u) - (int(7 * u) if deg else 0)
            _text(img, sv, (xr, y), 0.5 * u + 0.1, col, max(1, int(1.4 * u)), FONT_B, "r")
            if deg:  # Hershey fonts have no degree sign -> draw one
                cv2.circle(img, (xr + int(5 * u), y - int(12 * u)), max(2, int(3 * u)), col,
                           max(1, int(1.4 * u)), cv2.LINE_AA)
            if s:
                cv2.circle(img, (x0 + w - int(14 * u), y - int(6 * u)), max(3, int(5 * u)), col, -1,
                           cv2.LINE_AA)

    def _draw_right(self, img, t):
        r, u = self.r, self.u
        w = int(max(150, 200 * u))
        x1 = self.W - self.pad
        x0 = x1 - w
        y0 = self.header_h + self.pad
        done = [x for x in r.units if x.end <= t]
        last = done[-1] if done else None
        live_bad = bool(self._live_bad[t]) if 0 <= t < len(self._live_bad) else False
        good = (last.score >= 80 if last else True) and not live_bad
        if not r.is_isometric and r.phase[t] in ("ECC", "CON", "BTM", "PEAK"):
            good = not live_bad
        badge, bcol = ("GOOD FORM", TEAL) if good else ("CHECK FORM", MAGENTA)
        n_list = min(len(done), 6)
        h = int(110 * u) + int(22 * u) * ((n_list + 1) // 2) + 10
        _blend_rect(img, x0, y0, x1, y0 + h)
        cv2.rectangle(img, (x0, y0), (x1, y0 + int(40 * u)), bcol, -1)
        _text(img, badge, ((x0 + x1) // 2, y0 + int(28 * u)), 0.6 * u + 0.1, (20, 20, 20),
              max(1, int(1.6 * u)), FONT_B, "c", outline=False)
        score = "--" if last is None else f"{last.score:.0f}"
        lbl = "SCORE" if not r.is_isometric else "SEG SCORE"
        _text(img, lbl, (x0 + int(12 * u), y0 + int(66 * u)), 0.4 * u + 0.08, GREY)
        sc_col = WHITE if last is None else (TEAL if last.score >= 80 else AMBER if last.score >= 60 else MAGENTA)
        _text(img, score, (x1 - int(12 * u), y0 + int(92 * u)), 1.2 * u + 0.2, sc_col,
              max(2, int(2.2 * u)), FONT_B, "r")
        for i, x in enumerate(done[-6:]):
            col = TEAL if x.score >= 80 else AMBER if x.score >= 60 else MAGENTA
            cx = x0 + int(12 * u) + (i % 2) * (w // 2)
            cy = y0 + int(118 * u) + (i // 2) * int(22 * u)
            _text(img, f"{'S' if r.is_isometric else 'R'}{x.index} {x.score:.0f}", (cx, cy),
                  0.42 * u + 0.08, col, 1)

    # ---- chart recorder ---------------------------------------------
    def _chart_series(self):
        r = self.r
        if r.is_isometric:
            key = r.metrics[0].key
            m = r.metrics[0]
            return r.ctx.series[key], f"{m.label} (deg)", m.good
        return r.speed, "VELOCITY (m/s)", None

    def _build_chart(self):
        r = self.r
        x0, x1 = self.pad, self.W - self.pad
        y1 = self.H - self.pad
        y0 = y1 - self.chart_h
        w, h = x1 - x0, y1 - y0
        y_series, label, band = self._chart_series()
        y = np.asarray(y_series, float)
        fin = y[np.isfinite(y)]
        if fin.size == 0:
            fin = np.array([0.0, 1.0])
        lo = min(0.0, float(np.percentile(fin, 1))) if not r.is_isometric else float(fin.min()) - 3
        hi = float(np.percentile(fin, 99.5)) * 1.15 if not r.is_isometric else float(fin.max()) + 3
        if band:
            if band[0] is not None:
                lo = min(lo, band[0] - 3)
            if band[1] is not None:
                hi = max(hi, band[1] + 3)
        if hi - lo < 1e-6:
            hi = lo + 1
        top, bot = int(22 * self.u) + 6, 6
        T = r.T
        xs = (np.arange(T) / max(T - 1, 1) * (w - 1)).astype(np.int32)
        ys = (h - bot - (np.nan_to_num(y, nan=lo) - lo) / (hi - lo) * (h - top - bot)).astype(np.int32)
        static = np.zeros((h, w, 3), np.uint8)
        static[:] = PANEL
        for k in range(1, 4):
            gy = top + (h - top - bot) * k // 4
            cv2.line(static, (0, gy), (w, gy), (50, 50, 55), 1)
        if band:
            b0 = band[0] if band[0] is not None else lo
            b1 = band[1] if band[1] is not None else hi
            yb0 = int(h - bot - (b0 - lo) / (hi - lo) * (h - top - bot))
            yb1 = int(h - bot - (b1 - lo) / (hi - lo) * (h - top - bot))
            cv2.rectangle(static, (0, yb1), (w, yb0), (40, 60, 40), -1)
        if r.is_isometric and r.ctx.hold is not None and r.ctx.hold.found:
            for wdw in r.ctx.hold.windows:
                xa = xs[min(wdw.start, T - 1)]
                cv2.line(static, (xa, top), (xa, h), (70, 70, 75), 1)
        pts = np.stack([xs, ys], 1)
        thick = max(1, int(2 * self.u))
        cv2.polylines(static, [pts.reshape(-1, 1, 2)], False, DIM, thick, cv2.LINE_AA)
        _text(static, label, (8, int(16 * self.u) + 4), 0.38 * self.u + 0.08, GREY)
        _text(static, f"{hi:.1f}", (w - 6, int(16 * self.u) + 4), 0.34 * self.u + 0.08, DIM, 1, FONT, "r")
        return {
            "x0": x0, "y0": y0, "w": w, "h": h, "img": static,
            "prog": static.copy(), "last_t": -1,
            "line_col": TEAL if not r.is_isometric else AMBER, "line_thick": thick,
            "pts": pts, "top": top,
        }

    def _draw_chart(self, img, t):
        c = self._chart
        x0, y0, w, h = c["x0"], c["y0"], c["w"], c["h"]
        roi = img[y0:y0 + h, x0:x0 + w]
        if roi.shape[:2] != c["img"].shape[:2]:
            return
        pts = c["pts"]
        n_pts = len(pts)
        if n_pts > 0:
            ti = min(max(0, t), n_pts - 1)
            last_t = c["last_t"]
            prog = c["prog"]
            col = c["line_col"]
            thick = c["line_thick"]
            if ti == last_t + 1:
                if ti > 0:
                    cv2.line(prog, tuple(pts[ti - 1]), tuple(pts[ti]), col, thick, cv2.LINE_AA)
                c["last_t"] = ti
            elif ti > last_t + 1:
                s = max(0, last_t)
                seg = pts[s:ti + 1]
                if len(seg) > 1:
                    cv2.polylines(prog, [seg.reshape(-1, 1, 2)], False, col, thick, cv2.LINE_AA)
                c["last_t"] = ti
            elif ti < last_t:
                prog[:] = c["img"]
                seg = pts[:ti + 1]
                if len(seg) > 1:
                    cv2.polylines(prog, [seg.reshape(-1, 1, 2)], False, col, thick, cv2.LINE_AA)
                c["last_t"] = ti
        cv2.addWeighted(c["prog"], 0.78, roi, 0.22, 0, dst=roi)
        if n_pts > 0:
            xs = pts[:, 0]
            cx = int(xs[ti])
            cv2.line(roi, (cx, c["top"] - 4), (cx, h), WHITE, 1, cv2.LINE_AA)
            cv2.circle(roi, tuple(pts[ti]), max(3, int(4 * self.u)), ORANGE, -1, cv2.LINE_AA)
            # completion stamps
            for un in self.r.units:
                if un.end - 1 > t:
                    continue
                ux = int(xs[min(un.end - 1, n_pts - 1)])
                col = TEAL if un.score >= 80 else AMBER if un.score >= 60 else MAGENTA
                cv2.line(roi, (ux, c["top"]), (ux, h), col, 1, cv2.LINE_AA)
                tag = f"{'SEG' if self.r.is_isometric else 'REP'} {un.index}"
                _text(roi, tag, (ux - 3, c["top"] + int(12 * self.u)), 0.34 * self.u + 0.06, col, 1, FONT, "r")
