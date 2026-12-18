"""Metricool CSV posting plan and the operations dashboard (no network)."""
from __future__ import annotations

import csv
from datetime import date

from conftest import FakeLLM, write_brief

from yieldflow import config, ops, ops_dashboard, pipeline
from yieldflow.marketing import metricool


def _enable(home, extra=""):
    text = (home / "config.toml").read_text().replace(
        "[metricool]\n# Metricool's", "[metricool]\n# Metricool's", 1)
    text = text.replace("enabled = false\n# Metricool Free", "enabled = true\n# Metricool Free")
    text = text.replace('networks = []', 'networks = ["Bluesky", "Threads"]')
    (home / "config.toml").write_text(text + extra)
    return config.load(home)


def _published(cfg, conn, n=1):
    for i in range(n):
        pid = f"prod-{i}"
        write_brief(cfg, pid)
    pipeline.run_once(conn, cfg, FakeLLM(), max_steps=1000)
    for i, r in enumerate(conn.execute("SELECT id FROM products WHERE stage = 'awaiting_publish' ORDER BY id").fetchall()):
        pipeline.mark_published(conn, cfg, r["id"], f"https://payhip.com/b/AbC{i}")


def _rows(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_off_by_default(cfg, conn):
    assert "off" in metricool.export_if_due(conn, cfg)


def test_nothing_to_promote_without_a_real_buy_link(home, conn):
    cfg = _enable(home)
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())  # finished but not on sale anywhere
    assert "skipped" in metricool.export_if_due(conn, cfg, date(2027, 1, 1))


def test_csv_plan_respects_limits(home, conn):
    cfg = _enable(home)
    _published(cfg, conn, 1)
    out = metricool.export_if_due(conn, cfg, date(2027, 1, 1))
    rows = _rows(out["file"])
    assert list(rows[0].keys()) == metricool.DEFAULT_HEADER
    # one product, reposted at most every 30 days: one post in the 30-day window
    assert len(rows) == 1
    r = rows[0]
    assert r["Bluesky"] == "TRUE" and r["Threads"] == "TRUE" and r["Facebook"] == "FALSE"
    assert r["Draft"] == "TRUE" and r["Date"] == "2027-01-02" and r["Time"] == "10:00:00"
    assert "https://payhip.com/b/AbC0" in r["Text"] and len(r["Text"]) <= 300
    assert r["Picture Url 1"] == "", "no image link without a live own store"
    # not due again for 25 days
    assert "already" in metricool.export_if_due(conn, cfg, date(2027, 1, 10))


def test_monthly_cap_one_per_day_and_free_plan_ceiling(home, conn):
    cfg = _enable(home, "")
    cfg.metricool_posts_per_month = 50  # owner typo: still capped at the Free plan's 20
    cfg.marketing_repost_days = 1
    _published(cfg, conn, 3)
    out = metricool.export(conn, cfg, date(2027, 2, 28))
    rows = _rows(out["file"])
    per_month = {}
    for r in rows:
        per_month[r["Date"][:7]] = per_month.get(r["Date"][:7], 0) + 1
    assert all(n <= metricool.FREE_PLAN_MONTHLY_LIMIT for n in per_month.values())
    assert len({r["Date"] for r in rows}) == len(rows), "at most one post a day"


def test_owner_template_header_is_used_exactly(home, conn):
    cfg = _enable(home)
    (home / "metricool-template.csv").write_text("Text,Date,Time,Draft,Bluesky,Brand name\n")
    _published(cfg, conn, 1)
    out = metricool.export(conn, cfg, date(2027, 1, 1))
    with open(out["file"], encoding="utf-8") as fh:
        assert fh.readline().strip() == "Text,Date,Time,Draft,Bluesky,Brand name"


def test_dashboard_with_no_data_says_so(cfg, conn):
    page = ops_dashboard.build(conn, cfg).read_text()
    assert "no data: no real sales recorded yet" in page
    assert "Nothing needs you right now." in page
    assert "Paid advertising: <b>none</b>" in page


def test_dashboard_shows_real_state_and_escapes(cfg, conn):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    from yieldflow.publishing import marketplaces

    marketplaces.ensure_listings(conn, cfg)
    ops.enqueue(conn, "publish", "p")
    ops.wait_for_owner(conn, conn.execute("SELECT * FROM jobs").fetchone(), "<script>alert(1)</script>")
    with conn:
        conn.execute("INSERT INTO sales (store_sale_id, channel, external_id, product_id, gross_cents, currency, fee_cents,"
                     " net_cents, status, env, created_at, updated_at, synced_at) VALUES"
                     " (1, 'paypal', 'TEST-FIXTURE', 'moving-house', 400, 'USD', 63, 337, 'completed', 'live', 'x', 'x', 'x')")
    page = ops_dashboard.build(conn, cfg).read_text()
    assert "yieldflow approve moving-house" in page
    assert "<script>alert(1)" not in page and "&lt;script&gt;" in page
    assert "4.00" in page and "3.37" in page
    assert "awaiting_publish" in page
