"""Synthetic athlete generator for tests and demos.

Builds a proportional 2D stick figure (Drillis & Contini segment ratios),
animates it between a start pose and a turnaround pose with configurable
tempo, injects form faults, and emits:
  * a ``PoseSequence`` with all 33 MediaPipe landmarks (+ noise, visibility,
    world z for near/far side) and person segmentation masks
  * rendered RGB frames (silhouette + equipment) for HUD video tests
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

import cv2
import numpy as np

from .core.landmarks import MIRROR, N_LANDMARKS, PoseSequence, lm
from .core.pose_tracker import refine

RATIO = {"shank": 0.246, "thigh": 0.245, "trunk": 0.288, "upper_arm": 0.186,
         "forearm": 0.146, "neck": 0.10, "foot": 0.15}
SIDE_CHAIN = [  # (from, to, segment) built outward from the hip
    ("hip", "knee", "thigh", -1), ("knee", "ankle", "shank", -1),
    ("hip", "shoulder", "trunk", +1), ("shoulder", "ear", "neck", +1),
    ("shoulder", "elbow", "upper_arm", +1), ("elbow", "wrist", "forearm", +1),
]
# segment orientation is defined like the ghost model (from proximal-to-the-
# ground node): shank ankle->knee, thigh knee->hip, trunk hip->shoulder ...
# sign -1 above means we traverse the edge backwards.


def _dir(theta, facing):
    t = np.radians(theta)
    return np.array([facing * np.sin(t), -np.cos(t)])


@dataclass
class Scenario:
    key: str
    pose_a: dict
    pose_b: dict
    facing: float = 1.0
    view: str = "side"                    # side | front | back
    root: str = "ankle"                   # node pinned to ``anchor``
    anchor: tuple = (0.5, 0.88)           # fraction of (W, H)
    size: tuple = (480, 640)              # (W, H)
    height_cm: float = 175.0
    px_per_cm: float = 3.0
    reps: int = 5
    away_s: float = 1.6                   # start -> turnaround
    turn_s: float = 0.25
    back_s: float = 1.0
    rest_s: float = 0.6
    lead_s: float = 0.8
    far: dict = field(default_factory=dict)        # far-side pose overrides (a, b)
    fault: Optional[Callable] = None               # (rep_idx, progress, pose, far) -> bulge
    lumbar_bulge: float = 0.0                      # cm, + rounded / - arched
    isometric_s: float = 0.0                       # >0 => isometric clip
    setup_pose: Optional[dict] = None
    equipment: str = ""                            # bar_back | bar_hands | dumbbells | bar_over
    frontal: bool = False
    concentric_first: bool = False                 # away phase is the lifting phase
    slowdown: float = 0.0                          # concentric slows by this fraction per rep
    curve: dict = field(default_factory=dict)       # segment -> easing exponent
    post: Optional[Callable] = None                 # (nodes, progress, H, facing) -> None
    build: Optional[Callable] = None                # custom node builder replacing _side_nodes
    #                                                 (pose, H, facing) / _front_nodes (pose, H, view)
    yaw: float = 0.0                                # camera yaw (deg) away from the scenario's own
    #   view, about the vertical axis: a side scenario turns toward the athlete's front
    #   (45 = oblique, 90 = front, negative = toward the back); a frontal one turns to the side
    out_of_plane: Optional[Callable] = None         # (progress, pose, H) -> {node: offset}: where a
    #   joint leaves the figure's drawing plane, as a fraction of the body height. Keys are
    #   "<node>_<left|right>" or "<node>" (both sides) with node in shoulder elbow wrist hip
    #   knee ankle heel toe ear hand nose. Side figures: extra *lateral* offset (+ = away from
    #   the mid-line: elbows flaring, knees out). Frontal figures: *forward* offset (+ = toward
    #   where the athlete faces: a bent-over trunk, arms reaching to the front). Invisible in
    #   the native view (it is the depth axis), it makes the 3D body - and every other view - true.
    world3d: bool = True                            # False: no 3D world landmarks (figures whose
    #   2D nodes already bake in a camera projection cannot be lifted to a real 3D body;
    #   the engine then falls back to the 2D image angles)
    exercise: str = ""                              # exercise analysed (default: key)
    expect: dict = field(default_factory=dict)      # test expectations, see tests/test_exercises.py:
    #   variant: str                 expected variant key
    #   faults: {rule_key: [reps]}   1-based reps (isometric: windows) that must lose points on the rule
    #   clean: [reps]                reps without injected faults (default: all reps not in faults)
    #   min_clean: float             minimum score of every clean rep (default 85)
    #   auto: [keys] | False         acceptable results of automatic recognition (default [exercise])

    def __post_init__(self):
        if not self.exercise:
            self.exercise = self.key


def _interp(a: dict, b: dict, p: float, curve: dict | None = None) -> dict:
    out = dict(a)
    for k, v in b.items():
        q = p ** curve[k] if curve and k in curve else p
        out[k] = a.get(k, v) + (v - a.get(k, v)) * q
    return out


def _side_nodes(pose: dict, H: float, facing: float) -> dict:
    """Nodes relative to the hip (px), sagittal plane."""
    L = {k: v * H for k, v in RATIO.items()}
    n = {"hip": np.zeros(2)}
    n["knee"] = n["hip"] - _dir(pose["thigh"], facing) * L["thigh"]
    n["ankle"] = n["knee"] - _dir(pose["shank"], facing) * L["shank"]
    n["shoulder"] = n["hip"] + _dir(pose["trunk"], facing) * L["trunk"]
    n["ear"] = n["shoulder"] + _dir(pose.get("neck", pose["trunk"]), facing) * L["neck"]
    n["elbow"] = n["shoulder"] + _dir(pose["upper_arm"], facing) * L["upper_arm"]
    n["wrist"] = n["elbow"] + _dir(pose["forearm"], facing) * L["forearm"]
    foot_dir = np.array([facing, 0.0])
    n["heel"] = n["ankle"] + np.array([-facing * 0.25 * L["foot"], 0.04 * H])
    n["toe"] = n["heel"] + foot_dir * L["foot"]
    nd = _dir(pose.get("neck", pose["trunk"]), facing)
    ant = np.array([-nd[1] * facing, nd[0] * facing])
    n["nose"] = n["ear"] + ant * 0.055 * H + nd * 0.01 * H
    n["hand"] = n["wrist"] + _dir(pose["forearm"], facing) * 0.04 * H
    return n


def _front_nodes(pose: dict, H: float, view: str) -> dict:
    """Both-side nodes for frontal views. pose: abd_l/abd_r (upper arm from
    down, outward +), fa_l/fa_r (forearm from down), knee bend ignored."""
    L = {k: v * H for k, v in RATIO.items()}
    shw, hpw = 0.11 * H, 0.06 * H
    # person's left appears on screen-right when facing the camera
    sgn = {"left": 1.0, "right": -1.0} if view == "front" else {"left": -1.0, "right": 1.0}
    out = {}
    mid_hip = np.zeros(2)
    mid_sh = mid_hip + np.array([pose.get("tilt", 0.0) * H * 0.003, -L["trunk"]])
    for side in ("left", "right"):
        s = sgn[side]
        hip = mid_hip + np.array([s * hpw, 0])
        knee = hip + np.array([s * 0.01 * H, L["thigh"]])
        ankle = knee + np.array([0, L["shank"]])
        sh = mid_sh + np.array([s * shw, -pose.get("shrug", 0.0)])
        a = np.radians(pose[f"abd_{side[0]}"])
        el = sh + np.array([s * np.sin(a), np.cos(a)]) * L["upper_arm"]
        f = np.radians(pose[f"fa_{side[0]}"])
        wr = el + np.array([s * np.sin(f), np.cos(f)]) * L["forearm"]
        out.update({f"hip_{side}": hip, f"knee_{side}": knee, f"ankle_{side}": ankle,
                    f"shoulder_{side}": sh, f"elbow_{side}": el, f"wrist_{side}": wr,
                    f"heel_{side}": ankle + np.array([0, 0.035 * H]),
                    f"toe_{side}": ankle + np.array([s * 0.02 * H, 0.05 * H]),
                    f"ear_{side}": mid_sh + np.array([s * 0.045 * H, -0.12 * H]),
                    f"hand_{side}": wr + np.array([s * np.sin(f), np.cos(f)]) * 0.04 * H})
    out["nose"] = mid_sh + np.array([0, -0.115 * H])
    return out


def _timeline(sc: Scenario, fps: float):
    """Per-frame (rep_index, progress, phase) with phase in rest/away/turn/back."""
    seq = [(-1, 0.0, "rest")] * int(sc.lead_s * fps)
    ease = lambda x: 0.5 - 0.5 * np.cos(np.pi * np.clip(x, 0, 1))
    for r in range(sc.reps):
        slow = 1.0 + sc.slowdown * r
        con_away = sc.concentric_first
        f = (slow, 1.0) if con_away else (1.0, slow)
        na, nt, nb = int(sc.away_s * fps * f[0]), int(sc.turn_s * fps), int(sc.back_s * fps * f[1])
        seq += [(r, ease(i / max(na, 1)), "away") for i in range(na)]
        seq += [(r, 1.0, "turn")] * nt
        seq += [(r, 1.0 - ease(i / max(nb, 1)), "back") for i in range(nb)]
        seq += [(-1, 0.0, "rest")] * int(sc.rest_s * fps)
    return seq


def _call_fault(fault, r, p, pose, far, phase):
    """fault(rep, progress, pose, far[, phase]) - the phase argument is optional."""
    import inspect
    n = len(inspect.signature(fault).parameters)
    return fault(r, p, pose, far, phase) if n >= 5 else fault(r, p, pose, far)


def generate(sc: Scenario, fps: float = 30.0, seed: int = 0, mask_scale: float = 0.5,
             noise_px: float = 0.8, refined: bool = True):
    """Returns (PoseSequence, frame_renderer) where frame_renderer(t) -> BGR."""
    rng = np.random.default_rng(seed)
    W, Hpx = sc.size
    Hb = sc.height_cm * sc.px_per_cm
    if sc.isometric_s > 0:
        setup = int(1.5 * fps)
        tl = [(-2, 0.0, "setup")] * setup + [(0, t / fps, "hold") for t in range(int(sc.isometric_s * fps))]
        tl += [(-3, 0.0, "end")] * int(0.8 * fps)
    else:
        tl = _timeline(sc, fps)
    T = len(tl)
    xy = np.zeros((T, N_LANDMARKS, 2), np.float32)
    vis = np.full((T, N_LANDMARKS), 0.95, np.float32)
    world = np.zeros((T, N_LANDMARKS, 3), np.float32)
    mh, mw = int(Hpx * mask_scale), int(W * mask_scale)
    masks = np.zeros((T, mh, mw), np.uint8)
    draw_info = []
    anchor = np.array([sc.anchor[0] * W, sc.anchor[1] * Hpx])
    scale_m = sc.height_cm / 100.0 / Hb          # px -> metres (world landmarks)

    for t, (r, p, phase) in enumerate(tl):
        bulge = sc.lumbar_bulge
        if sc.isometric_s > 0:
            if r == -2:
                pose, far = dict(sc.setup_pose or sc.pose_a), {}
                pose = {k: v + 4 * np.sin(t / 3.0) for k, v in pose.items()}
            else:
                pose, far = dict(sc.pose_a), {}
                if sc.fault and r == 0:
                    bulge = _call_fault(sc.fault, 0, p, pose, far, phase) or bulge
        else:
            pose = _interp(sc.pose_a, sc.pose_b, p, sc.curve)
            far = {}
            if sc.far:
                far = _interp(sc.far.get("a", {}), sc.far.get("b", {}), p)
            if sc.fault and r >= 0:
                b = _call_fault(sc.fault, r, p, pose, far, phase)
                if b is not None:
                    bulge = b
        if sc.frontal:
            nodes = (sc.build or _front_nodes)(pose, Hb, sc.view)
            if sc.post is not None:
                sc.post(nodes, p if sc.isometric_s <= 0 else 0.0, Hb, sc.facing)
            root = nodes[f"{sc.root}_left"] * 0.5 + nodes[f"{sc.root}_right"] * 0.5
            shift = anchor - root
            nodes = {k: v + shift for k, v in nodes.items()}
            oop = sc.out_of_plane(p if sc.isometric_s <= 0 else 0.0, pose, Hb) if sc.out_of_plane else None
            proj = _fill_front(xy[t], vis[t], world[t], nodes, sc.view, Hb, sc.yaw, anchor[0], scale_m, oop)
            if abs(sc.yaw) > 1e-9:
                nodes = proj
            planar = True
        else:
            near = (sc.build or _side_nodes)(pose, Hb, sc.facing)
            farn = (sc.build or _side_nodes)({**pose, **far}, Hb, sc.facing)
            if sc.post is not None:
                q = p if sc.isometric_s <= 0 else 0.0
                sc.post(near, q, Hb, sc.facing)
                sc.post(farn, q, Hb, sc.facing)
            shift = anchor - near[sc.root]
            near = {k: v + shift for k, v in near.items()}
            farn = {k: v + shift for k, v in farn.items()}
            oop = sc.out_of_plane(p if sc.isometric_s <= 0 else 0.0, pose, Hb) if sc.out_of_plane else None
            proj = _fill_side(xy[t], vis[t], world[t], near, farn, Hb, sc.facing, sc.yaw, anchor[0], scale_m, oop)
            if abs(sc.yaw) < 1e-9:
                par = np.array([sc.facing * 0.012 * Hb, -0.008 * Hb])
                farn = {k: v + par for k, v in farn.items()}
                nodes = {"near": near, "far": farn}
                planar = False
            else:               # rotated camera: draw from the projected joints; the trunk keeps
                # its front-back depth (and the lumbar bulge), seen at cos(yaw)
                nodes, planar = proj, ("side", abs(float(np.cos(np.radians(sc.yaw)))))
        draw_info.append((nodes, bulge * sc.px_per_cm, pose, planar))
        masks[t] = _draw_body(np.zeros((mh, mw), np.uint8), nodes, Hb, sc, bulge * sc.px_per_cm,
                              mask_scale, 255, planar)
    noise = rng.normal(0, noise_px, xy.shape).astype(np.float32)
    if not sc.frontal and sc.facing > 0:
        # the near side is the athlete's right when they face screen-right; keep
        # every physical joint on the noise sample it always had
        noise = noise[:, MIRROR]
    xy += noise
    # world landmarks: independent jitter, depth (z) is the noisier axis as with MediaPipe
    wrng = np.random.default_rng(seed + 7919)
    world += (wrng.normal(0, 1.0, world.shape) * np.array([0.003, 0.003, 0.006])).astype(np.float32)
    raw = PoseSequence(xy=xy, vis=vis, fps=fps, width=W, height=Hpx,
                       world=world if sc.world3d else None, masks=masks,
                       mask_scale=mask_scale, meta={"source": f"synthetic:{sc.key}"})
    seq = refine(raw) if refined else raw

    def render(t: int) -> np.ndarray:
        img = _background(W, Hpx)
        nodes, bulge_px, pose, planar = draw_info[t]
        body = _draw_body(np.zeros((Hpx, W), np.uint8), nodes, Hb, sc, bulge_px, 1.0, 255, planar)
        col = np.array([150, 140, 128], np.uint8)
        img[body > 0] = (0.35 * img[body > 0] + 0.65 * col).astype(np.uint8)
        _draw_equipment(img, nodes, sc, Hb, planar)
        return img

    return seq, render


# half widths as a fraction of body height (lateral position of each joint)
SHW, HPW, EARW = 0.11, 0.06, 0.045
_JOINTS = (("shoulder", "shoulder", SHW), ("elbow", "elbow", SHW), ("wrist", "wrist", SHW),
           ("hip", "hip", HPW), ("knee", "knee", HPW), ("ankle", "ankle", HPW),
           ("heel", "heel", HPW), ("foot_index", "toe", HPW), ("ear", "ear", EARW))
_FAR_IDX = {s: {lm(n, s) for n in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle", "heel",
                                   "foot_index", "ear", "pinky", "index", "thumb")}
            for s in ("left", "right")}
# forward offset (fraction of height) of joints that are not in the frontal plane
_FWD = {"nose": 0.05, "toe": 0.07, "heel": -0.03}


def _oop(extra, node, side):
    if not extra:
        return 0.0
    return float(extra.get(f"{node}_{side}", extra.get(node, 0.0)))


def _fill_side(xy, vis, world, near, far, H, facing=1.0, yaw=0.0, ax=0.0, scale_m=0.01, extra=None):
    """Sagittal figure -> 33 landmarks seen from a camera turned ``yaw`` degrees
    toward the athlete's front (0 = pure side view).

    The 2D nodes are the sagittal coordinates (forward, up) of a 3D body: every
    joint of one side sits at that side's lateral offset, so each limb chain is
    planar. The near side is the athlete's right when they face screen-right
    (physically consistent left/right). Image = orthographic projection, world =
    the same 3D points in camera axes (x right, y down, z away), hip centred.
    Returns the projected joints as a frontal-style node dict (for drawing)."""
    c, sn = np.cos(np.radians(yaw)), np.sin(np.radians(yaw))
    near_side, far_side = ("right", "left") if facing > 0 else ("left", "right")
    par = np.array([facing * 0.012 * H, -0.008 * H]) * c * c    # far-side parallax cue (side view)
    cam = np.zeros((N_LANDMARKS, 3))
    proj = {}

    def put(i, node, lat):
        dx = node[0] - ax
        cam[i] = (ax + dx * c - facing * lat * sn, node[1], -facing * dx * sn - lat * c)

    for side, nodes, v, sgn in ((near_side, near, 0.95, 1.0),
                                (far_side, far, 0.7 + 0.25 * abs(sn), -1.0)):
        for name, node, w in _JOINTS:
            i = lm(name, side)
            put(i, nodes[node], sgn * (w + _oop(extra, node, side)) * H)
            vis[i] = v
            proj[f"{node}_{side}"] = cam[i, :2].copy()
        for name in ("pinky", "index", "thumb"):
            i = lm(name, side)
            put(i, nodes["hand"], sgn * (SHW + _oop(extra, "hand", side)) * H)
            vis[i] = v
        proj[f"hand_{side}"] = cam[lm("index", side), :2].copy()
    for i in (0, 1, 2, 3, 4, 5, 6, 9, 10):
        put(i, near["nose"], 0.0)
        if sn < -0.75:                 # seen from behind: the face is hidden
            vis[i] = 0.2
    proj["nose"] = cam[0, :2].copy()
    xy[:] = cam[:, :2]
    for i in _FAR_IDX[far_side]:       # far-side landmarks carry the parallax cue
        xy[i] += par
    origin = 0.5 * (cam[lm("hip", "left")] + cam[lm("hip", "right")])
    world[:] = (cam - origin) * scale_m
    return proj


def _fill_front(xy, vis, world, nodes, view, H, yaw=0.0, ax=0.0, scale_m=0.01, extra=None):
    """Frontal figure (all joints in the frontal plane) -> 33 landmarks seen
    from a camera turned ``yaw`` degrees to the side (0 = straight on)."""
    c, sn = np.cos(np.radians(yaw)), np.sin(np.radians(yaw))
    toward = -1.0 if view == "front" else 1.0      # depth of the athlete's forward direction
    cam = np.zeros((N_LANDMARKS, 3))
    out = {}

    def put(i, node, fwd=0.0):
        lam, dz = node[0] - ax, toward * fwd * H
        cam[i] = (ax + lam * c - dz * sn, node[1], lam * sn + dz * c)

    for side in ("left", "right"):
        for name, node, _ in _JOINTS:
            i = lm(name, side)
            put(i, nodes[f"{node}_{side}"], _FWD.get(node, 0.0) + _oop(extra, node, side))
            out[f"{node}_{side}"] = cam[i, :2].copy()
        for name in ("pinky", "index", "thumb"):
            put(lm(name, side), nodes[f"hand_{side}"], _oop(extra, "hand", side))
        out[f"hand_{side}"] = cam[lm("index", side), :2].copy()
    hidden = (view == "back") != (abs(yaw) > 90)
    for i in (0, 1, 2, 3, 4, 5, 6, 9, 10):
        put(i, nodes["nose"], _FWD["nose"] + _oop(extra, "nose", ""))
        if hidden:
            vis[i] = 0.2
    out["nose"] = cam[0, :2].copy()
    xy[:] = cam[:, :2]
    origin = 0.5 * (cam[lm("hip", "left")] + cam[lm("hip", "right")])
    world[:] = (cam - origin) * scale_m
    return out


def _limb(img, a, b, w, s, val):
    a = tuple(int(round(v * s)) for v in a)
    b = tuple(int(round(v * s)) for v in b)
    cv2.line(img, a, b, val, max(1, int(round(w * s))), cv2.LINE_AA)


def _draw_body(img, nodes, H, sc, bulge_px, s, val, planar=None):
    if sc.frontal if planar is None else planar:
        n = nodes
        for side in ("right", "left"):
            _limb(img, n[f"hip_{side}"], n[f"knee_{side}"], 0.08 * H, s, val)
            _limb(img, n[f"knee_{side}"], n[f"ankle_{side}"], 0.055 * H, s, val)
            _limb(img, n[f"shoulder_{side}"], n[f"elbow_{side}"], 0.05 * H, s, val)
            _limb(img, n[f"elbow_{side}"], n[f"wrist_{side}"], 0.04 * H, s, val)
        poly = np.array([n["shoulder_left"], n["shoulder_right"], n["hip_right"] + [0, 0.02 * H],
                         n["hip_left"] + [0, 0.02 * H]]) * s
        cv2.fillPoly(img, [np.round(poly).astype(np.int32)], val, cv2.LINE_AA)
        c = (n["ear_left"] + n["ear_right"]) / 2
        cv2.circle(img, tuple(int(v * s) for v in c), int(0.06 * H * s), val, -1, cv2.LINE_AA)
        if isinstance(planar, tuple) and planar[1] > 0.05 and "nose" in n:
            # a sagittal figure filmed at an angle: the silhouette of the trunk is its
            # front-back depth (with the lumbar bulge on the back) foreshortened by cos(yaw)
            k = planar[1]
            hip, sh = (n["hip_left"] + n["hip_right"]) / 2, (n["shoulder_left"] + n["shoulder_right"]) / 2
            L = np.linalg.norm(sh - hip)
            if L > 1e-6:
                u = (sh - hip) / L
                perp = np.array([-u[1], u[0]])
                back = -perp if np.dot(n["nose"] - c, perp) > 0 else perp
                depth = 0.065 * H
                ss = np.linspace(-0.12, 1.0, 24)
                bul = bulge_px * np.clip(np.sin(np.pi * (ss - 0.05) / 0.55), 0, None) * (ss < 0.6)
                back_edge = [hip + u * (q * L) + back * (depth + b) * k for q, b in zip(ss, bul)]
                front_edge = [hip + u * (q * L) - back * depth * 0.95 * k for q in ss[::-1]]
                poly = np.array(back_edge + front_edge) * s
                cv2.fillPoly(img, [np.round(poly).astype(np.int32)], val, cv2.LINE_AA)
        return img
    for key in ("far", "near"):
        n = nodes[key]
        _limb(img, n["hip"], n["knee"], 0.085 * H, s, val)
        _limb(img, n["knee"], n["ankle"], 0.055 * H, s, val)
        _limb(img, n["heel"], n["toe"], 0.03 * H, s, val)
        _limb(img, n["shoulder"], n["elbow"], 0.05 * H, s, val)
        _limb(img, n["elbow"], n["wrist"], 0.04 * H, s, val)
    n = nodes["near"]
    hip, sh = n["hip"], n["shoulder"]
    u = (sh - hip) / (np.linalg.norm(sh - hip) + 1e-9)
    perp = np.array([-u[1], u[0]])
    face = n["nose"] - n["ear"]
    back = -perp if np.dot(face, perp) > 0 else perp
    L = np.linalg.norm(sh - hip)
    depth = 0.065 * H
    ss = np.linspace(-0.12, 1.0, 24)
    bul = bulge_px * np.clip(np.sin(np.pi * (ss - 0.05) / 0.55), 0, None) * (ss < 0.6)
    back_edge = [hip + u * (k * L) + back * (depth + b) for k, b in zip(ss, bul)]
    front_edge = [hip + u * (k * L) - back * depth * 0.95 for k in ss[::-1]]
    poly = np.array(back_edge + front_edge) * s
    cv2.fillPoly(img, [np.round(poly).astype(np.int32)], val, cv2.LINE_AA)
    _limb(img, sh, n["ear"], 0.05 * H, s, val)
    c = n["ear"] + (n["nose"] - n["ear"]) * 0.4
    cv2.circle(img, tuple(int(v * s) for v in c), int(0.06 * H * s), val, -1, cv2.LINE_AA)
    return img


def _background(W, H):
    g = np.linspace(38, 22, H, dtype=np.float32)[:, None]
    img = np.repeat(np.repeat(g, W, axis=1)[..., None], 3, axis=2).astype(np.uint8)
    img[..., 0] = np.clip(img[..., 0] + 6, 0, 255)
    return img


def _draw_equipment(img, nodes, sc, H, planar=None):
    if sc.equipment == "":
        return
    if sc.frontal if planar is None else planar:
        if sc.equipment == "bar_over":
            y = int((nodes["wrist_left"][1] + nodes["wrist_right"][1]) / 2) - 4
            cv2.line(img, (0, y), (img.shape[1], y), (90, 90, 90), 6)
        if sc.equipment == "dumbbells":
            for side in ("left", "right"):
                c = tuple(int(v) for v in nodes[f"hand_{side}"])
                cv2.circle(img, c, int(0.03 * H), (70, 70, 70), -1)
        return
    n = nodes["near"]
    if sc.equipment == "bar_back":
        c = n["shoulder"] - (n["shoulder"] - n["hip"]) * 0.02
    elif sc.equipment in ("bar_hands", "dumbbells"):
        c = n["hand"]
    else:
        return
    r = int(0.13 * H) if sc.equipment != "dumbbells" else int(0.05 * H)
    cv2.circle(img, tuple(int(v) for v in c), r, (60, 60, 66), -1, cv2.LINE_AA)
    cv2.circle(img, tuple(int(v) for v in c), r, (100, 100, 110), 2, cv2.LINE_AA)
    cv2.circle(img, tuple(int(v) for v in c), max(3, r // 6), (150, 150, 160), -1, cv2.LINE_AA)


# ---------------------------------------------------------------------------
# scenario library (one per exercise)
# ---------------------------------------------------------------------------

def _late(r, start=3):
    return r >= start


def scenarios() -> dict:
    S = {}

    def squat_fault(r, p, pose, far):
        if _late(r):          # fatigue: more lean + butt wink at the bottom
            pose["trunk"] += 10 * p
            return 1.3 * max(0.0, p - 0.6) / 0.4
        return 0.0
    S["squat"] = Scenario("squat", pose_a=dict(shank=5, thigh=-5, trunk=8, neck=10, upper_arm=-150,
                                                  forearm=15), curve=dict(trunk=0.6, thigh=1.3),
                          pose_b=dict(shank=34, thigh=-96, trunk=35, neck=38, upper_arm=-150,
                                      forearm=15),
                          fault=squat_fault, equipment="bar_back", anchor=(0.42, 0.86),
                          slowdown=0.09)

    def bulg_fault(r, p, pose, far):
        if r == 4:
            pose["trunk"] += 22 * p
        return None
    S["bulgarian_squat"] = Scenario(
        "bulgarian_squat", pose_a=dict(shank=3, thigh=-3, trunk=5, neck=8, upper_arm=180, forearm=180),
        pose_b=dict(shank=22, thigh=-88, trunk=12, neck=14, upper_arm=180, forearm=180),
        far={"a": dict(thigh=25, shank=115), "b": dict(thigh=5, shank=140)},
        fault=bulg_fault, anchor=(0.55, 0.88), equipment="dumbbells")

    def bench_fault(r, p, pose, far):
        if r == 3:
            pose["thigh"] -= 10 * p   # hips lift off the bench
        return None
    lying = dict(trunk=-90, neck=-92, thigh=-98, shank=11)

    def press_path(drop, shift):
        """Upper arm foreshortened in the sagittal view: elbow travels almost
        vertically, forearm stays vertical (realistic bar path)."""
        def post(n, p, H, facing):
            Lu, Lf = RATIO["upper_arm"] * H, RATIO["forearm"] * H
            head = np.sign(n["shoulder"][0] - n["hip"][0]) or 1.0
            n["elbow"] = n["shoulder"] + np.array([-head * shift * Lu * p, -Lu * (1 - p) + drop * Lu * p])
            n["wrist"] = n["elbow"] + np.array([0.0, -Lf])
            n["hand"] = n["wrist"] + np.array([0.0, -0.04 * H])
        return post
    S["bench_press"] = Scenario(
        "bench_press", facing=-1, root="hip", anchor=(0.45, 0.62), size=(720, 480),
        pose_a=dict(lying, upper_arm=0, forearm=0), pose_b=dict(lying, upper_arm=160, forearm=0),
        fault=bench_fault, post=press_path(0.35, 0.3), equipment="bar_hands", px_per_cm=3.0, away_s=1.4, back_s=0.9)
    S["dumbbell_press"] = Scenario(
        "dumbbell_press", facing=-1, root="hip", anchor=(0.45, 0.62), size=(720, 480),
        pose_a=dict(lying, upper_arm=0, forearm=0), pose_b=dict(lying, upper_arm=170, forearm=0),
        equipment="dumbbells", post=press_path(0.6, 0.1), away_s=1.4, back_s=0.9)

    def push_fault(r, p, pose, far):
        if _late(r):          # hips sag on the last reps
            pose["shank"] += 7
            pose["thigh"] += 7
            pose["trunk"] -= 7
        return None
    S["push_up"] = Scenario(
        "push_up", root="ankle", anchor=(0.18, 0.86), size=(720, 480), px_per_cm=2.6,
        pose_a=dict(shank=76, thigh=76, trunk=76, neck=78, upper_arm=180, forearm=180),
        pose_b=dict(shank=86, thigh=86, trunk=86, neck=88, upper_arm=-80, forearm=175),
        fault=push_fault, away_s=1.1, back_s=0.8)
    S["dips"] = Scenario(
        "dips", root="wrist", anchor=(0.5, 0.5), size=(480, 720), px_per_cm=2.6,
        pose_a=dict(forearm=180, upper_arm=180, trunk=10, neck=12, thigh=-5, shank=40),
        pose_b=dict(forearm=180, upper_arm=268, trunk=32, neck=32, thigh=-5, shank=40),
        equipment="", away_s=1.3)

    def pull_fault(r, p, pose, far):
        return None
    S["pull_up"] = Scenario(
        "pull_up", view="back", frontal=True, root="wrist", anchor=(0.5, 0.12), size=(480, 720),
        px_per_cm=2.4,
        pose_a=dict(abd_l=160, abd_r=160, fa_l=168, fa_r=168),
        pose_b=dict(abd_l=35, abd_r=35, fa_l=165, fa_r=165), equipment="bar_over",
        away_s=1.0, back_s=1.5)
    S["lat_pulldown"] = Scenario(
        "lat_pulldown", root="hip", anchor=(0.45, 0.62), size=(480, 720), px_per_cm=2.6,
        pose_a=dict(thigh=-90, shank=0, trunk=-10, neck=-5, upper_arm=8, forearm=5),
        pose_b=dict(thigh=-90, shank=0, trunk=-14, neck=-8, upper_arm=176, forearm=15),
        away_s=1.0, back_s=1.5, equipment="bar_hands")

    def row_fault(r, p, pose, far):
        if r == 4:
            pose["trunk"] -= 18 * p   # stands up to cheat the last rep
        return 1.2 * p if r >= 3 else 0.0
    S["row"] = Scenario(
        "row", root="ankle", anchor=(0.4, 0.88), size=(640, 560), px_per_cm=2.6,
        pose_a=dict(shank=10, thigh=-25, trunk=55, neck=50, upper_arm=180, forearm=180),
        pose_b=dict(shank=10, thigh=-25, trunk=55, neck=50, upper_arm=255, forearm=180),
        fault=row_fault, equipment="bar_hands", away_s=0.9, back_s=1.3)

    def press_fault(r, p, pose, far):
        if _late(r):
            pose["trunk"] -= 6 * p
            return -1.2 * p   # lumbar arch at lockout
        return 0.0
    S["shoulder_press"] = Scenario(
        "shoulder_press", root="ankle", anchor=(0.45, 0.9), size=(480, 800), px_per_cm=2.6,
        pose_a=dict(shank=2, thigh=0, trunk=3, neck=6, upper_arm=155, forearm=0),
        pose_b=dict(shank=2, thigh=0, trunk=3, neck=4, upper_arm=0, forearm=0),
        fault=press_fault, equipment="bar_hands", away_s=1.1, back_s=1.4)

    def raise_fault(r, p, pose, far):
        if _late(r):
            pose["shrug"] = 0.03 * 175 * 2.6 * p   # traps take over (px)
        return None
    S["side_raise"] = Scenario(
        "side_raise", view="front", frontal=True, root="ankle", anchor=(0.5, 0.9),
        size=(640, 720), px_per_cm=2.4,
        pose_a=dict(abd_l=12, abd_r=12, fa_l=5, fa_r=5, shrug=0.0),
        pose_b=dict(abd_l=86, abd_r=88, fa_l=78, fa_r=80, shrug=0.0),
        fault=raise_fault, equipment="dumbbells", away_s=1.0, back_s=1.5)

    def curl_fault(r, p, pose, far):
        if _late(r):
            pose["trunk"] -= 9 * p      # swinging the torso back
            pose["upper_arm"] -= 15 * p
        return None
    S["curl"] = Scenario(
        "curl", root="ankle", anchor=(0.45, 0.9), size=(480, 760), px_per_cm=2.6,
        pose_a=dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=180, forearm=178),
        pose_b=dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=182, forearm=30),
        fault=curl_fault, equipment="dumbbells", away_s=1.0, back_s=1.6)
    S["triceps_pressdown"] = Scenario(
        "triceps_pressdown", root="ankle", anchor=(0.4, 0.9), size=(480, 760), px_per_cm=2.6,
        pose_a=dict(shank=3, thigh=-3, trunk=12, neck=15, upper_arm=176, forearm=70),
        pose_b=dict(shank=3, thigh=-3, trunk=12, neck=15, upper_arm=176, forearm=178),
        away_s=0.9, back_s=1.3)

    def plank_fault(r, secs, pose, far):
        d = float(np.clip((secs - 12.0) / 8.0, 0, 1)) * 9.0   # hips sag after 12 s
        pose["shank"] += d
        pose["thigh"] += d
        pose["trunk"] -= d
        return None
    S["plank"] = Scenario(
        "plank", root="ankle", anchor=(0.15, 0.86), size=(720, 480), px_per_cm=2.6,
        pose_a=dict(shank=80, thigh=80, trunk=80, neck=82, upper_arm=180, forearm=90),
        pose_b=dict(shank=80, thigh=80, trunk=80, neck=82, upper_arm=180, forearm=90),
        setup_pose=dict(shank=40, thigh=20, trunk=45, neck=50, upper_arm=180, forearm=90),
        isometric_s=22.0, fault=plank_fault)

    S["squat"].expect = dict(variant="parallel", faults={"butt_wink": [4, 5], "bar_path": [4, 5]}, min_clean=95)
    S["bulgarian_squat"].expect = dict(variant="upright", faults={"lean_fwd": [5]})
    S["bench_press"].expect = dict(auto=["bench_press", "dumbbell_press"])
    S["dumbbell_press"].expect = dict(auto=["bench_press", "dumbbell_press"])
    S["push_up"].expect = dict(variant="standard", faults={"sag": [4, 5]})
    S["dips"].expect = dict(variant="chest")
    S["pull_up"].expect = dict(variant="pull_up")
    S["lat_pulldown"].expect = dict(variant="standard")
    S["row"].expect = dict(variant="bent_over", faults={"round": [4, 5], "cheat": [5]}, steady=False)
    S["shoulder_press"].expect = dict(variant="strict", faults={"arch": [4, 5], "bar_top": [4, 5]})
    S["side_raise"].expect = dict(variant="standard", faults={"shrug": [4, 5]})
    S["curl"].expect = dict(variant="standard", faults={"swing_back": [4, 5], "elbow_fix": [4, 5]})
    S["plank"].expect = dict(variant="forearm", faults={"sag": [4, 5], "shake": [3, 4, 5]})

    # scenario plug-ins: every module in formlens/scenarios adds its own
    import importlib
    import pkgutil

    from . import scenarios as _pkg
    for mod in sorted(pkgutil.iter_modules(_pkg.__path__), key=lambda m: m.name):
        if mod.name.startswith("_"):
            continue
        try:
            importlib.import_module(f"{_pkg.__name__}.{mod.name}").register(S)
        except Exception as e:      # noqa: BLE001
            import os
            import warnings
            if not os.environ.get("FORMLENS_DEV_TOLERANT"):
                raise
            warnings.warn(f"scenario module {mod.name} failed: {e!r}")
    for k, sc in S.items():
        if sc.key != k:
            raise ValueError(f"scenario registered as {k!r} has key {sc.key!r}")
    return S


def primary_scenarios() -> dict:
    """One scenario per exercise (key == exercise); the rest are variant scenarios."""
    return {k: sc for k, sc in scenarios().items() if sc.exercise == k}


def make(key: str, fps: float = 30.0, seed: int = 0, **overrides):
    sc = scenarios()[key]
    for k, v in overrides.items():
        setattr(sc, k, v)
    return sc, *generate(sc, fps=fps, seed=seed)
