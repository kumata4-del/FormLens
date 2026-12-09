"""Silhouette (segmentation-mask) analysis.

Lumbar window
-------------
The posterior edge of the silhouette is sampled along rays perpendicular to
the hip->shoulder axis, but only inside a *lumbar window* (default 12%..55%
of trunk length above the hip, max ray depth 45% of trunk length, posterior
side only). This ROI excludes the upper back, the barbell/plates at shoulder
height and the arms (which are anterior or above the window), so their motion
does not contaminate the measurement.

The curvature of the sampled edge is converted to an arc angle using the
sagitta formula  theta = 4*atan(2h/c):
    positive  -> posterior bulge  -> lumbar flexion (rounding / butt wink)
    negative  -> posterior concavity -> extension (arching)
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class LumbarROI:
    s_range: tuple = (0.12, 0.55)
    depth: float = 0.45
    n_rays: int = 12


def _seg_dist(pts: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    ab = b - a
    t = np.clip(np.sum((pts - a) * ab, -1) / max(float(np.dot(ab, ab)), 1e-9), 0, 1)
    return np.linalg.norm(pts - (a + t[..., None] * ab), axis=-1)


def back_edge_points(mask: np.ndarray, scale: float, hip, shoulder, back_normal,
                     roi: LumbarROI = LumbarROI(), exclude=()):
    """Returns (s values, edge distance in image px, edge points in image px).

    ``exclude``: [(p, q, radius_px)] image-space capsules (arms, bar) - any
    ray that touches one before reaching the body edge is discarded, so limbs
    overlapping the lower back never distort the contour."""
    if mask is None:
        return None
    hip = np.asarray(hip, float) * scale
    sh = np.asarray(shoulder, float) * scale
    nb = np.asarray(back_normal, float)
    if not (np.isfinite(hip).all() and np.isfinite(sh).all() and np.isfinite(nb).all()):
        return None
    L = np.linalg.norm(sh - hip)
    if L < 8:
        return None
    u = (sh - hip) / L
    nb = nb / (np.linalg.norm(nb) + 1e-9)
    s = np.linspace(roi.s_range[0], roi.s_range[1], roi.n_rays)
    R = int(roi.depth * L) + 1
    r = np.arange(R)
    centers = hip[None, :] + (s * L)[:, None] * u[None, :]
    pts = centers[:, None, :] + r[None, :, None] * nb[None, None, :]
    # bilinear sampling of the soft mask -> sub-pixel edge localisation
    vals = cv2.remap(mask, pts[..., 0].astype(np.float32), pts[..., 1].astype(np.float32),
                     cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0).astype(np.float32)
    inside = vals >= 128
    blocked = np.zeros(inside.shape, bool)
    k = 2
    for a, b, rad in exclude:
        a = np.asarray(a, float) * scale
        b = np.asarray(b, float) * scale
        if np.isfinite(a).all() and np.isfinite(b).all():
            blocked |= _seg_dist(pts, a, b) < rad * scale
            k = max(k, int(rad * scale * 0.5))
    d = np.full(len(s), np.nan)
    for i in range(len(s)):
        row = inside[i]
        if not row[0]:
            continue
        out = np.flatnonzero(~row)
        if out.size == 0:
            continue  # edge beyond window (arm/bench merged) -> unreliable
        j = out[0]
        lo, hi = max(0, j - k), min(R, j + k + 1)
        if blocked[i, lo:hi].any():
            continue  # a limb touches the back edge on this ray -> unreliable
        v0, v1 = vals[i, j - 1], vals[i, j]
        d[i] = (j - 1) + (v0 - 128.0) / max(v0 - v1, 1e-6)
    edge = centers + d[:, None] * nb[None, :]
    return s, d / scale, edge / scale


def lumbar_curvature_deg(mask: np.ndarray, scale: float, hip, shoulder, back_normal,
                         roi: LumbarROI = LumbarROI(), exclude=()):
    """Signed lumbar arc angle (deg) and the edge points used (image px)."""
    res = back_edge_points(mask, scale, hip, shoulder, back_normal, roi, exclude)
    if res is None:
        return np.nan, None
    s, d, edge = res
    ok = np.isfinite(d)
    if ok.sum() < max(5, int(0.5 * len(s))):
        return np.nan, None
    L = np.linalg.norm(np.asarray(shoulder, float) - np.asarray(hip, float))
    x = s[ok] * L
    y = d[ok]
    coef = np.polyfit(x, y, 2)
    x0, x1 = x[0], x[-1]
    xm = 0.5 * (x0 + x1)
    f = np.poly1d(coef)
    sag = f(xm) - 0.5 * (f(x0) + f(x1))
    chord = np.hypot(x1 - x0, f(x1) - f(x0))
    if chord < 1e-6:
        return np.nan, None
    return float(np.degrees(4 * np.arctan(2 * sag / chord))), edge[ok]
