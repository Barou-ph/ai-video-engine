"""ffprobe / ffmpeg helpers."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}


@dataclass
class Clip:
    path: Path
    kind: str            # "video" | "image"
    duration: float      # seconds; 0 for images
    width: int
    height: int

    @property
    def name(self) -> str:
        return self.path.name


def run(cmd: list[str]) -> None:
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({p.returncode}):\n{' '.join(cmd)}\n{p.stderr[-2000:]}")


def probe(path: Path) -> Clip:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True, check=True).stdout
    info = json.loads(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    kind = "image" if path.suffix.lower() in IMAGE_EXT else "video"
    dur = float(info.get("format", {}).get("duration") or 0) if kind == "video" else 0.0
    return Clip(path, kind, dur, int(v["width"]), int(v["height"]))


def scan(folder: Path) -> list[Clip]:
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in VIDEO_EXT | IMAGE_EXT)
    if not files:
        raise ValueError(f"No video or image files in {folder}")
    return [probe(p) for p in files]


def thumbnail(clip: Clip, width: int = 384) -> bytes:
    """One JPEG frame from the middle of a clip, small enough to send to a vision model."""
    args = ["ffmpeg", "-v", "error"]
    if clip.kind == "video":
        args += ["-ss", f"{clip.duration / 2:.2f}"]
    args += ["-i", str(clip.path), "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2", "-c:v", "mjpeg", "-"]
    return subprocess.run(args, capture_output=True, check=True).stdout
