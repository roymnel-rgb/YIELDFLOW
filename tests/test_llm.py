"""OllamaClient resilience tests against a small fake HTTP server (TEST DATA ONLY).

The real-server integration tests live in tests/test_ollama_integration.py.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from yieldflow import ai_tasks, pipeline
from yieldflow.llm import LLMError, LLMUnavailable, OllamaClient, is_cloud_model
from conftest import FakeLLM, write_brief


class FakeOllama:
    """Scriptable stand-in for Ollama's HTTP API."""

    def __init__(self, port: int = 0):
        self.models = ["m:latest"]
        self.fail_generate = 0  # number of 500 answers before success
        self.generate_delay = 0.0
        self.capabilities = ["completion"]
        self.requests: list[tuple[str, dict]] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                outer.requests.append((self.path, {}))
                if self.path == "/api/version":
                    return self._send(200, {"version": "0.0-test"})
                if self.path == "/api/tags":
                    return self._send(200, {"models": [{"name": n} for n in outer.models]})
                self._send(404, {"error": "no"})

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                outer.requests.append((self.path, payload))
                if self.path == "/api/show":
                    return self._send(200, {"capabilities": outer.capabilities})
                if self.path == "/api/pull":
                    outer.models.append(payload["model"])
                    return self._send(200, {"status": "success"})
                if self.path == "/api/generate":
                    if payload["model"] not in outer.models and f"{payload['model']}:latest" not in outer.models:
                        return self._send(404, {"error": f"model '{payload['model']}' not found"})
                    if outer.fail_generate:
                        outer.fail_generate -= 1
                        return self._send(500, {"error": "boom"})
                    time.sleep(outer.generate_delay)
                    return self._send(200, {"response": '{"ok": true}', "eval_count": 5,
                                            "eval_duration": 1_000_000_000, "done_reason": "stop"})
                self._send(404, {"error": "no"})

        self.server = ThreadingHTTPServer(("127.0.0.1", port), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake():
    f = FakeOllama()
    yield f
    f.close()


def client(url, model="m", **kw):
    kw.setdefault("sleep", lambda s: None)
    return OllamaClient(url, model, **kw)


def test_refuses_cloud_models_and_remote_hosts():
    assert is_cloud_model("gpt-oss:120b-cloud") and is_cloud_model("qwen3:cloud")
    assert not is_cloud_model("qwen3.5:9b")
    with pytest.raises(LLMError):
        OllamaClient("http://127.0.0.1:11434", "gpt-oss:120b-cloud")
    with pytest.raises(LLMError):
        OllamaClient("http://ollama.com:443", "m")


def test_cloud_entries_never_count_as_available(fake):
    fake.models = ["big:480b-cloud", "m:latest"]
    assert list(client(fake.url)._local_models()) == ["m:latest"]


def test_generate_sends_profile_and_schema(fake):
    c = client(fake.url)
    assert c.generate_json("p", "s", schema={"type": "object"}, task="analysis") == {"ok": True}
    _, payload = [r for r in fake.requests if r[0] == "/api/generate"][-1]
    assert payload["format"] == {"type": "object"}
    assert payload["options"]["temperature"] == 0.2 and "think" not in payload
    assert c.last_stats["eval_count"] == 5


def test_think_disabled_for_thinking_models(fake):
    fake.capabilities = ["completion", "thinking"]
    client(fake.url).generate_json("p", "s")
    _, payload = [r for r in fake.requests if r[0] == "/api/generate"][-1]
    assert payload["think"] is False


def test_retries_server_errors_then_succeeds(fake):
    fake.fail_generate = 2
    assert client(fake.url, retries=3).generate_json("p", "s") == {"ok": True}


def test_gives_up_after_retries(fake):
    fake.fail_generate = 10
    with pytest.raises(LLMError):
        client(fake.url, retries=2).generate_json("p", "s")


def test_missing_model_is_downloaded_then_used(fake):
    fake.models = []
    c = client(fake.url, "newmodel")
    assert c.generate_json("p", "s") == {"ok": True}
    assert any(r[0] == "/api/pull" for r in fake.requests)


def test_missing_model_without_auto_pull_is_unavailable(fake):
    fake.models = []
    with pytest.raises(LLMUnavailable):
        client(fake.url, "newmodel", auto_pull=False).generate_json("p", "s")


def test_request_timeout(fake):
    fake.generate_delay = 2
    with pytest.raises(LLMUnavailable):
        client(fake.url, timeout=0.3, retries=1).generate_json("p", "s")


def test_server_down_is_unavailable():
    c = client("http://127.0.0.1:9", retries=1)  # nothing listens on port 9
    assert c.version() is None and not c.available()
    with pytest.raises(LLMUnavailable):
        c.wait_until_ready(max_wait=0)


def test_recovers_when_server_comes_back(fake):
    """Connection refused first, then the server returns (e.g. Ollama restarting)."""
    port = fake.server.server_port
    fake.close()
    revived = {}

    def bring_back(_seconds):
        if "f" not in revived:
            revived["f"] = FakeOllama(port)

    c = OllamaClient(f"http://127.0.0.1:{port}", "m", retries=2, sleep=bring_back)
    try:
        assert c.generate_json("p", "s") == {"ok": True}
    finally:
        revived["f"].close()


def test_pipeline_does_not_burn_attempts_when_ollama_down(cfg, conn):
    write_brief(cfg)
    llm = FakeLLM([LLMUnavailable("ollama down")] * 5)
    for _ in range(4):
        summary = pipeline.run_once(conn, cfg, llm)
        assert "ollama down" in summary["llm_unavailable"]
    row = conn.execute("SELECT stage, attempts FROM products").fetchone()
    assert row["stage"] == "new" and row["attempts"] == 0


def test_grounding_check_flags_invented_numbers():
    source = {"views": 81, "seasonality": 1.19}
    assert ai_tasks.check_grounded({"r": "81 views a day, seasonality 1.19, rank 2"}, source) == []
    assert ai_tasks.check_grounded({"r": "a 40% jump to 5000 buyers"}, source) == ["40", "5000"]


def test_grounded_call_reasks_then_rejects():
    src = {"views": 81}
    good = FakeLLM([{"r": "about 5000 a year"}, {"r": "81 a day"}])
    assert ai_tasks.grounded_call(good, "p", {}, "analysis", src) == {"r": "81 a day"}
    assert good.calls == 2
    bad = FakeLLM([{"r": "5000"}, {"r": "6000"}])
    with pytest.raises(ai_tasks.GroundingError):
        ai_tasks.grounded_call(bad, "p", {}, "analysis", src)
