"""Synthetic scenarios: arms."""
from __future__ import annotations

import numpy as np

from ..synthetic import Scenario


def _paused(pose_a: dict, pose_b: dict, hold: float):
    """Re-time the return phase so that it ends with a pause at the start
    posture lasting ``hold`` (fraction of ``back_s``).

    Unlike the scenario's rest frames (always ``pose_a``), this pause is seen
    by the fault callback, so a rep that stops short of the start posture
    stays short until the next rep begins - which is how a missed lockout /
    a half-stretched bottom really looks. Returns the re-timed progress."""
    def apply(p, pose, phase):
        if phase != "back":
            return p
        x = np.arccos(np.clip(2.0 * p - 1.0, -1.0, 1.0)) / np.pi     # time fraction of the phase
        q = float(0.5 + 0.5 * np.cos(np.pi * min(1.0, x / (1.0 - hold))))
        for k, b in pose_b.items():
            pose[k] = pose_a[k] + (b - pose_a[k]) * q
        return q
    return apply


def register(S: dict) -> None:
    def hammer_fault(r, p, pose, far):
        if r >= 3:                 # elbows drift forward on the last two reps
            pose["upper_arm"] -= 24 * p
        if r == 4:                 # ... and the torso swings back on the last one
            pose["trunk"] -= 11 * p
        return None
    S["hammer_curl"] = Scenario(
        "hammer_curl", root="ankle", anchor=(0.45, 0.9), size=(480, 760), px_per_cm=2.6,
        pose_a=dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=180, forearm=178),
        pose_b=dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=182, forearm=32),
        fault=hammer_fault, equipment="dumbbells", away_s=1.0, back_s=1.6,
        expect=dict(variant="standard", faults={"elbow_fix": [4, 5], "swing_back": [5]},
                    auto=["curl", "hammer_curl"]))

    # ---- alternating dumbbell curl ----------------------------------------
    # The arms take turns: reps 1, 3, 5 with the near arm, 2, 4, 6 with the far
    # one while the other hangs still. The variant (left / right elbow angles
    # in anti-phase, 3D) and the rep count must not depend on the camera side.
    alt_a = dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=180, forearm=178)
    alt_b = dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=182, forearm=30)

    def alternating_fault(r, p, pose, far):
        moving = dict(upper_arm=pose["upper_arm"], forearm=pose["forearm"])
        hanging = dict(upper_arm=alt_a["upper_arm"], forearm=alt_a["forearm"])
        if r % 2 == 0:
            far.update(hanging)
        else:
            far.update(moving)
            pose.update(hanging)
        return None
    S["curl_alternating"] = Scenario(
        "curl_alternating", exercise="curl", root="ankle", anchor=(0.45, 0.9), size=(480, 760),
        px_per_cm=2.6, pose_a=alt_a, pose_b=alt_b, fault=alternating_fault, equipment="dumbbells",
        away_s=1.0, back_s=1.6, reps=6,
        # form metrics and the wrist speed follow the near arm only: the far-arm
        # reps read as "not curled to the top" there and have no wrist speed
        expect=dict(variant="alternating", faults={"contraction": [2, 4, 6]}, min_clean=95,
                    auto=["curl", "hammer_curl"], steady=False))

    # ---- incline dumbbell curl -------------------------------------------
    # Seated on a 45 deg incline bench, arms hanging straight down (behind the
    # trunk line). 1 s up, 2 s down, 0.5 s pause in the stretch position.
    incline = dict(shank=0, thigh=-90, trunk=-45, neck=-40)
    inc_a = dict(incline, upper_arm=180, forearm=176)
    inc_b = dict(incline, upper_arm=176, forearm=42)
    inc_pause = _paused(inc_a, inc_b, 0.2)

    def incline_fault(r, p, pose, far, phase):
        p = inc_pause(p, pose, phase)
        if (r == 2 and phase == "back") or (r == 3 and phase == "away"):
            pose["forearm"] -= 40 * (1 - p)     # rep 3 is not lowered all the way: rep 4 starts half-stretched
        if r == 4:                              # last rep: elbows swing forward ...
            pose["upper_arm"] -= 26 * p
            pose["forearm"] -= 26 * p
            pose["trunk"] += 9 * p              # ... and the shoulders come off the pad
            pose["neck"] += 9 * p
        return None
    S["incline_curl"] = Scenario(
        "incline_curl", root="hip", anchor=(0.45, 0.55), size=(560, 600), px_per_cm=2.6,
        pose_a=inc_a, pose_b=inc_b, fault=incline_fault, equipment="dumbbells",
        concentric_first=True, away_s=1.0, back_s=2.5, rest_s=0.0,
        expect=dict(variant="standard",
                    faults={"extension": [4], "elbow_fix": [5], "torso_lift": [5]}))

    # From the lowering of rep 3 on, the arms no longer go back to the hanging
    # position: the elbows stay parked in front of it, slightly bent (no
    # stretch at the bottom).
    def incline_forward_fault(r, p, pose, far, phase):
        p = inc_pause(p, pose, phase)
        k = (1 - p) if (r == 2 and phase == "back") else 1.0 if r >= 3 else 0.0
        pose["upper_arm"] -= 35 * k
        pose["forearm"] -= 35 * k + 30 * k * (1 - p)
        return None
    S["incline_curl_forward"] = Scenario(
        "incline_curl_forward", exercise="incline_curl", root="hip", anchor=(0.45, 0.55),
        size=(560, 600), px_per_cm=2.6, pose_a=inc_a, pose_b=inc_b, fault=incline_forward_fault,
        equipment="dumbbells", concentric_first=True, away_s=1.0, back_s=2.5, rest_s=0.0,
        expect=dict(variant="standard",
                    faults={"elbow_fix": [3, 4, 5], "hang": [4, 5], "extension": [4, 5]},
                    steady=False))      # the shortened range slows the wrist on the last reps

    # ---- overhead triceps extension --------------------------------------
    # Standing, one dumbbell in both hands, upper arms parked beside the head.
    # 2 s down, 1 s up, 0.5 s at lockout. Rep 4 is cut short at both ends
    # (shallow bottom, no lockout); on rep 5 the elbows tip forward and the
    # torso leans back.
    oh_a = dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=10, forearm=6)
    oh_b = dict(shank=0, thigh=0, trunk=0, neck=4, upper_arm=12, forearm=-125)
    oh_pause = _paused(oh_a, oh_b, 1 / 3)

    def overhead_fault(r, p, pose, far, phase):
        p = oh_pause(p, pose, phase)
        if r == 3:
            pose["forearm"] += 50 * p                      # shallow bottom
            if phase == "back":
                pose["forearm"] -= 22 * (1 - p)            # stops short of lockout
        if r == 4:
            if phase == "away":
                pose["forearm"] -= 22 * (1 - p)            # (starts from that short top)
            pose["upper_arm"] += 22 * p                    # elbows drop forward
            pose["forearm"] += 29 * p
            pose["trunk"] -= 9 * p                         # leaning back
            pose["neck"] -= 9 * p
        return None
    S["overhead_triceps_extension"] = Scenario(
        "overhead_triceps_extension", root="ankle", anchor=(0.45, 0.9), size=(480, 800), px_per_cm=2.6,
        pose_a=oh_a, pose_b=oh_b, fault=overhead_fault, equipment="dumbbells",
        away_s=2.0, back_s=1.5, rest_s=0.0,
        expect=dict(variant="standing",
                    faults={"stretch": [4], "lockout": [4], "elbow_fix": [5], "arm_vertical": [5],
                            "lean_back": [5]},
                    steady=False))      # the faulty reps shorten the wrist path

    def overhead_seated_fault(r, p, pose, far):
        if r == 3:
            pose["forearm"] += 48 * p                      # shallow bottom
        if r == 4:
            pose["upper_arm"] += 20 * p                    # elbows drop forward
            pose["forearm"] += 27 * p
        return None
    S["overhead_triceps_extension_seated"] = Scenario(
        "overhead_triceps_extension_seated", exercise="overhead_triceps_extension",
        root="hip", anchor=(0.42, 0.62), size=(480, 720), px_per_cm=2.6,
        pose_a=dict(shank=0, thigh=-90, trunk=-3, neck=2, upper_arm=8, forearm=4),
        pose_b=dict(shank=0, thigh=-90, trunk=-3, neck=2, upper_arm=10, forearm=-128),
        fault=overhead_seated_fault, equipment="dumbbells", away_s=2.0, back_s=1.0,
        expect=dict(variant="seated", faults={"stretch": [4], "elbow_fix": [5], "arm_vertical": [5]},
                    steady=False))

    # ---- lying triceps extension (skull crusher) --------------------------
    # Supine on a flat bench (same lying figure as the bench press scenario:
    # head toward screen-right), upper arms ~10 deg toward the head.
    # 2 s down, 1 s up, 0.5 s at lockout.
    lying = dict(trunk=-90, neck=-92, thigh=-98, shank=11)
    ly_a = dict(lying, upper_arm=-10, forearm=-12)
    ly_b = dict(lying, upper_arm=-12, forearm=-135)
    ly_pause = _paused(ly_a, ly_b, 1 / 3)

    def lying_fault(r, p, pose, far, phase):
        p = ly_pause(p, pose, phase)
        if r == 3:
            pose["forearm"] += 45 * p                      # shallow bottom
            if phase == "back":
                pose["forearm"] -= 22 * (1 - p)            # stops short of lockout
        if r == 4:
            if phase == "away":
                pose["forearm"] -= 22 * (1 - p)
            pose["upper_arm"] -= 20 * p                    # shoulders move: pullover-style swing
            pose["forearm"] -= 14 * p
        return None
    S["lying_triceps_extension"] = Scenario(
        "lying_triceps_extension", facing=-1, root="hip", anchor=(0.42, 0.66), size=(720, 480),
        px_per_cm=2.8, pose_a=ly_a, pose_b=ly_b, fault=lying_fault, equipment="dumbbells",
        away_s=2.0, back_s=1.5, rest_s=0.0,
        expect=dict(variant="standard", faults={"stretch": [4], "lockout": [4], "arm_fix": [5]}))
