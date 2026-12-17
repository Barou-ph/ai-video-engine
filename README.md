# AI Short-Video Engine (Claude vision + ffmpeg)

Turns a folder of **raw clips and photos** plus a short **brief** into a ready-to-post **vertical video** (TikTok / Reels / Shorts): hook, scene-by-scene captions, branded layout, end card with call to action, music with voice-over ducking, a post caption with hashtags, and a **review step before anything is published**.

Grew out of a promo-video tool I built for a Vietnamese tour operator that needed a steady flow of short videos from the photos and clips its guides already had. This is a rebuilt, reusable version.

![frames](preview.jpg)

## Pipeline

```
clips/ + brief.json
   │
   ├─ 1. Scan      ffprobe every file (video or image, length, size)
   ├─ 2. Plan      Claude sees one frame of every clip + the brief → hook, 4-6 scenes (line, clip, duration), CTA, post caption
   │               (validated: invented file names are replaced, durations clamped, only facts from the brief)
   ├─ 3. Voice    (optional, --tts) OpenAI or ElevenLabs reads each scene line; scenes stretch to fit the voice,
   │               lines are placed exactly on their scene starts
   ├─ 4. Render    each scene → 1080x1920 30fps (smart crop, Ken Burns on photos, loops short clips, fades)
   │               + brand bar + TikTok-style burned captions (ASS) + end card + music/voice-over mix (ducking, -14 LUFS)
   └─ 5. Review    status: pending_review → approve / reject (with a note) → approve POSTs to a publishing webhook (n8n)
output/<id>/ video.mp4 · captions.srt · caption.txt · thumbnail.jpg · plan.json · status.json
```

## Run it

```bash
pip install -r requirements.txt          # and ffmpeg on PATH
python tests/make_fixtures.py            # creates sample clips in examples/clips (or use your own)
python -m engine make examples/brief.json --clips examples/clips [--music music.mp3] [--voiceover vo.mp3]
python -m engine make examples/brief.json --clips examples/clips --music music.mp3 --tts   # AI voice-over
python -m engine review list
python -m engine review approve <id>     # with PUBLISH_WEBHOOK_URL set, hands the video to your publisher
python -m engine review reject <id> --note "open with the waterfall"
```

Without `ANTHROPIC_API_KEY` the planner runs in **demo mode**: it uses the scenes written in the brief and matches clips by file name, so the whole pipeline can be shown for free. With a key, Claude (`claude-opus-5-5`, change with `CLAUDE_MODEL`) writes the script and picks the clips by looking at them.

A 17-second, 5-scene video renders in about 12 seconds on a 4-core laptop CPU. No GPU, no paid editing API.

## Tests

```bash
pytest -q     # 8 tests: AI voice-over timing (scenes stretch to fit, track aligned), clip matching, plan validation, caption timing, CTA layout,
              # full renders with and without music/voice-over (checks 1080x1920, audio track, duration),
              # Claude planner request with images against a fake API
```

## Extending it for a client

- **Voice-over**: built in with `--tts` (OpenAI `gpt-4o-mini-tts` or ElevenLabs `eleven_multilingual_v2`; set `OPENAI_API_KEY` or `ELEVENLABS_API_KEY`, voice and style via env, see `engine/tts.py`). Or record your own and pass `--voiceover`.
- **Long recordings (Zoom, webinars)**: add a transcription step (Whisper) and let Claude pick the moments by timestamp; the renderer already cuts by start time and duration.
- **Publishing**: the approve webhook goes to n8n → TikTok / Instagram / YouTube nodes or a scheduler (Buffer, Metricool).
- **Brand kit**: colour, name and CTA come from the brief; fonts from `FONT_DIR`.
