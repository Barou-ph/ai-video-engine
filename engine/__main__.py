"""CLI.

  python -m engine make examples/brief.json --clips examples/clips [--music m.mp3] [--voiceover vo.mp3 | --tts auto]
  python -m engine review list
  python -m engine review approve <id>      # sends it to the publishing webhook (n8n)
  python -m engine review reject <id> --note "use the waterfall clip first"
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .media import scan
from .planner import Plan, default_planner, validate
from .render import render, slugify

OUT = Path(os.getenv("OUTPUT_DIR", "output"))


def make(args) -> Path:
    brief = json.loads(Path(args.brief).read_text(encoding="utf-8"))
    clips = scan(Path(args.clips))
    t0 = time.time()
    planner = default_planner()
    plan = validate(planner(brief, clips), clips)
    vid_id = f"{datetime.now():%Y%m%d-%H%M%S}-{slugify(brief['title'])}"
    out_dir = OUT / vid_id
    voiceover = Path(args.voiceover) if args.voiceover else None
    if args.tts and not voiceover:
        from .tts import build_voiceover, get_tts
        voiceover = out_dir / "voiceover.mp3"
        plan = build_voiceover(plan, get_tts(args.tts), out_dir / "vo_lines", voiceover)
    video = render(plan, clips, brief.get("brand", {}), out_dir,
                   Path(args.music) if args.music else None, voiceover)
    (out_dir / "plan.json").write_text(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "caption.txt").write_text(
        plan.social_caption + "\n\n" + " ".join("#" + h.lstrip("#") for h in plan.hashtags), encoding="utf-8")
    _status(out_dir, {"id": vid_id, "status": "pending_review", "planner": type(planner).__name__,
                      "render_seconds": round(time.time() - t0, 1), "created": _now()})
    print(f"✓ {video}  ({plan.total + 2.5:.1f}s, {len(plan.scenes)} scenes, {time.time() - t0:.1f}s to make)")
    return video


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _status(d: Path, data: dict | None = None) -> dict:
    p = d / "status.json"
    cur = json.loads(p.read_text()) if p.exists() else {}
    if data:
        cur.update(data)
        p.write_text(json.dumps(cur, indent=2))
    return cur


def review(args) -> None:
    if args.action == "list":
        for d in sorted(OUT.glob("*/")):
            s = _status(d)
            print(f"{s.get('status', '?'):16} {d.name}")
        return
    d = OUT / args.id
    if not (d / "video.mp4").exists():
        sys.exit(f"No video with id {args.id}")
    if args.action == "reject":
        _status(d, {"status": "rejected", "note": args.note or "", "reviewed": _now()})
        print("rejected")
        return
    _status(d, {"status": "approved", "reviewed": _now()})
    url = os.getenv("PUBLISH_WEBHOOK_URL")
    if url:
        import httpx
        plan = json.loads((d / "plan.json").read_text())
        r = httpx.post(url, json={"id": args.id, "video_path": str((d / "video.mp4").resolve()),
                                  "caption": (d / "caption.txt").read_text(), "hook": plan["hook"]}, timeout=15)
        r.raise_for_status()
        _status(d, {"status": "sent_to_publisher"})
    print(_status(d)["status"])


def main() -> None:
    ap = argparse.ArgumentParser(prog="engine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("brief")
    m.add_argument("--clips", required=True)
    m.add_argument("--music")
    m.add_argument("--voiceover")
    m.add_argument("--tts", nargs="?", const="auto", choices=["auto", "openai", "elevenlabs"],
                   help="generate the voice-over from the script with a TTS API")
    r = sub.add_parser("review")
    r.add_argument("action", choices=["list", "approve", "reject"])
    r.add_argument("id", nargs="?")
    r.add_argument("--note")
    args = ap.parse_args()
    make(args) if args.cmd == "make" else review(args)


if __name__ == "__main__":
    main()
