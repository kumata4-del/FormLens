"""Pose extraction with MediaPipe Pose Landmarker (Heavy) + robust post-processing.

Pipeline
--------
1. ``PoseTracker.extract``      - 33 landmarks + world landmarks + person mask per frame
2. ``refine``                   - visibility / out-of-frame invalidation
                                  -> contralateral fill (occlusion by equipment)
                                  -> temporal gap interpolation
                                  -> foot / midfoot estimation when feet are cropped
                                  -> Savitzky-Golay smoothing
"""
from __future__ import annotations

import os
import urllib.request

os.environ.setdefault("GLOG_minloglevel", "2")       # quieten MediaPipe C++ logs
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
from pathlib import Path
from typing import Callable, Optional

import cv2
import numpy as np

from .geometry import nanmedian_safe
from .landmarks import MIRROR, N_LANDMARKS, PoseSequence, lm

MODEL_URLS = {
    "heavy": "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
             "pose_landmarker_heavy/float16/latest/pose_landmarker_heavy.task",
    "full": "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
            "pose_landmarker_full/float16/latest/pose_landmarker_full.task",
    "lite": "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
            "pose_landmarker_lite/float16/latest/pose_landmarker_lite.task",
}

ProgressFn = Optional[Callable[[float, str], None]]


def models_dir() -> Path:
    env = os.environ.get("FORMLENS_MODELS")
    if env:
        return Path(env)
    repo = Path(__file__).resolve().parents[2] / "models"
    if repo.exists():
        return repo
    return Path.home() / ".cache" / "formlens" / "models"


def ensure_model(variant: str = "heavy") -> Path:
    path = models_dir() / f"pose_landmarker_{variant}.task"
    if not path.exists() or path.stat().st_size < 1_000_000:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(MODEL_URLS[variant], tmp)
        tmp.replace(path)
    return path


def _lm_vis(p) -> float:
    v = p.visibility if p.visibility is not None else 1.0
    pr = p.presence if getattr(p, "presence", None) is not None else 1.0
    return float(min(v, pr))


def _pose_signature(lms, W: int, H: int) -> tuple[float, float, float, float]:
    """Return (cx, cy, torso_scale, mean_conf) in pixel units for target tracking."""
    torso_idx = (11, 12, 23, 24)
    pts = np.array([(lms[j].x * W, lms[j].y * H) for j in torso_idx], dtype=np.float64)
    vis = np.array([_lm_vis(lms[j]) for j in torso_idx], dtype=np.float64)
    w_sum = float(vis.sum())
    if w_sum > 1e-6:
        cx = float((pts[:, 0] * vis).sum() / w_sum)
        cy = float((pts[:, 1] * vis).sum() / w_sum)
    else:
        cx = float(pts[:, 0].mean())
        cy = float(pts[:, 1].mean())
    sh_mid = 0.5 * (pts[0] + pts[1])
    hip_mid = 0.5 * (pts[2] + pts[3])
    scale = float(np.hypot(sh_mid[0] - hip_mid[0], sh_mid[1] - hip_mid[1]))
    if not np.isfinite(scale) or scale < 1e-3:
        all_xy = np.array([(p.x * W, p.y * H) for p in lms], dtype=np.float64)
        span = np.ptp(all_xy, axis=0)
        scale = float(np.hypot(span[0], span[1])) * 0.35
    return cx, cy, max(scale, 1.0), float(vis.mean())


def _select_pose_idx(pose_landmarks: list, prev_sig: Optional[tuple[float, float, float]],
                     W: int, H: int) -> tuple[int, tuple[float, float, float, float]]:
    """Select the tracked athlete when multiple poses are detected."""
    sigs = [_pose_signature(lms, W, H) for lms in pose_landmarks]
    if len(sigs) == 1:
        return 0, sigs[0]
    if prev_sig is None:
        diag = max(float(np.hypot(W, H)), 1.0)
        best_i, best_score = 0, -1.0
        for idx, (cx, cy, scale, conf) in enumerate(sigs):
            size_norm = scale / diag
            dist_center = float(np.hypot((cx - 0.5 * W) / max(W, 1), (cy - 0.5 * H) / max(H, 1)))
            centrality = max(0.2, 1.0 - dist_center)
            score = size_norm * centrality * max(0.1, conf)
            if score > best_score:
                best_score = score
                best_i = idx
        return best_i, sigs[best_i]
    prev_cx, prev_cy, prev_scale = prev_sig
    ref_scale = max(prev_scale, 1.0)
    best_i, best_cost = 0, float("inf")
    for idx, (cx, cy, scale, conf) in enumerate(sigs):
        pos_err = float(np.hypot(cx - prev_cx, cy - prev_cy)) / ref_scale
        scale_err = abs(float(np.log(max(scale, 1.0) / ref_scale)))
        cost = pos_err + 1.5 * scale_err + 0.1 * (1.0 - conf)
        if cost < best_cost:
            best_cost = cost
            best_i = idx
    return best_i, sigs[best_i]


class PoseTracker:
    def __init__(self, model: str = "heavy", min_visibility: float = 0.5,
                 mask_max_width: int | None = None, smooth_window_s: float = 0.2,
                 polyorder: int = 2, with_masks: bool = True, mask_max_dim: int = 256,
                 num_poses: int = 2):
        self.model = model
        self.min_visibility = min_visibility
        self.mask_max_dim = int(mask_max_width) if mask_max_width is not None else int(mask_max_dim)
        self.mask_max_width = self.mask_max_dim
        self.smooth_window_s = smooth_window_s
        self.polyorder = polyorder
        self.with_masks = with_masks
        self.num_poses = max(1, int(num_poses))

    def mask_dims(self, width: int, height: int) -> tuple[float, int, int]:
        """Compute segmentation mask scale and (mw, mh) capped by longest edge."""
        mscale = min(1.0, self.mask_max_dim / max(width, height, 1))
        return mscale, max(1, int(round(width * mscale))), max(1, int(round(height * mscale)))

    def extract(self, video_path: str | Path, progress: ProgressFn = None,
                max_frames: int | None = None) -> PoseSequence:
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise IOError(f"cannot open video: {video_path}")
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        if not np.isfinite(fps) or fps < 1 or fps > 480:
            fps = 30.0
        n_est = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
        W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        options = vision.PoseLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(ensure_model(self.model))),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=self.num_poses,
            min_pose_detection_confidence=0.5,
            min_pose_presence_confidence=0.5,
            min_tracking_confidence=0.5,
            output_segmentation_masks=self.with_masks,
        )
        xy_l, vis_l, world_l, mask_l, ts_ms_l = [], [], [], [], []
        mscale, mw, mh = self.mask_dims(W, H)
        prev_sig: Optional[tuple[float, float, float]] = None
        prev_ms = -1.0
        prev_mp_ts = -1
        with vision.PoseLandmarker.create_from_options(options) as landmarker:
            i = 0
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                pos_ms = cap.get(cv2.CAP_PROP_POS_MSEC)
                if i == 0:
                    cur_ms = float(pos_ms) if (np.isfinite(pos_ms) and pos_ms >= 0.0) else 0.0
                elif np.isfinite(pos_ms) and pos_ms > prev_ms:
                    cur_ms = float(pos_ms)
                else:
                    cur_ms = prev_ms + 1000.0 / fps
                prev_ms = cur_ms
                ts_ms_l.append(cur_ms)

                if i == 0 and (frame.shape[1], frame.shape[0]) != (W, H):
                    H, W = frame.shape[:2]  # auto-rotated by OpenCV
                    mscale, mw, mh = self.mask_dims(W, H)
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                mp_ts = int(round(cur_ms))
                if i > 0 and mp_ts <= prev_mp_ts:
                    mp_ts = prev_mp_ts + 1
                prev_mp_ts = mp_ts
                res = landmarker.detect_for_video(image, mp_ts)
                xy = np.full((N_LANDMARKS, 2), np.nan, np.float32)
                vis = np.zeros(N_LANDMARKS, np.float32)
                world = np.full((N_LANDMARKS, 3), np.nan, np.float32)
                mask = np.zeros((mh, mw), np.uint8)
                if res.pose_landmarks:
                    idx, sig = _select_pose_idx(res.pose_landmarks, prev_sig, W, H)
                    if prev_sig is None or sig[3] >= 0.2:
                        prev_sig = (sig[0], sig[1], sig[2])
                    for j, p in enumerate(res.pose_landmarks[idx]):
                        xy[j] = (p.x * W, p.y * H)
                        vis[j] = _lm_vis(p)
                    if res.pose_world_landmarks and idx < len(res.pose_world_landmarks):
                        for j, p in enumerate(res.pose_world_landmarks[idx]):
                            world[j] = (p.x, p.y, p.z)
                    if self.with_masks and res.segmentation_masks and idx < len(res.segmentation_masks):
                        m = np.asarray(res.segmentation_masks[idx].numpy_view(), np.float32)
                        m = m.reshape(m.shape[0], m.shape[1])
                        mask = (cv2.resize(m, (mw, mh), interpolation=cv2.INTER_AREA) * 255
                                ).clip(0, 255).astype(np.uint8)
                xy_l.append(xy); vis_l.append(vis); world_l.append(world)
                if self.with_masks:
                    mask_l.append(mask)
                i += 1
                if progress and (i % 10 == 0):
                    progress(min(0.99, i / max(n_est, i + 1)), f"pose {i}/{n_est or '?'}")
                if max_frames and i >= max_frames:
                    break
        cap.release()
        if not xy_l:
            raise ValueError("video contains no frames")
        timestamps = np.asarray(ts_ms_l, dtype=np.float64) / 1000.0
        raw = PoseSequence(
            xy=np.stack(xy_l), vis=np.stack(vis_l), fps=fps, width=W, height=H,
            world=np.stack(world_l),
            masks=np.stack(mask_l) if mask_l else None, mask_scale=mscale,
            meta={"source": str(video_path), "model": f"pose_landmarker_{self.model}",
                  "with_masks": bool(self.with_masks), "min_visibility": float(self.min_visibility)},
            timestamps=timestamps,
        )
        detected = float(np.mean(raw.vis.max(axis=1) > 0))
        raw.meta["detection_rate"] = detected
        if detected < 0.2:
            raise ValueError("人物をほとんど検出できませんでした (検出率 %.0f%%)" % (detected * 100))
        return refine(raw, self.min_visibility, smooth_window_s=self.smooth_window_s,
                      polyorder=self.polyorder)


# ---------------------------------------------------------------------------
# Post-processing
# ---------------------------------------------------------------------------

def estimate_facing(xy: np.ndarray) -> float:
    """+1 if the athlete faces screen-right, -1 if screen-left (side view)."""
    nose = xy[:, 0, 0]
    ears = np.nanmean(xy[:, [7, 8], 0], axis=1)
    v = nanmedian_safe(nose - ears, 0.0)
    if abs(v) < 1e-3:
        toes = np.nanmean(xy[:, [31, 32], 0], axis=1) - np.nanmean(xy[:, [29, 30], 0], axis=1)
        v = nanmedian_safe(toes, 1.0)
    return 1.0 if v >= 0 else -1.0


def _interp_gaps(x: np.ndarray, max_gap: int) -> tuple[np.ndarray, np.ndarray]:
    """Linearly interpolate NaN runs of length <= ``max_gap`` (bounded edge-hold
    for leading/trailing runs <= ``max_gap``). Longer runs remain NaN.
    Returns (filled, was_filled)."""
    x = x.copy()
    ok = np.isfinite(x)
    was_filled = np.zeros_like(ok)
    if ok.all() or not ok.any() or max_gap <= 0:
        return x, was_filled
    idx = np.arange(len(x))
    interp_vals = np.interp(idx, idx[ok], x[ok])
    bad = ~ok
    edges = np.diff(np.concatenate(([False], bad, [False])).astype(np.int8))
    starts = np.flatnonzero(edges == 1)
    ends = np.flatnonzero(edges == -1)
    for s, e in zip(starts, ends):
        if (e - s) <= max_gap:
            x[s:e] = interp_vals[s:e]
            was_filled[s:e] = True
    return x, was_filled


def _savgol_smooth(arr: np.ndarray, win: int, polyorder: int) -> np.ndarray:
    """Vectorized Savitzky-Golay smoothing along axis=0 for (T, J, D) arrays.

    Fully finite columns are smoothed in a single vectorized call; columns that
    still contain NaNs (from gaps > max_gap) are smoothed per contiguous finite
    segment of length > ``win``.
    """
    from scipy.signal import savgol_filter

    T = arr.shape[0]
    if T <= win:
        return arr
    flat = arr.reshape(T, -1)
    all_fin = np.isfinite(flat).all(axis=0)
    if all_fin.all():
        return savgol_filter(flat, win, polyorder, axis=0, mode="interp").reshape(arr.shape)
    out = flat.copy()
    if all_fin.any():
        out[:, all_fin] = savgol_filter(flat[:, all_fin], win, polyorder, axis=0, mode="interp")
    for col_idx in np.flatnonzero(~all_fin):
        col = flat[:, col_idx]
        ok = np.isfinite(col)
        if ok.sum() <= win:
            continue
        edges = np.diff(np.concatenate(([False], ok, [False])).astype(np.int8))
        starts = np.flatnonzero(edges == 1)
        ends = np.flatnonzero(edges == -1)
        for s, e in zip(starts, ends):
            if (e - s) > win:
                out[s:e, col_idx] = savgol_filter(col[s:e], win, polyorder, mode="interp")
    return out.reshape(arr.shape)


def refine(seq: PoseSequence, min_visibility: float = 0.5, max_gap_s: float = 0.6,
           smooth_window_s: float = 0.2, polyorder: int = 2,
           margin: float = 0.02) -> PoseSequence:
    out = seq.copy()
    xy = out.xy.astype(np.float64)
    vis = out.vis.astype(np.float64)
    T = out.T
    W, H = out.width, out.height
    with np.errstate(invalid="ignore"):
        off = ((xy[..., 0] < -margin * W) | (xy[..., 0] > W * (1 + margin)) |
               (xy[..., 1] < -margin * H) | (xy[..., 1] > H * (1 + margin)))
    missing = (vis < min_visibility) | ~np.isfinite(xy).all(-1) | off
    imputed = missing.copy()
    xy[missing] = np.nan

    # 1) occlusion: borrow the contralateral landmark + its typical offset
    for i in range(N_LANDMARKS):
        j = MIRROR[i]
        if j == i:
            continue
        both = ~missing[:, i] & ~missing[:, j]
        need = missing[:, i] & ~missing[:, j]
        if both.sum() >= max(5, 0.1 * T) and need.any():
            offset = np.median(xy[both, i] - xy[both, j], axis=0)
            xy[need, i] = xy[need, j] + offset
            vis[need, i] = np.minimum(vis[need, j], 0.6)

    # 2) temporal interpolation of remaining gaps; landmarks that are never
    #    confidently visible (e.g. the face in a back view) keep the raw model
    #    estimate, flagged as imputed with their low visibility.
    max_gap = int(max_gap_s * out.fps)
    raw_xy = seq.xy.astype(np.float64)
    for i in range(N_LANDMARKS):
        for k in range(2):
            col = xy[:, i, k]
            if np.isfinite(col).any():
                xy[:, i, k], _ = _interp_gaps(col, max_gap)
            elif np.isfinite(raw_xy[:, i, k]).any():
                xy[:, i, k], _ = _interp_gaps(raw_xy[:, i, k], max_gap)

    # 3) feet cut off by the frame edge -> estimate heel / toe (midfoot)
    facing = estimate_facing(xy)
    for side in ("left", "right"):
        ia, ik = lm("ankle", side), lm("knee", side)
        ih, it = lm("heel", side), lm("foot_index", side)
        shank = nanmedian_safe(np.linalg.norm(xy[:, ik] - xy[:, ia], axis=1), np.nan)
        if not np.isfinite(shank):
            continue
        foot_len = 0.6 * shank
        heel_cov = 1.0 - missing[:, ih].mean()
        toe_cov = 1.0 - missing[:, it].mean()
        if heel_cov < 0.3:
            xy[:, ih] = xy[:, ia] + np.array([-facing * 0.15 * foot_len, 0.25 * foot_len])
            imputed[:, ih] = True
        if toe_cov < 0.3:
            xy[:, it] = xy[:, ih] + np.array([facing * foot_len, 0.0])
            imputed[:, it] = True

    # 4) Savitzky-Golay smoothing (jitter removal, vectorized)
    win = int(round(smooth_window_s * out.fps)) | 1
    win = max(win, (polyorder + 2) | 1)
    if T > win:
        xy = _savgol_smooth(xy, win, polyorder)
    out.xy = xy.astype(np.float32)
    out.vis = vis.astype(np.float32)
    out.imputed = imputed
    # 5) world (3D) landmarks: gate by visibility -> interpolate gaps <= max_gap -> smooth
    if out.world is not None and np.isfinite(out.world).any():
        w = out.world.astype(np.float64)
        w_missing = (seq.vis < min_visibility) | ~np.isfinite(w).all(-1)
        w[w_missing] = np.nan
        if not np.isfinite(w).all():
            for i in range(N_LANDMARKS):
                if not np.isfinite(w[:, i]).any() or np.isfinite(w[:, i]).all():
                    continue
                for k in range(3):
                    w[:, i, k], _ = _interp_gaps(w[:, i, k], max_gap)
        if T > win:
            w = _savgol_smooth(w, win, polyorder)
        out.world = w.astype(np.float32)
    out.meta["facing"] = facing
    out.meta["refined"] = True
    return out
