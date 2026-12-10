"""Validate specs/exercises.json and generate the copy used by the mobile PWA.

    python tools/sync_specs.py            # validate + write mobile/js/exercises/specs.generated.js
                                          # (+ refresh the exercise table in README.md)
    python tools/sync_specs.py --check    # exit 1 if the generated file is out of date
    python tools/sync_specs.py --merge    # fold specs/parts/*.json into exercises.json (then sync)
    python tools/sync_specs.py --format   # rewrite exercises.json in the canonical layout

The PWA is deployed as static files from ``mobile/`` and cannot read the repo
root, so it imports a generated ES module with the identical content.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from formlens import specs  # noqa: E402

OUT = ROOT / "mobile" / "js" / "exercises" / "specs.generated.js"
PKG_OUT = ROOT / "formlens" / "data" / "exercises.json"
HEADER = ("// AUTO-GENERATED from specs/exercises.json by tools/sync_specs.py - do not edit.\n"
          "// Shared exercise specification (thresholds, rules, messages) used by both the\n"
          "// Python engine and this PWA.\n")

AGGS = {"min", "max", "mean", "range", "start", "turn", "end", "absmax", "std", "delta_max",
        "delta_min"}          # plus any percentile "pNN" (both engines implement exactly these)
BUILTIN = {"ecc_time", "con_time", "turn_time", "rep_time", "con_v_mean", "con_v_peak",
           "ecc_v_mean", "ecc_v_peak", "rom_cm"}
PHASES = {"ECC", "BTM", "CON", "PEAK", "HOLD"}
SEGMENTS = {"shank", "thigh", "trunk", "neck", "upper_arm", "forearm", "foot", "shoulders", "hips"}
VIEWS = {"side", "front", "back", "oblique"}


def dumps(obj, indent: int = 0, width: int = 170) -> str:
    """JSON with short arrays / objects kept on one line (stable, diff-friendly)."""
    flat = json.dumps(obj, ensure_ascii=False)
    pad = "  " * indent
    if not isinstance(obj, (dict, list)) or len(flat) + len(pad) <= width or not obj:
        return flat
    inner = "  " * (indent + 1)
    if isinstance(obj, dict):
        rows = [f"{inner}{json.dumps(k, ensure_ascii=False)}: {dumps(v, indent + 1, width)}" for k, v in obj.items()]
        return "{\n" + ",\n".join(rows) + f"\n{pad}}}"
    rows = [f"{inner}{dumps(v, indent + 1, width)}" for v in obj]
    return "[\n" + ",\n".join(rows) + f"\n{pad}]"


def _range_ok(r) -> bool:
    return r is None or (isinstance(r, list) and len(r) == 2
                         and all(x is None or isinstance(x, (int, float)) for x in r))


def _texts(v, n: int) -> bool:
    """a list of at least n non-empty strings"""
    return isinstance(v, list) and len(v) >= n and all(isinstance(x, str) and x.strip() for x in v)


def validate(data: dict) -> list[str]:
    errs = []
    parts = data.get("body_parts", {})
    muscles = data.get("muscles", {})
    if not muscles or not all(isinstance(v, str) and v.strip() for v in muscles.values()):
        errs.append('top level: "muscles" must map every muscle key to its Japanese name')
    for key, e in data["exercises"].items():
        def err(msg):
            errs.append(f"{key}: {msg}")
        # form guide (exercise list / detail sheet, scripts/generate_anatomy_nb3.py)
        pm = e.get("primary_muscles")
        if not (_texts(pm, 1) and len(set(pm)) == len(pm) and set(pm) <= set(muscles)):
            err('primary_muscles must be a non-empty list of keys of the top-level "muscles" table')
        ht = e.get("how_to")
        if not (isinstance(ht, dict) and _texts(ht.get("points"), 2) and _texts(ht.get("ng"), 1)
                and isinstance(ht.get("breathing"), str) and ht["breathing"].strip()):
            err("how_to needs points (2 or more), breathing and ng (1 or more)")
        for req in ("name", "name_ja", "body_part", "order", "mode", "camera_angle", "description_ja",
                    "variants", "metrics", "rules"):
            if req not in e:
                err(f"missing {req!r}")
        if e.get("body_part") not in parts:
            err(f"unknown body_part {e.get('body_part')!r}")
        if e.get("mode") not in ("rep_based", "isometric"):
            err(f"bad mode {e.get('mode')!r}")
        if not set(e.get("camera_angle", [])) <= VIEWS or not e.get("camera_angle"):
            err("camera_angle must be a non-empty list of " + "/".join(sorted(VIEWS)))
        if e.get("mode") == "rep_based":
            if e.get("first_phase") not in ("eccentric", "concentric"):
                err("first_phase must be eccentric|concentric")
            if not e.get("min_rom", 0) > 0:
                err("min_rom (> 0, in excursion units) is required")
            if e.get("excursion_unit") not in ("cm", "deg"):
                err("excursion_unit must be cm|deg")
        ra = e.get("rep_angle")
        if ra is not None:
            j = ra.get("joints")
            if not (isinstance(j, list) and len(j) == 3 and all(isinstance(x, str) for x in j)):
                err("rep_angle.joints must be three joint names [a, b, c] (angle at b)")
            if not ra.get("min_rom", 0) > 0:
                err("rep_angle.min_rom (deg, > 0) is required")
            if ra.get("sides") not in (None, "both"):
                err("rep_angle.sides must be \"both\" when given")
            if e.get("mode") != "rep_based":
                err("rep_angle only applies to rep_based exercises")
        vs = e.get("variants", [])
        if not vs or sum(1 for v in vs if v.get("default")) != 1:
            err("variants need exactly one default")
        vkeys = {v.get("key") for v in vs}
        mkeys = set()
        for m in e.get("metrics", []) + e.get("contour_checks", []):
            k = m.get("key", "low_back")
            if k in mkeys:
                err(f"duplicate metric {k!r}")
            mkeys.add(k)
            if not _range_ok(m.get("good")) or not _range_ok(m.get("warn")):
                err(f"metric {k}: bad good/warn range")
            if not set(m.get("segments", [])) <= SEGMENTS:
                err(f"metric {k}: unknown segment in {m.get('segments')}")
            if m.get("phases") and not set(m["phases"]) <= PHASES:
                err(f"metric {k}: unknown phase")
            if m.get("views") and not set(m["views"]) <= VIEWS:
                err(f"metric {k}: unknown view")
        if not e.get("metrics"):
            err("no metrics")
        rkeys = set()
        total = 0.0
        for r in e.get("rules", []):
            k = r.get("key")
            if k in rkeys:
                err(f"duplicate rule {k!r}")
            rkeys.add(k)
            for req in ("label", "feature", "good", "tolerance", "max_deduction"):
                if req not in r:
                    err(f"rule {k}: missing {req!r}")
            if not _range_ok(r.get("good")) or r.get("good") is None:
                err(f"rule {k}: bad good range")
            if not (r.get("tolerance", 0) > 0 and r.get("max_deduction", 0) > 0):
                err(f"rule {k}: tolerance / max_deduction must be > 0")
            total += r.get("max_deduction", 0)
            f = r.get("feature", "")
            if f != "fn" and f not in BUILTIN:
                head, _, phase = f.partition("/")
                mk, _, agg = head.partition("@")
                if mk not in mkeys:
                    err(f"rule {k}: feature references unknown metric {mk!r}")
                if agg not in AGGS and not re.fullmatch(r"p\d{1,2}", agg):
                    err(f"rule {k}: unknown aggregation {agg!r}")
                if phase and phase not in PHASES:
                    err(f"rule {k}: unknown phase {phase!r}")
            lo, hi = (r.get("good") or [None, None])
            if lo is not None and not r.get("low_msg"):
                err(f"rule {k}: low_msg required (good has a lower bound)")
            if hi is not None and not r.get("high_msg"):
                err(f"rule {k}: high_msg required (good has an upper bound)")
            if not r.get("good_msg"):
                err(f"rule {k}: good_msg required")
            if r.get("variants") and not set(r["variants"]) <= vkeys:
                err(f"rule {k}: unknown variant in {r['variants']}")
        if not e.get("rules"):
            err("no rules")
        for c in e.get("contour_checks", []):
            if c.get("views") is not None and not set(c["views"]) <= VIEWS:
                err(f"contour check {c.get('key', 'low_back')}: unknown view")
        for r in e.get("rules", []):
            if r.get("views") is not None and not (set(r["views"]) <= VIEWS and r["views"]):
                err(f"rule {r.get('key')}: views must be a non-empty list of " + "/".join(sorted(VIEWS)))
        g = e.get("ghost") or {}
        for kf in g.get("keyframes", []):
            if not (isinstance(kf, list) and len(kf) == 2 and set(kf[1]) <= SEGMENTS):
                err(f"bad ghost keyframe {kf}")
    return errs


def render(data: dict) -> str:
    return HEADER + "export default " + dumps(data) + ";\n"


README = ROOT / "README.md"
TABLE_START, TABLE_END = "<!-- exercises:start -->", "<!-- exercises:end -->"


def readme_table(data: dict) -> str:
    """Markdown table of every exercise (README 「対応種目」), generated from the spec."""
    cams = data.get("camera_labels", {})
    rows = ["| 部位 | 種目（key） | モード | 推奨アングル | 主な評価軸 | 自動判別するバリエーション |",
            "|---|---|---|---|---|---|"]
    order = list(data["body_parts"])
    for key, e in sorted(data["exercises"].items(),
                         key=lambda kv: (order.index(kv[1]["body_part"]), kv[1].get("order", 50), kv[0])):
        rules = []
        for r in e["rules"]:
            if r["label"] not in rules:
                rules.append(r["label"])
        vs = [v["label_ja"] for v in e["variants"]]
        rows.append("| {} | {} `{}` | {} | {} | {} | {} |".format(
            data["body_parts"][e["body_part"]], e["name_ja"], key,
            "ISO" if e["mode"] == "isometric" else "REP",
            " / ".join(cams.get(c, c) for c in e["camera_angle"]),
            "、".join(rules), " / ".join(vs) if len(vs) > 1 else "—"))
    return "\n".join(rows)


def render_readme(data: dict) -> str | None:
    """README text with the exercise table refreshed (None when it has no markers)."""
    if not README.exists():
        return None
    cur = README.read_text(encoding="utf-8")
    a, b = cur.find(TABLE_START), cur.find(TABLE_END)
    if a < 0 or b < a:
        return None
    return cur[:a + len(TABLE_START)] + "\n" + readme_table(data) + "\n" + cur[b:]


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def main(argv: list[str]) -> int:
    main_file = specs.SPEC_DIR / "exercises.json"
    if "--merge" in argv or "--format" in argv:
        data = specs.load()
        if "--merge" not in argv:   # format only: keep parts separate
            data = json.loads(main_file.read_text(encoding="utf-8"))
        order = list(data["body_parts"])
        data["exercises"] = dict(sorted(
            data["exercises"].items(),
            key=lambda kv: (order.index(kv[1]["body_part"]) if kv[1]["body_part"] in order else 99,
                            kv[1].get("order", 50), kv[0])))
        write_atomic(main_file, dumps(data) + "\n")
        if "--merge" in argv:
            for p in (specs.SPEC_DIR / "parts").glob("*.json"):
                p.unlink()
        specs.load.cache_clear()
    data = specs.load()
    errs = validate(data)
    if errs:
        print("specs/exercises.json is invalid:\n  " + "\n  ".join(errs), file=sys.stderr)
        return 2
    text = render(data)
    pkg_text = dumps(data) + "\n"
    if "--check" in argv:
        cur = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if cur != text:
            print(f"{OUT.relative_to(ROOT)} is out of date - run: python tools/sync_specs.py", file=sys.stderr)
            return 1
        pkg_cur = PKG_OUT.read_text(encoding="utf-8") if PKG_OUT.exists() else ""
        if pkg_cur != pkg_text:
            print(f"{PKG_OUT.relative_to(ROOT)} is out of date - run: python tools/sync_specs.py", file=sys.stderr)
            return 1
        doc = render_readme(data)
        if doc is not None and doc != README.read_text(encoding="utf-8"):
            print("README.md exercise table is out of date - run: python tools/sync_specs.py", file=sys.stderr)
            return 1
        print(f"ok: {len(data['exercises'])} exercises, generated module & packaged spec up to date")
        return 0
    write_atomic(OUT, text)
    PKG_OUT.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(PKG_OUT, pkg_text)
    doc = render_readme(data)
    if doc is not None and doc != README.read_text(encoding="utf-8"):
        write_atomic(README, doc)
    print(f"wrote {OUT.relative_to(ROOT)} and {PKG_OUT.relative_to(ROOT)} ({len(data['exercises'])} exercises)")
    return 2 if errs else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
