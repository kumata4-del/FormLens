"""Synthetic scenarios: chest (incline press, fly, chest machines)."""
from __future__ import annotations

import numpy as np

from ..synthetic import RATIO, Scenario, _front_nodes, _side_nodes


# ---------------------------------------------------------------------------
# the true 3D arm of a pressing figure
# ---------------------------------------------------------------------------

def _rigid_arm(sc, fore_out=None):
    """``out_of_plane`` for a side figure whose arm is drawn foreshortened (elbows
    pointing out to the side: bench / incline / machine presses, machine fly).

    The sagittal drawing shows less than the true length of the upper arm; what is
    missing lies on the lateral axis, outward - invisible from the side, the flare
    of the elbows from anywhere else. The forearm stays in the sagittal plane of
    the elbow (hands above the elbows, as the figures are drawn) unless
    ``fore_out(pose)`` gives the sign of its own lateral part (+1 hands wider than
    the elbows, -1 narrower). With this every arm segment keeps its true length in
    3D, whatever the camera position."""
    Lu, Lf = RATIO["upper_arm"], RATIO["forearm"]

    def oop(p, pose, H):
        n = (sc.build or _side_nodes)(pose, H, sc.facing)
        if sc.post is not None:
            sc.post(n, p, H, sc.facing)
        du = float(np.linalg.norm(n["elbow"] - n["shoulder"])) / H
        e = float(np.sqrt(max(Lu * Lu - du * du, 0.0)))
        w = e
        if fore_out is not None:
            df = float(np.linalg.norm(n["wrist"] - n["elbow"])) / H
            w = e + fore_out(pose) * float(np.sqrt(max(Lf * Lf - df * df, 0.0)))
        return {"elbow": e, "wrist": w, "hand": w}
    return oop


# ---------------------------------------------------------------------------
# incline press (side view)
# ---------------------------------------------------------------------------

def _incline_build(pose, H, facing):
    """Lying on an incline bench. The arm is not a sagittal 2-link chain: the
    elbows are abducted, so the upper arm is foreshortened in the side view.
    The elbow travels from straight above the shoulder (lockout) to a point
    given in the *bench frame*: ``tuck`` x upper-arm length toward the hips
    along the trunk and ``depth`` cm behind the trunk line; the forearm stays
    vertical to the floor unless ``fa_tilt`` (deg, + toward the head) or
    ``wob`` (cm, elbow sliding under the wrist) say otherwise."""
    n = _side_nodes(pose, H, facing)
    cm = H / 175.0
    Lu, Lf = RATIO["upper_arm"] * H, RATIO["forearm"] * H
    sh, hip = n["shoulder"], n["hip"]
    u = (hip - sh) / np.linalg.norm(hip - sh)          # toward the feet
    nb = np.array([-u[1], u[0]])
    if nb[1] < 0:                                      # back = into the bench = image-down
        nb = -nb
    head = np.sign(sh[0] - hip[0]) or 1.0
    p = float(pose["press"])
    top = np.array([0.0, -Lu])
    btm = u * pose["tuck"] * Lu + nb * pose["depth"] * cm
    elbow = sh + top * (1 - p) + btm * p
    wrist_x = elbow[0] + Lf * np.sin(np.radians(pose.get("fa_tilt", 0.0))) * head
    wrist = np.array([wrist_x, elbow[1] - Lf * np.cos(np.radians(pose.get("fa_tilt", 0.0)))])
    elbow = elbow + np.array([head * pose.get("wob", 0.0) * cm, 0.0])   # wrist stays on the bar path
    n["elbow"], n["wrist"] = elbow, wrist
    d = (wrist - elbow) / np.linalg.norm(wrist - elbow)
    n["hand"] = wrist + d * 0.04 * H
    return n


def _incline_pose(bench_deg, tuck=0.55, depth=6.0):
    t = -(90.0 - bench_deg)
    base = dict(trunk=t, neck=t - 2, thigh=-98, shank=11, upper_arm=0, forearm=0,
                tuck=tuck, depth=depth, fa_tilt=0.0, wob=0.0)
    return dict(base, press=0.0), dict(base, press=1.0)


# ---------------------------------------------------------------------------
# chest fly (frontal views)
# ---------------------------------------------------------------------------

# Dumbbell fly on a flat bench. The figure is drawn in the frontal picture of a
# camera at the foot end, level with the bench (image = left-right x height); the
# body's long axis is the depth axis and is declared in ``_fly_lying_depth``, so
# the athlete is a true 3D body that can be filmed from anywhere.
_FLY_RISE = 0.015                         # shoulder joints above the hip joints (deeper rib cage)
_FLY_KNEE = (0.04, 0.03)                  # knee from the hip in the picture: a little apart, just below
_FLY_EAR_UP = 0.005


def _fly_lying_build(pose, H, view):
    """Supine on a bench, feet on the floor, seen from the foot end: the arms move
    in the picture plane (the transverse plane through the shoulders) - straight
    up at the top, out to the sides at the bottom. Trunk and thighs point along
    the camera axis, so the shoulders sit just above the hips and the knees just
    below them; the shanks hang to the floor; the head rests behind the shoulder
    line, face up."""
    n = _front_nodes(pose, H, view)
    drop = (RATIO["trunk"] - _FLY_RISE) * H
    for k in list(n):
        if k == "nose" or k.rsplit("_", 1)[0] in ("shoulder", "elbow", "wrist", "hand", "ear"):
            n[k] = n[k] + np.array([0.0, drop])
    mid_sh = 0.5 * (n["shoulder_left"] + n["shoulder_right"])
    for side in ("left", "right"):
        hip = n[f"hip_{side}"]
        s = np.sign(hip[0]) or 1.0
        knee = hip + np.array([s * _FLY_KNEE[0] * H, _FLY_KNEE[1] * H])
        ankle = knee + np.array([0.0, RATIO["shank"] * H])
        n[f"knee_{side}"], n[f"ankle_{side}"] = knee, ankle
        n[f"heel_{side}"] = ankle + np.array([0.0, 0.035 * H])
        n[f"toe_{side}"] = ankle + np.array([s * 0.02 * H, 0.05 * H])
        n[f"ear_{side}"] = mid_sh + np.array([s * 0.045 * H, -_FLY_EAR_UP * H])
    n["nose"] = mid_sh + np.array([0.0, -(_FLY_EAR_UP + 0.055) * H])
    return n


def _fly_lying_depth(p, pose, H):
    """Depth of the lying fly figure (``out_of_plane`` of a frontal figure: + =
    toward the camera at the foot end). Shoulders, arms and head lie a trunk
    length behind the hips, the knees a thigh length in front of them; every
    segment keeps its true 3D length."""
    sh = -float(np.sqrt(RATIO["trunk"] ** 2 - _FLY_RISE ** 2))
    knee = float(np.sqrt(RATIO["thigh"] ** 2 - _FLY_KNEE[0] ** 2 - _FLY_KNEE[1] ** 2))
    ear = sh - float(np.sqrt(RATIO["neck"] ** 2 - _FLY_EAR_UP ** 2))
    # (nose / heel / toe carry the generator's own standing offsets 0.05 / -0.03 / 0.07:
    #  toes toward the camera is right for feet flat on the floor, the nose is put back)
    return {"shoulder": sh, "elbow": sh, "wrist": sh, "hand": sh, "ear": ear, "nose": ear - 0.01 - 0.05,
            "knee": knee, "ankle": knee, "heel": knee, "toe": knee}


def _rot(axis, ang):
    """Rodrigues rotation matrix."""
    k = axis / np.linalg.norm(axis)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(ang) * K + (1 - np.cos(ang)) * (K @ K)


def _cable_arm(q, A, back, bend, Lu, Lf, half_width, cm):
    """One arm of a standing high-to-low cable fly in body coordinates
    (x outward, y down, z toward the camera): (elbow, wrist) from the shoulder.
    q = 1: stretched - upper arm ``A`` deg from hanging, ``back`` deg behind the
    frontal plane; q = 0: hands together in front of the lower chest. The arm
    swings between the two as a rigid lever about the shoulder; ``bend`` (deg)
    is the elbow flexion, the forearm folding forward."""
    a, b = np.radians(A), np.radians(back)
    u = np.array([np.sin(a) * np.cos(b), np.cos(a), -np.sin(a) * np.sin(b)])
    t = np.array([0.0, -0.3, 1.0])
    v = t - np.dot(t, u) * u
    v /= np.linalg.norm(v)
    r0 = np.radians(25.0)
    w_open = Lu * u + Lf * (u * np.cos(r0) + v * np.sin(r0))
    reach = np.linalg.norm(w_open)
    x, y = -(half_width - 4.0 * cm), 0.5 * reach
    w_closed = np.array([x, y, np.sqrt(reach * reach - x * x - y * y)])
    axis = np.cross(w_open, w_closed)
    ang = np.arccos(np.clip(np.dot(w_open, w_closed) / reach ** 2, -1, 1))
    R = _rot(axis, ang * (1.0 - q))
    uq, vq = R @ u, R @ v
    e = Lu * uq
    w = e + Lf * (uq * np.cos(np.radians(bend)) + vq * np.sin(np.radians(bend)))
    return e, w


def _fly_cable_build(pose, H, view):
    n = _front_nodes(dict(pose, abd_l=0.0, abd_r=0.0, fa_l=0.0, fa_r=0.0), H, view)
    Lu, Lf, cm = RATIO["upper_arm"] * H, RATIO["forearm"] * H, H / 175.0
    for side in ("left", "right"):
        sh = n[f"shoulder_{side}"]
        s = np.sign(sh[0]) or 1.0
        q = float(pose["open"]) * pose.get(f"scale_{side[0]}", 1.0)
        e, w = _cable_arm(q, pose["A"], pose["back"], pose["bend"], Lu, Lf, 0.11 * H, cm)
        h = w + (w - e) / max(np.linalg.norm(w - e), 1e-9) * 0.04 * H
        for name, v in (("elbow", e), ("wrist", w), ("hand", h)):      # frontal picture: x, y
            n[f"{name}_{side}"] = sh + np.array([s * v[0], v[1]])
    return n


def _fly_cable_depth(p, pose, H):
    """Forward (toward the camera) position of the cable-fly arms: the z of the
    same 3D arm ``_fly_cable_build`` draws, so the standing athlete is a true 3D body."""
    Lu, Lf, cm = RATIO["upper_arm"] * H, RATIO["forearm"] * H, H / 175.0
    out = {}
    for side in ("left", "right"):
        q = float(pose["open"]) * pose.get(f"scale_{side[0]}", 1.0)
        e, w = _cable_arm(q, pose["A"], pose["back"], pose["bend"], Lu, Lf, 0.11 * H, cm)
        h = w + (w - e) / max(np.linalg.norm(w - e), 1e-9) * 0.04 * H
        out.update({f"elbow_{side}": e[2] / H, f"wrist_{side}": w[2] / H, f"hand_{side}": h[2] / H})
    return out


# ---------------------------------------------------------------------------
# seated chest machines (side view)
# ---------------------------------------------------------------------------

def _machine_build(pose, H, facing):
    """Seated at a chest press (fly = 0) or pec fly machine (fly = 1), side view.
    ``q`` 0 = hands back (stack at rest), 1 = end of the push. Press: the hand
    travels straight ahead 15 cm below the shoulder, the forearm level behind
    it (elbows out to the sides: upper arm foreshortened). Fly: the slightly
    bent arm swings about the shoulder from beside the body (pointing at the
    camera) to straight ahead. ``shrug`` (cm) lifts the shoulder toward the
    ear, ``sag`` (cm) drops the elbow while the hand stays on the handle."""
    n = _side_nodes(pose, H, facing)
    cm = H / 175.0
    Lu, Lf = RATIO["upper_arm"] * H, RATIO["forearm"] * H
    sh = n["shoulder"] + np.array([0.0, -pose.get("shrug", 0.0) * cm])
    n["shoulder"] = sh
    q, sag = float(pose["q"]), pose.get("sag", 0.0) * cm
    if pose["fly"] > 0.5:
        a = np.radians(-8.0 + 83.0 * q)
        elbow = sh + np.array([facing * Lu * np.sin(a), 6.0 * cm + sag])
        wrist = elbow + np.array([facing * Lf * np.sin(a + np.radians(20.0)), -2.0 * cm - sag])
    else:
        hy, reach = 15.0 * cm, 0.985 * (Lu + Lf)
        w0 = np.array([facing * 12.0 * cm, hy])
        w1 = np.array([facing * np.sqrt(reach * reach - hy * hy), hy])
        e0 = w0 - np.array([facing * Lf, 0.0])
        e1 = w1 * (Lu / reach) + np.array([0.0, 1.5 * cm])
        wrist = sh + w0 + (w1 - w0) * q
        elbow = sh + e0 + (e1 - e0) * q + np.array([0.0, sag])
    d = (wrist - elbow) / max(np.linalg.norm(wrist - elbow), 1e-9)
    n["elbow"], n["wrist"], n["hand"] = elbow, wrist, wrist + d * 0.04 * H
    return n


def _machine_fore_out(pose):
    """Lateral direction of the forearm of the seated machines: the fly arm points
    out to the side at the start and folds inward past straight ahead; on the
    press the forearm is level behind the handle and ends a little wider than the
    elbow (handles outside the shoulders)."""
    if pose["fly"] > 0.5:
        return float(np.sign(np.cos(np.radians(-8.0 + 83.0 * float(pose["q"]) + 20.0))))
    return 1.0


def register(S: dict) -> None:
    # ---- incline press: 35 deg bench, bar ------------------------------------
    def incline_fault(r, p, pose, far):
        if r >= 3:                 # elbows flare out level with the shoulders
            pose["tuck"] = 0.55 - 0.47 * min(1.0, p / 0.6)
        if r == 4:                 # ... and the last rep is cut short
            pose["depth"] = -7.0
        return None
    a, b = _incline_pose(35.0)
    S["incline_press"] = Scenario(
        "incline_press", facing=-1, root="hip", anchor=(0.42, 0.7), size=(720, 540), px_per_cm=3.0,
        pose_a=a, pose_b=b, build=_incline_build, fault=incline_fault, equipment="bar_hands",
        away_s=1.5, back_s=1.0,
        expect=dict(variant="incline", faults={"elbow_flare": [4, 5], "rom": [5]}, steady=False))

    # ---- low incline (15 deg), dumbbells: forearm / elbow stability faults ----
    def low_fault(r, p, pose, far, phase):
        if r == 3:                 # pressing perpendicular to the torso: forearm tips toward the feet
            pose["fa_tilt"] = -22.0 * p
        if r == 4 and phase != "turn":   # elbows shake under the dumbbells
            pose["wob"] = 4.0 * np.sin(2 * np.pi * 2.5 * p) * np.sin(np.pi * p)
        return None
    a, b = _incline_pose(15.0, tuck=0.5, depth=8.0)
    S["incline_press_low"] = Scenario(
        "incline_press_low", exercise="incline_press", facing=-1, root="hip", anchor=(0.42, 0.66),
        size=(720, 540), px_per_cm=3.0, pose_a=a, pose_b=b, build=_incline_build, fault=low_fault,
        equipment="dumbbells", away_s=1.5, back_s=1.0,
        # a 15 deg bench is inside the flat-bench detector's band (it accepts >= 65 deg trunk
        # inclination at full score), so automatic recognition may answer bench press
        expect=dict(variant="low_incline", faults={"forearm": [4], "elbow_wobble": [5]},
                    auto=["incline_press", "bench_press", "dumbbell_press"]))

    # ---- dumbbell fly, camera at the foot end of the bench ---------------------
    def fly_fault(r, p, pose, far):
        if r >= 3:                 # elbows fold at the bottom: the fly turns into a press
            pose["fa_l"] += 60.0 * p
            pose["fa_r"] += 60.0 * p
        if r == 4:                 # ... and the elbows sink well below the shoulder line
            pose["abd_l"] -= 22.0 * p
            pose["abd_r"] -= 22.0 * p
        return None
    S["chest_fly"] = Scenario(
        "chest_fly", view="front", frontal=True, root="hip", anchor=(0.5, 0.55), size=(600, 520),
        px_per_cm=2.0, build=_fly_lying_build, out_of_plane=_fly_lying_depth,
        pose_a=dict(abd_l=172, abd_r=172, fa_l=193, fa_r=193),
        pose_b=dict(abd_l=90, abd_r=90, fa_l=110, fa_r=110),
        fault=fly_fault, equipment="dumbbells", away_s=2.2, back_s=1.4,
        expect=dict(variant="dumbbell", steady=False,
                    faults={"elbow_keep": [4, 5], "elbow_bend": [4, 5], "shoulder_open": [5]}))

    # ---- cable fly (high-to-low), standing, camera in front ---------------------
    def cable_fault(r, p, pose, far):
        if r >= 3:                 # the right arm stops short of the left
            pose["scale_r"] = 1.0 - 0.24 * p
        if r == 4:                 # elbows fold to ~90 deg at the stretch (pressing the handles)
            pose["bend"] = 25.0 + 65.0 * p
        return None
    cable = dict(A=88.0, back=12.0, bend=25.0, scale_l=1.0, scale_r=1.0)
    S["chest_fly_cable"] = Scenario(
        "chest_fly_cable", exercise="chest_fly", view="front", frontal=True, root="ankle",
        anchor=(0.5, 0.9), size=(640, 720), px_per_cm=2.4, build=_fly_cable_build,
        out_of_plane=_fly_cable_depth,
        pose_a=dict(cable, open=0.0), pose_b=dict(cable, open=1.0),
        fault=cable_fault, away_s=2.2, back_s=1.4,
        expect=dict(variant="cable", steady=False, faults={"symmetry": [4, 5], "elbow_bend": [5]}))

    # ---- chest press machine ------------------------------------------------------
    seated = dict(thigh=-90, shank=0, trunk=-10, neck=-6, upper_arm=90, forearm=90,
                  shrug=0.0, sag=0.0)

    def press_machine_fault(r, p, pose, far, phase):
        if r >= 3:                 # shoulders creep up toward the ears as the set gets heavy
            pose["shrug"] = 3.6 * p
        if r == 3 and phase == "back":
            # ... the stack is dropped: the hands accelerate all the way back
            x = np.arccos(np.clip(2.0 * p - 1.0, -1.0, 1.0)) / np.pi     # time fraction of the return
            pose["q"] = 1.0 - x * x
        if r == 4:                 # ... and the elbows drop below the handles mid-push
            pose["sag"] = 12.0 * np.sin(np.pi * p)
        return None
    # a seated press and a seated row use the same joints over the same ranges; they are told
    # apart by where the hands dwell (at the chest here, arms long for a row)
    S["chest_machine"] = Scenario(
        "chest_machine", root="hip", anchor=(0.4, 0.62), size=(560, 640), px_per_cm=2.6,
        build=_machine_build, concentric_first=True,
        pose_a=dict(seated, fly=0.0, q=0.0), pose_b=dict(seated, fly=0.0, q=1.0),
        fault=press_machine_fault, away_s=1.2, back_s=2.0,
        expect=dict(variant="chest_press", faults={"shrug": [4, 5], "ecc_slam": [4], "elbow_keep": [5]}))

    # ---- pec fly machine ------------------------------------------------------------
    def pec_fly_fault(r, p, pose, far):
        if r >= 3:                 # elbows drop as the arms close
            pose["sag"] = 9.0 * p
        if r == 4:                 # ... and the last rep stops half way
            pose["q"] = 0.45 * p
        return None
    S["chest_machine_pec_fly"] = Scenario(
        "chest_machine_pec_fly", exercise="chest_machine", root="hip", anchor=(0.4, 0.62),
        size=(560, 640), px_per_cm=2.6, build=_machine_build, concentric_first=True,
        pose_a=dict(seated, fly=1.0, q=0.0), pose_b=dict(seated, fly=1.0, q=1.0),
        fault=pec_fly_fault, away_s=1.2, back_s=2.0,
        expect=dict(variant="pec_fly", steady=False, faults={"elbow_keep": [4, 5], "squeeze": [5]}))

    # ---- true 3D bodies (camera-position tests) --------------------------------------
    # the pressing arm is not a sagittal 2-link chain: give the elbows their flare
    for k in ("bench_press", "dumbbell_press", "incline_press", "incline_press_low"):
        S[k].out_of_plane = _rigid_arm(S[k])
    for k in ("chest_machine", "chest_machine_pec_fly"):
        S[k].out_of_plane = _rigid_arm(S[k], _machine_fore_out)
