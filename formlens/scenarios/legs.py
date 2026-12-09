"""Synthetic scenarios: legs (deadlift, Romanian deadlift, hip thrust, lunge, leg press).

Every figure is a true 3D body: where a 2D figure leaves its drawing plane
(abducted sumo thighs seen from the side, a bent-over trunk or a lunge seen
from the front, elbows pointing out in a hip thrust) the missing coordinate is
derived from the segment lengths and declared as ``Scenario.out_of_plane``, so
the same set can be filmed from any camera position.
"""
from __future__ import annotations

import numpy as np

from ..synthetic import RATIO, Scenario, _dir

CM = 1.0 / 175.0   # figure height fraction per cm (the synthetic athlete is 175 cm)


# ---------------------------------------------------------------------------
# generic sagittal figure with optional foreshortening
# ---------------------------------------------------------------------------

def _figure(pose: dict, H: float, facing: float) -> dict:
    """Like synthetic._side_nodes, plus ``thigh_len`` / ``shank_len`` /
    ``foot_len`` factors for segments that point out of the sagittal plane
    (abducted thighs, turned-out feet) and therefore look shorter."""
    L = {k: v * H for k, v in RATIO.items()}
    n = {"hip": np.zeros(2)}
    n["knee"] = n["hip"] - _dir(pose["thigh"], facing) * L["thigh"] * pose.get("thigh_len", 1.0)
    n["ankle"] = n["knee"] - _dir(pose["shank"], facing) * L["shank"] * pose.get("shank_len", 1.0)
    n["shoulder"] = n["hip"] + _dir(pose["trunk"], facing) * L["trunk"]
    nd = _dir(pose.get("neck", pose["trunk"]), facing)
    n["ear"] = n["shoulder"] + nd * L["neck"]
    n["elbow"] = n["shoulder"] + _dir(pose["upper_arm"], facing) * L["upper_arm"]
    n["wrist"] = n["elbow"] + _dir(pose["forearm"], facing) * L["forearm"]
    n["hand"] = n["wrist"] + _dir(pose["forearm"], facing) * 0.04 * H
    foot = L["foot"] * pose.get("foot_len", 1.0)
    n["heel"] = n["ankle"] + np.array([-facing * 0.25 * foot, 0.04 * H])
    n["toe"] = n["heel"] + np.array([facing * foot, 0.0])
    ant = np.array([-nd[1] * facing, nd[0] * facing])
    n["nose"] = n["ear"] + ant * 0.055 * H + nd * 0.01 * H
    return n


def _hang_arm(n: dict, bar_x: float, H: float) -> None:
    """Straight arm from the shoulder down to a bar at image x = ``bar_x``."""
    la = (RATIO["upper_arm"] + RATIO["forearm"]) * H
    dx = float(np.clip(bar_x - n["shoulder"][0], -0.95 * la, 0.95 * la))
    d = np.array([dx, np.sqrt(la * la - dx * dx)]) / la
    n["elbow"] = n["shoulder"] + d * RATIO["upper_arm"] * H
    n["wrist"] = n["shoulder"] + d * la
    n["hand"] = n["wrist"] + d * 0.04 * H


def _depth(a, b, length: float) -> float:
    """Out-of-plane extent (px) of a segment of true ``length`` drawn from a to b."""
    return float(np.sqrt(max(length * length - float(np.sum((np.asarray(b) - np.asarray(a)) ** 2)), 0.0)))


# ---------------------------------------------------------------------------
# deadlift: the bar hangs from straight arms at ``bar`` cm in front of the
# midfoot (the lats keep it there; the arm angle follows)
# ---------------------------------------------------------------------------

def _deadlift_nodes(pose: dict, H: float, facing: float) -> dict:
    n = _figure(pose, H, facing)
    midfoot = 0.5 * (n["heel"][0] + n["toe"][0])
    _hang_arm(n, midfoot + facing * pose.get("bar", 0.0) * CM * H, H)
    return n


# sumo seen from the side: ``thigh_len`` is the foreshortening of the abducted
# thigh (the knee points out to the side by the missing length); the foot stays
# planted ``stance`` cm outside the hip joint, which fixes the shank
SUMO_STANCE = 33.7


def _sumo_splay(pose: dict, H: float) -> tuple:
    """(knee, ankle) offset to the side of the hip joint (px) and the
    foreshortening of the shank that keeps the foot planted."""
    lt, ls = RATIO["thigh"] * H, RATIO["shank"] * H
    knee = lt * float(np.sqrt(max(1.0 - pose.get("thigh_len", 1.0) ** 2, 0.0)))
    ankle = pose.get("stance", SUMO_STANCE) * CM * H
    shank_len = float(np.sqrt(max(1.0 - ((ankle - knee) / ls) ** 2, 0.0)))
    return knee, ankle, shank_len


def _sumo_nodes(pose: dict, H: float, facing: float) -> dict:
    return _deadlift_nodes({**pose, "shank_len": _sumo_splay(pose, H)[2]}, H, facing)


def _sumo_out_of_plane(progress: float, pose: dict, H: float) -> dict:
    """Lateral position of the legs of the side-view sumo figure (3D body)."""
    knee, ankle, _ = _sumo_splay(pose, H)
    foot = RATIO["foot"] * H * float(np.sqrt(max(1.0 - pose.get("foot_len", 1.0) ** 2, 0.0)))   # toes turned out
    return {"knee": knee / H, "ankle": ankle / H, "heel": (ankle - 0.25 * foot) / H,
            "toe": (ankle + 0.75 * foot) / H}


def _deadlift_front_body(pose: dict, H: float, view: str) -> tuple:
    """Frontal deadlift as a 3D body -> (frontal nodes, forward offsets in px).

    Lengths in cm: ``stance`` / ``knee_w`` (half spacing of the ankles /
    knees), ``knee_h`` / ``hip_h`` (heights above the ankles), ``trunk``
    (forward lean, which foreshortens the torso), ``tilt`` (left hand higher
    than the right). The depth of every joint follows from the segment
    lengths: knees in front of the ankles, hips behind the knees, shoulders in
    front of the hips by the lean, straight arms down to a bar over the mid-foot."""
    k = CM * H
    shw, hpw = 0.11 * H, 0.06 * H
    sgn = {"left": 1.0, "right": -1.0} if view == "front" else {"left": -1.0, "right": 1.0}
    lean = np.radians(pose["trunk"])
    sh_y = -(pose["hip_h"] * k + RATIO["trunk"] * H * np.cos(lean))
    arm = (RATIO["upper_arm"] + RATIO["forearm"]) * H
    ua = RATIO["upper_arm"] * H / arm
    out, fwd = {}, {}
    for side in ("left", "right"):
        s = sgn[side]
        ankle = np.array([s * pose["stance"] * k, 0.0])
        knee = np.array([s * pose["knee_w"] * k, -pose["knee_h"] * k])
        hip = np.array([s * hpw, -pose["hip_h"] * k])
        knee_f = _depth(knee, ankle, RATIO["shank"] * H)
        hip_f = knee_f - _depth(hip, knee, RATIO["thigh"] * H)
        sh_f = hip_f + RATIO["trunk"] * H * np.sin(lean)
        bar_f = 0.02 * H                                        # over the mid-foot
        reach = float(np.clip(sh_f - bar_f, -0.95 * arm, 0.95 * arm))
        down = float(np.sqrt(arm * arm - reach * reach))
        sh = np.array([s * shw, sh_y])
        tilt = (0.5 if side == "left" else -0.5) * pose.get("tilt", 0.0) * k
        wr = sh + np.array([0.0, down - tilt])
        out.update({
            f"ankle_{side}": ankle, f"knee_{side}": knee, f"hip_{side}": hip, f"shoulder_{side}": sh,
            f"elbow_{side}": sh + np.array([0.0, ua * down - 0.5 * tilt]), f"wrist_{side}": wr,
            f"hand_{side}": wr + np.array([0.0, 0.04 * H]),
            f"heel_{side}": ankle + np.array([0.0, 0.035 * H]),
            f"toe_{side}": ankle + np.array([s * 0.05 * H, 0.05 * H]),
            f"ear_{side}": np.array([s * 0.045 * H, sh_y - 0.12 * H]),
        })
        head_f = sh_f + RATIO["neck"] * H * np.sin(lean)
        fwd.update({f"knee_{side}": knee_f, f"hip_{side}": hip_f, f"shoulder_{side}": sh_f,
                    f"elbow_{side}": sh_f - ua * reach, f"wrist_{side}": sh_f - reach,
                    f"hand_{side}": sh_f - reach, f"ear_{side}": head_f, "nose": head_f})
    out["nose"] = np.array([0.0, sh_y - 0.115 * H])
    return out, fwd


def _deadlift_front_nodes(pose: dict, H: float, view: str) -> dict:
    return _deadlift_front_body(pose, H, view)[0]


def _deadlift_front_out_of_plane(progress: float, pose: dict, H: float) -> dict:
    return {n: v / H for n, v in _deadlift_front_body(pose, H, "front")[1].items()}


def _joint(a, b, la: float, lb: float, toward) -> np.ndarray:
    """Middle joint of a two-link chain a -(la)- joint -(lb)- b; of the two
    solutions the one on the ``toward`` side of the line a-b."""
    d = b - a
    dist = float(np.hypot(*d))
    u = d / max(dist, 1e-9)
    dist = float(np.clip(dist, abs(la - lb) + 1e-6, la + lb - 1e-6))
    x = (la * la - lb * lb + dist * dist) / (2 * dist)
    h = float(np.sqrt(max(la * la - x * x, 0.0)))
    nrm = np.array([-u[1], u[0]])
    if float(np.dot(nrm, toward)) < 0:
        nrm = -nrm
    return a + u * x + nrm * h


def _head(n: dict, neck: float, H: float, facing: float) -> None:
    nd = _dir(neck, facing)
    n["ear"] = n["shoulder"] + nd * RATIO["neck"] * H
    ant = np.array([-nd[1] * facing, nd[0] * facing])
    n["nose"] = n["ear"] + ant * 0.055 * H + nd * 0.01 * H


# ---------------------------------------------------------------------------
# Romanian deadlift: the bar slides down the legs, ``gap`` cm in front of the
# leg line (hip - knee - ankle) at the height of the hands
# ---------------------------------------------------------------------------

def _rdl_nodes(pose: dict, H: float, facing: float) -> dict:
    n = _figure(pose, H, facing)
    la = (RATIO["upper_arm"] + RATIO["forearm"]) * H
    x = n["hip"][0]
    for _ in range(8):
        dx = float(np.clip(x - n["shoulder"][0], -0.95 * la, 0.95 * la))
        y = n["shoulder"][1] + np.sqrt(la * la - dx * dx)
        a, b = (n["hip"], n["knee"]) if y <= n["knee"][1] else (n["knee"], n["ankle"])
        t = float(np.clip((y - a[1]) / max(b[1] - a[1], 1e-6), 0, 1))
        x = a[0] + (b[0] - a[0]) * t + facing * pose.get("gap", 0.0) * CM * H
    _hang_arm(n, x, H)
    return n


# ---------------------------------------------------------------------------
# hip thrust: closed chain between the feet on the floor and the shoulders on
# a bench (``bench_x`` cm behind the ankles, ``bench_h`` cm above them); the
# trunk angle drives the hips up and down
# ---------------------------------------------------------------------------

def _hip_thrust_nodes(pose: dict, H: float, facing: float) -> dict:
    k = CM * H
    L = {key: v * H for key, v in RATIO.items()}
    n = {"ankle": np.zeros(2)}
    n["shoulder"] = np.array([-facing * pose.get("bench_x", 93.3) * k, -pose.get("bench_h", 43.0) * k])
    n["hip"] = n["shoulder"] - _dir(pose["trunk"], facing) * L["trunk"]
    n["knee"] = _joint(n["hip"], n["ankle"], L["thigh"], L["shank"], np.array([facing, -1.0]))
    _head(n, pose["neck"], H, facing)
    # hands hold the bar on the hip crease; the elbows point out to the sides,
    # so the arms look shortened from the side
    n["wrist"] = n["hip"] + np.array([facing * 4.0 * k, -9.0 * k])
    n["hand"] = n["wrist"].copy()
    frac = RATIO["upper_arm"] / (RATIO["upper_arm"] + RATIO["forearm"])
    n["elbow"] = n["shoulder"] + (n["wrist"] - n["shoulder"]) * frac + np.array([0.0, 3.0 * k])
    n["heel"] = n["ankle"] + np.array([-facing * 0.25 * L["foot"], 0.04 * H])
    n["toe"] = n["heel"] + np.array([facing * L["foot"], 0.0])
    return n


def _hip_thrust_out_of_plane(progress: float, pose: dict, H: float) -> dict:
    """The elbows point out to the sides (the arms are drawn shortened)."""
    n = _hip_thrust_nodes(pose, H, 1.0)
    elbow = _depth(n["shoulder"], n["elbow"], RATIO["upper_arm"] * H)
    wrist = elbow - _depth(n["elbow"], n["wrist"], RATIO["forearm"] * H)
    return {"elbow": elbow / H, "wrist": wrist / H, "hand": wrist / H}


# ---------------------------------------------------------------------------
# leg press (45-degree sled): back and shoulders fixed on the pad, the feet
# travel along the rail; ``knee`` (deg) drives the sled, ``lift`` (cm) is the
# pelvis rolling off the seat
# ---------------------------------------------------------------------------

def _leg_press_nodes(pose: dict, H: float, facing: float) -> dict:
    k = CM * H
    L = {key: v * H for key, v in RATIO.items()}
    a = np.radians(pose.get("rail", 45.0))
    rail = np.array([facing * np.cos(a), -np.sin(a)])
    up = np.array([-facing * np.sin(a), -np.cos(a)])          # along the foot plate, toes up
    n = {"pin": np.zeros(2)}                                 # hip joint with the pelvis flat on the seat
    n["shoulder"] = n["pin"] + _dir(pose["trunk"], facing) * L["trunk"]
    lt, ls = L["thigh"], L["shank"]
    d = np.sqrt(lt * lt + ls * ls - 2 * lt * ls * np.cos(np.radians(pose["knee"])))
    n["ankle"] = n["pin"] + rail * d
    off = _dir(pose["trunk"] + 90.0, facing)                 # away from the seat, perpendicular to the back rest
    n["hip"] = n["pin"] + off * pose.get("lift", 0.0) * k
    n["knee"] = _joint(n["hip"], n["ankle"], lt, ls, up)
    _head(n, pose["neck"], H, facing)
    n["wrist"] = n["pin"] + np.array([facing * 6.0 * k, 4.0 * k])   # handles beside the seat
    n["hand"] = n["wrist"] + np.array([facing * 0.04 * H, 0.0])
    n["elbow"] = _joint(n["shoulder"], n["wrist"], L["upper_arm"], L["forearm"], np.array([-facing, 1.0]))
    n["heel"] = n["ankle"] + rail * 0.04 * H - up * 0.25 * L["foot"]
    n["toe"] = n["heel"] + up * L["foot"]
    return n


# ---------------------------------------------------------------------------
# lunge: one foot stays planted (the "pin"), the other one travels. Positions
# in cm relative to the planted ankle, x along the facing direction, y up:
# hip_x / hip_y, step_x / step_y (travelling ankle), plant_y (planted heel
# rising onto the toes). The far-side figure is requested with ``is_far``.
# ---------------------------------------------------------------------------

def _lunge_nodes(near_planted: bool):
    def build(pose: dict, H: float, facing: float) -> dict:
        k = CM * H
        L = {key: v * H for key, v in RATIO.items()}
        V = lambda x, y: np.array([facing * x * k, -y * k])
        planted = (pose.get("is_far", 0.0) < 0.5) == near_planted
        lift = pose.get("plant_y", 0.0) if planted else pose.get("step_y", 0.0)
        n = {"pin": np.zeros(2), "hip": V(pose["hip_x"], pose["hip_y"])}
        n["ankle"] = V(0.0, lift) if planted else V(pose["step_x"], lift)
        n["knee"] = _joint(n["hip"], n["ankle"], L["thigh"], L["shank"], np.array([facing, 0.0]))
        # foot: flat, or pivoting on the ball of the foot when the heel rises
        toe0 = complex(0.75 * L["foot"], 0.04 * H)
        heel0 = complex(-0.25 * L["foot"], 0.04 * H)
        drop = min(0.04 * H + lift * k, 0.98 * abs(toe0))
        toe1 = complex(np.sqrt(abs(toe0) ** 2 - drop ** 2), drop)
        heel1 = heel0 * (toe1 / toe0)
        n["toe"] = n["ankle"] + np.array([facing * toe1.real, toe1.imag])
        n["heel"] = n["ankle"] + np.array([facing * heel1.real, heel1.imag])
        n["shoulder"] = n["hip"] + _dir(pose["trunk"], facing) * L["trunk"]
        _head(n, pose.get("neck", pose["trunk"]), H, facing)
        n["elbow"] = n["shoulder"] + _dir(pose.get("upper_arm", 178), facing) * L["upper_arm"]
        n["wrist"] = n["elbow"] + _dir(pose.get("forearm", 178), facing) * L["forearm"]
        n["hand"] = n["wrist"] + _dir(pose.get("forearm", 178), facing) * 0.04 * H
        return n
    return build


def _lunge_front_nodes(pose: dict, H: float, view: str) -> dict:
    """Lunge seen from the front, the left leg in front. Lengths in cm:
    ``drop`` (descent of the pelvis), ``rear_up`` (the rear foot is farther
    from the camera and appears higher), ``knee_in`` (front knee toward the
    midline). The front thigh points at the camera and is foreshortened."""
    k = CM * H
    L = {key: v * H for key, v in RATIO.items()}
    shw, hpw = 0.11 * H, 0.06 * H
    sgn = {"left": 1.0, "right": -1.0} if view == "front" else {"left": -1.0, "right": 1.0}
    q = pose["drop"] / 35.0
    hip_y = -(85.5 - pose["drop"]) * k
    sh_y = hip_y - L["trunk"]
    out = {}
    for side in ("left", "right"):
        s = sgn[side]
        hip = np.array([s * hpw, hip_y])
        sh = np.array([s * shw, sh_y])
        if side == "left":      # front leg: the shank stays near vertical
            ankle = np.array([s * (hpw + 1.0 * k), 0.0])
            knee_y = -(43.0 - 1.0 * q) * k
            t = (knee_y - hip[1]) / (ankle[1] - hip[1])
            knee = np.array([hip[0] + (ankle[0] - hip[0]) * t - s * pose.get("knee_in", 0.0) * k, knee_y])
        else:                   # rear leg: knee toward the floor, foot behind
            ankle = np.array([s * (hpw + 1.0 * k), -pose["rear_up"] * k])
            knee = np.array([s * (hpw + 0.5 * k), -(43.0 - 35.0 * q) * k])
        wr = sh + np.array([s * 0.03 * H, (RATIO["upper_arm"] + RATIO["forearm"]) * H])
        out.update({
            f"hip_{side}": hip, f"knee_{side}": knee, f"ankle_{side}": ankle, f"shoulder_{side}": sh,
            f"elbow_{side}": sh + np.array([s * 0.02 * H, L["upper_arm"]]), f"wrist_{side}": wr,
            f"hand_{side}": wr + np.array([0.0, 0.04 * H]),
            f"heel_{side}": ankle + np.array([0.0, 0.035 * H]),
            f"toe_{side}": ankle + np.array([s * 0.02 * H, 0.05 * H]),
            f"ear_{side}": np.array([s * 0.045 * H, sh_y - 0.12 * H]),
        })
    out["nose"] = np.array([0.0, sh_y - 0.115 * H])
    return out


def _lunge_front_out_of_plane(progress: float, pose: dict, H: float) -> dict:
    """Depth of the legs of the frontal lunge figure (3D body): the front
    (left) knee is in front of the hip by the foreshortening of the thigh and
    over the foot; the rear knee hangs just behind the hip, its shank reaches
    back to the rear foot."""
    n = _lunge_front_nodes(pose, H, "front")
    lt, ls = RATIO["thigh"] * H, RATIO["shank"] * H
    knee_f = _depth(n["hip_left"], n["knee_left"], lt)
    ankle_f = knee_f - _depth(n["knee_left"], n["ankle_left"], ls)
    knee_r = -_depth(n["hip_right"], n["knee_right"], lt)
    ankle_r = knee_r - _depth(n["knee_right"], n["ankle_right"], ls)
    out = {"knee_left": knee_f, "knee_right": knee_r}
    for name in ("ankle", "heel", "toe"):
        out[f"{name}_left"], out[f"{name}_right"] = ankle_f, ankle_r
    return {key: v / H for key, v in out.items()}


def register(S: dict) -> None:
    # ---- deadlift (conventional, side) ------------------------------------------
    def dl_fault(r, p, pose, far, phase):
        if r < 3:
            return 0.0
        if phase == "away":            # the hips shoot up as the bar breaks the floor
            k = float(np.sin(np.pi * min(1.0, p / 0.55)))
            pose["thigh"] += 13 * k
            pose["shank"] -= 3 * k
            pose["trunk"] += 23 * k
        if r == 4:                     # ... and the bar swings away from the legs
            pose["bar"] += 10 * float(np.sin(np.pi * p))
        return 1.5 * float(np.clip(1.0 - p / 0.8, 0, 1))   # back rounds under the load, straightens at lockout
    S["deadlift"] = Scenario(
        "deadlift", root="ankle", anchor=(0.42, 0.9), size=(560, 640), px_per_cm=2.6,
        pose_a=dict(shank=8, thigh=-58, trunk=66, neck=54, upper_arm=180, forearm=180, bar=0.0),
        pose_b=dict(shank=1, thigh=-2, trunk=2, neck=6, upper_arm=180, forearm=180, bar=2.5),
        curve=dict(trunk=1.5, neck=1.5, shank=0.6), build=_deadlift_nodes, fault=dl_fault,
        equipment="bar_hands", concentric_first=True, away_s=1.3, turn_s=0.4, back_s=1.5, rest_s=0.8,
        expect=dict(variant="conventional", steady=False,
                    faults={"hip_shoot": [4, 5], "round": [4, 5], "bar_path": [5]}))

    # ---- sumo deadlift, side view: abducted thighs are foreshortened ---------------
    def sumo_fault(r, p, pose, far):
        if r == 3:                     # stops short of the lockout
            pose["trunk"] += 11 * p
            pose["thigh"] -= 10 * p
        if r == 4:                     # leans back and hyperextends the lumbar spine at the top
            k = float(np.clip((p - 0.7) / 0.3, 0, 1))
            pose["trunk"] -= 13 * k
            pose["neck"] -= 13 * k
            return -1.4 * k
        return 0.0
    S["deadlift_sumo"] = Scenario(
        "deadlift_sumo", exercise="deadlift", root="ankle", anchor=(0.42, 0.9), size=(560, 640), px_per_cm=2.6,
        pose_a=dict(shank=8, thigh=-80, trunk=45, neck=36, upper_arm=180, forearm=180, bar=0.0,
                    thigh_len=0.66, foot_len=0.78),
        pose_b=dict(shank=1, thigh=-2, trunk=2, neck=6, upper_arm=180, forearm=180, bar=2.5,
                    thigh_len=0.92, foot_len=0.78),
        curve=dict(trunk=1.3, neck=1.3, shank=0.6), build=_sumo_nodes, out_of_plane=_sumo_out_of_plane,
        fault=sumo_fault,
        equipment="bar_hands", concentric_first=True, away_s=1.3, turn_s=0.4, back_s=1.5, rest_s=0.8,
        expect=dict(variant="sumo", faults={"lockout": [4], "lean_back": [5]}))

    # ---- sumo deadlift, front view: classified from the stance width ---------------
    def sumo_front_fault(r, p, pose, far):
        if r >= 3:                     # one side leads: the bar tilts during the pull
            pose["tilt"] = 7.0 * float(np.sin(np.pi * p))
        return None
    S["deadlift_sumo_front"] = Scenario(
        "deadlift_sumo_front", exercise="deadlift", view="front", frontal=True, root="ankle",
        anchor=(0.5, 0.9), size=(560, 640), px_per_cm=2.6,
        pose_a=dict(stance=38, knee_w=37, knee_h=41, hip_h=46, trunk=45, tilt=0.0),
        # lockout: the legs straight from the hip joints to the feet (a hip at 79 cm
        # over this stance would leave the knees bent 25 deg in 3D)
        pose_b=dict(stance=38, knee_w=24.2, knee_h=40.7, hip_h=81.3, trunk=2, tilt=0.0),
        build=_deadlift_front_nodes, out_of_plane=_deadlift_front_out_of_plane, fault=sumo_front_fault,
        concentric_first=True,
        away_s=1.3, turn_s=0.4, back_s=1.5, rest_s=0.8,
        expect=dict(variant="sumo", faults={"bar_level": [4, 5]}))

    # ---- Romanian deadlift -----------------------------------------------------
    def rdl_fault(r, p, pose, far):
        if r < 3:
            return 0.0
        pose["gap"] += 13 * p          # the bar drifts away from the legs ...
        if r == 4:                     # ... and the knees give way: the hinge turns into a squat
            pose["shank"] += 20 * p
            pose["thigh"] -= 16 * p
        return 1.5 * p                 # the lower back rounds toward the bottom
    S["romanian_deadlift"] = Scenario(
        "romanian_deadlift", root="ankle", anchor=(0.42, 0.9), size=(560, 640), px_per_cm=2.6,
        pose_a=dict(shank=1, thigh=-1, trunk=3, neck=6, upper_arm=180, forearm=180, gap=9.0),
        pose_b=dict(shank=-2, thigh=-24, trunk=76, neck=62, upper_arm=180, forearm=180, gap=6.0),
        build=_rdl_nodes, fault=rdl_fault, equipment="bar_hands",
        away_s=2.5, turn_s=0.3, back_s=1.3, rest_s=0.7,
        expect=dict(faults={"bar_close": [4, 5], "round": [4, 5], "knee_bend": [5]}))

    # ---- hip thrust ------------------------------------------------------------
    def thrust_fault(r, p, pose, far):
        if r == 3:                     # stops short: the hips stay below the shoulder-knee line
            pose["trunk"] += 10 * p
        if r == 4:                     # overshoots: ribs flare, the lumbar spine hyperextends
            pose["trunk"] -= 6 * float(np.clip((p - 0.6) / 0.4, 0, 1))
        return None
    S["hip_thrust"] = Scenario(
        "hip_thrust", root="ankle", anchor=(0.72, 0.84), size=(640, 480), px_per_cm=2.6,
        pose_a=dict(trunk=-54, neck=-32), pose_b=dict(trunk=-90, neck=-66),
        build=_hip_thrust_nodes, out_of_plane=_hip_thrust_out_of_plane, fault=thrust_fault,
        equipment="bar_hands", concentric_first=True,
        away_s=1.0, turn_s=0.5, back_s=1.5, rest_s=0.6,
        expect=dict(faults={"lockout": [4], "over_arch": [5]}))

    # partial reps: touch-and-go without lowering the hips all the way
    def thrust_partial(r, p, pose, far, phase):
        if (r == 3 and phase == "back") or r == 4:
            pose["trunk"] -= 14 * (1.0 - p)
            pose["neck"] -= 12 * (1.0 - p)
        return None
    S["hip_thrust_partial"] = Scenario(
        "hip_thrust_partial", exercise="hip_thrust", root="ankle", anchor=(0.72, 0.84), size=(640, 480),
        px_per_cm=2.6, pose_a=dict(trunk=-54, neck=-32), pose_b=dict(trunk=-90, neck=-66),
        build=_hip_thrust_nodes, out_of_plane=_hip_thrust_out_of_plane, fault=thrust_partial,
        equipment="bar_hands", concentric_first=True,
        away_s=1.0, turn_s=0.5, back_s=1.5, rest_s=0.0,
        expect=dict(steady=False, faults={"bottom_rom": [5]}))

    # ---- lunge: back (reverse) lunge, the near leg is the planted front leg --------
    def lunge_fault(r, p, pose, far):
        if r == 3:                     # shallow
            pose["hip_y"] += 13 * p
        if r == 4:                     # falls forward over the front knee
            pose["trunk"] += 24 * p
            pose["neck"] += 20 * p
            pose["hip_x"] += 14 * p
        return None
    is_far = {"a": {"is_far": 1.0}, "b": {"is_far": 1.0}}
    S["lunge"] = Scenario(
        "lunge", root="pin", anchor=(0.62, 0.9), size=(640, 640), px_per_cm=2.6,
        pose_a=dict(hip_x=0.5, hip_y=85.8, step_x=0.0, step_y=0.0, trunk=3, neck=6),
        pose_b=dict(hip_x=-33.0, hip_y=50.0, step_x=-87.0, step_y=8.0, trunk=8, neck=10),
        curve=dict(step_x=0.45, step_y=0.45), far=is_far, build=_lunge_nodes(True), fault=lunge_fault,
        equipment="dumbbells", away_s=1.5, turn_s=0.3, back_s=1.2, rest_s=0.7,
        expect=dict(variant="back", faults={"depth": [4], "lean_fwd": [5], "sway": [5], "path": [5]}))

    # ---- forward lunge: the near leg steps forward, the rear foot stays planted ----
    def lunge_front_fault(r, p, pose, far):
        if r == 3:                     # the rear leg stays stiff: the hips do not sink
            pose["hip_y"] += 13 * p
        if r == 4:                     # the step is too short: the knee shoots over the toes
            pose["step_x"] -= 26 * p
            pose["hip_x"] -= 8 * p
        return None
    S["lunge_front"] = Scenario(
        "lunge_front", exercise="lunge", root="pin", anchor=(0.3, 0.9), size=(640, 640), px_per_cm=2.6,
        pose_a=dict(hip_x=0.5, hip_y=85.8, step_x=0.0, plant_y=0.0, trunk=3, neck=6),
        pose_b=dict(hip_x=54.0, hip_y=50.0, step_x=87.0, plant_y=8.0, trunk=8, neck=10),
        curve=dict(step_x=0.45), far=is_far, build=_lunge_nodes(False), fault=lunge_front_fault,
        equipment="dumbbells", away_s=1.5, turn_s=0.3, back_s=1.2, rest_s=0.7,
        expect=dict(variant="front", steady=False, faults={"depth": [4], "path": [5]}))

    # ---- lunge from the front: knee valgus and depth from the pelvis drop -----------
    def lunge_valgus(r, p, pose, far):
        if r >= 3:                     # the front knee caves in
            pose["knee_in"] = 7.0 * p
        if r == 4:                     # and the rep is cut short
            pose["drop"] -= 20.0 * p
        return None
    S["lunge_knee_in"] = Scenario(
        "lunge_knee_in", exercise="lunge", view="front", frontal=True, root="ankle",
        anchor=(0.5, 0.9), size=(480, 640), px_per_cm=2.6,
        pose_a=dict(drop=0.0, rear_up=0.0, knee_in=0.0), pose_b=dict(drop=35.0, rear_up=9.0, knee_in=0.0),
        curve=dict(rear_up=0.45), build=_lunge_front_nodes, out_of_plane=_lunge_front_out_of_plane,
        fault=lunge_valgus, equipment="dumbbells", away_s=1.5, turn_s=0.3, back_s=1.2, rest_s=0.7,
        expect=dict(variant="back", steady=False, faults={"knee_in": [4, 5], "depth": [5]}))

    # ---- leg press (45-degree sled) ----------------------------------------------
    def press_fault(r, p, pose, far, phase):
        if r < 3:
            return None
        if phase == "back":            # slams into a full knee lockout at the top, then unlocks
            w = float(np.sin(np.pi * np.clip((0.35 - p) / 0.35, 0, 1)))
            pose["knee"] += (179.0 - pose["knee"]) * w
        if r == 3:                     # shallow
            pose["knee"] += 22 * p
        if r == 4:                     # too deep for the hips: the pelvis rolls off the seat
            pose["knee"] -= 12 * p
            pose["lift"] = 6.0 * float(np.clip((p - 0.6) / 0.4, 0, 1))
        return None
    S["leg_press"] = Scenario(
        "leg_press", root="pin", anchor=(0.36, 0.72), size=(640, 480), px_per_cm=2.6,
        pose_a=dict(knee=166, trunk=-55, neck=-45, lift=0.0), pose_b=dict(knee=85, trunk=-55, neck=-45, lift=0.0),
        build=_leg_press_nodes, fault=press_fault, away_s=1.8, turn_s=0.3, back_s=1.2, rest_s=0.7,
        expect=dict(steady=False, faults={"lockout": [4, 5], "depth": [4], "butt_wink": [5]}))
