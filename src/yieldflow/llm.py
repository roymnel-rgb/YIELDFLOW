"""Local LLM access through Ollama's HTTP API.

Only local, free inference is supported. There is deliberately no adapter for
paid AI APIs (permanent business requirement), and the client also refuses
Ollama *cloud* models (``...-cloud`` tags or models Ollama reports as remote),
so a misconfiguration can never silently send work to a hosted service.

Resilience:

* ``wait_until_ready`` waits (with backoff) for the server, e.g. while Ollama is
  still starting after boot.
* Every request has a timeout. Connection errors, timeouts and 5xx answers are
  retried with exponential backoff; a "model not found" answer triggers a
  model check (and a download from the official Ollama library, which is free,
  when ``auto_pull`` is on) followed by one more try.
* ``ensure_model`` checks that the configured model is present and local.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Protocol

# Ollama's default (one thread per core) collapses when the owner is using the
# laptop: its threads wait for each other. Measured 2026-12-18 with another
# program busy: default 0.78 tokens/s, 6 threads 5.2, 4 threads 6.5.
NUM_THREADS = min(4, os.cpu_count() or 4)

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1", "[::1]")


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    """The server cannot be reached or the model is missing."""


class LLM(Protocol):
    def generate_json(
        self, prompt: str, system: str, *, schema: dict | None = None, task: str = "product"
    ) -> dict: ...


@dataclass(frozen=True)
class TaskProfile:
    """Sampling settings tuned per kind of work (see docs/LOCAL_AI.md)."""

    temperature: float
    num_ctx: int = 8192
    num_predict: int = 3072
    top_p: float = 0.9
    repeat_penalty: float = 1.05


# Analysis and structured data want low temperature (stable, factual, follows
# the schema); creative copy wants a little more variety.
TASK_PROFILES: dict[str, TaskProfile] = {
    "product": TaskProfile(temperature=0.6, num_predict=3072),
    "copy": TaskProfile(temperature=0.75, num_predict=1024),
    "analysis": TaskProfile(temperature=0.2, num_predict=1536),
    "structured": TaskProfile(temperature=0.1, num_predict=1536),
}


def is_cloud_model(name: str) -> bool:
    tag = name.split(":", 1)[1] if ":" in name else ""
    return tag == "cloud" or tag.endswith("-cloud") or name.endswith("-cloud")


def _host_of(base_url: str) -> str:
    rest = base_url.split("//", 1)[-1]
    if rest.startswith("["):
        return rest.split("]", 1)[0] + "]"
    return rest.split(":", 1)[0].split("/", 1)[0]


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout: int = 900,
        *,
        connect_timeout: float = 10,
        retries: int = 3,
        backoff: float = 2.0,
        auto_pull: bool = True,
        pull_timeout: int = 7200,
        keep_alive: str = "10m",
        sleep: Callable[[float], None] = time.sleep,
    ):
        host = _host_of(base_url)
        if host not in LOCAL_HOSTS:
            # Guard against pointing YieldFlow at a remote (possibly paid) endpoint.
            raise LLMError(f"Ollama must run locally; refusing non-local host {host!r}")
        if is_cloud_model(model):
            raise LLMError(f"refusing Ollama cloud model {model!r}: YieldFlow uses local models only")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.connect_timeout = connect_timeout
        self.retries = retries
        self.backoff = backoff
        self.auto_pull = auto_pull
        self.pull_timeout = pull_timeout
        self.keep_alive = keep_alive
        self._sleep = sleep
        self._capabilities: list[str] | None = None
        self.last_stats: dict = {}

    # ---- low-level HTTP -------------------------------------------------
    def _request(self, path: str, payload: dict | None = None, timeout: float | None = None) -> dict:
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(
            self.base_url + path, data=data, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
            return json.loads(resp.read() or b"{}")

    @staticmethod
    def _http_error_text(exc: urllib.error.HTTPError) -> str:
        try:
            body = exc.read().decode(errors="replace")
            return json.loads(body).get("error", body)[:300]
        except Exception:
            return str(exc)

    # ---- health and model checks ---------------------------------------
    def version(self) -> str | None:
        try:
            return self._request("/api/version", timeout=self.connect_timeout).get("version")
        except Exception:
            return None

    def wait_until_ready(self, max_wait: float = 120) -> str:
        """Wait for the server (e.g. just after boot). Returns its version."""
        waited, delay = 0.0, 1.0
        while True:
            v = self.version()
            if v:
                return v
            if waited >= max_wait:
                raise LLMUnavailable(
                    f"Ollama is not answering at {self.base_url} after {int(waited)}s. "
                    "Is the Ollama service running? (systemctl status ollama)"
                )
            self._sleep(delay)
            waited += delay
            delay = min(delay * 2, 15)

    def _local_models(self) -> dict[str, dict]:
        tags = self._request("/api/tags", timeout=self.connect_timeout)
        out = {}
        for m in tags.get("models", []):
            name = m.get("name") or m.get("model")
            if not name or is_cloud_model(name) or m.get("remote_host") or m.get("remote_model"):
                continue  # cloud / remote entries never count as available
            out[name] = m
        return out

    def _has_model(self, models: dict) -> bool:
        return self.model in models or f"{self.model}:latest" in models

    def available(self) -> bool:
        try:
            return self._has_model(self._local_models())
        except Exception:
            return False

    def pull(self) -> None:
        """Download the model from the official Ollama library (free)."""
        try:
            res = self._request(
                "/api/pull", {"model": self.model, "stream": False}, timeout=self.pull_timeout
            )
        except urllib.error.HTTPError as exc:
            raise LLMUnavailable(f"could not download {self.model}: {self._http_error_text(exc)}") from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            raise LLMUnavailable(f"could not download {self.model}: {exc}") from exc
        if res.get("status") != "success":
            raise LLMUnavailable(f"could not download {self.model}: {res}")

    def ensure_model(self) -> None:
        """Server reachable + model present locally (pulling it if allowed)."""
        self.wait_until_ready(max_wait=60)
        if self._has_model(self._local_models()):
            return
        if not self.auto_pull:
            raise LLMUnavailable(f"model {self.model} is not installed; run: ollama pull {self.model}")
        self.pull()
        if not self._has_model(self._local_models()):
            raise LLMUnavailable(f"model {self.model} still missing after download")

    def capabilities(self) -> list[str]:
        if self._capabilities is None:
            try:
                info = self._request("/api/show", {"model": self.model}, timeout=30)
            except Exception:
                return []
            if info.get("remote_host") or info.get("remote_model"):
                raise LLMError(f"{self.model} is an Ollama cloud model; refusing (local only)")
            self._capabilities = list(info.get("capabilities") or [])
        return self._capabilities

    # ---- generation -----------------------------------------------------
    def generate_json(
        self, prompt: str, system: str, *, schema: dict | None = None, task: str = "product"
    ) -> dict:
        profile = TASK_PROFILES.get(task, TASK_PROFILES["product"])
        payload = {
            "model": self.model,
            "system": system,
            "prompt": prompt,
            # A JSON schema constrains decoding to that shape (Ollama structured
            # outputs); otherwise plain JSON mode.
            "format": schema or "json",
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": profile.temperature,
                "num_ctx": profile.num_ctx,
                "num_predict": profile.num_predict,
                "top_p": profile.top_p,
                "repeat_penalty": profile.repeat_penalty,
                "num_thread": NUM_THREADS,
            },
        }
        if "thinking" in self.capabilities():
            # Hidden reasoning roughly doubles CPU time on this hardware and
            # the schema already guides the answer.
            payload["think"] = False

        data = self._post_with_recovery("/api/generate", payload)
        self.last_stats = {
            k: data.get(k)
            for k in ("total_duration", "load_duration", "prompt_eval_count",
                      "prompt_eval_duration", "eval_count", "eval_duration", "done_reason")
        }
        text = data.get("response", "")
        if data.get("done_reason") == "length":
            raise LLMError(f"model output was cut off at {profile.num_predict} tokens")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError(f"Model did not return valid JSON: {text[:200]!r}") from exc

    def _post_with_recovery(self, path: str, payload: dict) -> dict:
        last: Exception | None = None
        model_checked = False
        delay = self.backoff
        for attempt in range(self.retries + 1):
            try:
                return self._request(path, payload)
            except urllib.error.HTTPError as exc:
                msg = self._http_error_text(exc)
                if exc.code == 404 and "not found" in msg and not model_checked:
                    model_checked = True
                    self.ensure_model()  # raises LLMUnavailable if it can't fix it
                    continue
                if exc.code < 500:
                    raise LLMError(f"Ollama rejected the request ({exc.code}): {msg}") from exc
                last = LLMError(f"Ollama server error ({exc.code}): {msg}")
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                last = LLMUnavailable(f"Ollama request failed: {exc}")
            if attempt < self.retries:
                self._sleep(delay)
                delay *= 2
                if isinstance(last, LLMUnavailable):
                    try:
                        self.wait_until_ready(max_wait=60)
                    except LLMUnavailable as exc:
                        last = exc
        raise last or LLMError("Ollama request failed")
