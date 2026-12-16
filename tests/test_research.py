"""Research tests. The HTTP responses below are TEST FIXTURES, not real data."""
from datetime import date, timedelta

from conftest import FakeLLM
from yieldflow import briefs, config, control, pipeline
from yieldflow.research import runner, wikipedia

TODAY = date(2026, 12, 16)


def fake_http(daily_views_by_article):
    calls = []

    def get(url, ua):
        calls.append((url, ua))
        article = next(a for a in daily_views_by_article if f"/{a}/daily/" in url)
        recent, previous = daily_views_by_article[article]
        end = TODAY - timedelta(days=1)
        items = []
        for i in range(120):
            d = end - timedelta(days=i)
            items.append({"timestamp": f"{d:%Y%m%d}00", "views": recent if i < 60 else previous})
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
    assert "averaged 500 views/day" in s.evidence_detail()
    url, ua = get.calls[0]
    assert "/user/Road_trip/daily/2026081800/2026121500" in url
    assert ua.startswith("YieldFlow/")


def all_seeds_views(qualifying):
    """All seed articles get 50/day except the named ones."""
    from yieldflow.research.runner import load_seeds

    views = {}
    for seed in load_seeds(config.load()):
        views[seed["article"]] = qualifying.get(seed["article"], (50, 50))
    return views


def test_research_writes_briefs_for_qualifying_topics_only(home):
    set_config(home, "default_price = 4.5")
    cfg = config.load(home)
    from yieldflow.db import connect

    conn = connect(cfg.db_path)
    get = fake_http(all_seeds_views({"Road_trip": (900, 800), "Job_interview": (3000, 2500)}))
    out = runner.run_research(conn, cfg, http_get=get, today=TODAY)
    assert out["ran"] and out["briefs_written"] == ["job-interview-checklist", "road-trip-checklist"]
    b = briefs.parse((cfg.briefs_dir / "job-interview-checklist.toml").read_text())
    assert b.price == 4.5 and b.evidence[0].source == "wikimedia-pageviews"
    assert "3,000 views/day" in b.evidence[0].detail
    # every measurement is kept as a signal, qualifying or not
    assert conn.execute("SELECT COUNT(*) FROM signals").fetchone()[0] == out["measured"]
    # and the pipeline takes the briefs all the way to the listing queue
    pipeline.run_once(conn, cfg, FakeLLM(unique_titles=True))
    stages = {r[0] for r in conn.execute("SELECT stage FROM products")}
    assert stages == {"awaiting_publish"}


def test_research_respects_weekly_cap_and_interval(home):
    set_config(home, "default_price = 3")
    cfg = config.load(home)
    from yieldflow.db import connect

    conn = connect(cfg.db_path)
    get = fake_http(all_seeds_views({a: (1000, 900) for a in all_seeds_views({})}))
    out = runner.run_research(conn, cfg, http_get=get, today=TODAY)
    assert len(out["briefs_written"]) == cfg.max_new_products_per_week == 3
    again = runner.run_research(conn, cfg, http_get=get, today=TODAY)
    assert not again["ran"]  # interval not elapsed


def test_research_without_price_records_evidence_but_writes_nothing(home):
    cfg = config.load(home)
    from yieldflow.db import connect

    conn = connect(cfg.db_path)
    get = fake_http(all_seeds_views({"Road_trip": (900, 800)}))
    out = runner.run_research(conn, cfg, http_get=get, today=TODAY)
    assert out["briefs_written"] == [] and "default_price" in out["note"]
    assert out["measured"] > 0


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
