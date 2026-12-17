import json
import subprocess
from pathlib import Path

import pytest

from engine.media import scan
from engine.planner import DemoPlanner, Plan, Scene, validate
from engine.render import caption_chunks, render, _cta_lines
from tests.make_fixtures import make_audio, make_clips


def probe(p: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(p)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    return scan(make_clips(tmp_path_factory.mktemp("clips")))


BRIEF = {"title": "Da Lat weekend", "brand": {"name": "Test Travel", "color": "#0f766e"}, "seconds": 8,
         "scenes": ["Chase the Datanla waterfall", "Sunrise over the tea hills", "Bus and breakfast included"],
         "cta": "Book now · Hotline 1900 0000"}


def test_demo_planner_matches_clips_by_name(clips):
    plan = DemoPlanner()(BRIEF, clips)
    assert [s.clip for s in plan.scenes] == ["datanla_waterfall.mp4", "tea_hills_sunrise.mov", "price_bus_breakfast.jpg"]


def test_validate_fixes_bad_model_output(clips):
    plan = Plan("h", [Scene("waterfall view", "does_not_exist.mp4", 30)], "cta", "c", [])
    plan = validate(plan, clips)
    assert plan.scenes[0].clip == "datanla_waterfall.mp4" and plan.scenes[0].duration == 6.0


def test_caption_chunks_cover_scene():
    chunks = caption_chunks("one two three four five six seven", 2.0, 3.5, max_words=3)
    assert [c[2] for c in chunks] == ["one two three", "four five six", "seven"]
    assert chunks[0][0] == 2.0 and abs(chunks[-1][1] - 5.5) < 1e-9


def test_cta_keeps_phone_number_together():
    assert _cta_lines("Book now · Hotline 1900 0000") == ["Book now", "Hotline 1900 0000"]


def test_render_vertical_video_with_music_and_voiceover(clips, tmp_path):
    plan = DemoPlanner()({**BRIEF, "seconds": 6}, clips)       # 3 scenes x 2 s
    music = make_audio(tmp_path / "music.mp3", 3, 220)          # shorter than video: must loop
    vo = make_audio(tmp_path / "vo.wav", 4, 660)
    video = render(plan, clips, BRIEF["brand"], tmp_path / "out", music, vo)
    info = probe(video)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1080, 1920)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert abs(float(info["format"]["duration"]) - (plan.total + 2.5)) < 0.3
    srt = (tmp_path / "out" / "captions.srt").read_text()
    assert "Datanla" in srt and (tmp_path / "out" / "thumbnail.jpg").exists()


def test_render_without_audio_keeps_silent_track(clips, tmp_path):
    plan = Plan("Hi", [Scene("Hotel room view", "hotel_room.mp4", 2.0)], "Call us", "c", [])  # clip is 1.2 s: must loop
    info = probe(render(plan, clips, {"name": "X"}, tmp_path / "o"))
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert abs(float(info["format"]["duration"]) - 4.5) < 0.3


def test_tts_voiceover_stretches_scenes_and_aligns_lines(clips, tmp_path):
    from engine.tts import PAD, audio_seconds, build_voiceover

    def fake_tts(text, out):  # a "voice" line 0.5 s per word, as a sine tone
        return make_audio(out.with_suffix(".wav"), 0.5 * len(text.split()), 440)

    plan = validate(DemoPlanner()(BRIEF, clips), clips)
    before = [s.duration for s in plan.scenes]
    vo = tmp_path / "vo.mp3"
    plan = build_voiceover(plan, fake_tts, tmp_path / "lines", vo)
    for b, s in zip(before, plan.scenes):
        assert s.duration >= b and s.duration >= 0.5 * len(s.text.split()) + PAD - 0.01
    assert abs(audio_seconds(vo) - plan.total) < 0.15   # one track, as long as the scenes

    video = render(plan, clips, BRIEF["brand"], tmp_path / "out", voiceover=vo)
    info = probe(video)
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    assert abs(float(info["format"]["duration"]) - (plan.total + 2.5)) < 0.3
