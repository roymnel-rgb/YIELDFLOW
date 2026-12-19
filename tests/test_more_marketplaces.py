"""Gumroad (official API + upload sheet) and Ko-fi (upload sheet only).

Every Gumroad response here is a TEST FIXTURE shaped like the examples in
Gumroad's API docs; nothing talks to the real Gumroad or Ko-fi.
"""
from __future__ import annotations

import io
import json
import urllib.error

import pytest
from conftest import FakeLLM, write_brief

from yieldflow import autopilot, ops, pipeline, store
from yieldflow.publishing import gumroad, manual_listing
from yieldflow.publishing import marketplaces as mk

TITLE = "Moving House Checklist"


class FakeGumroad:
    """TEST FIXTURE: stands in for GumroadClient."""

    def __init__(self, products=None, sales=None, fail=None):
        self.product_list = products or []
        self.sale_list = sales or []
        self.fail = fail
        self.calls = 0

    def products(self):
        self.calls += 1
        if self.fail:
            raise self.fail
        return self.product_list

    def sales(self, after=None):
        yield from self.sale_list


def no_fetch(url):
    raise AssertionError(f"must not fetch {url}")


def _ready(cfg, conn, pid="moving-house"):
    write_brief(cfg, pid)
    pipeline.run_once(conn, cfg, FakeLLM())
    mk.ensure_listings(conn, cfg)
    return pid


def _row(conn, pid, mp):
    return conn.execute("SELECT * FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()


def _age(conn, pid, mp, ts="2000-01-01T00:00:00+00:00"):
    with conn:
        conn.execute("UPDATE listings SET updated_at = ? WHERE product_id = ? AND marketplace = ?", (ts, pid, mp))


def _gumroad_on(cfg):
    cfg.secrets["gumroad"] = {"access_token": "TEST-TOKEN"}


# -- switching on ---------------------------------------------------------

def test_gumroad_switches_on_with_a_token_only(cfg):
    assert "gumroad" not in mk.enabled(cfg)
    _gumroad_on(cfg)
    assert "gumroad" in mk.enabled(cfg)
    assert "kofi" not in mk.enabled(cfg)
    cfg.marketplaces.append("kofi")
    assert "kofi" in mk.enabled(cfg)


# -- Gumroad ---------------------------------------------------------------

def test_gumroad_waits_for_approval_then_for_the_owners_upload(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    fake = FakeGumroad()
    # not approved: nothing happens, not even an API call
    mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)})
    assert fake.calls == 0 and _row(conn, pid, "gumroad")["state"] == "pending_approval"

    assert "gumroad" in mk.approve(conn, cfg, pid, "gumroad")
    mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)})
    row = _row(conn, pid, "gumroad")
    assert row["state"] == "waiting_owner"
    sheet = manual_listing.sheet_path(cfg, pid, "gumroad")
    assert sheet.exists() and str(sheet) in row["last_error"]
    text = sheet.read_text()
    assert TITLE in text and "upload-these-files/" in text and "Publish" in text
    assert "merchant of record" in text

    # rechecks wait 10 minutes; a recheck with nothing new adds no event
    events = conn.execute("SELECT COUNT(*) n FROM events").fetchone()["n"]
    mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)})
    assert fake.calls == 1
    _age(conn, pid, "gumroad")
    mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)})
    assert fake.calls == 2
    assert conn.execute("SELECT COUNT(*) n FROM events").fetchone()["n"] == events

    # the owner uploads it (published) -> found by exact title, no link to paste
    fake.product_list = [
        {"id": "other==", "name": "Something else", "published": True, "short_url": "https://x.gumroad.com/l/other"},
        {"id": "kUx==", "name": "  moving house   CHECKLIST ", "published": True, "deleted": False,
         "short_url": "https://roy.gumroad.com/l/moving"},
    ]
    _age(conn, pid, "gumroad")
    mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)})
    row = _row(conn, pid, "gumroad")
    assert (row["state"], row["url"], row["external_key"]) == ("published", "https://roy.gumroad.com/l/moving", "kUx==")

    # verified through the API, never by downloading Gumroad's page
    out = mk.verify_published(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)}, fetch=no_fetch)
    assert out["verified"] == [f"gumroad:{pid}"]
    assert _row(conn, pid, "gumroad")["state"] == "verified"


def test_gumroad_unpublished_or_duplicate_titles_wait_for_owner(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad([{"id": "a", "name": TITLE, "published": False}])
    mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)})
    assert "not published yet" in _row(conn, pid, "gumroad")["last_error"]
    fake.product_list = [{"id": "a", "name": TITLE, "published": True}, {"id": "b", "name": TITLE, "published": True}]
    _age(conn, pid, "gumroad")
    mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)})
    row = _row(conn, pid, "gumroad")
    assert row["state"] == "waiting_owner" and "won't guess" in row["last_error"]


def test_gumroad_offline_costs_nothing_and_bad_token_asks_owner(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=FakeGumroad(fail=urllib.error.URLError("offline")))})
    row = _row(conn, pid, "gumroad")
    assert row["state"] == "approved" and row["attempts"] == 0
    with pytest.raises(ops.OwnerNeeded):
        mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=FakeGumroad(fail=gumroad.GumroadError(
            "Gumroad refused the access token. Make a new one")))})
    assert _row(conn, pid, "gumroad")["state"] == "waiting_owner"


def test_gumroad_listing_removed_is_flagged_by_verification(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad([{"id": "kUx==", "name": TITLE, "published": True, "short_url": "https://roy.gumroad.com/l/m"}])
    mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)})
    fake.product_list = []
    for _ in range(mk.MAX_VERIFY_ATTEMPTS):
        mk.verify_published(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)}, fetch=no_fetch)
    row = _row(conn, pid, "gumroad")
    assert row["state"] == "failed" and "no longer lists" in row["last_error"]


def test_gumroad_sales_are_copied_without_buyer_details(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad([{"id": "kUx==", "name": TITLE, "published": True, "short_url": "https://roy.gumroad.com/l/m"}])
    mk.publish_approved(conn, cfg, {"gumroad": mk.GumroadMarketplace(client=fake)})
    sale = {"id": "s1", "email": "buyer@example.com", "full_name": "A Buyer", "product_id": "kUx==",
            "price": 399, "gumroad_fee": 90, "currency_symbol": "$", "refunded": False, "chargedback": False,
            "created_at": "2026-12-19T10:00:00Z"}
    fake.sale_list = [sale, {**sale, "id": "s2", "refunded": True},
                      {**sale, "id": "s3", "product_id": "someone-elses"}]
    assert gumroad.sync_sales(conn, fake) == 2
    assert gumroad.sync_sales(conn, fake) == 2  # idempotent
    rows = [dict(r) for r in conn.execute("SELECT * FROM marketplace_sales ORDER BY external_id")]
    assert [r["status"] for r in rows] == ["completed", "refunded"]
    assert rows[0]["product_id"] == pid and rows[0]["currency"] == "USD"
    assert "buyer@example.com" not in json.dumps(rows) and "A Buyer" not in json.dumps(rows)
    rep = store.report(conn, "live")
    assert rep["count"] == 2
    usd = rep["currencies"]["USD"]
    assert (usd["gross"], usd["fees"], usd["refunded"], usd["net"]) == (798, 180, 399, 309)
    assert "net 3.09" in store.format_report(rep)


def test_gumroad_sales_job_skips_without_token(cfg, conn):
    ctx = autopilot.Ctx(cfg=cfg, llm=None)
    assert autopilot.h_gumroad_sales(conn, ctx, {}) == "skipped: no Gumroad token"


def test_gumroad_client_reads_only_and_sends_the_token_in_a_header(cfg):
    seen = []

    def opener(req, timeout):
        seen.append(req)
        return io.BytesIO(json.dumps({"success": True, "products": [{"id": "1", "name": "x"}]}).encode())

    c = gumroad.GumroadClient("TEST-TOKEN", opener=opener)
    assert c.products() == [{"id": "1", "name": "x"}]
    assert seen[0].full_url == "https://api.gumroad.com/v2/products"
    assert seen[0].get_header("Authorization") == "Bearer TEST-TOKEN"
    assert "TEST-TOKEN" not in seen[0].full_url
    for path in ("/sales/s1/refund", "/offer_codes", "/payouts", "/products/1/disable"):
        with pytest.raises(gumroad.GumroadError):
            c._get(path)

    def refused(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    with pytest.raises(gumroad.GumroadError, match="refused the access token"):
        gumroad.GumroadClient("bad", opener=refused).products()
    with pytest.raises(gumroad.GumroadError):
        gumroad.GumroadClient("")


def test_gumroad_client_follows_sales_pages():
    pages = [{"success": True, "sales": [{"id": "1"}], "next_page_key": "k2"},
             {"success": True, "sales": [{"id": "2"}]}]
    urls = []

    def opener(req, timeout):
        urls.append(req.full_url)
        return io.BytesIO(json.dumps(pages[len(urls) - 1]).encode())

    assert [s["id"] for s in gumroad.GumroadClient("t", opener=opener).sales()] == ["1", "2"]
    assert "page_key=k2" in urls[1]


# -- Ko-fi -----------------------------------------------------------------

def test_kofi_sheet_then_owner_records_link_and_nothing_fetches_kofi(cfg, conn):
    cfg.marketplaces.append("kofi")
    pid = _ready(cfg, conn)
    assert _row(conn, pid, "kofi")["state"] == "pending_approval"
    mk.approve(conn, cfg, pid, "kofi")
    mk.publish_approved(conn, cfg, {"kofi": mk.KofiMarketplace()})
    row = _row(conn, pid, "kofi")
    assert row["state"] == "waiting_owner" and f"yieldflow listed {pid} kofi" in row["last_error"]
    text = manual_listing.sheet_path(cfg, pid, "kofi").read_text()
    assert "digital file" in text and "does NOT collect sales tax" in text and TITLE in text
    # a waiting Ko-fi listing is not retried on its own
    assert mk.publish_approved(conn, cfg, {"kofi": mk.KofiMarketplace()}) == {}

    with pytest.raises(ValueError):
        mk.record_manual(conn, cfg, pid, "kofi", "https://evil.example/s/abc")
    mk.record_manual(conn, cfg, pid, "kofi", "https://ko-fi.com/s/1a2b3c4d5e")
    row = _row(conn, pid, "kofi")
    assert (row["state"], row["url"]) == ("published", "https://ko-fi.com/s/1a2b3c4d5e")
    with pytest.raises(ValueError, match="already recorded"):
        mk.record_manual(conn, cfg, pid, "kofi", "https://ko-fi.com/s/ffffffffff")
    # verification never opens Ko-fi
    out = mk.verify_published(conn, cfg, fetch=no_fetch)
    assert out == {"verified": [], "unverified": [], "unreachable": []}
    assert _row(conn, pid, "kofi")["state"] == "published"


def test_cli_listed_and_gumroad_without_token(cfg, conn, capsys):
    from yieldflow import cli

    pid = _ready(cfg, conn)
    cli.main(["listed", pid, "kofi", "https://ko-fi.com/s/1a2b3c4d5e"])
    assert "is on Ko-fi" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="SETUP_CHECKLIST"):
        cli.main(["gumroad"])
    with pytest.raises(SystemExit):
        cli.main(["listed", "no-such-product", "kofi", "https://ko-fi.com/s/1a2b3c4d5e"])
