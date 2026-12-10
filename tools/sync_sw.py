"""Synchronize mobile/sw.js PRECACHE list with all PWA shell & JS modules.

Usage:
    python tools/sync_sw.py          # update mobile/sw.js PRECACHE block
    python tools/sync_sw.py --check  # exit 1 if out of date (for tests / CI)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOBILE = ROOT / "mobile"
SW = MOBILE / "sw.js"
START = "// precache:start"
END = "// precache:end"


def collect_precache() -> list[str]:
    entries: list[str] = [
        "./",
        "./index.html",
        "./manifest.json",
        "./css/app.css",
    ]
    js_files = sorted(
        f"./{p.relative_to(MOBILE).as_posix()}"
        for p in (MOBILE / "js").rglob("*.js")
        if p.is_file()
    )
    entries.extend(js_files)
    # the lists of generated images (the images themselves are cached when they are first shown)
    for manifest in ("assets/manifest.json", "assets/anatomy/manifest.json"):
        if (MOBILE / manifest).is_file():
            entries.append(f"./{manifest}")
    icons_dir = MOBILE / "assets" / "icons"
    if icons_dir.is_dir():
        entries.extend(
            sorted(
                f"./{p.relative_to(MOBILE).as_posix()}"
                for p in icons_dir.glob("*.png")
                if p.is_file()
            )
        )
    return entries


def render_block(entries: list[str]) -> str:
    lines = [START, "const PRECACHE = ["]
    # Pack 4 entries per line for compact readability
    for i in range(0, len(entries), 4):
        chunk = ", ".join(json.dumps(e) for e in entries[i : i + 4])
        lines.append(f"  {chunk},")
    lines.append("];")
    lines.append(END)
    return "\n".join(lines)


def patch_sw(text: str, entries: list[str]) -> str:
    pat = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
    if not pat.search(text):
        raise ValueError(f"markers {START!r} .. {END!r} not found in {SW}")
    return pat.sub(render_block(entries), text, count=1)


def main(argv: list[str] | None = None) -> int:
    check = "--check" in (argv or [])
    entries = collect_precache()
    cur = SW.read_text(encoding="utf-8")
    nxt = patch_sw(cur, entries)
    if check:
        if cur != nxt:
            print("mobile/sw.js PRECACHE is out of date - run: python tools/sync_sw.py", file=sys.stderr)
            return 1
        print(f"ok: mobile/sw.js precaches all {len(entries)} shell/JS files")
        return 0
    if cur != nxt:
        tmp = SW.with_suffix(SW.suffix + ".tmp")
        tmp.write_text(nxt, encoding="utf-8", newline="\n")
        tmp.replace(SW)
    print(f"wrote mobile/sw.js ({len(entries)} precache entries)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
