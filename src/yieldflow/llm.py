"""Local LLM access through Ollama's HTTP API.

Only local, free inference is supported. There is deliberately no adapter for
paid AI APIs (permanent business requirement).
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Protocol


class LLMError(RuntimeError):
    pass


class LLM(Protocol):
    def generate_json(self, prompt: str, system: str) -> dict: ...


class OllamaClient:
    def __init__(self, base_url: str, model: str, timeout: int = 900):
        host = base_url.split("//", 1)[-1].split(":", 1)[0].split("/", 1)[0]
        if host not in ("127.0.0.1", "localhost", "::1", "[::1]"):
            # Guard against pointing YieldFlow at a remote (possibly paid) endpoint.
            raise LLMError(f"Ollama must run locally; refusing non-local host {host!r}")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise LLMError(f"Ollama request failed: {exc}") from exc

    def available(self) -> bool:
        try:
            with urllib.request.urlopen(self.base_url + "/api/tags", timeout=5) as resp:
                tags = json.loads(resp.read())
        except Exception:
            return False
        names = {m.get("name") for m in tags.get("models", [])}
        return self.model in names or f"{self.model}:latest" in names

    def generate_json(self, prompt: str, system: str) -> dict:
        data = self._post(
            "/api/generate",
            {
                "model": self.model,
                "system": system,
                "prompt": prompt,
                "format": "json",
                "stream": False,
                "options": {"temperature": 0.6, "num_ctx": 8192},
            },
        )
        text = data.get("response", "")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError(f"Model did not return valid JSON: {text[:200]!r}") from exc
