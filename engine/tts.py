"""Voice-over from the plan: one TTS line per scene, scenes stretched to fit the voice,
then one voice track aligned to the scene starts (ready for the music ducking in render).

Providers (pick with --tts, or "auto" uses whichever key is set):
  openai      OPENAI_API_KEY      model OPENAI_TTS_MODEL (gpt-4o-mini-tts), voice OPENAI_TTS_VOICE (alloy)
  elevenlabs  ELEVENLABS_API_KEY  voice ELEVENLABS_VOICE_ID, model ELEVENLABS_MODEL (eleven_multilingual_v2)
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import httpx

from .media import run
from .planner import Plan

PAD = 0.4  # seconds of breathing room after each line


class OpenAITTS:
    def __init__(self, key: str):
        self.key = key
        self.model = os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
        self.voice = os.getenv("OPENAI_TTS_VOICE", "alloy")
        self.style = os.getenv("OPENAI_TTS_INSTRUCTIONS", "Upbeat, warm travel-vlog narrator. Natural pace.")

    def __call__(self, text: str, out: Path) -> Path:
        r = httpx.post("https://api.openai.com/v1/audio/speech", timeout=60,
                       headers={"Authorization": f"Bearer {self.key}"},
                       json={"model": self.model, "voice": self.voice, "input": text,
                             "instructions": self.style, "response_format": "mp3"})
        r.raise_for_status()
        out.write_bytes(r.content)
        return out


class ElevenLabsTTS:
    def __init__(self, key: str):
        self.key = key
        self.voice = os.getenv("ELEVENLABS_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
        self.model = os.getenv("ELEVENLABS_MODEL", "eleven_multilingual_v2")

    def __call__(self, text: str, out: Path) -> Path:
        r = httpx.post(f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice}",
                       params={"output_format": "mp3_44100_128"}, timeout=60,
                       headers={"xi-api-key": self.key},
                       json={"text": text, "model_id": self.model})
        r.raise_for_status()
        out.write_bytes(r.content)
        return out


def get_tts(name: str = "auto"):
    if name in ("openai", "auto") and os.getenv("OPENAI_API_KEY"):
        return OpenAITTS(os.environ["OPENAI_API_KEY"])
    if name in ("elevenlabs", "auto") and os.getenv("ELEVENLABS_API_KEY"):
        return ElevenLabsTTS(os.environ["ELEVENLABS_API_KEY"])
    raise SystemExit(f"--tts {name}: set OPENAI_API_KEY or ELEVENLABS_API_KEY")


def audio_seconds(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def build_voiceover(plan: Plan, tts, work: Path, out: Path) -> Plan:
    """Speaks every scene line, lengthens a scene when its line is longer than the cut,
    and writes one track where each line starts exactly when its scene starts."""
    work.mkdir(parents=True, exist_ok=True)
    lines = []
    for i, scene in enumerate(plan.scenes):
        clip = tts(scene.text, work / f"vo{i:02d}.mp3")
        scene.duration = round(max(scene.duration, audio_seconds(clip) + PAD), 2)
        lines.append(clip)
    inputs, chains = [], []
    for i, (clip, scene) in enumerate(zip(lines, plan.scenes)):
        inputs += ["-i", str(clip)]
        chains.append(f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo,apad,atrim=0:{scene.duration:.3f}[a{i}]")
    graph = ";".join(chains) + ";" + "".join(f"[a{i}]" for i in range(len(lines))) + \
        f"concat=n={len(lines)}:v=0:a=1[vo]"
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", graph, "-map", "[vo]",
         "-c:a", "libmp3lame", "-b:a", "160k", str(out)])
    return plan
