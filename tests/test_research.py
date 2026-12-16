"""Research tests. The HTTP responses below are TEST FIXTURES, not real data."""
from datetime import date, timedelta

from conftest import FakeLLM
from yieldflow import briefs, config, control, pipeline
from yieldflow.research import runner, wikipedia

TODAY = date(2026, 12, 16)


def fake_http(daily_views_by_article, seasonal=()):
    """Fixture: (recent, previous) daily views per article. Articles in
    ``seasonal`` get a 4x spike in one 30-day block eight months ago."""
    calls = []

    def get(url, ua):
        calls.append((url, ua))
        article = next(a for a in daily_views_by_article if f"/{a}/daily/" in url)
        recent, previous = daily_views_by_article[article]
        end = TODAY - timedelta(days=1)
        items = []
        for i in range(360):
            d = end - timedelta(days=i)
            v = recent if i < 60 else previous
            if article in seasonal and 240 <= i < 270:
                v *= 4
            items.append({"timestamp": f"{d:%Y%m%d}00", "views": v})
        return {"items": items}

    get.calls = calls
    return get


def set_config(cfg_home, extra: str):
    path = cfg_home / "config.toml"
    path.write_text(path.read_text().replace("default_price = 0", extra))


def test_fetch_stats_splits_windows_and_builds_evidence():
    get = fake_http({"Road_trip": (500, 250)})
    s = wikipedia.fetch_stats("Road_trip", today=TODAY, http_get=get)
    assert s.recent_avg == 500 and s.previous_avg == 250 and s.trend == 2
    assert len(s.monthly) == 12 and s.seasonality == 2.0  # 500 vs median 250
    assert "averaged 500 views/day" in s.evidence_detail() and "median month) 2.00" in s.evidence_detail()
    url, ua = get.calls[0]
    assert "/user/Road_trip/daily/2025122100/2026121500" in url
    assert ua.startswith("YieldFlow/")


def test_seasonality_detects_evergreen_vs_seasonal():
    steady = wikipedia.fetch_stats("A", today=TODAY, http_get=fake_http({"A": (300, 300)}))
    spiky = wikipedia.fetch_stats("B", today=TODAY, http_get=fake_http({"B": (300, 300)}, seasonal=("B",)))
    assert steady.is_evergreen(1.6) and steady.seasonality == 1.0
    assert not spiky.is_evergreen(1.6) and spiky.seasonality == 4.0


def all_seeds_views(qualifying):
    """All seed articles get 50/day except the named ones."""
    from yieldflow.research.runner import load_seeds

    views = {}
    for seed in load_seeds(config.load()):
        views[seed["article"]] = qualifying.get(seed["article"], (50, 50))
    return views


def test_research_prefers_evergreen_then_traffic(home):
    cfg = config.load(home)
    from yieldflow.db import connect

    conn = connect(cfg.db_path)
    # Wedding planning has the most traffic but is seasonal; the two steady topics win.
    get = fake_http(
        all_seeds_views({"Wedding_planner": (5000, 5000), "Road_trip": (900, 900), "Job_interview": (3000, 3000), "Pet_adoption": (400, 400)}),
        seasonal=("Wedding_planner",),
    )
    out = runner.run_research(conn, cfg, http_get=get, today=TODAY)
    assert out["briefs_written"] == ["job-interview-checklist", "road-trip-checklist", "new-pet-checklist"]
    b = briefs.parse((cfg.briefs_dir / "job-interview-checklist.toml").read_text())
    assert b.price is None and b.evidence[0].source == "wikimedia-pageviews"
    assert "3,000 views/day" in b.evidence[0].detail
    assert conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == out["measured"]
    # the pipeline prices them (fallback: no competitor data) and takes them to the listing queue
    pipeline.run_once(conn, cfg, FakeLLM(unique_titles=True))
    rows = conn.execute("SELECT stage, price, price_source FROM products").fetchall()
    assert {r["stage"] for r in rows} == {"awaiting_publish"}
    assert all(r["price"] == 3.99 and r["price_source"].startswith("fallback") for r in rows)


def test_research_respects_weekly_cap_and_interval(home):
    cfg = config.load(home)
    from yieldflow.db import connect

    conn = connect(cfg.db_path)
    get = fake_http(all_seeds_views({a: (1000, 900) for a in all_seeds_views({})}))
    out = runner.run_research(conn, cfg, http_get=get, today=TODAY)
    assert len(out["briefs_written"]) == cfg.max_new_products_per_week == 3
    again = runner.run_research(conn, cfg, http_get=get, today=TODAY)
    assert not again["ran"]  # interval not elapsed


def test_research_paused_does_nothing(home):
    set_config(home, "default_price = 3")
    cfg = config.load(home)
    from yieldflow.db import connect

    conn = connect(cfg.db_path)
    control.pause(conn)
    get = fake_http({})
    out = runner.run_research(conn, cfg, http_get=get, today=TODAY)
    assert not out["ran"] and get.calls == []


def test_research_survives_api_errors(home):
    set_config(home, "default_price = 3")
    cfg = config.load(home)
    from yieldflow.db import connect

    conn = connect(cfg.db_path)

    def broken(url, ua):
        raise OSError("network down")

    out = runner.run_research(conn, cfg, http_get=broken, today=TODAY)
    assert out["ran"] and out["errors"] and out["briefs_written"] == []
