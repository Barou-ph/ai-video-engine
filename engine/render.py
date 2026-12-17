"""Renders a Plan into a 1080x1920 MP4 with burned-in captions, brand bar, end card and audio mix."""
from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path

from .media import Clip, run
from .planner import Plan

W, H, FPS = 1080, 1920, 30
FONT_DIR = "/usr/share/fonts/opentype/inter"
FONT_FILE = f"{FONT_DIR}/Inter-ExtraBold.otf"
END_CARD = 2.5
X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p", "-r", str(FPS)]
SILENT = ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
AAC = ["-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2"]


def _hex_to_ass(color: str) -> str:
    c = color.lstrip("#")
    return f"&H00{c[4:6]}{c[2:4]}{c[0:2]}".upper()


def _ts(t: float, ass: bool) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    if ass:
        return f"{int(h)}:{int(m):02d}:{s:05.2f}"
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int(round((s % 1) * 1000)):03d}"


def caption_chunks(text: str, start: float, duration: float, max_words: int = 5) -> list[tuple[float, float, str]]:
    """Split a line into short bursts (TikTok style), timed by word count."""
    words = text.split()
    groups = [words[i:i + max_words] for i in range(0, len(words), max_words)] or [[""]]
    total = sum(len(g) for g in groups)
    out, t = [], start
    for g in groups:
        d = duration * len(g) / total
        out.append((t, t + d, " ".join(g)))
        t += d
    return out


def write_captions(plan: Plan, accent: str, ass_path: Path, srt_path: Path) -> None:
    accent_ass = _hex_to_ass(accent)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Inter ExtraBold,78,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,6,2,2,80,80,520,1
Style: Hook,Inter ExtraBold,96,&H00FFFFFF,&H00FFFFFF,{accent_ass},&H64000000,0,0,0,0,100,100,0,0,1,8,3,5,80,80,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events, srt, t, n = [], [], 0.0, 1
    for i, scene in enumerate(plan.scenes):
        style = "Hook" if i == 0 else "Cap"
        for a, b, txt in caption_chunks(scene.text, t, scene.duration, 4 if i == 0 else 5):
            safe = txt.replace("{", "(").replace("}", ")")
            events.append(f"Dialogue: 0,{_ts(a, True)},{_ts(b, True)},{style},,0,0,0,,{{\\fad(80,60)}}{safe}")
            srt.append(f"{n}\n{_ts(a, False)} --> {_ts(b, False)}\n{txt}\n")
            n += 1
        t += scene.duration
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    srt_path.write_text("\n".join(srt), encoding="utf-8")


def _scene(clip: Clip, duration: float, out: Path) -> None:
    fade = f"fade=t=in:st=0:d=0.2,fade=t=out:st={max(duration - 0.2, 0):.2f}:d=0.2"
    if clip.kind == "image":
        frames = int(round(duration * FPS))
        vf = (f"scale={int(W * 1.15)}:{int(H * 1.15)}:force_original_aspect_ratio=increase,"
              f"crop={int(W * 1.15)}:{int(H * 1.15)},"
              f"zoompan=z='min(zoom+0.0010,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
              f"setsar=1,{fade}")
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(clip.path), *SILENT, "-vf", vf,
               "-frames:v", str(frames), "-t", f"{duration:.3f}", *X264, *AAC, "-shortest", str(out)]
    else:
        start = max(0.0, (clip.duration - duration) / 3) if clip.duration > duration else 0.0
        loop = ["-stream_loop", "-1"] if clip.duration < duration else []
        vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS},{fade}"
        cmd = ["ffmpeg", "-y", "-v", "error", *loop, "-ss", f"{start:.2f}", "-i", str(clip.path), *SILENT,
               "-map", "0:v:0", "-map", "1:a:0", "-vf", vf, "-t", f"{duration:.3f}", *X264, *AAC, str(out)]
    run(cmd)


def _cta_lines(cta: str, width: int = 22) -> list[str]:
    """Split on ' · ' first (keeps 'Hotline 1900 0000' together), then wrap long parts by words."""
    lines = []
    for part in [p.strip() for p in cta.split("·") if p.strip()]:
        cur = ""
        for w in part.split():
            if cur and len(cur) + len(w) + 1 > width:
                lines.append(cur)
                cur = w
            else:
                cur = f"{cur} {w}".strip()
        lines.append(cur)
    return lines[:4]


def _end_card(brand: dict, cta: str, tmp: Path, out: Path) -> None:
    (tmp / "brand.txt").write_text(brand.get("name", ""), encoding="utf-8")
    color = brand.get("color", "#0f766e").lstrip("#")
    draws = [f"drawtext=fontfile={FONT_FILE}:textfile={tmp / 'brand.txt'}:fontsize=60:fontcolor=white@0.85:"
             f"x=(w-text_w)/2:y=h*0.34"]
    for i, line in enumerate(_cta_lines(cta)):
        f = tmp / f"cta{i}.txt"
        f.write_text(line, encoding="utf-8")
        draws.append(f"drawtext=fontfile={FONT_FILE}:textfile={f}:fontsize=80:fontcolor=white:"
                     f"x=(w-text_w)/2:y=h*0.45+{i * 120}")
    vf = ",".join(draws) + ",fade=t=in:st=0:d=0.3"
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x{color}:s={W}x{H}:d={END_CARD}:r={FPS}",
         *SILENT, "-vf", vf, "-t", str(END_CARD), *X264, *AAC, "-shortest", str(out)])


def render(plan: Plan, clips: list[Clip], brand: dict, out_dir: Path,
           music: Path | None = None, voiceover: Path | None = None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    by_name = {c.name: c for c in clips}
    tmp = Path(tempfile.mkdtemp(prefix="vidgen-"))
    try:
        parts = []
        for i, s in enumerate(plan.scenes):
            p = tmp / f"s{i:02d}.mp4"
            _scene(by_name[s.clip], s.duration, p)
            parts.append(p)
        end = tmp / "end.mp4"
        _end_card(brand, plan.cta, tmp, end)
        parts.append(end)
        (tmp / "list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
        joined = tmp / "joined.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(tmp / "list.txt"),
             "-c", "copy", str(joined)])

        ass, srt = tmp / "captions.ass", out_dir / "captions.srt"
        write_captions(plan, brand.get("color", "#0f766e"), ass, srt)
        total = plan.total + END_CARD
        (tmp / "brand.txt").write_text(brand.get("name", "").upper(), encoding="utf-8")
        vf = (f"drawbox=x=0:y=0:w=iw:h=150:color=black@0.35:t=fill:enable='lt(t,{plan.total})',"
              f"drawtext=fontfile={FONT_FILE}:textfile={tmp / 'brand.txt'}:fontsize=40:fontcolor=white:"
              f"x=(w-text_w)/2:y=62:enable='lt(t,{plan.total})',"
              f"ass={ass}:fontsdir={FONT_DIR}")

        inputs, afilter = ["-i", str(joined)], None
        if music:
            inputs += ["-stream_loop", "-1", "-i", str(music)]
        if voiceover:
            inputs += ["-i", str(voiceover)]
        fade_out = f"afade=t=out:st={max(total - 1.5, 0):.2f}:d=1.5"
        if music and voiceover:
            afilter = (f"[1:a]volume=0.35,atrim=0:{total:.2f}[m];[2:a]apad,atrim=0:{total:.2f},asplit[v1][v2];"
                       f"[m][v1]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck];"
                       f"[duck][v2]amix=inputs=2:normalize=0,{fade_out},loudnorm=I=-14:TP=-1.5[a]")
        elif music:
            afilter = f"[1:a]volume=0.5,atrim=0:{total:.2f},{fade_out},loudnorm=I=-14:TP=-1.5[a]"
        elif voiceover:
            afilter = f"[1:a]apad,atrim=0:{total:.2f},loudnorm=I=-14:TP=-1.5[a]"

        video = out_dir / "video.mp4"
        cmd = ["ffmpeg", "-y", "-v", "error", *inputs, "-vf", vf]
        if afilter:
            cmd += ["-filter_complex", afilter, "-map", "0:v", "-map", "[a]"]
        else:
            cmd += ["-map", "0:v", "-map", "0:a"]
        cmd += [*X264, *AAC, "-t", f"{total:.3f}", "-movflags", "+faststart", str(video)]
        run(cmd)
        run(["ffmpeg", "-y", "-v", "error", "-ss", "0.6", "-i", str(video), "-frames:v", "1",
             "-vf", "scale=540:-2", str(out_dir / "thumbnail.jpg")])
        return video
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "video"
