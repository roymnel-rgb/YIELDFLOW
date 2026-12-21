"""Commercial readiness: live-link rules, UTM tagging, the promotion approval
queue, the funnel and the phone dashboard. All data here is TEST FIXTURE data
(FakeLLM products, fake listing URLs); nothing is posted or fetched."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

from conftest import FakeLLM, write_brief

from yieldflow import funnel, phone, pipeline
from yieldflow.db import now
from yieldflow.marketing import _buy_url, links, promotions

GUMROAD_URL = "https://royalmanor.gumroad.com/l/test-fixture"


def _product(cfg, conn):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    return "moving-house"


def _listing(conn, pid, mp, state, url):
    with conn:
        conn.execute("INSERT OR REPLACE INTO listings (product_id, marketplace, state, url, updated_at) VALUES (?, ?, ?, ?, ?)",
                     (pid, mp, state, url, now()))


def test_utm_replaces_existing_tags():
    u = links.utm("https://x.gumroad.com/l/a?utm_source=old&wanted=1", "pinterest", "social", "camp")
    assert u == "https://x.gumroad.com/l/a?wanted=1&utm_source=pinterest&utm_medium=social&utm_campaign=camp"


def test_sandbox_store_is_never_a_live_link(cfg, conn):
    pid = _product(cfg, conn)
    _listing(conn, pid, "store", "verified", "https://shop.pages.dev/p/moving-house.html")
    assert cfg.paypal_env != "live"
    assert links.live_links(conn, cfg, pid) == {}
    assert links.best_link(conn, cfg, pid) is None


def test_gumroad_listing_is_preferred_and_promoted_by_bluesky(cfg, conn):
    pid = _product(cfg, conn)
    _listing(conn, pid, "gumroad", "pending_approval", GUMROAD_URL)
    assert links.best_link(conn, cfg, pid) is None  # not published yet
    _listing(conn, pid, "gumroad", "published", GUMROAD_URL)
    pipeline.mark_published(conn, cfg, pid, "https://payhip.com/b/AbC1")
    assert links.best_link(conn, cfg, pid) == ("gumroad", GUMROAD_URL)
    row = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
    assert _buy_url(conn, cfg, row) == GUMROAD_URL + "?utm_source=bluesky&utm_medium=social&utm_campaign=moving-house"


def test_no_promotions_without_a_live_listing(cfg, conn):
    pid = _product(cfg, conn)
    out = promotions.prepare(conn, cfg, log=lambda *a: None)
    assert out["prepared"] == [] and out["no_live_listing"] == [pid]


def test_promotions_prepared_once_with_tracked_links_and_sheets(cfg, conn):
    pid = _product(cfg, conn)
    _listing(conn, pid, "gumroad", "verified", GUMROAD_URL)
    out = promotions.prepare(conn, cfg, log=lambda *a: None)
    chans = {p.split(":")[0] for p in out["prepared"]}
    assert {"pinterest", "facebook"} <= chans
    assert "linkedin" not in chans  # audience "First-time movers" is not professional
    assert promotions.prepare(conn, cfg, log=lambda *a: None)["prepared"] == []  # no duplicates
    rows = promotions.summary(conn)
    assert all(r["state"] == "prepared" and r["post_url"] is None for r in rows)
    pin = next(r for r in rows if r["channel"] == "pinterest")
    assert pin["link"] == GUMROAD_URL + "?utm_source=pinterest&utm_medium=social&utm_campaign=moving-house"
    assert len(pin["title"]) <= 100 and len(pin["text"]) <= 500
    sheet = (cfg.home / "promotions" / pid / "POST-ON-PINTEREST.md").read_text()
    assert pin["link"] in sheet and f"yieldflow promoted {pin['id']}" in sheet
    fb = next(r for r in rows if r["channel"] == "facebook")
    assert fb["link"] in fb["text"]
    # Prepared is not published: the funnel says so.
    f = funnel.snapshot(conn, cfg)["funnel"]
    assert f["promotions_prepared"] == len(rows) and f["promotions_published"] == 0


def test_recording_needs_a_real_post_url_then_verifies(cfg, conn):
    pid = _product(cfg, conn)
    _listing(conn, pid, "gumroad", "verified", GUMROAD_URL)
    promotions.prepare(conn, cfg, log=lambda *a: None)
    pin = next(r for r in promotions.summary(conn) if r["channel"] == "pinterest")
    for bad in ("", "http://pinterest.com/pin/1", "https://example.com/pin/1", "https://www.pinterest.com/me/"):
        try:
            promotions.record(conn, pin["id"], bad)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)
    assert promotions.record(conn, pin["id"], "https://www.pinterest.com/pin/123456/") == "published"
    out = promotions.verify(conn, fetch=lambda url: (403, ""))
    assert out["unconfirmed"] == [pin["id"]]
    row = conn.execute("SELECT state, last_error FROM promotions WHERE id = ?", (pin["id"],)).fetchone()
    assert row["state"] == "published" and "could not confirm" in row["last_error"]  # owner-reported, not failed
    assert promotions.verify(conn, fetch=lambda url: (200, ""))["verified"] == [pin["id"]]
    assert funnel.snapshot(conn, cfg)["funnel"]["promotions_verified"] == 1


def test_funnel_separates_unavailable_from_zero_and_ignores_sandbox(cfg, conn):
    pid = _product(cfg, conn)
    with conn:
        conn.execute("INSERT INTO sales (store_sale_id, channel, external_id, product_id, gross_cents, currency, fee_cents, net_cents,"
                     " refunded_cents, status, env, created_at, updated_at, synced_at) VALUES"
                     " (1, 'paypal', 'TEST-CAPTURE', ?, 399, 'USD', 63, 336, 0, 'completed', 'sandbox', ?, ?, ?)", (pid, now(), now(), now()))
    snap = funnel.snapshot(conn, cfg)
    f = snap["funnel"]
    assert f["genuine_sales"] == 0 and f["net_revenue"] == {}
    assert f["listing_visits"] is None and f["impressions"] is None and f["payout_status"] is None
    text = funnel.format_text(snap)
    assert "Listing visits" in text and "unavailable" in text and "TEST mode" in text
    acts = funnel.actions(conn, cfg, snap)
    assert any("Nothing can be bought" in b for b in acts["blockers"])


def test_funnel_counts_real_gumroad_sales_by_window(cfg, conn):
    pid = _product(cfg, conn)
    with conn:
        conn.execute("INSERT INTO marketplace_sales (channel, external_id, product_id, gross_cents, currency, fee_cents,"
                     " refunded_cents, status, env, created_at, synced_at) VALUES"
                     " ('gumroad', 'TEST-1', ?, 399, 'USD', 90, 0, 'completed', 'live', ?, ?)", (pid, now(), now()))
        conn.execute("INSERT INTO marketplace_sales (channel, external_id, product_id, gross_cents, currency, fee_cents,"
                     " refunded_cents, status, env, created_at, synced_at) VALUES"
                     " ('gumroad', 'TEST-2', ?, 399, 'USD', 90, 399, 'refunded', 'live', '2026-01-02T00:00:00Z', ?)", (pid, now()))
    rev = funnel.revenue(conn)
    assert rev["windows"]["today"] == {"USD": 309}
    assert rev["windows"]["lifetime"] == {"USD": 309}
    assert rev["totals"]["sales"] == 2 and rev["totals"]["refunds"] == 1
    assert rev["best_products"][0]["product"] == pid


def test_phone_view_is_keyed_read_only_and_private(cfg, conn):
    _product(cfg, conn)
    server = phone.make_server(cfg, "127.0.0.1", 0, key="K" * 43)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        def get(path):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, b""
        assert get("/")[0] == 403
        assert get("/?k=wrong")[0] == 403
        code, body = get("/?k=" + "K" * 43)
        assert code == 200 and b"YieldFlow" in body
        code, body = get("/api/business?k=" + "K" * 43)
        d = json.loads(body)
        assert code == 200 and d["funnel"]["listing_visits"] is None and d["revenue"]["lifetime"] == {}
        assert "K" * 43 not in body.decode()  # the key is never echoed
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/business?k=" + "K" * 43, data=b"{}", method="POST")
        try:
            urllib.request.urlopen(req, timeout=5)
        except urllib.error.HTTPError as e:
            assert e.code == 405
    finally:
        server.shutdown()
        server.server_close()
    assert phone.private_client("192.168.1.20") and phone.private_client("10.0.0.5")
    assert not phone.private_client("8.8.8.8")


def test_phone_key_is_persistent_and_private(cfg):
    k1 = phone.access_key(cfg)
    assert phone.access_key(cfg) == k1
    assert (cfg.home / "phone-key").stat().st_mode & 0o077 == 0
    assert phone.access_key(cfg, new=True) != k1
