"""Synthetic scenarios: shoulders (front raise, rear raise, upright row)."""
from __future__ import annotations

import numpy as np

from ..synthetic import RATIO, Scenario, _front_nodes, _side_nodes

SHW = 0.11          # half shoulder width / body height (as in synthetic._front_nodes)


# ---------------------------------------------------------------------------
# rear raise: the arms open sideways, i.e. out of the sagittal plane, so the
# figure is built from a small 3D arm model and projected for the camera.
# 3D axes: x = forward (facing), y = up, z = sideways (away from the midline).
# ---------------------------------------------------------------------------

def _unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def _rear_arm(pose: dict, cable: bool):
    """Unit directions (upper arm, forearm) for the opening angle pose['open']
    (deg, 0 = arm in the sagittal plane, 90 = straight out to the side).

    bent-over: the arm hangs and swings up sideways to the shoulder line;
               pose['pull'] drags the elbow back toward the hips (rowing).
    cable:     the arm reaches forward on the shoulder line and opens sideways;
               pose['drop'] lets the elbow sink below the shoulder line.
    pose['bend'] = elbow flexion at the top (deg): the forearm lags behind."""
    phi = np.radians(pose["open"])
    lag = phi - np.radians(pose.get("bend", 10.0)) * np.sin(phi)
    if cable:
        drop = 0.12 + pose.get("drop", 0.0)
        return (_unit([np.cos(phi), -drop, np.sin(phi)]),
                _unit([np.cos(lag), -drop, np.sin(lag)]))
    pull = pose.get("pull", 0.0)
    return (_unit([-pull, -np.cos(phi), np.sin(phi)]),
            _unit([-0.4 * pull, -np.cos(lag), np.sin(lag)]))


def _rear_side(cable: bool):
    """Side-view builder: sagittal projection (x, y) of the 3D arm."""
    def build(pose, H, facing):
        n = _side_nodes({**pose, "upper_arm": 180.0, "forearm": 180.0}, H, facing)
        t = np.radians(pose["trunk"])
        axis = np.array([facing * np.sin(t), -np.cos(t)])           # hip -> shoulder
        n["shoulder"] = n["shoulder"] + axis * pose.get("shrug", 0.0)   # ear stays: shrug
        du, df = _rear_arm(pose, cable)
        proj = lambda d: np.array([facing * d[0], -d[1]])
        n["elbow"] = n["shoulder"] + proj(du) * RATIO["upper_arm"] * H
        n["wrist"] = n["elbow"] + proj(df) * RATIO["forearm"] * H
        n["hand"] = n["wrist"] + proj(df) * 0.04 * H
        return n
    return build


def _rear_side_oop(cable: bool):
    """Side figure -> 3D body: the lateral (out-of-picture) part of the arm."""
    def oop(p, pose, H):
        du, df = _rear_arm(pose, cable)
        el = du[2] * RATIO["upper_arm"]
        wr = el + df[2] * RATIO["forearm"]
        return {"elbow": el, "wrist": wr, "hand": wr + df[2] * 0.04}
    return oop


def _rear_back_oop(cable: bool):
    """Frontal figure -> 3D body: the forward part the back view foreshortens -
    the leaning trunk carries shoulders, head and arms forward, and the arms
    reach forward by the sagittal component of the 3D arm model."""
    def oop(p, pose, H):
        t, nk = np.radians(pose["trunk"]), np.radians(pose.get("neck", pose["trunk"]))
        base = RATIO["trunk"] * np.sin(t)
        sh = base + pose.get("shrug", 0.0) / H * np.sin(t)
        du, df = _rear_arm(pose, cable)
        el = sh + du[0] * RATIO["upper_arm"]
        wr = el + df[0] * RATIO["forearm"]
        return {"shoulder": sh, "ear": base + 0.12 * np.sin(nk), "nose": base + 0.115 * np.sin(nk),
                "elbow": el, "wrist": wr, "hand": wr + df[0] * 0.04}
    return oop


def _rear_back(cable: bool):
    """Frontal builder (camera behind / in front): projection (z, y). The
    forward-leaning trunk is foreshortened to L * cos(inclination)."""
    def build(pose, H, view):
        n = _front_nodes({"abd_l": 0.0, "abd_r": 0.0, "fa_l": 0.0, "fa_r": 0.0}, H, view)
        sgn = {"left": 1.0, "right": -1.0} if view == "front" else {"left": -1.0, "right": 1.0}
        t = np.radians(pose["trunk"])
        mid_sh = np.array([0.0, -RATIO["trunk"] * H * np.cos(t)])
        head = np.cos(np.radians(pose.get("neck", pose["trunk"])))
        du, df = _rear_arm(pose, cable)
        for side in ("left", "right"):
            s = sgn[side]
            proj = lambda d: np.array([s * d[2], -d[1]])
            # a shrug lifts the shoulder along the trunk axis (foreshortened like the trunk)
            sh = mid_sh + np.array([s * SHW * H, -pose.get("shrug", 0.0) * np.cos(t)])
            el = sh + proj(du) * RATIO["upper_arm"] * H
            wr = el + proj(df) * RATIO["forearm"] * H
            n.update({f"shoulder_{side}": sh, f"elbow_{side}": el, f"wrist_{side}": wr,
                      f"hand_{side}": wr + proj(df) * 0.04 * H,
                      f"ear_{side}": mid_sh + np.array([s * 0.045 * H, -0.12 * H * head])})
        n["nose"] = mid_sh + np.array([0.0, -0.115 * H * head])
        return n
    return build


# ---------------------------------------------------------------------------
# upright row (frontal): the bar travels straight up close to the body, the
# elbows travel up and out. The elbows also flare forward, so the projected
# upper arm is shortened; its length follows from the forearm reaching the bar.
# ---------------------------------------------------------------------------

def _upright_build(pose, H, view):
    """pose: abd_l / abd_r = elbow elevation (deg from straight down),
    grip = half grip width / H, bar = bar depth below the shoulder line / H,
    bar_tilt = left hand lower (+) / higher (-) / H, shrug (px)."""
    n = _front_nodes({**pose, "fa_l": 0.0, "fa_r": 0.0}, H, view)
    sgn = {"left": 1.0, "right": -1.0} if view == "front" else {"left": -1.0, "right": 1.0}
    lu, lf = RATIO["upper_arm"] * H, RATIO["forearm"] * H
    line_y = 0.5 * (n["shoulder_left"][1] + n["shoulder_right"][1]) + pose.get("shrug", 0.0)
    for side in ("left", "right"):
        s = sgn[side]
        sh = n[f"shoulder_{side}"]
        tilt = pose.get("bar_tilt", 0.0) * (1.0 if side == "left" else -1.0)
        wr = np.array([s * pose["grip"] * H, line_y + (pose["bar"] + tilt) * H])
        a = np.radians(pose[f"abd_{side[0]}"])
        e = np.array([s * np.sin(a), np.cos(a)])
        # elbow on the ray sh + r*e with |elbow - wrist| = forearm length
        b = float(np.dot(e, sh - wr))
        c = float(np.dot(sh - wr, sh - wr)) - lf ** 2
        disc = b * b - c
        r = (-b + np.sqrt(disc)) if disc > 0 else -b
        r = float(np.clip(r, 0.35 * lu, lu))
        el = sh + e * r
        n.update({f"elbow_{side}": el, f"wrist_{side}": wr,
                  f"hand_{side}": wr + np.array([0.0, 0.02 * H])})
    return n


def _upright_oop(p, pose, H):
    """Frontal figure -> 3D body: the projected upper arm is shorter than the
    real one because the elbows flare forward; the forearm (drawn at full
    length) lies in a frontal plane, so the hands are as far forward as the elbows."""
    n = _upright_build(pose, H, "front")
    lu = RATIO["upper_arm"] * H
    out = {}
    for side in ("left", "right"):
        r = float(np.linalg.norm(n[f"elbow_{side}"] - n[f"shoulder_{side}"]))
        f = float(np.sqrt(max(lu * lu - r * r, 0.0))) / H
        out.update({f"elbow_{side}": f, f"wrist_{side}": f, f"hand_{side}": f})
    return out


def register(S: dict) -> None:
    # ---- front raise (side view) ------------------------------------------
    def front_fault(r, p, pose, far):
        if r >= 3:                  # last two reps: the torso swings back to get the weight up
            pose["trunk"] -= 11 * p
            pose["neck"] -= 11 * p
        if r == 4:                  # ... and on the last one the elbows bend to shorten the lever
            pose["forearm"] -= 34 * p
            pose["upper_arm"] += 8 * p
        return None
    S["front_raise"] = Scenario(
        "front_raise", root="ankle", anchor=(0.42, 0.9), size=(520, 760), px_per_cm=2.6,
        pose_a=dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=180, forearm=172),
        pose_b=dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=90, forearm=82),
        fault=front_fault, equipment="dumbbells", away_s=1.1, back_s=1.7,
        expect=dict(variant="standard", faults={"swing_back": [4, 5], "elbow_stab": [5]}))

    # ---- rear raise ---------------------------------------------------------
    PX = 2.6

    def bent_fault(r, p, pose, far):
        if r >= 3:                  # the torso comes up to throw the weight and the
            pose["trunk"] -= 16 * p     # elbows are dragged back toward the hips (rowing)
            pose["neck"] -= 16 * p
            pose["pull"] = 1.6 * p
        if r == 4:                  # ... and on the last rep the traps take over
            pose["shrug"] = 3.6 * PX * p
        return None
    bent = dict(shank=12, thigh=-22, trunk=68, neck=60, pull=0.0, shrug=0.0, bend=10.0)
    S["rear_raise"] = Scenario(
        "rear_raise", root="ankle", anchor=(0.36, 0.9), size=(640, 600), px_per_cm=PX,
        pose_a=dict(bent, open=4), pose_b=dict(bent, open=85),
        build=_rear_side(cable=False), out_of_plane=_rear_side_oop(cable=False), fault=bent_fault,
        equipment="dumbbells", away_s=1.1, back_s=1.8,
        expect=dict(variant="bent_over", faults={"cheat": [4, 5], "path": [4, 5], "shrug": [5]}))

    def bent_back_fault(r, p, pose, far):
        if r >= 3:                  # the torso comes up
            pose["trunk"] -= 16 * p
            pose["neck"] -= 16 * p
        if r == 3:                  # the arms stop well below the shoulder line, elbows bent
            pose["open"] = 4 + (58 - 4) * p
            pose["bend"] = 10 + 50 * p
        return None
    S["rear_raise_back"] = Scenario(
        "rear_raise_back", exercise="rear_raise", view="back", frontal=True, root="ankle",
        anchor=(0.5, 0.92), size=(640, 600), px_per_cm=PX,
        pose_a=dict(bent, open=4), pose_b=dict(bent, open=85),
        build=_rear_back(cable=False), out_of_plane=_rear_back_oop(cable=False), fault=bent_back_fault,
        equipment="dumbbells", away_s=1.1, back_s=1.8,
        expect=dict(variant="bent_over", faults={"cheat": [4, 5], "level": [4], "elbow_top": [4]}))

    def cable_fault(r, p, pose, far):
        if r >= 3:                  # shoulders shrug toward the ears
            pose["shrug"] = 4.0 * PX * p
        if r == 3:                  # elbows sink below the shoulder line (pulling down)
            pose["drop"] = 0.5 * p
        return None
    stand = dict(trunk=4, neck=6, shrug=0.0, drop=0.0, bend=10.0)
    S["rear_raise_cable"] = Scenario(
        "rear_raise_cable", exercise="rear_raise", view="back", frontal=True, root="ankle",
        anchor=(0.5, 0.9), size=(640, 720), px_per_cm=2.4,
        pose_a=dict(stand, open=6), pose_b=dict(stand, open=86),
        build=_rear_back(cable=True), out_of_plane=_rear_back_oop(cable=True), fault=cable_fault,
        away_s=1.1, back_s=1.8,
        expect=dict(variant="cable", faults={"shrug_back": [4, 5], "level": [4]}))

    def cable_side_fault(r, p, pose, far):
        if r >= 3:                  # leaning back to yank the cable
            pose["trunk"] -= 10 * p
            pose["neck"] -= 10 * p
        if r == 3:                  # the arms stop short of the shoulder line
            pose["open"] = 6 + (65 - 6) * p
        return None
    S["rear_raise_cable_side"] = Scenario(
        "rear_raise_cable_side", exercise="rear_raise", root="ankle", anchor=(0.4, 0.9),
        size=(560, 760), px_per_cm=PX,
        pose_a=dict(stand, shank=3, thigh=-2, open=6), pose_b=dict(stand, shank=3, thigh=-2, open=86),
        build=_rear_side(cable=True), out_of_plane=_rear_side_oop(cable=True), fault=cable_side_fault,
        away_s=1.1, back_s=1.8,
        expect=dict(variant="cable", faults={"swing": [4, 5], "rom": [4]}))

    # ---- upright row (front view) -------------------------------------------
    def upright_fault(r, p, pose, far):
        if r == 3:                  # bar yanked to the chin with the hands, elbows lagging below
            pose["abd_l"] = 10 + (72 - 10) * p
            pose["abd_r"] = 10 + (72 - 10) * p
            pose["bar"] = 0.315 + (0.012 - 0.315) * p
        if r == 4:                  # elbows far above the shoulders, shoulders shrugged
            pose["abd_l"] = 10 + (107 - 10) * p
            pose["abd_r"] = 10 + (107 - 10) * p
            pose["bar"] = 0.315 + (0.03 - 0.315) * p
            pose["shrug"] = 4.2 * 2.4 * p
        return None
    S["upright_row"] = Scenario(
        "upright_row", view="front", frontal=True, root="ankle", anchor=(0.5, 0.9),
        size=(640, 720), px_per_cm=2.4,
        pose_a=dict(abd_l=10, abd_r=10, grip=0.075, bar=0.315, shrug=0.0),
        pose_b=dict(abd_l=84, abd_r=84, grip=0.075, bar=0.055, shrug=0.0),
        build=_upright_build, out_of_plane=_upright_oop, fault=upright_fault, equipment="dumbbells",
        away_s=1.0, back_s=1.5,
        expect=dict(variant="standard",
                    faults={"elbow_lead": [4], "over_height": [5], "shrug": [5]}))

    def wide_fault(r, p, pose, far):
        if r >= 3:                  # one elbow stays low, the bar tilts
            pose["abd_r"] = 12 + (64 - 12) * p
            pose["bar_tilt"] = -0.02 * p
        return None
    S["upright_row_wide_grip"] = Scenario(
        "upright_row_wide_grip", exercise="upright_row", view="front", frontal=True, root="ankle",
        anchor=(0.5, 0.9), size=(640, 720), px_per_cm=2.4,
        pose_a=dict(abd_l=12, abd_r=12, grip=0.16, bar=0.325, bar_tilt=0.0, shrug=0.0),
        pose_b=dict(abd_l=80, abd_r=80, grip=0.16, bar=0.085, bar_tilt=0.0, shrug=0.0),
        build=_upright_build, out_of_plane=_upright_oop, fault=wide_fault, equipment="dumbbells",
        away_s=1.0, back_s=1.5,
        expect=dict(variant="wide_grip", faults={"symmetry": [4, 5]}))
