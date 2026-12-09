"""Command line interface.

    formlens analyze squat.mp4 --exercise auto --height 175 -o out/
    formlens list
    formlens serve --port 8000
    formlens demo --exercise squat -o demo_out/
    formlens download-model
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _utf8_stdout():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass


def _progress(p: float, msg: str) -> None:
    bar = "#" * int(p * 30)
    sys.stderr.write(f"\r[{bar:<30}] {p * 100:5.1f}%  {msg:<28}")
    sys.stderr.flush()
    if p >= 1.0:
        sys.stderr.write("\n")


def _print_summary(paths: dict) -> None:
    res = paths["result"]
    s = res.summary
    print()
    print(f"種目      : {res.exercise.name_ja}  [{res.variant.label_ja}]  (view={res.ctx.view})")
    if res.is_isometric:
        print(f"保持時間  : {s.get('hold_s', 0):.1f}s  区間 {s['n_units']}")
    else:
        print(f"レップ    : {s['n_units']}   速度低下率 {s.get('velocity_loss_pct', 0):.0f}%")
    print(f"スコア    : 平均 {s.get('score_avg')}  ({', '.join(f'{x:.0f}' for x in s['scores'])})")
    for lp in s.get("lost_points", [])[:4]:
        print(f"  - {lp['label']}: {lp['text']}")
    for w in res.warnings:
        print(f"  ! {w}")
    print()
    for k in ("video", "html", "pdf", "json"):
        if paths.get(k):
            print(f"{k:<6}: {paths[k]}")


def cmd_analyze(a) -> int:
    from .pipeline import run

    paths = run(video=a.video, out_dir=a.out, exercise=a.exercise, height_cm=a.height,
                reference=a.ref, set_number=a.set, render_video=not a.no_video,
                report=not a.no_report, pdf=not a.no_pdf, ghost=not a.no_ghost, model=a.model,
                progress=_progress)
    _print_summary(paths)
    return 0


def cmd_list(a) -> int:
    from .exercises import list_exercises

    items = list_exercises()
    if a.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0
    part = None
    for e in items:
        if e["body_part"] != part:
            part = e["body_part"]
            print(f"\n[{e['body_part_ja']} / {part}]")
        mode = "ISO" if e["mode"] == "isometric" else "REP"
        print(f"  {e['key']:<18} {mode}  {e['name_ja']}  (推奨: {e['camera_ja']})")
    return 0


def cmd_serve(a) -> int:
    import uvicorn

    print(f"FormLens UI: http://{a.host}:{a.port}")
    uvicorn.run("formlens.web.app:app", host=a.host, port=a.port, log_level="warning")
    return 0


def cmd_demo(a) -> int:
    from . import synthetic
    from .pipeline import run

    keys = list(synthetic.primary_scenarios()) if a.exercise == "all" else [a.exercise]
    for k in keys:
        sc, seq, render = synthetic.make(k)
        out = Path(a.out) / k
        paths = run(seq=seq, frames=lambda: (render(i) for i in range(seq.T)), out_dir=str(out),
                    exercise="auto" if a.auto else sc.exercise, height_cm=sc.height_cm, pdf=not a.no_pdf,
                    progress=_progress)
        _print_summary(paths)
    return 0


def cmd_download(a) -> int:
    from .core.pose_tracker import ensure_model

    print(ensure_model(a.model))
    return 0


def main(argv=None) -> int:
    _utf8_stdout()
    ap = argparse.ArgumentParser(prog="formlens", description="筋トレ動画のフォーム解析 (HUD動画 + レポート)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("analyze", help="動画を解析して HUD 動画とレポートを出力")
    p.add_argument("video")
    p.add_argument("-e", "--exercise", default="auto", help="種目キー (formlens list) または auto")
    p.add_argument("--height", type=float, default=None, help="身長 cm (未入力時は 170cm を仮定)")
    p.add_argument("--ref", default=None,
                   help="基準長: 'shank:42' (体節:cm) / 'px:310:45' (画素長:cm)")
    p.add_argument("--set", type=int, default=1, help="セット番号")
    p.add_argument("-o", "--out", default="output")
    p.add_argument("--model", default="heavy", choices=["heavy", "full", "lite"])
    p.add_argument("--no-video", action="store_true")
    p.add_argument("--no-report", action="store_true")
    p.add_argument("--no-pdf", action="store_true")
    p.add_argument("--no-ghost", action="store_true")
    p.set_defaults(fn=cmd_analyze)

    p = sub.add_parser("list", help="対応種目の一覧")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("serve", help="ローカル Web UI を起動")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("demo", help="合成データでパイプライン全体を実行")
    p.add_argument("-e", "--exercise", default="squat", help="種目キー または all")
    p.add_argument("-o", "--out", default="demo_output")
    p.add_argument("--auto", action="store_true", help="種目を自動判定させる")
    p.add_argument("--no-pdf", action="store_true")
    p.set_defaults(fn=cmd_demo)

    p = sub.add_parser("download-model", help="MediaPipe Pose Landmarker モデルを取得")
    p.add_argument("--model", default="heavy", choices=["heavy", "full", "lite"])
    p.set_defaults(fn=cmd_download)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
