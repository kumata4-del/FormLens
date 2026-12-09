"""Generate the PWA's copy of the shared set-report stylesheet.

    python tools/sync_report_css.py            # write mobile/js/report_css.js
    python tools/sync_report_css.py --check    # exit 1 if the generated file is out of date

The PC report and the mobile report use the same stylesheet
(``formlens/render/report.css``). The PWA is deployed as static files from
``mobile/`` and builds its report as one self-contained HTML document, so it
imports the stylesheet as an ES module string.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "formlens" / "render" / "report.css"
OUT = ROOT / "mobile" / "js" / "report_css.js"
HEADER = ("// AUTO-GENERATED from formlens/render/report.css by tools/sync_report_css.py - do not edit.\n"
          "// Shared stylesheet of the set report (PC report + this PWA).\n")


def render() -> str:
    css = SRC.read_text(encoding="utf-8").replace("\r\n", "\n")
    return HEADER + "export const REPORT_CSS = " + json.dumps(css, ensure_ascii=False) + ";\n"


def main(argv: list[str]) -> int:
    want = render()
    if "--check" in argv:
        have = OUT.read_text(encoding="utf-8").replace("\r\n", "\n") if OUT.exists() else ""
        if have != want:
            print(f"out of date: {OUT.relative_to(ROOT)} (run: python tools/sync_report_css.py)")
            return 1
        print("ok: report stylesheet up to date")
        return 0
    OUT.write_text(want, encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
