"""Wikimedia Pageviews collector.

API: https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/
Requests are sequential (Wikimedia asks clients not to parallelise) and carry
an identifying User-Agent as Wikimedia's access policy requires.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

BASE = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia.org/all-access/user"


@dataclass
class PageviewStats:
    article: str
    recent_avg: float      # mean daily views, most recent window
    previous_avg: float    # mean daily views, the window before that
    recent_start: date
    recent_end: date
    url: str

    @property
    def trend(self) -> float:
        return (self.recent_avg / self.previous_avg) if self.previous_avg else 0.0

    def evidence_detail(self) -> str:
        return (
            f"Wikipedia article '{self.article.replace('_', ' ')}' averaged {self.recent_avg:,.0f} views/day "
            f"(human readers, {self.recent_start.isoformat()} to {self.recent_end.isoformat()}); "
            f"{self.previous_avg:,.0f}/day in the preceding period."
        )


def user_agent(contact: str) -> str:
    from .. import __version__

    contact_part = f" ({contact})" if contact else ""
    return f"YieldFlow/{__version__}{contact_part} python-urllib"


def _http_get(url: str, ua: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def fetch_stats(
    article: str,
    today: date | None = None,
    window_days: int = 60,
    contact: str = "",
    http_get: Callable[[str, str], dict] = _http_get,
) -> PageviewStats:
    today = today or date.today()
    end = today - timedelta(days=1)  # yesterday is the latest complete day
    start = end - timedelta(days=2 * window_days - 1)
    title = urllib.parse.quote(article.replace(" ", "_"), safe="")
    url = f"{BASE}/{title}/daily/{start:%Y%m%d}00/{end:%Y%m%d}00"
    data = http_get(url, user_agent(contact))
    views = {}
    for item in data.get("items", []):
        d = date(int(item["timestamp"][:4]), int(item["timestamp"][4:6]), int(item["timestamp"][6:8]))
        views[d] = int(item["views"])
    split = end - timedelta(days=window_days - 1)
    recent = [v for d, v in views.items() if d >= split]
    previous = [v for d, v in views.items() if d < split]
    # Days missing from the API mean zero recorded views; divide by the full window.
    return PageviewStats(
        article=article,
        recent_avg=sum(recent) / window_days,
        previous_avg=sum(previous) / window_days,
        recent_start=split,
        recent_end=end,
        url=f"https://pageviews.wmcloud.org/?project=en.wikipedia.org&pages={title}&range=latest-{2 * window_days}",
    )
