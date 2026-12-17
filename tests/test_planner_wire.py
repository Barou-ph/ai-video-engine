"""Runs ClaudePlanner against a local fake API: checks images are sent and the plan is validated."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from engine.media import scan
from engine.planner import ClaudePlanner
from tests.make_fixtures import make_clips

SEEN = {}


class Fake(BaseHTTPRequestHandler):
    def do_POST(self):
        SEEN["body"] = json.loads(self.rfile.read(int(self.headers["content-length"])))
        plan = {"hook": "Escape the heat", "scenes": [
            {"text": "Escape the heat", "clip": "datanla_waterfall.mp4", "duration": 3},
            {"text": "Tea hills at sunrise", "clip": "invented.mp4", "duration": 99}],
            "cta": "Book now", "social_caption": "Go.", "hashtags": ["dalat"]}
        data = json.dumps({"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                           "content": [{"type": "text", "text": json.dumps(plan)}], "stop_reason": "end_turn",
                           "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def test_claude_planner(tmp_path, monkeypatch):
    clips = scan(make_clips(tmp_path / "c"))
    srv = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{srv.server_port}")
    plan = ClaudePlanner()({"title": "t", "seconds": 10}, clips)
    srv.shutdown()
    images = [b for b in SEEN["body"]["messages"][0]["content"] if b["type"] == "image"]
    assert len(images) == len(clips)
    assert plan.scenes[1].clip == "tea_hills_sunrise.mov"   # invented file name replaced
    assert plan.scenes[1].duration == 6.0                    # 99 s clamped
