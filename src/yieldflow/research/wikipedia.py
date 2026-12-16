"""Wikimedia Pageviews collector.

API: https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/
Requests are sequential (Wikimedia asks clients not to parallelise) and carry
an identifying User-Agent as Wikimedia's access policy requires.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
import statistics
from dataclasses import dataclass, field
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
    monthly: list[int] = field(default_factory=list)  # last 12 complete 30-day blocks, oldest first

    @property
    def trend(self) -> float:
        return (self.recent_avg / self.previous_avg) if self.previous_avg else 0.0

    @property
    def seasonality(self) -> float:
        """Busiest 30-day block divided by the median block over the past year.

        About 1.0 = steady all year (evergreen); 2.0+ = strongly seasonal.
        """
        blocks = [m for m in self.monthly if m > 0]
        if len(blocks) < 12:
            return float("inf")  # not enough history to call it evergreen
        return max(blocks) / statistics.median(blocks)

    def is_evergreen(self, max_seasonality: float) -> bool:
        return self.seasonality <= max_seasonality

    def evidence_detail(self) -> str:
        season = "n/a (under a year of data)" if self.seasonality == float("inf") else f"{self.seasonality:.2f}"
        return (
            f"Wikipedia article '{self.article.replace('_', ' ')}' averaged {self.recent_avg:,.0f} views/day "
            f"(human readers, {self.recent_start.isoformat()} to {self.recent_end.isoformat()}); "
            f"{self.previous_avg:,.0f}/day in the preceding 60 days; "
            f"12-month seasonality (busiest month / median month) {season}."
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
    """One request for the last 360 days of daily views."""
    today = today or date.today()
    end = today - timedelta(days=1)  # yesterday is the latest complete day
    start = end - timedelta(days=359)
    title = urllib.parse.quote(article.replace(" ", "_"), safe="")
    url = f"{BASE}/{title}/daily/{start:%Y%m%d}00/{end:%Y%m%d}00"
    data = http_get(url, user_agent(contact))
    views: dict[date, int] = {}
    for item in data.get("items", []):
        ts = item["timestamp"]
        views[date(int(ts[:4]), int(ts[4:6]), int(ts[6:8]))] = int(item["views"])

    def total(a: date, b: date) -> int:  # inclusive range; missing days count as zero
        return sum(v for d, v in views.items() if a <= d <= b)

    split = end - timedelta(days=window_days - 1)
    prev_start = split - timedelta(days=window_days)
    monthly = []
    for i in range(11, -1, -1):
        b_end = end - timedelta(days=30 * i)
        monthly.append(total(b_end - timedelta(days=29), b_end))
    return PageviewStats(
        article=article,
        recent_avg=total(split, end) / window_days,
        previous_avg=total(prev_start, split - timedelta(days=1)) / window_days,
        recent_start=split,
        recent_end=end,
        url=f"https://pageviews.wmcloud.org/?project=en.wikipedia.org&pages={title}&range=last-year",
        monthly=monthly,
    )
