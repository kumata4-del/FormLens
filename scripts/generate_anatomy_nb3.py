#!/usr/bin/env python3
"""Generate the FORMLENS anatomy form guides with Nano Banana 3 (`gemini-nano-banana-3`).

For each of the 36 exercises of specs/exercises.json a pair of 1K (1024 x 1024)
PNGs on the sheet background #0B0D12 - a matte grey ecorche figure with realistic
muscle fibres, dark metal equipment, only the primary muscles glowing red #EF4444:

    mobile/assets/anatomy/<exercise id>_start.png     start position
    mobile/assets/anatomy/<exercise id>_peak.png      bottom / peak-contraction position
    mobile/assets/anatomy/thumb/<exercise id>.png     192 px copy for the round list thumbnail
    mobile/assets/anatomy/anim/<exercise id>.webp     the pair as one looping animation (start <-> peak cross-fade)
    mobile/assets/anatomy/manifest.json               what exists (the app reads this)

An isometric exercise (plank, side plank) has nothing that moves: it gets one
picture, the hold (<exercise id>_peak.png), and neither a start picture nor an
animation. That makes 70 images: 34 pairs and 2 holds.

    set GEMINI_API_KEY=...             (PowerShell: $env:GEMINI_API_KEY = "...")
    python scripts/generate_anatomy_nb3.py --dry-run                    # list the 70 images, call nothing
    python scripts/generate_anatomy_nb3.py --only squat,bench_press     # a trial with two exercises
    python scripts/generate_anatomy_nb3.py                              # everything that is missing
    python scripts/generate_anatomy_nb3.py --retry-failed
    python scripts/generate_anatomy_nb3.py --redo pull_up_peak,deadlift # draw these again: one image, or every image of an exercise
    python scripts/generate_anatomy_nb3.py --finalize                   # after adding images by hand
    python scripts/generate_anatomy_nb3.py --animate --anim-format both # rebuild the animations (WebP and GIF), no API call

How the set keeps one look:

* The first image (bench_press_start.png) is the style master. It is attached to
  the request of every other start image and of every hold.
* A peak image is an edit of its own start image: that PNG is attached and the
  request continues the interaction that produced it (`previous_interaction_id`,
  a second turn), asking for the same figure, equipment and camera with only the
  pose changed and the red glow intensified. When that interaction is not
  available any more (resumed days later, start image made by hand, --stateless)
  the same edit is sent as a single turn with the start image attached.
* Where the model does not reach the pose by editing (RENDER_PEAK: it keeps the
  figure nearly where it is), the peak image is a new picture instead: one fresh
  request with the start image attached as the reference for figure, equipment
  and camera.

* The API key is read from the environment variable GEMINI_API_KEY only.
* Images that exist are skipped (--force regenerates both images of an exercise,
  --redo names single images); an interrupted run goes on where it stopped. Failures are recorded in scripts/.generate_anatomy_state.json
  and --retry-failed runs only those.
* A partly generated set never breaks the UI: the app shows an image only when
  the manifest lists it and draws the SVG pictogram otherwise.
* Every finished pair is also written as one looping animation - animated WebP by
  default, GIF with --anim-format gif|both: each pose is held, then cross-fades to
  the other one, 1.5 s per pose like the viewer of the app. They are made locally
  from the two PNGs (no API call) and rebuilt whenever a pair changes.

The same prompts are written to docs/ANATOMY_PROMPTS.md (--write-prompts) for
generating by hand in the Gemini app / AI Studio.

Only the standard library and Pillow are used.
"""
from __future__ import annotations

import argparse
import base64
import fnmatch
import hashlib
import io
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_assets_nb3 as nb3  # noqa: E402 - the API transport, response parsing and state file are shared

ApiError, AssetError = nb3.ApiError, nb3.AssetError

ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "specs" / "exercises.json"
ANATOMY = ROOT / "mobile" / "assets" / "anatomy"
STATE = ROOT / "scripts" / ".generate_anatomy_state.json"
PROMPTS_MD = ROOT / "docs" / "ANATOMY_PROMPTS.md"

MODEL = nb3.MODEL              # gemini-nano-banana-3
IMAGE_SIZE = "1K"              # fixed: every image is 1K ...
SIZE = 1024                    # ... = 1024 x 1024 px
ASPECT = "1:1"
THUMB = 192                    # round list thumbnail
ANIM_SIZE = {"webp": 720, "gif": 480}   # px (square); GIF is smaller: 256 colours and no real compression
ANIM_HOLD_MS = 1050            # a pose stays ...
ANIM_FADE_MS = 450             # ... then cross-fades to the other one: 1.5 s per pose, 3 s per loop
ANIM_STEP_MS = 50              # one frame of the cross-fade
ANIM_FORMATS = ("webp", "gif")
BG_HEX = "#0B0D12"             # the background of the detail sheet
BG = (11, 13, 18)
RED = "#EF4444"                # target muscles
MASTER = "bench_press"         # <MASTER>_start.png fixes the style of the whole set

# ---------------------------------------------------------------------------
# prompts
# ---------------------------------------------------------------------------
STYLE = (
    "Style: photorealistic 3D anatomy render, like a medical muscle atlas. One adult human figure shown as an ecorche (no skin): "
    "every muscle modelled with realistic striated muscle fibres and tendons in matte neutral grey, no hair, no clothing, "
    "a smooth featureless face. "
    f"Only the target muscles named above are vivid red {RED} and glow (emissive red with a soft bloom along the fibres); "
    "every other muscle stays matte grey and there is no other colour anywhere in the image. "
    "All equipment is dark gunmetal metal with soft highlights. "
    f"Background: one flat, solid near-black colour {BG_HEX} filling the whole canvas - no floor plane, no horizon, no gradient, "
    "no vignette, no reflections, at most a faint contact shadow. Soft studio key light from the upper left and a thin cool rim light. "
    "{camera} The whole body and all of the equipment are inside the frame with even margins, the subject centred. "
    "No text, letters, numbers, labels, arrows, logos or watermark. Square 1:1 image."
)
CAMERA = {
    "front": "Camera: front three-quarter view (about 45 degrees to the side of the figure's front), at chest height, looking slightly down.",
    "rear": "Camera: rear three-quarter view (about 45 degrees to the side of the figure's back), at chest height, looking slightly down.",
    "back": "Camera: straight rear view from directly behind the figure (square to the back, not turned to either side), at chest height, "
            "looking slightly down. The barbell therefore runs horizontally across the picture, parallel to its bottom edge, both plates the same size.",
}
STYLE_REF = (
    "The attached image is the style master of this series. Reproduce its look exactly: the same anatomical model and body proportions, "
    "the same matte grey muscle material and fibre detail, the same red glow colour, the same dark metal, lighting, background colour "
    "and rendering quality. Take only the style from it - not its pose, its equipment or its camera angle."
)
NO_TEXT = "No text, letters, numbers, labels, arrows, logos or watermark. Square 1:1 image."

MUSCLE_EN = {
    "quadriceps": "the quadriceps (front of the thighs)",
    "gluteus_maximus": "the gluteus maximus (buttocks)",
    "hamstrings": "the hamstrings (back of the thighs)",
    "erector_spinae": "the erector spinae (the long muscle columns along the spine)",
    "pectoralis_major": "the pectoralis major (the whole chest)",
    "upper_pectoralis": "the upper, clavicular part of the pectoralis major (upper chest)",
    "anterior_deltoid": "the anterior deltoid (front of the shoulder)",
    "lateral_deltoid": "the lateral deltoid (side of the shoulder)",
    "posterior_deltoid": "the posterior deltoid (back of the shoulder)",
    "latissimus_dorsi": "the latissimus dorsi (the wide back muscles below the armpits)",
    "rhomboids": "the rhomboids (between the shoulder blades)",
    "trapezius": "the trapezius (upper and middle back, up to the neck)",
    "biceps": "the biceps brachii (front of the upper arm)",
    "brachialis": "the brachialis (under the biceps, outer side of the upper arm)",
    "brachioradialis": "the brachioradialis (top of the forearm near the elbow)",
    "triceps": "the triceps brachii (back of the upper arm)",
    "rectus_abdominis": "the rectus abdominis (the abdominal wall)",
    "obliques": "the external obliques (sides of the waist)",
    "hip_flexors": "the hip flexors (iliopsoas, deep at the front of the hip)",
}

# exercise id -> (English name, equipment, start pose, peak pose, camera)
# start = the posture a rep starts from, peak = its turning point (bottom of an
# eccentric-first lift, end of the lifting phase otherwise, the hold of an
# isometric exercise - which has no start pose: None, only the hold is drawn).
# camera "rear": the target muscles are on the back of the body and would be
# hidden from the front three-quarter view; "back": square to the figure's back.
POSES: dict[str, tuple[str, str, str | None, str, str]] = {
    "squat": ("barbell back squat", "a loaded barbell carried across the upper back",
              "standing upright, feet shoulder-width apart with the toes turned slightly out, hips and knees extended, chest up, barbell across the upper back",
              "the bottom of the squat: hips just below the top of the knees, thighs parallel to the floor, knees tracking over the toes, "
              "torso leaning slightly forward with a neutral spine, barbell over the middle of the feet", "front"),
    "bulgarian_squat": ("Bulgarian split squat", "a flat bench behind the figure and a dumbbell in each hand",
                        "split stance with the rear foot resting laces-down on the bench behind, front leg almost straight, torso upright, dumbbells hanging at the sides",
                        "front knee bent to about 90 degrees with the front thigh parallel to the floor, rear knee lowered close to the floor, "
                        "torso leaning slightly forward, dumbbells hanging at the sides", "front"),
    "deadlift": ("conventional barbell deadlift", "a loaded barbell with large plates",
                 "the set-up: barbell on the floor over the middle of the feet, feet hip-width apart, hips hinged back, knees bent, flat neutral back, "
                 "straight arms gripping the bar just outside the knees. Framing for this exercise: the bent-over figure and the barbell are small and "
                 "in the lower part of the picture - the top of the head is no higher than the middle of the picture and the whole upper half is "
                 "empty background, the room the body needs when it stands up later",
                 "the lockout, the finished lift: the figure stands at full height like a person standing to attention - knees locked, legs straight and "
                 "vertical, hips pushed all the way through, torso vertical, chest up, shoulders pulled back. The arms hang straight down and the hands hold "
                 "the barbell against the front of the upper thighs, at the height of the hip joints; the plates hang in the air, their lower edge at about "
                 "knee height. Compared with the set-up the figure is much taller in the picture and its head reaches into the upper part: "
                 "nothing is bent any more - the knees and the hips are straight, the back is upright - and the barbell is far above the floor. "
                 "The feet stay exactly where they are", "back"),
    "romanian_deadlift": ("Romanian deadlift", "a loaded barbell held in both hands",
                          "standing upright with the knees slightly unlocked, barbell held at arm's length against the upper thighs, shoulders back",
                          "a deep hip hinge: hips pushed far back, knees only slightly bent, flat neutral back almost parallel to the floor, "
                          "barbell hanging close to the shins just below the knees", "rear"),
    "hip_thrust": ("barbell hip thrust", "a flat bench supporting the upper back and a loaded barbell across the hip crease",
                   "sitting on the floor with the upper back against the edge of the bench, knees bent, feet flat, hips lowered close to the floor, "
                   "barbell resting across the hip crease and held by both hands",
                   "the top of the hip thrust: hips driven all the way up to full extension so that shoulders, hips and knees form one straight horizontal line "
                   "like a table top, shins vertical, upper back resting on the bench, chin tucked, barbell across the hips. Compared with the start the hips are "
                   "far higher: level with the knees and the top of the bench, well off the floor", "front"),
    "lunge": ("dumbbell forward lunge", "a dumbbell in each hand",
              "standing upright with the feet hip-width apart, dumbbells hanging at the sides",
              "the bottom of the lunge, which is the half-kneeling position - the pose of a person kneeling on one knee: the front foot is flat on the floor "
              "a long step ahead, the front shin stands vertically and the front thigh lies horizontally, parallel to the floor, so that the front knee "
              "forms a right angle (90 degrees) and the hip is down at the height of the front knee. The rear knee is lowered all the way until it touches "
              "the floor directly below the hip, the rear thigh vertical, the rear shin lying back along the floor on the tucked toes with the heel up - "
              "a right angle at the rear knee as well. Torso upright, arms straight down, the dumbbells hanging beside the hips just above the floor. "
              "Compared with the standing start the whole body is far lower: the head is down where the chest was, the hips are at knee height, and "
              "the legs are folded into the kneeling position instead of standing in a wide stride", "front"),
    "leg_press": ("45-degree leg press", "a 45-degree leg press machine with a reclined padded seat and a weighted sled plate",
                  "seated reclined in the machine with the feet shoulder-width apart on the sled plate, legs extended with the knees slightly unlocked, hands on the side handles",
                  "the sled lowered: knees bent to about 90 degrees and drawn toward the chest, hips and lower back flat against the seat pad", "front"),
    "bench_press": ("barbell bench press", "a flat bench and a loaded barbell",
                    "lying on the flat bench with the shoulder blades retracted and the feet flat on the floor, barbell held on straight arms directly above the shoulders, "
                    "grip slightly wider than shoulder width",
                    "the barbell lowered to touch the lower chest, elbows bent and tucked about 45 degrees from the torso, forearms vertical, shoulder blades retracted", "front"),
    "dumbbell_press": ("dumbbell bench press", "a flat bench and a dumbbell in each hand",
                       "lying on the flat bench with the feet on the floor, both dumbbells pressed up on straight arms above the chest",
                       "the dumbbells lowered beside the chest, elbows bent to about 90 degrees and slightly below the bench line, forearms vertical, chest stretched", "front"),
    "push_up": ("push-up", "no equipment, only the bare floor",
                "a high plank: hands slightly wider than shoulder width, arms straight, body in one straight line from head to heels",
                "the bottom of the push-up: the whole body lowered until the chest is a fist's height above the floor - elbows bent to 90 degrees or more "
                "so that the upper arms are parallel to the floor, elbows about 45 degrees out from the torso, body still in one straight line from head to heels. "
                "Compared with the high plank the shoulders are far lower: level with the elbows, close to the floor", "front"),
    "dips": ("parallel-bar dip", "a pair of parallel dip bars",
             "the body supported on the parallel bars with straight arms, shoulders down, knees bent with the ankles crossed behind, torso leaning slightly forward",
             "the bottom of a deep dip: the body has sunk straight down between the bars until the elbows are bent to a right angle (90 degrees) - "
             "the upper arms are horizontal, parallel to the floor and to the bars, the forearms stand vertically on the hands, the elbows point back. "
             "The shoulders are down at the height of the elbows, only a forearm's length above the bars, and the chest hangs between the hands; "
             "torso leaning slightly forward, chest stretched, knees bent to 90 degrees with the ankles crossed behind so that the feet stay clear of "
             "the floor. Compared with the start, where the arms are straight, the whole body is lower by the length of an upper arm: "
             "the chest is down at the height of the bars and the hands", "front"),
    "incline_press": ("incline barbell bench press", "an incline bench set to about 30 degrees and a loaded barbell",
                      "lying back on the incline bench with the feet on the floor, barbell held on straight arms above the upper chest",
                      "the barbell lowered to the upper chest just below the collarbones, elbows bent under the bar, forearms vertical", "front"),
    "chest_fly": ("dumbbell chest fly", "a flat bench and a dumbbell in each hand",
                  "lying on the flat bench, both arms extended above the chest with the palms facing each other and the elbows slightly bent, dumbbells close together",
                  "the arms opened wide to the sides in a big arc, elbows slightly bent, dumbbells level with the chest, the chest fully stretched", "front"),
    "chest_machine": ("pec-deck machine fly", "a pec-deck fly machine with a padded seat and two swinging arm handles",
                      "seated upright with the back against the pad, arms opened out to the sides at chest height holding the two handles, elbows slightly bent",
                      "both handles brought together in front of the chest, arms almost straight forward, the chest fully contracted", "front"),
    "pull_up": ("pull-up", "a straight overhead pull-up bar",
                "a dead hang from the bar with an overhand grip slightly wider than shoulder width, arms straight, legs straight and together. "
                "Framing for this exercise: the bar is clearly below the top edge of the picture - above it there is empty background about as tall as "
                "the figure's head and shoulders, the room the head needs when the body is pulled up later - and the whole body down to the feet is still in the picture",
                "the top of the pull-up: the whole body pulled up until the chin is clearly above the bar and the upper chest almost touches it - "
                "elbows fully bent and driven down and back beside the ribs, hands level with the shoulders, shoulder blades pulled down and together, "
                "knees bent with the ankles crossed behind. Compared with the dead hang the body is much higher: the head is above the bar, not far below it, "
                "and the arms are sharply bent, not straight. The bar itself stays exactly where it is in the picture", "rear"),
    "lat_pulldown": ("lat pulldown", "a lat pulldown machine with a seat, thigh pads and a wide bar on a high cable",
                     "seated with the thighs under the pads, arms fully extended overhead holding the wide bar, torso upright",
                     "the bar pulled down to the upper chest, elbows driven down and back, chest lifted, a slight backward lean", "rear"),
    "row": ("bent-over barbell row", "a loaded barbell",
            "torso hinged forward to about 45 degrees with a flat back, knees slightly bent, barbell hanging at arm's length below the shoulders",
            "the top of the row: the barbell pulled all the way up until it touches the lower ribs - elbows sharply bent and driven back and up behind the torso, "
            "shoulder blades squeezed together, torso angle unchanged. Compared with the start the barbell is much higher: against the trunk, "
            "no longer hanging at arm's length", "rear"),
    "face_pull": ("cable face pull", "a cable machine with a rope attachment on a high pulley",
                  "standing facing the cable machine, arms extended forward at face height holding both ends of the rope, cable taut",
                  "the rope pulled toward the face, hands beside the ears, elbows high and flared out to the sides, shoulder blades squeezed together", "rear"),
    "straight_arm_pulldown": ("straight-arm cable pulldown", "a cable machine with a straight bar on a high pulley",
                              "standing facing the cable machine with a slight forward lean, straight arms raised to about head height holding the bar",
                              "the bar pressed down in an arc to the upper thighs with the arms kept straight, chest up", "rear"),
    "back_extension": ("45-degree back extension", "a 45-degree hyperextension bench with hip pads and ankle rollers",
                       "hips on the pads and ankles hooked under the rollers, the body held in one straight line from head to heels, arms crossed on the chest",
                       "the torso lowered by hinging at the hips until it hangs well below the line of the legs, back kept flat, arms crossed on the chest", "rear"),
    "shoulder_press": ("standing barbell overhead press", "a loaded barbell",
                       "standing upright, barbell held at the collarbones with the elbows slightly in front of the bar and the forearms vertical. "
                       "Framing for this exercise: the figure stands in the lower part of the picture - above the head there is empty background as tall as "
                       "the figure's whole arm, the room the barbell needs when it is pressed overhead later",
                       "the full lockout: the barbell pressed all the way overhead on completely straight arms with locked elbows, upper arms beside the ears, "
                       "the barbell directly above the shoulders and the middle of the feet, ribs down. Compared with the start the barbell is far higher: "
                       "a whole forearm's length above the top of the head, and the elbows are straight, not bent. "
                       "The figure itself stays where it is in the picture", "front"),
    "side_raise": ("dumbbell lateral raise", "a dumbbell in each hand",
                   "standing upright, arms hanging at the sides with a dumbbell in each hand, elbows slightly bent",
                   "both arms raised out to the sides to shoulder height forming a T, elbows slightly bent and level with the wrists, shoulders kept down", "front"),
    "front_raise": ("dumbbell front raise", "a dumbbell in each hand",
                    "standing upright, a dumbbell in each hand resting in front of the thighs, palms facing the body",
                    "both arms raised straight forward to shoulder height, parallel to the floor, palms down, torso upright", "front"),
    "rear_raise": ("bent-over rear delt raise", "a dumbbell in each hand",
                   "torso hinged forward almost parallel to the floor with a flat back, knees slightly bent, arms hanging straight down below the shoulders holding the dumbbells",
                   "both arms raised out to the sides like wings to shoulder height, elbows slightly bent, torso still almost horizontal", "rear"),
    "upright_row": ("barbell upright row", "a loaded barbell",
                    "standing upright, barbell held with a shoulder-width overhand grip at arm's length in front of the thighs",
                    "the barbell pulled up along the body to chest height, elbows high and flared out above the wrists at about shoulder level", "front"),
    "curl": ("barbell biceps curl", "a loaded barbell",
             "standing upright with the elbows pinned to the sides, barbell held with an underhand grip at arm's length in front of the thighs",
             "the barbell curled up to shoulder height, elbows still pinned to the sides, forearms almost vertical", "front"),
    "triceps_pressdown": ("triceps cable pressdown", "a cable machine with a straight bar on a high pulley",
                          "standing facing the cable machine, elbows pinned to the sides and bent so that the forearms point up and forward, hands gripping the bar at chest height",
                          "the bar pressed down to the thighs with the arms fully extended, elbows still pinned to the sides", "front"),
    "hammer_curl": ("dumbbell hammer curl", "a dumbbell in each hand",
                    "standing upright, a dumbbell in each hand at the sides with the palms facing each other, elbows close to the torso",
                    "both dumbbells curled up in front of the shoulders with a neutral hammer grip - palms facing each other, thumbs on top - so that each dumbbell "
                    "stands upright like a hammer: its handle close to vertical, one weight plate above the fist and one below it, never lying horizontally "
                    "across the body as in a normal biceps curl; elbows pinned to the sides", "front"),
    "incline_curl": ("incline dumbbell curl", "an incline bench set to about 60 degrees and a dumbbell in each hand",
                     "reclined on the incline bench, arms hanging straight down behind the line of the torso, palms facing forward",
                     "both dumbbells curled up to shoulder height while the upper arms still hang vertically", "front"),
    "overhead_triceps_extension": ("overhead dumbbell triceps extension", "one dumbbell held with both hands",
                                   "standing upright, the dumbbell held overhead with both hands on fully extended arms, upper arms beside the ears",
                                   "the dumbbell lowered behind the head, elbows bent deeply and pointing up, upper arms still vertical beside the ears", "rear"),
    "lying_triceps_extension": ("lying triceps extension (skull crusher)", "a flat bench and an EZ curl bar",
                                "lying on the flat bench, the EZ bar held on extended arms above the shoulders, upper arms vertical",
                                "the EZ bar lowered toward the forehead, elbows bent to about 90 degrees and pointing at the ceiling, upper arms still vertical", "front"),
    "plank": ("forearm plank", "no equipment, only the bare floor", None,
              "the plank hold: forearms on the floor with the elbows under the shoulders, knees lifted, body in one straight line from head to heels, "
              "supported on the forearms and the toes only", "front"),
    "side_plank": ("side plank", "no equipment, only the bare floor", None,
                   "the side plank hold: propped on the lower forearm with the elbow under the shoulder, legs straight and stacked, the hips lifted high "
                   "off the floor so that the body forms one straight diagonal line from head to feet - only the lower forearm and the side of the lower foot "
                   "touch the floor, free hand on the hip. The hip and the legs do not rest on the floor: there is a clear triangle of empty space "
                   "between the waist and the floor", "front"),
    "hanging_leg_raise": ("hanging leg raise", "a straight overhead pull-up bar",
                          "a dead hang from the bar on straight arms, legs straight and hanging vertically, body still",
                          "the straight legs raised forward to horizontal, pelvis tilted back, arms still straight", "front"),
    "ab_rollout": ("kneeling ab wheel rollout", "an ab wheel roller",
                   "kneeling on all fours behind the ab wheel: knees on the floor below the hips, arms straight and vertical, both hands gripping the handles "
                   "of the wheel, which stands on the floor directly below the shoulders, back slightly rounded. Framing for this exercise: the kneeling figure "
                   "is small - no taller than half the picture - and kneels in the rear part of the picture; in front of the wheel, in the direction "
                   "the figure faces, there is empty background as long as the figure's whole body, the room the body needs when it rolls out later",
                   "the full extension of the rollout: the wheel has rolled far forward and the body is stretched out long and flat just above the floor - "
                   "the arms reach straight out beyond the head, in line with the torso, and the hips are fully opened, so that hands, shoulders, hips and "
                   "knees lie on one long, almost horizontal line. Chest and belly hover a hand's width above the floor without touching it, the head is "
                   "between the upper arms with the face toward the floor, the lower back does not sag; only the knees, the toes and the wheel touch the floor. "
                   "Compared with the start the body is no longer folded over the knees: the knees stay exactly where they are, the hips are far in front of "
                   "them and the wheel has rolled away into the empty part of the picture, a whole torso length further from the knees", "front"),
    "cable_crunch": ("kneeling cable crunch", "a cable machine with a rope attachment on a high pulley",
                     "kneeling below the high pulley with the rope held beside the head in both hands, torso upright, hips above the knees",
                     "the spine curled forward and down so that the elbows approach the knees, hips staying in place", "front"),
}


# Peak poses the model does not reach when it edits the start picture (it keeps the figure nearly where it is, even when told
# how far the body moves): these are drawn as a new picture that takes figure, equipment and camera from the start picture.
RENDER_PEAK = frozenset({"deadlift", "lunge", "dips", "ab_rollout"})


@dataclass(frozen=True)
class Item:
    id: str            # "squat_start" | "squat_peak"
    key: str           # exercise id
    kind: str          # start | peak
    title: str         # Japanese label (docs / log)
    prompt: str
    # peak images: "edit" of the start picture | "render" a new picture with the start picture as the reference |
    # "hold": the only picture of an isometric exercise, drawn like a start picture
    mode: str = "edit"

    def path(self, assets: Path = ANATOMY) -> Path:
        return assets / f"{self.id}.png"

    @property
    def styled(self) -> bool:
        """drawn from the text and the style master alone, not from another picture of its exercise"""
        return self.kind == "start" or self.mode == "hold"


def pair_keys(items: list["Item"]) -> list[str]:
    """the exercises drawn as two pictures (a hold has one, and nothing to animate)"""
    return [it.key for it in items if it.kind == "start"]


def exercise_keys(items: list["Item"]) -> list[str]:
    return list(dict.fromkeys(it.key for it in items))


def phase_of(spec: dict) -> tuple[str, str]:
    """(English, Japanese) name of the posture the peak image shows."""
    if spec.get("mode") == "isometric":
        return "HOLD", "保持姿勢"
    if spec.get("first_phase", "eccentric") == "eccentric":
        return "BOTTOM (deepest)", "ボトム姿勢"
    return "PEAK-CONTRACTION (end of the lifting phase)", "最大収縮姿勢"


def muscles_text(keys: list[str]) -> str:
    names = [MUSCLE_EN[k] for k in keys]
    return (", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]) + ", on both sides of the body"


def load_items(specs_path: Path = SPECS, *, master: str = MASTER, camera: str = "auto") -> list[Item]:
    """The 70 images in generation order: the style master first, each start image right before its peak image;
    an isometric exercise has one image, its hold."""
    specs = json.loads(specs_path.read_text(encoding="utf-8"))
    order = list(specs["body_parts"])
    exercises = sorted(specs["exercises"].items(), key=lambda kv: (order.index(kv[1]["body_part"]), kv[1].get("order", 0)))
    keys = [k for k, _ in exercises]
    missing = [k for k in keys if k not in POSES]
    if missing:
        raise SystemExit(f"POSES has no entry for: {', '.join(missing)} (add the poses to scripts/generate_anatomy_nb3.py)")
    if master not in keys:
        raise SystemExit(f"--master {master}: unknown exercise (one of: {', '.join(keys)})")
    unknown = sorted({m for _, s in exercises for m in s["primary_muscles"]} - set(MUSCLE_EN))
    if unknown:
        raise SystemExit(f"MUSCLE_EN has no entry for: {', '.join(unknown)} (add them to scripts/generate_anatomy_nb3.py)")
    items = []
    for key, spec in sorted(exercises, key=lambda kv: kv[0] != master):      # stable: the master moves to the front
        name, equipment, start, peak, view = POSES[key]
        style = STYLE.replace("{camera}", CAMERA["front" if camera == "front" else view])
        muscles = muscles_text(spec["primary_muscles"])
        phase_en, phase_ja = phase_of(spec)
        tense = (f"Form guide image, {phase_en} position of the {name}. Equipment: {equipment}. Pose: {peak}. "
                 f"Target muscles (the only red, glowing parts - under maximum tension here, so the glow is bright and saturated, "
                 f"with a strong bloom): {muscles}. {style}")
        if spec.get("mode") == "isometric":       # nothing moves: one picture, the hold
            items.append(Item(f"{key}_peak", key, "peak", f"{spec['name_ja']} {phase_ja}", tense, "hold"))
            continue
        if start is None:
            raise SystemExit(f"POSES['{key}'] has no start pose (only an isometric exercise is drawn as a single picture)")
        items.append(Item(f"{key}_start", key, "start", f"{spec['name_ja']} 開始姿勢",
                          f"Form guide image, START position of the {name}. Equipment: {equipment}. Pose: {start}. "
                          f"Target muscles (the only red, glowing parts - relaxed here, so the glow is moderate): {muscles}. {style}"))
        if key in RENDER_PEAK:
            items.append(Item(f"{key}_peak", key, "peak", f"{spec['name_ja']} {phase_ja}",
                              f"{tense} "
                              f"The attached image shows the START position of the same exercise; the two pictures are shown alternately as a "
                              f"two-frame animation. Take from it the anatomical model, the design of the equipment, "
                              f"the camera angle and distance, the lighting and the background - but not the pose: draw the pose described above in full, "
                              f"however much it differs from the attached image. Equipment that stands on the floor stays where it is; "
                              f"equipment held in the hands moves with them.", "render"))
            continue
        items.append(Item(f"{key}_peak", key, "peak", f"{spec['name_ja']} {phase_ja}",
                          f"Edit the attached image, which shows the START position of the {name}. Keep the same person (the identical anatomical model), "
                          f"the same equipment, the same camera position and framing, the same lighting and the same flat {BG_HEX} background. "
                          f"Change only the pose, to the {phase_en} position: {peak}. The body has to reach this position completely - "
                          f"the result must be clearly different from the attached image, not a small adjustment of it. "
                          f"The equipment moves only as far as the exercise requires. "
                          f"Intensify the red glow of the target muscles ({muscles}) to show them under maximum tension: brighter, more saturated {RED} "
                          f"with a stronger bloom; every other muscle stays matte grey. {NO_TEXT}"))
    return items


# ---------------------------------------------------------------------------
# API request
# ---------------------------------------------------------------------------
def build_payload(prompt: str, images: list[bytes] = (), model: str = MODEL, *, previous: str | None = None, store: bool | None = None) -> dict:
    """Request body: 1K, 1:1, opaque PNG; the text first, then the attached images.
    previous: id of the interaction this request continues (multi-turn edit).
    store=False: the request is not kept on the server (and cannot be continued)."""
    body = {
        "model": model,
        "input": [{"type": "text", "text": prompt},
                  *({"type": "image", "mime_type": "image/png", "data": base64.b64encode(im).decode("ascii")} for im in images)],
        "response_format": {"type": "image", "background": "opaque", "mime_type": "image/png", "aspect_ratio": ASPECT, "image_size": IMAGE_SIZE},
    }
    if previous:
        body["previous_interaction_id"] = previous
    if store is False:
        body["store"] = False
    return body


# ---------------------------------------------------------------------------
# images
# ---------------------------------------------------------------------------
def normalise(data: bytes):
    """Any returned image -> 1024 x 1024 opaque RGB on the dark background.
    Returns (image, notes). Raises AssetError when it cannot be used."""
    from PIL import Image, ImageStat

    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as e:  # noqa: BLE001
        raise AssetError(f"not an image: {e}") from e
    notes = []
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        if rgba.getextrema()[3][0] < 255:           # transparent although an opaque background was requested
            flat = Image.new("RGBA", rgba.size, (*BG, 255))
            flat.alpha_composite(rgba)
            im = flat
            notes.append(f"flattened on {BG_HEX}")
    im = im.convert("RGB")
    if im.width != im.height:
        side = max(im.size)
        sq = Image.new("RGB", (side, side), BG)
        sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        im = sq
        notes.append("padded to square")
    if im.size != (SIZE, SIZE):
        notes.append(f"resized from {im.width}px")
        im = im.resize((SIZE, SIZE), Image.LANCZOS)
    lo, hi = zip(*im.getextrema())
    if max(hi) - min(lo) < 32:
        raise AssetError("the image is empty")
    c = SIZE // 16
    corners = [im.crop(box) for box in ((0, 0, c, c), (SIZE - c, 0, SIZE, c), (0, SIZE - c, c, SIZE), (SIZE - c, SIZE - c, SIZE, SIZE))]
    if max(sum(ImageStat.Stat(p).mean) / 3 for p in corners) > 64:
        raise AssetError(f"the background is not dark ({BG_HEX} was requested)")
    return im, notes


def write_thumb(key: str, assets: Path = ANATOMY) -> Path | None:
    """thumb/<key>.png: a small copy of the peak image (the start image when there is no peak yet)."""
    from PIL import Image

    src = next((p for p in (assets / f"{key}_peak.png", assets / f"{key}_start.png") if p.exists()), None)
    out = assets / "thumb" / f"{key}.png"
    if src is None:
        out.unlink(missing_ok=True)
        return None
    im = Image.open(src).convert("RGB")
    m = round(im.width * 0.05)                       # the figure fills the circle a little better
    nb3.save_png(im.crop((m, m, im.width - m, im.height - m)).resize((THUMB, THUMB), Image.LANCZOS), out)
    return out


def animation_path(key: str, fmt: str, assets: Path = ANATOMY) -> Path:
    return assets / "anim" / f"{key}.{fmt}"


def animation_frames(start, peak) -> tuple[list, list[int]]:
    """One loop of a pair: start (held) -> cross-fade -> peak (held) -> cross-fade back. -> (frames, ms per frame)"""
    from PIL import Image

    n = ANIM_FADE_MS // ANIM_STEP_MS                         # frames of one cross-fade
    ease = [t * t * (3 - 2 * t) for t in (i / (n + 1) for i in range(1, n + 1))]      # smoothstep: no jump at either end
    fade = [Image.blend(start, peak, a) for a in ease]
    frames = [start, *fade, peak, *reversed(fade)]
    return frames, [ANIM_HOLD_MS, *[ANIM_STEP_MS] * n, ANIM_HOLD_MS, *[ANIM_STEP_MS] * n]


def write_animation(key: str, assets: Path = ANATOMY, fmt: str = "webp", size: int | None = None) -> Path | None:
    """anim/<key>.<fmt>: the start and the peak image as one looping animation. Without both images the file is removed."""
    from PIL import Image

    out = animation_path(key, fmt, assets)
    pair = [assets / f"{key}_start.png", assets / f"{key}_peak.png"]
    if not all(p.exists() for p in pair):
        out.unlink(missing_ok=True)
        return None
    px = size or ANIM_SIZE[fmt]
    start, peak = (Image.open(p).convert("RGB").resize((px, px), Image.LANCZOS) for p in pair)
    frames, durations = animation_frames(start, peak)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    if fmt == "gif":
        # one palette for the whole loop (taken from both poses), so the colours do not flicker from frame to frame.
        # Octree, not median cut: median cut spends the palette on the greys and leaves the red muscles speckled.
        both = Image.new("RGB", (px * 2, px))
        both.paste(start, (0, 0))
        both.paste(peak, (px, 0))
        palette = both.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
        frames = [f.quantize(palette=palette, dither=Image.Dither.FLOYDSTEINBERG) for f in frames]
        frames[0].save(tmp, "GIF", save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=False, disposal=1)
    else:
        # kmax=1: every frame is stored whole - frames built on the previous one leave a faint ghost of the other pose on the dark background
        frames[0].save(tmp, "WEBP", save_all=True, append_images=frames[1:], duration=durations, loop=0, quality=86, method=4, kmax=1)
    try:
        tmp.replace(out)
    except OSError:                       # e.g. the old animation is open in a viewer that locks it
        tmp.unlink(missing_ok=True)
        raise
    return out


def try_animation(key: str, assets: Path = ANATOMY, fmt: str = "webp", size: int | None = None, log: Callable[[str], None] = print) -> Path | None:
    """write_animation, but a file that cannot be written costs only this animation - never the run that has just paid for the picture."""
    try:
        return write_animation(key, assets, fmt, size)
    except OSError as e:
        log(f"anim/{key}.{fmt}: not written ({e.strerror or e}) - close the file if a viewer has it open, then run --animate")
        return None


def animation_is_current(key: str, fmt: str, assets: Path = ANATOMY) -> bool:
    """the animation exists and is not older than the two images it is made of"""
    out = animation_path(key, fmt, assets)
    pair = [assets / f"{key}_start.png", assets / f"{key}_peak.png"]
    return out.exists() and all(p.exists() and p.stat().st_mtime <= out.stat().st_mtime for p in pair)


def build_animations(items: list[Item], assets: Path = ANATOMY, formats: tuple[str, ...] = ("webp",), *, size: int | None = None,
                     force: bool = False, log: Callable[[str], None] = print) -> tuple[int, int]:
    """The animations of every finished pair (only the missing / outdated ones unless force). -> (written, pairs with an animation)
    A hold is one picture: an animation left over from the time it had two is removed."""
    written, have = 0, 0
    pairs = pair_keys(items)
    for key in exercise_keys(items):
        if key not in pairs:
            for fmt in ANIM_FORMATS:
                animation_path(key, fmt, assets).unlink(missing_ok=True)
    for key in pairs:
        done = False
        for fmt in formats:
            if not force and animation_is_current(key, fmt, assets):
                done = True
                continue
            out = try_animation(key, assets, fmt, size, log)
            if out is not None:
                written, done = written + 1, True
                log(f"anim/{out.name}: {out.stat().st_size / 1024:.0f} KB")
        have += done
    return written, have


def write_manifest(items: list[Item], assets: Path = ANATOMY) -> list[str]:
    """anatomy/manifest.json: the images the app may show (paths relative to the anatomy folder)."""
    files = [f"{it.id}.png" for it in items if it.path(assets).exists()]
    files += [f"thumb/{key}.png" for key in dict.fromkeys(it.key for it in items) if (assets / "thumb" / f"{key}.png").exists()]
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "manifest.json").write_text(json.dumps({"files": files}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return files


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------
Transport = Callable[[dict], dict]


def parse_only(values: list[str], keys: list[str]) -> list[str]:
    """--only squat,bench_press (repeatable, shell patterns allowed) -> exercise ids"""
    pats = [p.strip() for v in values for p in v.split(",") if p.strip()]
    if not pats:
        return list(keys)
    bad = [p for p in pats if not any(fnmatch.fnmatch(k, p) for k in keys)]
    if bad:
        raise SystemExit(f"--only: unknown exercise {', '.join(bad)} (one of: {', '.join(keys)})")
    return [k for k in keys if any(fnmatch.fnmatch(k, p) for p in pats)]


def parse_redo(values: list[str], items: list[Item]) -> set[str]:
    """--redo pull_up_peak,deadlift (repeatable) -> image ids; an exercise id stands for all of its images"""
    ids, keys, out = {it.id for it in items}, {it.key for it in items}, set()
    for tok in (p.strip() for v in values for p in v.split(",") if p.strip()):
        tok = tok[:-4] if tok.endswith(".png") else tok
        if tok in ids:
            out.add(tok)
        elif tok in keys:
            out |= {it.id for it in items if it.key == tok}
        else:
            raise SystemExit(f"--redo: unknown image or exercise {tok} (an image id such as squat_peak, or one of: {', '.join(sorted(keys))})")
    return out


def select(items: list[Item], *, only: list[str], retry_failed: bool, force: bool, state: dict, assets: Path,
           redo: set[str] = frozenset()) -> tuple[set[str], list[Item], bool]:
    """-> (ids to generate, selected items skipped because the file exists, the style master was added)
    redo: images that are drawn again although they exist."""
    chosen = [it for it in items if it.key in only]
    if retry_failed:
        failed = {k for k, v in state["items"].items() if v.get("status") == "failed"}
        todo = {it.id for it in chosen if it.id in failed}
    else:
        todo = {it.id for it in chosen if force or not it.path(assets).exists() or it.id in redo}
    master = items[0]
    added = False
    # every other start image (and every hold) is drawn after the style master
    if any(it.styled and it is not master and it.id in todo for it in items) and not master.path(assets).exists() and master.id not in todo:
        todo.add(master.id)
        added = True
    # a pair stays one figure: a new start image gets a new peak image
    for it in items:
        if it.kind == "peak" and f"{it.key}_start" in todo and (it.key in only or it.path(assets).exists()):
            todo.add(it.id)
    return todo, [] if retry_failed else [it for it in chosen if it.id not in todo], added


def chain_id(state: dict, start: Item, data: bytes, model: str) -> str | None:
    """id of the interaction that produced this very start image (None: not known, or the file was replaced)"""
    rec = state["items"].get(start.id) or {}
    ok = rec.get("status") == "ok" and rec.get("interaction") and rec.get("sha") == digest(data) and rec.get("model") == model
    return rec["interaction"] if ok else None


def generate(items: list[Item], todo: set[str], transport: Transport, *, assets: Path = ANATOMY, state: dict, state_path: Path = STATE,
             anim_formats: tuple[str, ...] = ("webp",), anim_size: int | None = None,
             model: str = MODEL, retries: int = 2, delay: float = 2.0, stateless: bool = False,
             log: Callable[[str], None] = print, sleep: Callable[[float], None] = time.sleep) -> tuple[list[str], list[str]]:
    """Generate `todo` in the order of `items`. Returns (ok ids, failed ids)."""
    master = items[0]
    by_id = {it.id: it for it in items}
    queue = [it for it in items if it.id in todo]
    ok, failed = [], []

    def record(it: Item, status: str, **extra):
        state["items"][it.id] = {"status": status, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model": model, **extra}
        nb3.write_state(state, state_path)

    def fail(it: Item, tag: str, error: str, **extra):
        failed.append(it.id)
        record(it, "failed", error=error, **extra)
        log(f"{tag}: FAILED - {error}")

    for n, it in enumerate(queue, 1):
        tag = f"[{n}/{len(queue)}] {it.id}"
        store = False if stateless else None
        # (request, how it is logged); a later entry is the fallback of the one before
        if it.styled:
            if it is master:
                plans = [(build_payload(it.prompt, [], model, store=store), "style master")]
            elif not master.path(assets).exists():
                fail(it, tag, f"the style master {master.id}.png is missing (generate it first)")
                continue
            else:
                plans = [(build_payload(f"{it.prompt} {STYLE_REF}", [master.path(assets).read_bytes()], model, store=store), "")]
        else:
            start = by_id[f"{it.key}_start"]
            if not start.path(assets).exists():
                fail(it, tag, f"{start.id}.png is missing (the peak image is an edit of it)")
                continue
            data = start.path(assets).read_bytes()
            if it.mode == "render":       # a new picture, not a turn of the conversation that drew the start pose
                plans = [(build_payload(it.prompt, [data], model, store=store), "new render with the start image as reference")]
            else:
                prev = None if stateless else chain_id(state, start, data, model)
                plans = [(build_payload(it.prompt, [data], model, previous=prev), "multi-turn edit")] if prev else []
                plans.append((build_payload(it.prompt, [data], model, store=store), "single-turn edit"))

        error, attempts, done = "", 0, False
        for p, (payload, how) in enumerate(plans):
            last = p == len(plans) - 1
            refused = False                 # the request itself was rejected (not a passing failure)
            for attempt in range(1, retries + 2):
                attempts += 1
                try:
                    response = transport(payload)
                    im, notes = normalise(nb3.extract_image(response))
                    nb3.save_png(im, it.path(assets))
                    record(it, "ok", attempts=attempts, mode=how or "style reference", sha=digest(it.path(assets).read_bytes()),
                           **({"interaction": response["id"]} if isinstance(response.get("id"), str) and not stateless else {}))
                    write_thumb(it.key, assets)
                    for fmt in ANIM_FORMATS if it.mode != "hold" else ():      # a new picture: the old animation of this pair is out of date
                        if fmt in anim_formats or animation_path(it.key, fmt, assets).exists():      # ... in a format not asked for, too
                            try_animation(it.key, assets, fmt, anim_size, log)
                    write_manifest(items, assets)
                    ok.append(it.id)
                    log(f"{tag}: ok" + (f" ({', '.join(x for x in [how, *notes] if x)})" if how or notes else ""))
                    error, done = "", True
                    break
                except ApiError as e:
                    error = str(e)
                    if e.status in (401, 403) or e.bad_key or (e.fatal and last):   # wrong key / no access to the model: stop the whole run
                        record(it, "failed", error=error, attempts=attempts)
                        raise
                    if not e.transient:
                        refused = True
                        break
                    if attempt > retries:
                        break
                    wait = e.retry_after or delay * 2 ** attempt
                    log(f"{tag}: {error} - retrying in {wait:.0f}s")
                    sleep(wait)
                except AssetError as e:
                    error = str(e)
                    if attempt > retries:
                        break
                    log(f"{tag}: {error} - trying again")
            if done or last or not refused:
                break
            log(f"{tag}: {error} - the earlier interaction cannot be continued, sending the start image as a single-turn edit")
        if not done:
            fail(it, tag, error, attempts=attempts)
        elif delay and n < len(queue):
            sleep(delay)
    return ok, failed


def finalize(items: list[Item], assets: Path, log: Callable[[str], None] = print) -> int:
    """Images added by hand: normalise them, rebuild the thumbnails and the manifest. -> number of unusable files"""
    bad = 0
    for it in items:
        p = it.path(assets)
        if not p.exists():
            continue
        try:
            raw = p.read_bytes()
            im, notes = normalise(raw)
            if notes or raw[:8] != b"\x89PNG\r\n\x1a\n":
                nb3.save_png(im, p)
                log(f"{it.id}: {', '.join(notes) or 'converted to PNG'}")
        except AssetError as e:
            bad += 1
            log(f"{it.id}: UNUSABLE - {e} (left out of the manifest)")
            p.replace(p.with_suffix(".rejected.png"))
    pairs = pair_keys(items)
    for key in exercise_keys(items):
        write_thumb(key, assets)
        for fmt in ANIM_FORMATS:                 # an animation whose pair is gone (rejected, deleted) goes too
            if key not in pairs or not all((assets / f"{key}_{kind}.png").exists() for kind in ("start", "peak")):
                animation_path(key, fmt, assets).unlink(missing_ok=True)
    return bad


def prompts_markdown(items: list[Item]) -> str:
    """docs/ANATOMY_PROMPTS.md: the same prompts for generating by hand."""
    master = items[0]
    pairs, keys = pair_keys(items), exercise_keys(items)
    holds = [k for k in keys if k not in pairs]
    out = [
        "# 解剖フォームガイド生成プロンプト一覧（Nano Banana 3）",
        "",
        "<!-- AUTO-GENERATED by `python scripts/generate_anatomy_nb3.py --write-prompts` - do not edit by hand. -->",
        "",
        f"種目一覧の丸サムネイルと種目詳細シートのフォームガイドに使う画像 {len(items)} 点"
        f"（{len(pairs)} 種目 × 開始姿勢／ボトム・最大収縮姿勢 ＋ 保持種目 {len(holds)} 種目 × 保持姿勢 1 枚）のプロンプトです。",
        "`scripts/generate_anatomy_nb3.py` が API に送るものと同じ内容なので、Gemini アプリや AI Studio で手動生成するときにそのまま使えます。",
        "",
        "## 一括生成（推奨）",
        "",
        "```",
        "set GEMINI_API_KEY=...                                           （PowerShell: $env:GEMINI_API_KEY = \"...\"）",
        "python scripts/generate_anatomy_nb3.py --dry-run                    # 生成対象の確認（API は呼びません）",
        "python scripts/generate_anatomy_nb3.py --only squat,bench_press     # まず 2 種目だけ試す",
        "python scripts/generate_anatomy_nb3.py                              # 未生成のものだけ生成（途中で止めても続きから）",
        "python scripts/generate_anatomy_nb3.py --retry-failed",
        "python scripts/generate_anatomy_nb3.py --redo pull_up_peak,deadlift # 指定した画像だけ描き直す（種目名だけならその種目の全部）",
        "```",
        "",
        f"- モデル: `{MODEL}`（Interactions API）／出力: **{IMAGE_SIZE}（{SIZE}×{SIZE}）・{ASPECT}・不透過 PNG・背景 `{BG_HEX}` 固定**",
        f"- **スタイルの統一**: 1 枚目（`{master.id}.png`）をマスタースタイル参照画像として固定し、ほかのすべての開始姿勢（と保持種目の 1 枚）のリクエストに添付します。",
        "- **ペアの一貫性**: `_peak.png` は対応する `_start.png` を参照画像として渡し、その画像を生成した interaction の続き"
        "（`previous_interaction_id` によるマルチターン編集）として「同じ人物・同じ器具・同じカメラ位置のまま、ポーズだけを変え、赤い発光を強める」よう指示します。",
        "  続きの interaction が使えないとき（数日後の再開、手動で置いた開始画像、`--stateless`）は、開始画像を添付した 1 ターンの編集に自動で切り替えます。",
        f"- **編集では姿勢が変わりきらない種目**（{'・'.join(sorted(RENDER_PEAK))}）は、開始画像を「同じ人物・器具・カメラの参照」として添付したうえで、"
        "ボトム／最大収縮姿勢を新しい 1 枚として描かせます（編集だと体をほとんど動かしてくれないため）。",
        f"- **保持種目**（{'・'.join(holds)}）は動きが無いので、保持姿勢の 1 枚（`_peak.png`）だけを作ります。開始姿勢とアニメーションはありません"
        "（アプリでも切替なしでこの 1 枚を表示します）。",
        "- 生成済みのファイルはスキップ（`--force` で再生成）。開始姿勢を作り直した種目は、ペアを揃えるためボトム側も作り直します。",
        "- 気になる画像は `--redo` で描き直せます。`--redo pull_up_peak` は開始姿勢を残してボトム／最大収縮側だけ、`--redo deadlift` はその種目の全部"
        "（開始姿勢を描き直すと、ペアを揃えるためもう 1 枚も描き直します）。カンマ区切りで複数指定できます。",
        f"- **アニメーション**: 2 枚が揃った種目は、開始姿勢 ⇄ ボトム／最大収縮姿勢をクロスフェードでつないだループアニメーション `anim/<種目>.webp`"
        f"（{ANIM_SIZE['webp']}px・1 姿勢 {(ANIM_HOLD_MS + ANIM_FADE_MS) / 1000:g} 秒）も自動で作ります。API は使いません。"
        f"GIF（{ANIM_SIZE['gif']}px）が必要なら `--anim-format gif`（両方は `both`、不要なら `none`）、作り直しは `--animate`。",
        f"- カメラは斜め前クォータービューが基本です。主働筋が体の背面にある種目（背中の種目・デッドリフトなど）だけは、発光が見えるよう斜め後ろクォータービューにしています"
        "（`--camera front` で全種目を斜め前に統一できます）。デッドリフトだけは、バーベルが画面に水平に写るよう真後ろから描きます。",
        f"- Nano Banana 3 は有料枠のみ（1K 画像 1 枚あたり約 $0.034、{len(items)} 枚で約 ${len(items) * 0.0336:.1f}。料金は変わることがあります）。",
        "",
        "## 手動で生成する場合",
        "",
        f"1. 最初に `{master.id}` を生成し、気に入った 1 枚を **マスタースタイル参照画像** として決めます。",
        "2. ほかの開始姿勢（`_start`）と保持種目の 1 枚は、その画像を添付して各プロンプトの末尾に次の一文を足します。",
        f"   > {STYLE_REF}",
        "3. ボトム／最大収縮姿勢（`_peak`）は、開始姿勢を生成した **同じチャットの続き** で（または開始姿勢の画像を添付して）「編集プロンプト」を送ります。",
        "   「開始画像を参照に新規描画」と書かれたものは、新しいチャットで開始姿勢の画像を添付して送ります。",
        f"4. 設定は **{ASPECT}・{IMAGE_SIZE}・PNG**。下の「保存先」のファイル名で保存します。",
        "5. 最後に次を実行すると、サイズと背景の正規化、サムネイルとアニメーションの作成、`mobile/assets/anatomy/manifest.json` の更新をまとめて行います（API キー不要）。",
        "",
        "   ```",
        "   python scripts/generate_anatomy_nb3.py --finalize",
        "   ```",
        "",
        "画像が 1 枚も無くても、片方だけでもアプリは崩れません（`manifest.json` に載っていない画像は SVG ピクトグラムで描画され、1 枚だけのときは切替なしで表示されます）。",
        "",
        "## 共通スタイル",
        "",
        "開始姿勢・保持姿勢・新規描画のプロンプトの末尾に含まれています（`{camera}` は種目ごとのカメラ指定に置き換わります）。",
        "",
        f"> {STYLE}",
        "",
        f"配色: 背景 `{BG_HEX}` ／ ターゲット筋 `{RED}` ／ その他の筋肉はマットグレー ／ 器具はダークメタリック。",
        "",
        "## 種目別プロンプト",
        "",
    ]
    how = {"edit": "（編集プロンプト）", "render": "（開始画像を参照に新規描画）", "hold": "（この 1 枚だけ・動きなし）"}
    for key in keys:
        group = [it for it in items if it.key == key]
        out += [f"### `{key}` — {group[0].title.rsplit(' ', 1)[0]}" + ("（マスタースタイル参照画像）" if group[0] is master else ""), ""]
        for it in group:
            label = "開始姿勢 " if it.kind == "start" else it.title.rsplit(" ", 1)[1] + how[it.mode]
            out += [f"{label}— 保存先: `mobile/assets/anatomy/{it.id}.png`", "", "```text", it.prompt, "```", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None, transport: Transport | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate the FORMLENS anatomy form guides (36 exercises: start / peak, one picture for a hold; 1K PNG) "
                                             "with Nano Banana 3.")
    ap.add_argument("--dry-run", action="store_true", help="list what would be generated; no API call, nothing written")
    ap.add_argument("--only", action="append", default=[], metavar="IDS", help="exercise ids, comma separated, e.g. squat,bench_press (repeatable; every image of each)")
    ap.add_argument("--force", action="store_true", help="regenerate images that already exist")
    ap.add_argument("--retry-failed", action="store_true", help="only the images that failed in the previous run")
    ap.add_argument("--redo", action="append", default=[], metavar="IDS",
                    help="draw these again although they exist: image ids (pull_up_peak) or exercise ids (every image), comma separated; "
                         "a new start image takes its peak image along")
    ap.add_argument("--retries", type=int, default=2, help="extra attempts per image (default 2)")
    ap.add_argument("--delay", type=float, default=2.0, help="pause between requests in seconds (default 2)")
    ap.add_argument("--model", default=os.environ.get("FORMLENS_IMAGE_MODEL", MODEL), help=f"model id (default {MODEL})")
    ap.add_argument("--master", default=MASTER, metavar="ID", help=f"exercise whose start image is the style master (default {MASTER})")
    ap.add_argument("--camera", choices=("auto", "front"), default="auto",
                    help="auto: rear three-quarter view where the target muscles are on the back of the body; front: front three-quarter view for every exercise")
    ap.add_argument("--stateless", action="store_true", help="do not continue or store interactions (store=false): every peak image is a single-turn edit of its start image")
    ap.add_argument("--finalize", action="store_true", help="no generation: normalise the images on disk, rebuild the thumbnails, the animations and the manifest")
    ap.add_argument("--animate", action="store_true", help="no generation: rebuild the animation of every finished pair (no API key needed)")
    ap.add_argument("--anim-format", choices=("webp", "gif", "both", "none"), default="webp",
                    help="animation of each finished pair: animated WebP (default), GIF, both, or none")
    ap.add_argument("--anim-size", type=int, default=None, metavar="PX",
                    help=f"side of the animations in px (default {ANIM_SIZE['webp']} for WebP, {ANIM_SIZE['gif']} for GIF)")
    ap.add_argument("--write-prompts", action="store_true", help=f"write {PROMPTS_MD.relative_to(ROOT).as_posix()} and exit")
    ap.add_argument("--check-prompts", action="store_true", help="exit 1 when docs/ANATOMY_PROMPTS.md is out of date")
    ap.add_argument("--assets", type=Path, default=ANATOMY, help="output directory (default mobile/assets/anatomy)")
    ap.add_argument("--state", type=Path, default=STATE, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):      # a console that cannot print Japanese must not stop the run
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    assets: Path = args.assets

    if args.write_prompts or args.check_prompts:
        text = prompts_markdown(load_items())
        if args.check_prompts:
            current = PROMPTS_MD.read_text(encoding="utf-8").replace("\r\n", "\n") if PROMPTS_MD.exists() else ""
            if current != text:
                print(f"{PROMPTS_MD.relative_to(ROOT).as_posix()} is out of date: run python scripts/generate_anatomy_nb3.py --write-prompts")
                return 1
            print("prompts up to date")
            return 0
        PROMPTS_MD.parent.mkdir(parents=True, exist_ok=True)
        PROMPTS_MD.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {PROMPTS_MD.relative_to(ROOT).as_posix()} ({text.count('```text')} prompts)")
        return 0

    items = load_items(master=args.master, camera=args.camera)
    master = items[0]
    formats = {"both": ANIM_FORMATS, "none": ()}.get(args.anim_format, (args.anim_format,))
    if args.anim_size is not None and not 64 <= args.anim_size <= SIZE:
        raise SystemExit(f"--anim-size: {args.anim_size} is out of range (64 to {SIZE})")

    def animations(force: bool = False) -> None:
        if not formats or not assets.exists():
            return
        written, have = build_animations(items, assets, formats, size=args.anim_size, force=force)
        print(f"animations ({' + '.join(formats)}): {have}/{len(pair_keys(items))} pairs, {written} written to {(assets / 'anim').as_posix()}")

    if args.animate:
        if not formats:
            raise SystemExit("--animate with --anim-format none: nothing to do")
        animations(force=True)
        return 0

    if args.finalize:
        bad = finalize(items, assets)
        animations(force=True)
        files = write_manifest(items, assets)
        print(f"manifest: {sum(1 for f in files if '/' not in f)}/{len(items)} images, {sum(1 for f in files if '/' in f)} thumbnails")
        return 1 if bad else 0

    state = nb3.read_state(args.state)
    keys = exercise_keys(items)
    redo = parse_redo(args.redo, items)
    only = parse_only(args.only, keys)
    if redo:                              # --redo alone means just these exercises; with --only both lists count
        named = {it.key for it in items if it.id in redo}
        only = [k for k in keys if k in named or (args.only and k in only)]
    todo, skipped, added = select(items, only=only, retry_failed=args.retry_failed, force=args.force, state=state, assets=assets, redo=redo)
    note = f"the style master {master.id}.png does not exist yet: it is generated first" if added else ""

    if args.dry_run:
        pairs = len(pair_keys(items))
        print(f"model {args.model} | {IMAGE_SIZE} ({SIZE}x{SIZE}) {ASPECT} opaque PNG on {BG_HEX} | {len(items)} images "
              f"({pairs} exercises x start / peak, {len(keys) - pairs} holds x 1)")
        for it in items:
            mark = "generate" if it.id in todo else "exists  " if it.path(assets).exists() else "-       "
            how = ("style master" if it is master else f"style: {master.id}" if it.styled
                   else f"new render, reference: {it.key}_start" if it.mode == "render" else f"edit of {it.key}_start")
            print(f"  {mark}  {it.id + '.png':38s} {it.title}  ({how})")
        print(f"{len(todo)} to generate, {len(skipped)} already there" + (f" | {note}" if note else "")
              + nb3.key_note())
        if formats:
            print(f"each finished pair is also written as an animation ({' + '.join(formats)}) to {(assets / 'anim').as_posix()}/<exercise id>")
        return 0

    if not todo:
        print("nothing to generate" + (" (no failed images recorded)" if args.retry_failed else f" ({len(skipped)} images already exist; use --force to regenerate)"))
        if assets.exists():
            for key in keys:
                write_thumb(key, assets)
            animations()
            files = write_manifest(items, assets)
            print(f"manifest: {sum(1 for f in files if '/' not in f)}/{len(items)} images")
        return 0

    if transport is None:
        key, problem = nb3.read_key()
        if problem:                       # before anything is sent: no request, no traceback, the value is not shown
            print(problem, file=sys.stderr)
            return 2

        def transport(payload: dict) -> dict:
            return nb3.call_api(payload, key)

    print(f"generating {len(todo)} image(s) with {args.model} ({IMAGE_SIZE}, opaque PNG on {BG_HEX}); {len(skipped)} already there")
    if note:
        print(note)
    try:
        ok, failed = generate(items, todo, transport, assets=assets, state=state, state_path=args.state, model=args.model,
                              retries=max(0, args.retries), delay=max(0.0, args.delay), stateless=args.stateless,
                              anim_formats=formats, anim_size=args.anim_size)
    except ApiError as e:
        print(nb3.stop_message(e, args.model), file=sys.stderr)
        write_manifest(items, assets)
        return 2
    except KeyboardInterrupt:
        print("\ninterrupted - run the same command again to go on where it stopped", file=sys.stderr)
        write_manifest(items, assets)
        return 130
    animations()                                 # pairs that were finished earlier and have no animation yet
    files = write_manifest(items, assets)
    print(f"done: {len(ok)} generated, {len(failed)} failed, manifest {sum(1 for f in files if '/' not in f)}/{len(items)}")
    if failed:
        print("failed: " + ", ".join(failed) + "\nrun again with --retry-failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
