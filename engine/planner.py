"""Turns a brief + a folder of raw clips into an edit plan (script, clip per scene, timing, caption).

With an API key, Claude looks at one frame of every clip and writes the plan.
Without one, DemoPlanner builds it from the brief and file names, so the pipeline runs for free.
"""
from __future__ import annotations

import base64
import json
import os
import re
from dataclasses import dataclass, asdict

from .media import Clip, thumbnail


@dataclass
class Scene:
    text: str          # on-screen caption / voiceover line
    clip: str          # file name in the clips folder
    duration: float    # seconds


@dataclass
class Plan:
    hook: str
    scenes: list[Scene]
    cta: str
    social_caption: str
    hashtags: list[str]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Plan":
        return cls(d["hook"], [Scene(**s) for s in d["scenes"]], d["cta"], d["social_caption"], d["hashtags"])

    @property
    def total(self) -> float:
        return sum(s.duration for s in self.scenes)


PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "hook": {"type": "string"},
        "scenes": {"type": "array", "items": {
            "type": "object",
            "properties": {"text": {"type": "string"}, "clip": {"type": "string"}, "duration": {"type": "number"}},
            "required": ["text", "clip", "duration"], "additionalProperties": False}},
        "cta": {"type": "string"},
        "social_caption": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["hook", "scenes", "cta", "social_caption", "hashtags"],
    "additionalProperties": False,
}

PROMPT = """You are a short-form video editor for {brand}.
Make a {seconds}-second vertical video (TikTok / Reels / Shorts) from the clips shown above.

Brief:
{brief}

Rules:
- Scene 1 opens with a scroll-stopping hook (max 8 words) that names the viewer's desire or problem.
- 4 to 6 scenes. Each scene: one short on-screen line (max 12 words), the file name of the clip that shows it best, and a duration of 2 to 5 seconds. Durations add up to about {seconds} seconds.
- Use only facts from the brief (prices, dates, places). Never invent them.
- Use each clip at most once unless there are fewer clips than scenes. Skip clips that look blurry, dark or off-topic.
- The cta is one short line for the end card (what to do next + contact from the brief).
- social_caption: 2 to 3 sentences for the post, plus 5 to 8 hashtags in hashtags (without #).
- Write in {language}."""


def _overlap(a: str, b: str) -> int:
    wa = set(re.findall(r"[a-zà-ỹ]+", a.lower()))
    wb = set(re.findall(r"[a-zà-ỹ]+", b.lower().replace("_", " ").replace("-", " ")))
    return len(wa & wb)


class DemoPlanner:
    """Uses the scenes written in the brief; picks the clip whose file name best matches each line."""

    def __call__(self, brief: dict, clips: list[Clip]) -> Plan:
        lines = brief.get("scenes") or [brief.get("hook", brief["title"])] + brief.get("highlights", [])
        lines = [l if isinstance(l, str) else l["text"] for l in lines]
        per = max(2.0, min(5.0, brief.get("seconds", 15) / max(len(lines), 1)))
        unused, scenes = list(clips), []
        for line in lines:
            pool = unused or clips
            best = max(pool, key=lambda c: (_overlap(line, c.path.stem), c.kind == "video"))
            if best in unused:
                unused.remove(best)
            scenes.append(Scene(line, best.name, round(per, 2)))
        tags = brief.get("hashtags") or ["travel", "vietnam"]
        return Plan(lines[0], scenes, brief.get("cta", "Book now"), brief.get("caption", brief["title"]), tags)


class ClaudePlanner:
    def __init__(self) -> None:
        import anthropic

        self.client = anthropic.Anthropic()
        self.model = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")

    def __call__(self, brief: dict, clips: list[Clip]) -> Plan:
        content: list[dict] = []
        for c in clips:
            desc = f"{c.name} ({c.kind}{f', {c.duration:.1f}s' if c.kind == 'video' else ''})"
            content.append({"type": "text", "text": f"Clip: {desc}"})
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/jpeg",
                "data": base64.b64encode(thumbnail(c)).decode()}})
        content.append({"type": "text", "text": PROMPT.format(
            brand=brief.get("brand", {}).get("name", "the brand"), seconds=brief.get("seconds", 15),
            brief=json.dumps(brief, ensure_ascii=False, indent=2), language=brief.get("language", "English"))})
        resp = self.client.beta.messages.create(
            model=self.model, max_tokens=4000,
            messages=[{"role": "user", "content": content}],
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": PLAN_SCHEMA}},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("Claude declined to plan this video")
        plan = Plan.from_dict(json.loads(next(b.text for b in resp.content if b.type == "text")))
        return validate(plan, clips)


def validate(plan: Plan, clips: list[Clip]) -> Plan:
    """Never trust a model's file names or timings blindly."""
    names = {c.name for c in clips}
    for s in plan.scenes:
        if s.clip not in names:
            s.clip = max(clips, key=lambda c: _overlap(s.text, c.path.stem)).name
        s.duration = round(min(6.0, max(1.5, float(s.duration))), 2)
    if not plan.scenes:
        raise ValueError("Plan has no scenes")
    return plan


def default_planner():
    has_key = os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")
    return ClaudePlanner() if has_key and os.getenv("DEMO_MODE") != "1" else DemoPlanner()
