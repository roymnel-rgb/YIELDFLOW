"""Polite HTTP client shared by all research sources.

- Identifying User-Agent (Wikimedia and Open Library policies ask for one).
- Strictly sequential, with a minimum gap per host.
- Honours Retry-After / backoff on 429 and 503, then gives up (no hammering).
- Every response is returned with the exact URL and retrieval time so evidence
  can always be traced back to its source.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Protocol


@dataclass
class Fetched:
    url: str
    data: dict
    retrieved_at: str


class Http(Protocol):
    def get_json(self, url: str) -> Fetched: ...


@dataclass
class FetchedText:
    url: str
    text: str
    retrieved_at: str


MAX_TEXT_BYTES = 2_000_000  # feeds are small; refuse anything absurd


class SourceError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class PoliteHttp:
    def __init__(self, contact: str = "", min_gap: float = 1.0, timeout: int = 30,
                 opener: Callable | None = None, sleep: Callable[[float], None] = time.sleep):
        from .. import __version__

        self.ua = f"YieldFlow/{__version__}" + (f" ({contact})" if contact else "") + " python-urllib"
        self.min_gap = min_gap
        self.timeout = timeout
        self._last: dict[str, float] = {}
        self._open = opener or urllib.request.urlopen
        self._sleep = sleep

    def _wait(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            gap = time.monotonic() - last
            if gap < self.min_gap:
                self._sleep(self.min_gap - gap)
        self._last[host] = time.monotonic()

    def get_json(self, url: str) -> Fetched:
        raw, at = self._fetch(url, "application/json")
        try:
            return Fetched(url=url, data=json.loads(raw), retrieved_at=at)
        except json.JSONDecodeError as exc:
            raise SourceError(f"{urllib.parse.urlsplit(url).hostname}: invalid JSON") from exc

    def get_text(self, url: str, accept: str = "application/rss+xml, application/xml, text/xml") -> FetchedText:
        """Fetch a text document (e.g. an RSS feed) with the same politeness rules."""
        raw, at = self._fetch(url, accept)
        return FetchedText(url=url, text=raw.decode("utf-8", errors="replace"), retrieved_at=at)

    def _fetch(self, url: str, accept: str) -> tuple[bytes, str]:
        host = urllib.parse.urlsplit(url).hostname or ""
        for attempt in range(3):
            self._wait(host)
            req = urllib.request.Request(url, headers={"User-Agent": self.ua, "Accept": accept})
            try:
                with self._open(req, timeout=self.timeout) as resp:
                    raw = resp.read(MAX_TEXT_BYTES + 1)
                    if len(raw) > MAX_TEXT_BYTES:
                        raise SourceError(f"{host}: response too large")
                    return raw, _now()
            except urllib.error.HTTPError as exc:
                if exc.code in (429, 503) and attempt < 2:
                    retry = exc.headers.get("Retry-After") if exc.headers else None
                    self._sleep(min(float(retry) if retry and retry.isdigit() else 5 * (attempt + 1), 60))
                    continue
                raise SourceError(f"{host}: HTTP {exc.code}") from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                if attempt < 2:  # transient network errors (e.g. connection reset): back off and retry
                    self._sleep(5 * (attempt + 1))
                    continue
                raise SourceError(f"{host}: {exc}") from exc
        raise SourceError(f"{host}: gave up after retries")
