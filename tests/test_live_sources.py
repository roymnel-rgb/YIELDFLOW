"""Live checks against the real research sources (network required).

Skipped unless YIELDFLOW_LIVE_TESTS=1, so CI never depends on third-party
uptime. Run on the laptop with:

    YIELDFLOW_LIVE_TESTS=1 pytest -q tests/test_live_sources.py
"""
import os

import pytest

from yieldflow.research import sources
from yieldflow.research.http import PoliteHttp

pytestmark = pytest.mark.skipif(os.environ.get("YIELDFLOW_LIVE_TESTS") != "1", reason="live network tests are opt-in")


@pytest.fixture(scope="module")
def http():
    return PoliteHttp(min_gap=1.0)


def test_wikimedia_pageviews_live(http):
    pv = sources.pageviews(http, "Job_interview")
    assert pv.recent_daily > 0 and len(pv.monthly) == 12 and pv.seasonality is not None


def test_mediawiki_live(http):
    cats, disamb, title = sources.article_categories(http, "Job interview")
    assert title == "Job interview" and cats and not disamb
    assert sources.related_articles(http, "Job_interview", 3)


def test_openlibrary_live(http):
    assert sources.openlibrary_evidence(http, "job interview").value > 0


def test_hackernews_live(http):
    assert sources.hackernews_evidence(http, "job interview").value >= 0


def test_google_trends_rss_live(http):
    feed = sources.trending_feed(http, "US")
    assert feed.items and all(i.term for i in feed.items)
    assert any(i.traffic for i in feed.items), "Google changed the approx_traffic format"
