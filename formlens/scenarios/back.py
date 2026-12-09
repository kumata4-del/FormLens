"""Synthetic scenarios: back (face pull, straight-arm pulldown, back extension)
and the 3D bodies of the older back scenarios defined in ``formlens/synthetic.py``."""
from __future__ import annotations

import numpy as np

from ..synthetic import RATIO, Scenario, _dir, _interp, _side_nodes


# ---------------------------------------------------------------------------
# face pull: the elbows flare toward the camera, so the upper arm is
# foreshortened in the side view. The pose carries the elbow position directly
# (``elb_fwd`` / ``elb_up`` in upper-arm lengths from the shoulder) and the
# projected forearm direction (``forearm``, deg from straight up).
# ---------------------------------------------------------------------------

def _face_pull_nodes(pose: dict, H: float, facing: float) -> dict:
    n = _side_nodes(pose, H, facing)
    lu, lf = RATIO["upper_arm"] * H, RATIO["forearm"] * H
    n["elbow"] = n["shoulder"] + np.array([facing * pose["elb_fwd"] * lu, -pose["elb_up"] * lu])
    fa = _dir(pose["forearm"], facing)
    n["wrist"] = n["elbow"] + fa * lf
    n["hand"] = n["wrist"] + fa * 0.04 * H
    return n


def _face_pull_flare(progress: float, pose: dict, H: float) -> dict:
    """3D body of the face pull figure: the elbow leaves the sagittal plane by
    exactly what its side-view projection is short of the upper arm's length
    (elbows flaring out to the side); the forearm stays in its own sagittal
    plane, so wrist and hand sit at the elbow's lateral offset."""
    lat = RATIO["upper_arm"] * float(np.sqrt(max(1.0 - pose["elb_fwd"] ** 2 - pose["elb_up"] ** 2, 0.0)))
    return {"elbow": lat, "wrist": lat, "hand": lat}


# ---------------------------------------------------------------------------
# lat pulldown (figure defined in synthetic.py): the hands hold the bar wider
# than the shoulders. LAT_GRIP is the extra half width (fraction of the body
# height): grip = (0.11 + 0.05) / 0.11 = 1.45 x shoulder width, a standard grip.
# The elbows are on the shoulder-hand line with the arms long and flare out to
# the hands' width at the bottom.
# ---------------------------------------------------------------------------
LAT_GRIP = 0.05


def _lat_grip(progress: float, pose: dict | None = None, H: float = 0.0) -> dict:
    return {"elbow": LAT_GRIP * (0.56 + 0.44 * progress), "wrist": LAT_GRIP, "hand": LAT_GRIP}


def _lat_grip_post(n: dict, progress: float, H: float, facing: float) -> None:
    """Shorten the side-view projection of the arm by its lateral part, so the
    3D upper arm / forearm keep their true length (< 1.5 % in the picture)."""
    g = _lat_grip(progress)
    lu, lf = RATIO["upper_arm"] * H, RATIO["forearm"] * H
    ua = (n["elbow"] - n["shoulder"]) / np.linalg.norm(n["elbow"] - n["shoulder"])
    fa = (n["wrist"] - n["elbow"]) / np.linalg.norm(n["wrist"] - n["elbow"])
    n["elbow"] = n["shoulder"] + ua * np.sqrt(lu ** 2 - (g["elbow"] * H) ** 2)
    n["wrist"] = n["elbow"] + fa * np.sqrt(lf ** 2 - ((g["wrist"] - g["elbow"]) * H) ** 2)
    n["hand"] = n["wrist"] + fa * 0.04 * H


# ---------------------------------------------------------------------------
# back extension: legs fixed on the bench at ``leg`` deg (45 = incline bench,
# 90 = horizontal), the torso hinges by ``flex`` deg about the hip; neck and
# the arms (crossed on the chest) are given relative to the trunk.
# ---------------------------------------------------------------------------

def _back_ext_nodes(pose: dict, H: float, facing: float) -> dict:
    leg = pose["leg"]
    tr = leg + pose["flex"]
    n = _side_nodes(dict(shank=leg, thigh=leg, trunk=tr, neck=tr + pose["neck_rel"],
                         upper_arm=tr + pose["ua_rel"], forearm=tr + pose["fa_rel"]), H, facing)
    # feet on the foot plate, perpendicular to the leg line
    lfoot = RATIO["foot"] * H
    axis, plate = _dir(leg, facing), _dir(leg + 90, facing)
    n["heel"] = n["ankle"] - axis * 0.04 * H - plate * 0.25 * lfoot
    n["toe"] = n["heel"] + plate * lfoot
    return n


def _retime(pose: dict, a: dict, b: dict, q: float, curve: dict | None = None) -> None:
    """Re-pose at progress ``q`` instead of the timeline's progress (faults that
    change the tempo of one phase: letting the weight drop, diving down)."""
    pose.update(_interp(a, b, q, curve))


def register(S: dict) -> None:
    # ---- lat pulldown (base library): a real grip width for the 3D body ----
    S["lat_pulldown"].post = _lat_grip_post
    S["lat_pulldown"].out_of_plane = _lat_grip

    # ---- chin-up filmed from the side, kipping on the last reps ---------------
    # (the base library's pull-up is a strict wide-grip set filmed from behind,
    # where the fore-aft leg swing is the depth axis)
    cu_a = dict(shank=3, thigh=-3, trunk=0, neck=0, upper_arm=0, forearm=0)
    cu_b = dict(shank=3, thigh=-3, trunk=-8, neck=-5, upper_arm=165, forearm=8)

    def chin_up_kip_fault(r, p, pose, far, phase):
        pose["forearm"] -= 24 * np.sin(np.pi * p)      # elbows travel in front of the bar mid-way
        if r >= 3 and phase == "away":                 # fatigue: the legs swing forward to get up
            k = float(np.sin(np.pi * p))
            pose["thigh"] -= 38 * k
            pose["shank"] -= 22 * k
        return None
    S["chin_up_kip"] = Scenario(
        "chin_up_kip", exercise="pull_up", root="wrist", anchor=(0.45, 0.12), size=(480, 720), px_per_cm=2.4,
        pose_a=cu_a, pose_b=cu_b, fault=chin_up_kip_fault, concentric_first=True, away_s=1.0, back_s=2.0,
        expect=dict(variant="chin_up", faults={"kip": [4, 5], "hip_kip": [4, 5]}))

    # ---- face pull ---------------------------------------------------------
    fp_a = dict(shank=2, thigh=-2, trunk=-3, neck=0, upper_arm=84, forearm=86, elb_fwd=0.99, elb_up=0.06)
    fp_b = dict(shank=2, thigh=-2, trunk=-3, neck=0, upper_arm=84, forearm=5, elb_fwd=-0.12, elb_up=-0.06)
    fp_curve = dict(forearm=1.5)         # the forearm turns upright late in the pull
    fp = dict(root="ankle", anchor=(0.36, 0.9), size=(520, 760), px_per_cm=2.6, pose_a=fp_a, pose_b=fp_b,
              curve=fp_curve, build=_face_pull_nodes, out_of_plane=_face_pull_flare, concentric_first=True,
              away_s=1.0, turn_s=0.3, back_s=1.7)

    def face_pull_fault(r, p, pose, far):
        if r == 3:                 # no external rotation: the forearms stay pointing at the pulley
            pose["forearm"] += 46 * p
        if r == 4:                 # elbows drop below the shoulder line + leaning back to move the weight
            pose["elb_up"] -= 0.36 * p
            pose["trunk"] -= 16 * p
        return None
    S["face_pull"] = Scenario(
        "face_pull", fault=face_pull_fault, **fp,
        expect=dict(variant="standard",
                    faults={"ext_rot": [4], "elbow_height": [5], "cheat": [5], "lean_back": [5]}))

    def face_pull_short_fault(r, p, pose, far, phase):
        if r >= 3:                 # fatigue: the pull stops in front of the shoulders, the stack drops back
            q = p ** 6 if phase == "back" else p
            _retime(pose, fp_a, fp_b, q, fp_curve)
            pose["elb_fwd"] += 0.42 * q
        return None
    S["face_pull_short"] = Scenario(
        "face_pull_short", exercise="face_pull", fault=face_pull_short_fault, **fp,
        expect=dict(variant="standard", steady=False, faults={"rom": [4, 5], "ecc": [4, 5]}))

    # ---- straight-arm pulldown ----------------------------------------------
    sap_a = dict(shank=6, thigh=-10, trunk=25, neck=28, upper_arm=58, forearm=42)
    sap_b = dict(shank=6, thigh=-10, trunk=25, neck=28, upper_arm=192, forearm=176)
    sap = dict(root="ankle", anchor=(0.36, 0.92), size=(520, 780), px_per_cm=2.6, pose_a=sap_a, pose_b=sap_b,
               concentric_first=True, away_s=1.1, turn_s=0.3, back_s=2.0)

    def sap_fault(r, p, pose, far):
        if r == 3:                 # elbows bend on the way down and press out at the bottom (pressdown)
            pose["forearm"] -= 48 * np.sin(np.pi * p)
        if r == 4:                 # folds onto the bar with the body and stops short of the thighs
            pose["trunk"] += 14 * p
            pose["neck"] += 14 * p
            pose["upper_arm"] -= 22 * p
            pose["forearm"] -= 22 * p
        return None
    S["straight_arm_pulldown"] = Scenario(
        "straight_arm_pulldown", fault=sap_fault, **sap,
        expect=dict(variant="standard", steady=False,   # the faults bend the bar path and cut the ROM
                    faults={"elbow_bend": [4], "elbow_fix": [4], "sway": [5], "rom_bottom": [5]}))

    def sap_rushed_fault(r, p, pose, far, phase):
        if r >= 3 and phase == "back":     # lets the cable yank the arms back up
            _retime(pose, sap_a, sap_b, p ** 4)
        return None
    S["straight_arm_pulldown_rushed"] = Scenario(
        "straight_arm_pulldown_rushed", exercise="straight_arm_pulldown", fault=sap_rushed_fault, **sap,
        expect=dict(variant="standard", steady=False, faults={"ecc": [4, 5]}))

    # ---- back extension -------------------------------------------------------
    arms = dict(neck_rel=4, ua_rel=160, fa_rel=-12)     # arms crossed on the chest

    def overshoot(p):
        """Swinging up with momentum: 0..1 bump over the way up (progress 1 -> 0)
        that peaks at progress 0.2 and fades out as the body settles on the leg line."""
        return float(p * (1.0 - p) ** 4 / 0.08192)

    def back_ext_fault(r, p, pose, far, phase):
        if r == 3:                 # lowers by rounding the spine instead of hinging: back + head curl
            pose["neck_rel"] += 32 * p
            return 1.4 * float(np.clip((p - 0.35) / 0.65, 0, 1))
        if r == 4 and phase == "back":     # swings up into hyperextension, lumbar arch at the top
            k = overshoot(p)
            pose["flex"] -= 30 * k
            pose["neck_rel"] -= 8 * k
            return -1.4 * k
        return 0.0
    S["back_extension"] = Scenario(
        "back_extension", root="hip", anchor=(0.42, 0.45), size=(640, 600), px_per_cm=2.6,
        pose_a=dict(arms, leg=45, flex=0), pose_b=dict(arms, leg=45, flex=80),
        build=_back_ext_nodes, fault=back_ext_fault, away_s=2.0, turn_s=0.3, back_s=1.5,
        expect=dict(variant="incline", steady=False,
                    faults={"round": [4], "spine_line": [4], "over_ext": [5], "arch": [5]}))

    hz_a, hz_b = dict(arms, leg=90, flex=0), dict(arms, leg=90, flex=78)

    def shallow_fault(r, p, pose, far, phase):
        if r >= 3:                 # fatigue: dives down quickly and turns around well short of the bottom
            if phase == "away":
                _retime(pose, hz_a, hz_b, 1.0 - (1.0 - p) ** 5)
            pose["flex"] *= 0.5
        return 0.0
    S["back_extension_horizontal"] = Scenario(
        "back_extension_horizontal", exercise="back_extension", root="hip", anchor=(0.45, 0.4),
        size=(720, 560), px_per_cm=2.6, pose_a=hz_a, pose_b=hz_b,
        build=_back_ext_nodes, fault=shallow_fault, away_s=2.0, turn_s=0.3, back_s=1.5,
        expect=dict(variant="horizontal", steady=False, faults={"depth": [4, 5], "ecc": [4, 5]}))
