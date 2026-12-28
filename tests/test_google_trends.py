"""Google Trends "Trending now" RSS source.

ALL FEED CONTENT AND HTTP RESPONSES IN THIS FILE ARE TEST FIXTURES, not real
Google Trends data. The live check is in tests/test_live_sources.py and runs
only when YIELDFLOW_LIVE_TESTS=1.
"""
from __future__ import annotations

import io
import json

import pytest

from test_research_engine import TODAY, FixtureHttp, setup
from yieldflow.research import engine, market, sources
from yieldflow.research.evaluate import evaluate
from yieldflow.research.http import FetchedText, PoliteHttp, SourceError


def rss(*items: tuple[str, str]) -> str:
    """Build a feed in the shape Google publishes (ht: namespace). Fixture only."""
    body = "".join(
        f"<item><title>{t}</title><ht:approx_traffic>{traffic}</ht:approx_traffic><description></description>"
        f"<link>https://trends.google.com/trending/rss?geo=US</link><pubDate>Fri, 18 Dec 2026 20:00:00 -0800</pubDate>"
        f"<ht:news_item><ht:news_item_title>Fixture headline</ht:news_item_title>"
        f"<ht:news_item_url>https://example.org/a</ht:news_item_url><ht:news_item_source>Fixture News</ht:news_item_source>"
        f"</ht:news_item></item>"
        for t, traffic in items
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?><rss xmlns:atom="http://www.w3.org/2005/Atom" '
        'xmlns:ht="https://trends.google.com/trending/rss" version="2.0"><channel>'
        "<title>Daily Search Trends</title><description>Recent searches</description>"
        f"<link>https://trends.google.com/trending/rss?geo=US</link>{body}</channel></rss>"
    )


class TrendsHttp(FixtureHttp):
    def __init__(self, feed: str = "", feed_error: bool = False, **kw):
        super().__init__(**kw)
        self.feed = feed
        self.feed_error = feed_error

    def get_text(self, url):
        self.urls.append(url)
        assert url == "https://trends.google.com/trending/rss?geo=US"
        if self.feed_error:
            raise SourceError("trends.google.com: HTTP 503")
        return FetchedText(url, self.feed, "2026-12-16T10:00:03+00:00")


def feed_of(*items) -> sources.TrendingFeed:
    return sources.TrendingFeed("US", "https://trends.google.com/trending/rss?geo=US", "2026-12-16T10:00:03+00:00",
                                sources.parse_trending_rss(rss(*items)))


def test_parse_traffic_buckets():
    assert sources.parse_traffic("2000+") == 2000
    assert sources.parse_traffic("2,000+") == 2000
    assert sources.parse_traffic("20K+") == 20000
    assert sources.parse_traffic("1M+") == 1_000_000
    assert sources.parse_traffic("") is None and sources.parse_traffic("lots") is None


def test_parse_feed_keeps_googles_labels():
    items = sources.parse_trending_rss(rss(("sourdough bread", "2000+"), ("naomi osaka", "200+")))
    assert [i.term for i in items] == ["sourdough bread", "naomi osaka"]
    assert items[0].traffic == 2000 and items[0].traffic_label == "2000+"
    assert items[0].news_sources == ["Fixture News"] and items[0].published.startswith("Fri, 18 Dec 2026")


def test_parse_feed_refuses_bad_xml_and_entities():
    with pytest.raises(SourceError):
        sources.parse_trending_rss("<rss><channel><item>")
    with pytest.raises(SourceError):
        sources.parse_trending_rss('<!DOCTYPE r [<!ENTITY a "x">]><rss/>')


def test_polite_http_get_text():
    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    seen = {}

    def opener(req, timeout):
        seen["accept"] = req.get_header("Accept")
        return Resp(rss(("x", "100+")).encode())

    f = PoliteHttp(opener=opener, sleep=lambda s: None).get_text("https://trends.google.com/trending/rss?geo=US")
    assert "rss" in seen["accept"] and sources.parse_trending_rss(f.text)[0].term == "x" and f.retrieved_at


def test_trending_evidence_match_and_no_match_cite_google():
    feed = feed_of(("sourdough bread recipe", "2000+"), ("naomi osaka", "200+"))
    hit = sources.trending_evidence(feed, "sourdough bread checklist", "Sourdough")
    assert hit.value == 2000 and "2000+" in hit.detail and "Data source: Google Trends" in hit.detail
    assert hit.kind == "observed" and hit.confidence == "low" and hit.url.startswith("https://trends.google.com/")
    miss = sources.trending_evidence(feed, "home maintenance checklist", "Home maintenance")
    assert miss.value == 0 and "Not among the 2 searches" in miss.detail and "Data source: Google Trends" in miss.detail


def test_trending_signal_adds_no_points_or_confidence(cfg):
    opp = {"title": "Sourdough checklist", "query": "sourdough checklist", "problem": "x", "product_type": "printable_checklist"}
    base = [sources.Evidence("Wikimedia Pageviews", "observed", "daily_views_60d", 900, "d", "u", "t"),
            sources.Evidence("Wikimedia Pageviews", "observed", "seasonality", 1.2, "d", "u", "t")]
    trend = sources.trending_evidence(feed_of(("sourdough", "50K+")), "sourdough checklist", "Sourdough")
    a = evaluate(opp, base, [], cfg)
    b = evaluate(opp, base + [trend], [], cfg)
    assert a.score == b.score and a.confidence == b.confidence == "low"
    assert "Insufficient evidence: fewer than 2 independent sources returned data" in b.rejection_reasons
    assert "Google Trends now" in b.assessments["Search trends"]["value"]


def test_trending_candidates_are_filtered_and_must_be_evergreen(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, set())
    http = TrendsHttp(
        feed=rss(("naomi osaka", "50K+"), ("bitcoin price", "20K+"), ("sourdough bread", "2000+"),
                 ("solar eclipse", "1000+"), ("mercury", "500+")),
        related={"naomi osaka": ["Naomi Osaka"], "sourdough bread": ["Sourdough"], "solar eclipse": ["Eclipse"],
                 "mercury": ["Mercury"]},
        categories={"Naomi Osaka": ["Living people"], "Sourdough": ["Breads"], "Eclipse": ["Astronomical events"]},
        views={"Sourdough": (900, 900, False), "Eclipse": (900, 900, True)},
        books={"Sourdough checklist": 150, "Eclipse checklist": 150},
    )
    # "Mercury" is ambiguous in real life; the fixture marks it a disambiguation page.
    real_cats = sources.article_categories
    monkeypatch.setattr(sources, "article_categories",
                        lambda h, a: ([], True, a) if a == "Mercury" else real_cats(h, a))
    for i in range(3):   # TEST DATA: others charge for it, which a trending search alone doesn't show
        market.observe(conn, cfg, "sourdough", "gumroad", f"Rival {i}", 9.0)
    out = engine.run_research(conn, cfg, http, TODAY)
    assert out["trending_searches"] == 5
    rows = {r["id"]: r for r in conn.execute("SELECT * FROM opportunities")}
    # person, restricted term and ambiguous title never become candidates
    assert set(rows) == {"sourdough-checklist", "eclipse-checklist"}
    assert not any("bitcoin" in u for u in http.urls)
    assert rows["sourdough-checklist"]["origin"] == "trends:US"
    assert rows["sourdough-checklist"]["status"] == "queued"  # qualified, then sent to production
    eclipse = json.loads(rows["eclipse-checklist"]["evaluation_json"])
    assert rows["eclipse-checklist"]["status"] == "rejected"
    assert any("trending search but is not evergreen" in r for r in eclipse["rejection_reasons"])
    ev = conn.execute("SELECT * FROM opportunity_evidence WHERE opportunity_id = 'sourdough-checklist' "
                      "AND metric = 'trending_now'").fetchone()
    assert ev["value"] == 2000 and "Data source: Google Trends" in ev["detail"]
    assert conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'trending_candidate'").fetchone()[0] == 2


def test_feed_failure_is_recorded_not_fatal(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, {"job-interview-checklist"})
    http = TrendsHttp(feed_error=True, views={"Job_interview": (2500, 2300, False)})
    out = engine.run_research(conn, cfg, http, TODAY)
    assert out["ran"] and out["evaluated"] == 1 and out["trending_searches"] == 0
    assert any("google trends" in e for e in out["errors"])


def test_trends_can_be_switched_off(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, {"job-interview-checklist"}, research_google_trends=False)
    http = TrendsHttp(feed=rss(("sourdough bread", "2000+")))
    engine.run_research(conn, cfg, http, TODAY)
    assert not any("trends.google.com" in u for u in http.urls)
    assert not conn.execute("SELECT 1 FROM opportunity_evidence WHERE metric = 'trending_now'").fetchone()


def test_sports_team_categories_count_as_brands():
    # Found in the first live feed read (2026-12-19): "flyers" mapped to an NHL team whose
    # categories say "National Hockey League teams", not "sports teams".
    from yieldflow.research.evaluate import RISKY_CATEGORY_RE

    for c in ("National Hockey League teams", "Ice hockey clubs established in 1967", "Sports teams in Ohio"):
        assert RISKY_CATEGORY_RE.search(c)
    for c in ("Weather warnings and advisories", "Home improvement", "Book clubs"):
        assert not RISKY_CATEGORY_RE.search(c)
