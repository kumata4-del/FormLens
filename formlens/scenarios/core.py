"""Synthetic scenarios: core (side plank, hanging leg raise, ab wheel roll-out, cable crunch)."""
from __future__ import annotations

import numpy as np

from ..synthetic import RATIO, Scenario, _dir, _side_nodes


# ---------------------------------------------------------------------------
# figure builders
# ---------------------------------------------------------------------------

def _two_link(root, tip, la, lb, toward):
    """Middle joint of a two-segment limb root -> joint -> tip (lengths la, lb);
    of the two solutions the one on the ``toward`` side of the root-tip line."""
    d = tip - root
    dist = float(np.clip(np.hypot(*d), abs(la - lb) + 1e-6, la + lb - 1e-6))
    e = d / (np.hypot(*d) + 1e-9)
    x = (la * la + dist * dist - lb * lb) / (2 * dist)
    y = np.sqrt(max(la * la - x * x, 0.0))
    n = np.array([-e[1], e[0]])
    if np.dot(n, toward) < 0:
        n = -n
    return root + e * x + n * y


def _side_plank_builder(support: str, straight_arm: bool):
    """Side plank seen from the front / back: the body is one diagonal line,
    the left / right joints of every pair are stacked, the lower arm props the
    shoulder up.

    pose: incline  body line above the floor when straight (deg)
          sag      angle at the pelvis between legs and trunk (deg, + = pelvis toward the floor)
          roll     trunk rotation about the body axis (deg; the stacked pairs look narrower)
          head     head hanging toward the floor (deg)
          arm_dx   support point ahead of the shoulder along the floor (fraction of body height)
    """
    top = "right" if support == "left" else "left"

    def build(pose, H, view):
        L = {k: v * H for k, v in RATIO.items()}
        hs = 1.0 if (view == "front") == (support == "left") else -1.0     # screen direction of the head
        inc, sag, roll, head = (np.radians(pose.get(k, 0.0)) for k in ("incline", "sag", "roll", "head"))
        leg, trunk = L["shank"] + L["thigh"], L["trunk"]
        # the feet stay on the floor and the support arm keeps the shoulder at
        # its height, so a sagging pelvis flattens the legs and steepens the trunk
        h = (leg + trunk) * np.sin(inc)
        a1 = inc
        for _ in range(40):
            f = leg * np.sin(a1) + trunk * np.sin(a1 + sag) - h
            a1 -= f / (leg * np.cos(a1) + trunk * np.cos(a1 + sag))
        a2 = a1 + sag
        a3 = a2 - head
        ax = lambda a: np.array([hs * np.cos(a), -np.sin(a)])      # along the body, toward the head
        up = lambda a: np.array([-hs * np.sin(a), -np.cos(a)])     # across the body, toward the ceiling
        mid = {"ankle": np.zeros(2)}
        mid["knee"] = mid["ankle"] + ax(a1) * L["shank"]
        mid["hip"] = mid["knee"] + ax(a1) * L["thigh"]
        mid["shoulder"] = mid["hip"] + ax(a2) * trunk
        mid["ear"] = mid["shoulder"] + ax(a3) * 0.12 * H
        half = {"ankle": (0.035, a1), "knee": (0.05, a1), "hip": (0.06 * np.cos(roll), 0.5 * (a1 + a2)),
                "shoulder": (0.11 * np.cos(roll), a2), "ear": (0.045, a3)}
        n = {"nose": mid["shoulder"] + ax(a3) * 0.115 * H}
        for j, (w, a) in half.items():
            n[f"{j}_{support}"] = mid[j] - up(a) * w * H
            n[f"{j}_{top}"] = mid[j] + up(a) * w * H
        # support arm: upper arm (nearly) vertical under the shoulder; the forearm
        # lies on the floor pointing at the camera (foreshortened) or, with a
        # straight arm, continues down to the hand
        dx = pose.get("arm_dx", 0.0) * H
        sh = n[f"shoulder_{support}"]
        el = sh + np.array([hs * dx, np.sqrt(max(L["upper_arm"] ** 2 - dx * dx, 0.0))])
        if straight_arm:
            wr = el + (el - sh) / L["upper_arm"] * L["forearm"]
        else:
            wr = el + np.array([hs * 0.1, 0.25]) * L["forearm"]
        n[f"elbow_{support}"], n[f"wrist_{support}"] = el, wr
        n[f"hand_{support}"] = wr + np.array([0.0, 0.02 * H])
        # top arm rests along the body, hand on the hip
        sh = n[f"shoulder_{top}"]
        n[f"elbow_{top}"] = sh - ax(a2) * L["upper_arm"]
        n[f"wrist_{top}"] = n[f"elbow_{top}"] - ax(a2) * 0.8 * L["forearm"] - up(a2) * 0.03 * H
        n[f"hand_{top}"] = n[f"wrist_{top}"] - ax(a2) * 0.04 * H
        for side in (support, top):                       # feet point at the camera
            an = n[f"ankle_{side}"]
            n[f"heel_{side}"] = an - ax(a1) * 0.02 * H
            n[f"toe_{side}"] = an + np.array([0.0, 0.04 * H])
        return n
    return build


def _side_plank_depth(support: str, straight_arm: bool):
    """Where the side-plank figure leaves its drawing (frontal) plane, so that the
    3D body is true from every camera position (``Scenario.out_of_plane``: forward
    offsets as a fraction of the body height).

    * roll: the figure draws a rolled trunk as a narrower shoulder / pelvis stack.
      The stack keeps its width and turns about the body axis: the top side comes
      forward (chest toward the floor), the support side goes back, arms attached.
    * forearm variant: the forearm lies on the floor pointing forward; the short
      stub the figure draws is its foreshortened view."""
    top = "right" if support == "left" else "left"
    fore = 0.0 if straight_arm else float(np.sqrt(1.0 - 0.1 ** 2 - 0.25 ** 2)) * RATIO["forearm"]

    def depth(progress, pose, H):
        r = float(np.sin(np.radians(pose.get("roll", 0.0))))
        o = {f"hip_{top}": 0.06 * r, f"hip_{support}": -0.06 * r}
        for j in ("shoulder", "elbow", "wrist", "hand"):
            o[f"{j}_{top}"] = 0.11 * r
            o[f"{j}_{support}"] = -0.11 * r
        for j in ("wrist", "hand"):
            o[f"{j}_{support}"] += fore
        return o
    return depth


def _rollout_nodes(pose, H, facing):
    """Kneeling ab-wheel figure: knees on the floor, feet behind, both hands on
    the wheel axle which stays at a fixed height above the floor. Legs / trunk
    come from the pose angles, the arms are solved so the hands hold the wheel."""
    n = _side_nodes(pose, H, facing)
    lu, lf = RATIO["upper_arm"] * H, RATIO["forearm"] * H
    bend = np.radians(pose.get("elbow", 172.0))
    reach = np.sqrt(lu * lu + lf * lf - 2 * lu * lf * np.cos(bend))
    axle_y = n["knee"][1] - 0.02 * H                     # knee centre ~5 cm, axle ~9 cm above the floor
    dy = axle_y - n["shoulder"][1]
    dx = np.sqrt(max(reach * reach - dy * dy, 0.0))
    n["wrist"] = n["shoulder"] + np.array([facing * dx, min(dy, reach)])
    n["elbow"] = _two_link(n["shoulder"], n["wrist"], lu, lf, np.array([0.0, 1.0]))
    n["hand"] = n["wrist"] + np.array([facing * 0.02 * H, 0.02 * H])
    n["heel"] = n["ankle"] + np.array([-facing * 0.03 * H, -0.02 * H])   # toes tucked behind
    n["toe"] = n["ankle"] + np.array([-facing * 0.05 * H, 0.035 * H])
    return n


def _crunch_nodes(pose, H, facing):
    """Kneeling cable-crunch figure with a spine that can bend.

    The trunk is a circular arc of constant length from the pelvis to the
    shoulders: ``trunk`` + ``hinge`` is the direction it leaves the pelvis
    (hip flexion tips the whole arc), ``flex`` is the total spinal flexion.
    The chord hip -> shoulder is then shorter (sin(x)/x) and rotated by
    flex / 2, while the neck follows the top of the arc (flex). The hands hold
    the rope beside the head."""
    L = {k: v * H for k, v in RATIO.items()}
    n = {"hip": np.zeros(2)}
    n["knee"] = n["hip"] - _dir(pose["thigh"], facing) * L["thigh"]
    n["ankle"] = n["knee"] - _dir(pose["shank"], facing) * L["shank"]
    base = pose["trunk"] + pose.get("hinge", 0.0)
    flex = pose.get("flex", 0.0)
    half = np.radians(flex) / 2
    chord = L["trunk"] * (np.sin(half) / half if abs(half) > 1e-6 else 1.0)
    n["shoulder"] = n["hip"] + _dir(base + flex / 2, facing) * chord
    nd = _dir(base + flex + pose.get("neck", 0.0), facing)
    ant = np.array([-nd[1] * facing, nd[0] * facing])
    n["ear"] = n["shoulder"] + nd * L["neck"]
    n["nose"] = n["ear"] + ant * 0.055 * H + nd * 0.01 * H
    n["wrist"] = n["ear"] + ant * 0.035 * H + nd * 0.02 * H
    n["elbow"] = _two_link(n["shoulder"], n["wrist"], L["upper_arm"], L["forearm"], ant - nd)
    n["hand"] = n["wrist"] + nd * 0.03 * H
    n["heel"] = n["ankle"] + np.array([-facing * 0.03 * H, -0.02 * H])
    n["toe"] = n["ankle"] + np.array([-facing * 0.05 * H, 0.035 * H])
    return n


# ---------------------------------------------------------------------------
# scenarios
# ---------------------------------------------------------------------------

def register(S: dict) -> None:
    # ---- side plank (isometric): front view, back view, straight arm ----------
    def ramp(secs, start, end):
        return float(np.clip((secs - start) / (end - start), 0.0, 1.0))

    def sp_fault(r, secs, pose, far):
        pose["sag"] += 13.0 * ramp(secs, 13.0, 19.0)      # pelvis sinks with fatigue ...
        pose["roll"] += 38.0 * ramp(secs, 15.6, 18.5)     # ... and the chest rolls toward the floor
        return None

    def sp_back_fault(r, secs, pose, far):
        pose["sag"] += 12.0 * ramp(secs, 13.0, 19.0)
        if secs > 15.6:                                   # trembling once the pelvis has dropped
            pose["sag"] += 4.0 * ramp(secs, 15.6, 16.2) * np.sin(2 * np.pi * 1.3 * secs)
        return None

    def sp_arm_fault(r, secs, pose, far):
        pose["sag"] -= 24.0 * ramp(secs, 15.6, 18.0)      # over-corrects: pelvis pushed far too high
        pose["head"] += 30.0 * ramp(secs, 15.6, 18.0)     # head hangs
        return None

    lying = dict(sag=38.0, roll=0.0, head=0.0)            # set-up: propped on the arm, pelvis still on the floor
    hold = dict(sag=0.0, roll=0.0, head=0.0)
    S["side_plank"] = Scenario(
        "side_plank", view="front", frontal=True, root="ankle", anchor=(0.2, 0.7), size=(720, 520),
        px_per_cm=2.4, build=_side_plank_builder("left", False),
        pose_a=dict(hold, incline=17.0), pose_b=dict(hold, incline=17.0),
        setup_pose=dict(lying, incline=17.0), isometric_s=22.0, fault=sp_fault,
        expect=dict(variant="forearm", faults={"sag": [4, 5], "rotation": [4, 5]}))
    S["side_plank_back"] = Scenario(
        "side_plank_back", exercise="side_plank", view="back", frontal=True, root="ankle",
        anchor=(0.2, 0.7), size=(720, 520), px_per_cm=2.4, build=_side_plank_builder("right", False),
        pose_a=dict(hold, incline=17.0), pose_b=dict(hold, incline=17.0),
        setup_pose=dict(lying, incline=17.0), isometric_s=22.0, fault=sp_back_fault,
        expect=dict(variant="forearm", faults={"sag": [4, 5], "shake": [4, 5]}))
    S["side_plank_straight_arm"] = Scenario(
        "side_plank_straight_arm", exercise="side_plank", view="front", frontal=True, root="ankle",
        anchor=(0.8, 0.72), size=(720, 560), px_per_cm=2.4, build=_side_plank_builder("right", True),
        pose_a=dict(hold, incline=28.5), pose_b=dict(hold, incline=28.5),
        setup_pose=dict(lying, incline=28.5), isometric_s=22.0, fault=sp_arm_fault,
        expect=dict(variant="straight_arm", faults={"hike": [4, 5], "head": [4, 5]}))

    S["side_plank"].out_of_plane = _side_plank_depth("left", False)
    S["side_plank_back"].out_of_plane = _side_plank_depth("right", False)
    S["side_plank_straight_arm"].out_of_plane = _side_plank_depth("right", True)

    # ---- hanging leg raise / knee raise ------------------------------------------
    hang = dict(forearm=0, upper_arm=0, trunk=0, neck=4, thigh=-4, shank=2)
    lr_top = dict(forearm=4, upper_arm=4, trunk=8, neck=12, thigh=-108, shank=-100)
    kr_top = dict(forearm=3, upper_arm=3, trunk=6, neck=10, thigh=-115, shank=-20)

    def lr_fault(r, p, pose, far, phase):
        bulge = 1.5 * p                       # the lumbar spine rounds as the pelvis curls up
        if r == 3:                            # stops at hip flexion: legs to horizontal, no pelvic curl
            for k in ("thigh", "shank"):
                pose[k] = hang[k] + (pose[k] - hang[k]) * 0.72
            bulge = 0.0
        if r >= 3:                            # momentum: the whole body swings under the bar
            sw = 15.0 * p - (10.0 * np.sin(np.pi * p) if phase == "back" else 0.0)
            for k in pose:
                pose[k] += sw
        return bulge
    S["hanging_leg_raise"] = Scenario(
        "hanging_leg_raise", root="wrist", anchor=(0.36, 0.08), size=(600, 800), px_per_cm=3.0,
        pose_a=hang, pose_b=lr_top, concentric_first=True, fault=lr_fault,
        away_s=1.2, back_s=1.8,
        expect=dict(variant="leg_raise", faults={"swing": [4, 5], "reach": [4], "curl": [4]},
                    steady=False))        # the swing changes the path speed of the knee

    def kr_fault(r, p, pose, far, phase):
        q = p
        if r >= 3 and phase == "back":        # the legs are dropped instead of lowered
            q = p ** 4
            for k in pose:
                pose[k] = hang[k] + (kr_top[k] - hang[k]) * q
        bulge = 1.5 * q
        if r == 4:                            # ... and the last rep is only a hip flexion
            pose["thigh"] = hang["thigh"] + (pose["thigh"] - hang["thigh"]) * 0.78
            bulge = 0.0
        return bulge
    S["hanging_leg_raise_knee_raise"] = Scenario(
        "hanging_leg_raise_knee_raise", exercise="hanging_leg_raise", root="wrist", anchor=(0.36, 0.08),
        size=(600, 800), px_per_cm=3.0, pose_a=hang, pose_b=kr_top, concentric_first=True,
        fault=kr_fault, away_s=1.1, back_s=1.8,
        expect=dict(variant="knee_raise", faults={"ecc": [4, 5], "reach_knee": [5], "curl": [5]},
                    steady=False))

    # ---- ab wheel roll-out ---------------------------------------------------------
    kneel = dict(shank=90, thigh=2, trunk=72, neck=74, upper_arm=180, forearm=180)
    stretched = dict(shank=90, thigh=68, trunk=82, neck=84, upper_arm=180, forearm=180)

    def ro_fault(r, p, pose, far):
        if r >= 3:                            # the pelvis drops and the lower back arches when stretched out
            k = 11.0 if r == 3 else 16.0     # worse on the last rep
            pose["thigh"] += k * p
            pose["trunk"] -= k * p
            return -(1.5 if r == 3 else 1.9) * p
        return 0.0
    S["ab_rollout"] = Scenario(
        "ab_rollout", root="knee", anchor=(0.25, 0.68), size=(760, 520), px_per_cm=3.0,
        pose_a=kneel, pose_b=stretched, build=_rollout_nodes, fault=ro_fault,
        away_s=1.8, back_s=1.3,
        expect=dict(variant="kneeling", faults={"sag": [4, 5], "arch": [4, 5]}))

    def ro_partial(r, p, pose, far):
        if r >= 3:                            # rolls out less than half way
            for k in ("thigh", "trunk"):
                pose[k] = kneel[k] + (pose[k] - kneel[k]) * 0.45
        return 0.0
    S["ab_rollout_partial"] = Scenario(
        "ab_rollout_partial", exercise="ab_rollout", root="knee", anchor=(0.25, 0.68), size=(760, 520),
        px_per_cm=3.0, pose_a=kneel, pose_b=stretched, build=_rollout_nodes, fault=ro_partial,
        away_s=1.8, back_s=1.3,
        expect=dict(variant="kneeling", faults={"rom": [4, 5]}, steady=False))

    # ---- cable crunch -----------------------------------------------------------------
    tall = dict(shank=90, thigh=-5, trunk=35, hinge=0, flex=0, neck=5)
    curled = dict(shank=90, thigh=-5, trunk=35, hinge=5, flex=65, neck=5)

    def cc_fault(r, p, pose, far):
        if r >= 3:                            # bows from the hips with a flat back instead of curling
            pose["hinge"] = 45.0 * p
            pose["flex"] = 5.0 * p
            if r == 4:                        # ... and sits back toward the heels
                pose["thigh"] -= 14.0 * p
            return 0.0
        return 1.5 * p                        # the back rounds on a real crunch
    S["cable_crunch"] = Scenario(
        "cable_crunch", root="knee", anchor=(0.42, 0.72), size=(560, 600), px_per_cm=3.0,
        pose_a=tall, pose_b=curled, build=_crunch_nodes, concentric_first=True, fault=cc_fault,
        away_s=1.2, back_s=1.6,
        expect=dict(variant="kneeling",
                    faults={"curl": [4, 5], "hinge": [4, 5], "shorten": [4, 5], "round": [4, 5],
                            "hip_shift": [5]}))
