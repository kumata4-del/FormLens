// Exercise registry. Browsers cannot list a directory, so each exercise module
// is imported here explicitly - adding an exercise = one new file + one line.
import { REGISTRY, BODY_PARTS } from "./base.js";
import "./legs_squat.js";
import "./legs_bulgarian.js";
import "./legs_deadlift.js";
import "./legs_rdl.js";
import "./legs_hip_thrust.js";
import "./legs_lunge.js";
import "./legs_leg_press.js";
import "./chest_bench_press.js";
import "./chest_dumbbell_press.js";
import "./chest_pushup.js";
import "./chest_dips.js";
import "./chest_incline_press.js";
import "./chest_fly.js";
import "./chest_machine.js";
import "./back_pullup.js";
import "./back_lat_pulldown.js";
import "./back_row.js";
import "./back_face_pull.js";
import "./back_straight_arm_pulldown.js";
import "./back_extension.js";
import "./shoulders_press.js";
import "./shoulders_side_raise.js";
import "./shoulders_front_raise.js";
import "./shoulders_rear_raise.js";
import "./shoulders_upright_row.js";
import "./arms_curl.js";
import "./arms_pressdown.js";
import "./arms_hammer_curl.js";
import "./arms_incline_curl.js";
import "./arms_overhead_extension.js";
import "./arms_lying_extension.js";
import "./core_plank.js";
import "./core_side_plank.js";
import "./core_leg_raise.js";
import "./core_ab_rollout.js";
import "./core_cable_crunch.js";

export { REGISTRY, BODY_PARTS };

export function getExercise(key) {
  const ex = REGISTRY[key];
  if (!ex) throw new Error(`unknown exercise ${key}`);
  return ex;
}

const PART_ORDER = Object.keys(BODY_PARTS);
export function listExercises() {
  return Object.values(REGISTRY)
    .sort((a, b) => PART_ORDER.indexOf(a.bodyPart) - PART_ORDER.indexOf(b.bodyPart) || a.order - b.order)
    .map((e) => e.info());
}
