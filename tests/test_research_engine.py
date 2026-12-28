"""Research engine tests.

ALL HTTP RESPONSES IN THIS FILE ARE TEST FIXTURES, not real research data.
Live checks against the real sources are in tests/test_live_sources.py and
run only when YIELDFLOW_LIVE_TESTS=1.
"""
from __future__ import annotations

import json
import urllib.parse
from datetime import date, timedelta

from conftest import FakeLLM
from yieldflow import config, control, pipeline
from yieldflow.db import connect
from yieldflow.research import dashboard, engine, sources
from yieldflow.research.evaluate import evaluate
from yieldflow.research.http import Fetched, SourceError

TODAY = date(2026, 12, 16)


class FixtureHttp:
    """Routes URLs to fixture payloads. views: article -> (recent/day, previous/day, seasonal?)."""

    def __init__(self, views=None, books=None, hn=None, categories=None, related=None, fail_hosts=()):
        self.views = views or {}
        self.books = books or {}
        self.hn = hn or {}
        self.categories = categories or {}
        self.related = related or {}
        self.fail_hosts = fail_hosts
        self.urls = []

    def get_json(self, url):
        self.urls.append(url)
        parts = urllib.parse.urlsplit(url)
        if parts.hostname in self.fail_hosts:
            raise SourceError(f"{parts.hostname}: HTTP 503")
        q = dict(urllib.parse.parse_qsl(parts.query))
        if parts.hostname == "wikimedia.org":
            article = urllib.parse.unquote(parts.path.split("/user/")[1].split("/daily/")[0])
            recent, previous, seasonal = self.views.get(article, (50, 50, False))
            end = TODAY - timedelta(days=1)
            items = []
            for i in range(360):
                v = recent if i < 60 else previous
                if seasonal and 240 <= i < 270:
                    v *= 4
                items.append({"timestamp": f"{end - timedelta(days=i):%Y%m%d}00", "views": v})
            return Fetched(url, {"items": items}, "2026-12-16T10:00:00+00:00")
        if parts.hostname == "en.wikipedia.org":
            if "srsearch" in q:
                art = q["srsearch"].removeprefix("morelike:")
                return Fetched(url, {"query": {"search": [{"title": t} for t in self.related.get(art, [])]}}, "t")
            title = q["titles"]
            if title in self.categories and self.categories[title] is None:
                return Fetched(url, {"query": {"pages": [{"title": title, "missing": True}]}}, "t")
            cats = [{"title": "Category:" + c} for c in self.categories.get(title, ["Household management"])]
            return Fetched(url, {"query": {"pages": [{"title": title.replace("_", " "), "categories": cats}]}}, "t")
        if parts.hostname == "openlibrary.org":
            return Fetched(url, {"numFound": self.books.get(q["q"], 120)}, "2026-12-16T10:00:01+00:00")
        if parts.hostname == "hn.algolia.com":
            return Fetched(url, {"nbHits": self.hn.get(q["query"], 3)}, "2026-12-16T10:00:02+00:00")
        raise AssertionError(f"unexpected URL {url}")


_ORIGINAL_LOAD_SEEDS = engine.load_seeds


def only_seeds(cfg, ids):
    """Restrict the library to a few seeds for a focused test."""
    return [s for s in _ORIGINAL_LOAD_SEEDS(cfg) if s["id"] in ids]


def setup(home, monkeypatch, ids, **cfg_over):
    cfg = config.load(home)
    for k, v in cfg_over.items():
        setattr(cfg, k, v)
    monkeypatch.setattr(engine, "load_seeds", lambda c: only_seeds(c, ids))
    return cfg, connect(cfg.db_path)


def test_pageview_maths_and_seasonality():
    http = FixtureHttp(views={"A": (500, 250, False), "B": (300, 300, True)})
    a = sources.pageviews(http, "A", TODAY)
    assert a.recent_daily == 500 and a.previous_daily == 250 and a.momentum == 2 and a.seasonality == 2.0
    b = sources.pageviews(http, "B", TODAY)
    assert b.seasonality == 4.0
    assert "/user/A/daily/2025122100/2026121500" in http.urls[0]


def test_one_day_traffic_spikes_do_not_count_as_demand():
    # Seen live on 2026-12-18: "Home improvement" gets about 80 views on a normal day, but a few
    # days of 3,000-21,000 made its mean 1,289/day.
    class Spiky(FixtureHttp):
        def get_json(self, url):
            f = super().get_json(url)
            for i in (3, 17, 31, 45):
                f.data["items"][i]["views"] = 20000
            return f

    pv = sources.pageviews(Spiky(views={"A": (80, 80, False)}), "A", TODAY)
    assert pv.recent_daily == 80 and pv.momentum == 1 and pv.seasonality == 1


def test_rejected_topics_are_measured_again_when_stale_or_forced(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, {"job-interview-checklist"})
    status = lambda: conn.execute("SELECT status FROM opportunities").fetchone()["status"]  # noqa: E731
    engine.run_research(conn, cfg, FixtureHttp(views={"Job_interview": (20, 20, False)}), TODAY)
    assert status() == "rejected"
    with conn:
        conn.execute("UPDATE opportunities SET last_evaluated = '2026-01-01T00:00:00+00:00'")
    strong = FixtureHttp(views={"Job_interview": (2500, 2300, False)}, books={"job interview": 400}, hn={"job interview": 20})
    engine.run_research(conn, cfg, strong, TODAY, force=True)
    assert status() in ("qualified", "queued")


def test_hackernews_query_disables_typo_tolerance():
    # Found in the first live run: with typo tolerance, 'composting' also matched 'composing' (1,528 vs 8 hits).
    http = FixtureHttp()
    sources.hackernews_evidence(http, "composting", TODAY)
    assert "typoTolerance=false" in http.urls[0] and "restrictSearchableAttributes=title" in http.urls[0]


def test_strong_evergreen_topic_qualifies_with_traceable_evidence(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, {"job-interview-checklist"})
    http = FixtureHttp(views={"Job_interview": (2500, 2300, False)}, books={"job interview": 400}, hn={"job interview": 20})
    out = engine.run_research(conn, cfg, http, TODAY)
    assert out["qualified"] == ["job-interview-checklist"]
    row = conn.execute("SELECT * FROM opportunities").fetchone()
    ev = json.loads(row["evaluation_json"])
    assert row["confidence"] == "high" and 60 <= row["score"] <= 100
    assert abs(sum(f["points"] for f in ev["factors"]) - row["score"]) < 0.01
    bases = {f["name"]: f["basis"] for f in ev["factors"]}
    assert bases["Demand (public interest)"] == "observed" and bases["Feasibility (creation complexity)"] == "estimate"
    assert ev["assessments"]["Customer dissatisfaction"]["basis"] == "no data"
    evidence = conn.execute("SELECT * FROM opportunity_evidence").fetchall()
    assert evidence and all(e["url"].startswith("https://") and e["retrieved_at"] for e in evidence)
    # advanced into production as a brief carrying the observed evidence
    assert out["advanced"] == ["job-interview-checklist"]
    brief = (cfg.briefs_dir / "job-interview-checklist.toml").read_text()
    assert "wikimedia" in brief.lower() and "openlibrary.org" in brief
    pipeline.run_once(conn, cfg, FakeLLM())
    assert conn.execute("SELECT stage FROM products").fetchone()["stage"] == "awaiting_publish"


def test_rejections(home, monkeypatch):
    ids = {"job-interview-checklist", "road-trip-checklist", "camping-checklist", "gardening-checklist"}
    cfg, conn = setup(home, monkeypatch, ids)
    http = FixtureHttp(
        views={"Job_interview": (30, 30, False), "Road_trip": (900, 900, False), "Camping": (900, 900, False),
               "Gardening": (900, 900, False)},
        categories={"Road_trip": ["American films"], "Camping": None},
        fail_hosts=(),
    )
    engine.run_research(conn, cfg, http, TODAY)
    reasons = {r["id"]: json.loads(r["evaluation_json"])["rejection_reasons"]
               for r in conn.execute("SELECT * FROM opportunities WHERE status = 'rejected'")}
    assert "below the 50 minimum" in reasons["job-interview-checklist"][0]
    assert "copyright/trademark" in reasons["road-trip-checklist"][0]
    assert any("not found" in x for x in reasons["camping-checklist"])
    assert "gardening-checklist" not in reasons


def test_restricted_topic_rejected(cfg):
    ev = evaluate({"title": "Mortgage application checklist", "problem": "", "query": "mortgage", "product_type": "printable_checklist"},
                  [], [], cfg)
    assert ev.status == "rejected" and any("Restricted topic" in r for r in ev.rejection_reasons)


def test_insufficient_sources_rejected(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, {"gardening-checklist"})
    http = FixtureHttp(views={"Gardening": (5000, 5000, False)}, fail_hosts=("openlibrary.org", "hn.algolia.com"))
    out = engine.run_research(conn, cfg, http, TODAY)
    row = conn.execute("SELECT * FROM opportunities").fetchone()
    assert row["status"] == "rejected" and row["confidence"] == "low"
    assert any("fewer than 2 independent sources" in r for r in json.loads(row["evaluation_json"])["rejection_reasons"])
    assert out["errors"]


def test_ideas_others_charge_for_come_first_and_weekly_cap(home, monkeypatch):
    ids = {"wedding-planning-checklist", "volunteering-checklist", "job-interview-checklist", "gardening-checklist"}
    cfg, conn = setup(home, monkeypatch, ids, max_new_products_per_week=2)
    http = FixtureHttp(views={"Wedding_planner": (9000, 9000, True), "Volunteering": (900, 900, False),
                              "Job_interview": (3000, 3000, False), "Gardening": (800, 800, False)})
    out = engine.run_research(conn, cfg, http, TODAY)
    # A busy but seasonal topic, and a topic nobody was seen charging for, don't make it.
    assert set(out["qualified"]) == {"gardening-checklist", "job-interview-checklist"}
    assert out["advanced"] == ["job-interview-checklist", "gardening-checklist"]
    brief = (cfg.briefs_dir / "gardening-checklist.toml").read_text()
    assert "similar product(s) seen on Gumroad" in brief and "gumroad.com/l/" in brief


def test_duplicate_detection_and_related_expansion(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, {"job-interview-checklist"})
    http = FixtureHttp(views={"Job_interview": (2500, 2300, False), "Résumé": (3000, 3000, False)},
                       related={"Job_interview": ["Job interview", "Résumé", "Job_interview"]})
    out = engine.run_research(conn, cfg, http, TODAY)
    ids = [r["id"] for r in conn.execute("SELECT id FROM opportunities ORDER BY first_seen")]
    assert ids == ["job-interview-checklist", "resume-checklist"]
    assert conn.execute("SELECT origin FROM opportunities WHERE id = 'resume-checklist'").fetchone()[0] == "related:job-interview-checklist"
    assert "resume-checklist" in out["discovered"]
    # a second forced run discovers nothing new and does not duplicate
    engine.run_research(conn, cfg, http, TODAY, force=True)
    assert conn.execute("SELECT COUNT(*) FROM opportunities").fetchone()[0] == 2
    assert engine.is_duplicate(conn, "Job interview", "anything") == "job-interview-checklist"
    assert engine.is_duplicate(conn, "Other", "job interview prep") == "job-interview-checklist"


def test_auto_advance_off_keeps_opportunities_qualified(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, {"job-interview-checklist"}, auto_advance=False)
    http = FixtureHttp(views={"Job_interview": (2500, 2300, False)}, books={"job interview": 400}, hn={"job interview": 20})
    out = engine.run_research(conn, cfg, http, TODAY)
    assert out["advanced"] == [] and conn.execute("SELECT status FROM opportunities").fetchone()[0] == "qualified"


def test_schedule_interval_and_pause(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, {"job-interview-checklist"})
    http = FixtureHttp()
    assert engine.run_research(conn, cfg, http, TODAY)["ran"]
    assert not engine.run_research(conn, cfg, http, TODAY)["ran"]
    control.pause(conn)
    assert engine.run_research(conn, cfg, http, TODAY, force=True)["note"] == "disabled or paused"


def test_dashboard_plain_english_and_no_demo_data(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, {"job-interview-checklist", "road-trip-checklist"})
    empty = dashboard.build(conn, cfg).read_text()
    assert "No research has been run yet" in empty and "Reddit Data API" in empty
    http = FixtureHttp(views={"Job_interview": (2500, 2300, False)}, categories={"Road_trip": ["American films"]})
    engine.run_research(conn, cfg, http, TODAY)
    html = dashboard.build(conn, cfg).read_text()
    assert "Job interview preparation checklist" in html and "Why rejected" in html
    assert "pageviews.wmcloud.org" in html and "observed" in html and "estimate" in html


def test_registry_documents_excluded_sources():
    names = {s.name: s for s in sources.REGISTRY}
    for excluded in ("Google Trends API / Explore page", "Reddit Data API", "Etsy Open API v3", "eBay Browse API", "Stack Exchange API"):
        assert names[excluded].used is False and names[excluded].notes


def test_polite_http_retries_transient_errors_then_succeeds():
    import io
    import urllib.error

    from yieldflow.research.http import PoliteHttp

    calls = {"n": 0}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def opener(req, timeout):
        calls["n"] += 1
        assert req.get_header("User-agent").startswith("YieldFlow/")
        if calls["n"] == 1:
            raise urllib.error.URLError(ConnectionResetError(104, "reset"))
        return Resp(b'{"ok": 1}')

    http = PoliteHttp(opener=opener, sleep=lambda s: None)
    assert http.get_json("https://example.org/x").data == {"ok": 1} and calls["n"] == 2
