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
from yieldflow.publishing import distribution, gumroad, manual_listing
from yieldflow.publishing import marketplaces as mk

OWN_TITLE = "Moving House Checklist"
TITLE = "Moving House Checklist (Printable PDF + Excel)"   # what Gumroad is told (publishing/discovery.py)
FILES = 5                                                   # checklist and planner in two paper sizes, and the ZIP
PNG = "\ufffdPNG\r\n\x1a\n"                                 # how a real picture starts, read as text


class FakeGumroad:
    """TEST FIXTURE: stands in for GumroadClient and records every write."""
    known_categories = {"self-improvement", "self-improvement/outdoors", "self-improvement/crafts-and-dyi"}

    def __init__(self, products=None, sales=None, fail=None, fail_on=None, price_echo=None):
        self.product_list = products or []
        self.sale_list = sales or []
        self.fail = fail            # raised by products()
        self.fail_on = fail_on or {}  # method name -> exception, raised once
        self.price_echo = price_echo
        self.calls = 0
        self.log = []

    def _maybe_fail(self, name):
        if name in self.fail_on:
            raise self.fail_on.pop(name)

    def products(self):
        self.calls += 1
        if self.fail:
            raise self.fail
        return self.product_list

    def sales(self, after=None):
        yield from self.sale_list

    def categories(self):
        self._maybe_fail("categories")
        return set(self.known_categories)

    def product(self, gid):
        self._maybe_fail("product")
        for p in self.product_list:
            if p["id"] == gid:
                return dict(p)
        raise gumroad.GumroadError("Gumroad said: The product was not found.")

    def create_draft(self, name, price_cents, description, tags, category=None, summary=None):
        self._maybe_fail("create_draft")
        p = {"id": f"gid{len(self.product_list) + 1}==", "name": name, "published": False,
             "price": self.price_echo if self.price_echo is not None else price_cents,
             "short_url": f"https://roy.gumroad.com/l/p{len(self.product_list) + 1}", "description": description,
             "tags": list(tags), "category": category, "custom_summary": summary}
        self.product_list.append(p)
        self.log.append(("create", name, price_cents, tuple(tags)))
        return dict(p)

    def update(self, gid, **fields):
        self._maybe_fail("update")
        self.log.append(("update", gid, tuple(sorted(fields))))
        p = next(p for p in self.product_list if p["id"] == gid)
        names = {"price_cents": "price", "summary": "custom_summary"}
        for k, v in fields.items():
            if not (k == "price_cents" and self.price_echo is not None):
                p[names.get(k, k)] = v
        return dict(p)

    def upload_file(self, path):
        self._maybe_fail("upload_file")
        assert path.is_file()
        self.log.append(("upload", path.name))
        return f"https://files.example/attachments/x/{path.name}"

    def set_files(self, gid, files):
        self._maybe_fail("set_files")
        self.log.append(("set_files", gid, tuple(n for _, n in files)))
        return {}

    def add_cover(self, gid, url):
        self.log.append(("cover", gid, url))
        return {}

    def enable(self, gid):
        self._maybe_fail("enable")
        self.log.append(("enable", gid))
        for p in self.product_list:
            if p["id"] == gid:
                p["published"] = True
                return dict(p)
        raise AssertionError("enable on unknown product")

    def kinds(self):
        return [e[0] for e in self.log]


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

def test_gumroad_switches_on_with_a_token_only(cfg, conn):
    assert "gumroad" not in distribution.enabled(conn, cfg)
    _gumroad_on(cfg)
    assert "gumroad" in distribution.enabled(conn, cfg)
    assert "kofi" not in distribution.enabled(conn, cfg)
    cfg.marketplaces.append("kofi")
    assert "kofi" in distribution.enabled(conn, cfg)


# -- Gumroad ---------------------------------------------------------------

def G(fake, fetch=None):
    return {"gumroad": mk.GumroadMarketplace(client=fake, fetch=fetch)}


def test_gumroad_publishes_through_the_api_only_after_approval(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    fake = FakeGumroad()
    # not approved: nothing happens, not even a read
    mk.publish_approved(conn, cfg, G(fake))
    assert fake.calls == 0 and fake.log == [] and _row(conn, pid, "gumroad")["state"] == "pending_approval"

    assert "gumroad" in mk.approve(conn, cfg, pid, "gumroad")
    mk.publish_approved(conn, cfg, G(fake))
    row = _row(conn, pid, "gumroad")
    assert (row["state"], row["external_key"], row["url"]) == ("published", "gid1==", "https://roy.gumroad.com/l/p1")
    # draft first, every file uploaded and attached in one call, then published; no cover without a public copy
    assert fake.kinds() == ["create"] + ["upload"] * FILES + ["set_files", "enable"]
    create = fake.log[0]
    assert create[1] == TITLE and create[2] == round(float(_price(conn, pid)) * 100)
    assert "<p>" in fake.product_list[0]["description"] and "AI model" in fake.product_list[0]["description"]
    assert conn.execute("SELECT COUNT(*) n FROM events WHERE kind = 'listing:gumroad:no_cover'").fetchone()["n"] == 1

    # never twice
    mk.publish_approved(conn, cfg, G(fake))
    assert fake.kinds().count("create") == 1
    # verified through the API, never by downloading Gumroad's page
    out = mk.verify_published(conn, cfg, G(fake), fetch=no_fetch)
    assert out["verified"] == [f"gumroad:{pid}"] and _row(conn, pid, "gumroad")["state"] == "verified"


def _price(conn, pid):
    return conn.execute("SELECT price FROM products WHERE id = ?", (pid,)).fetchone()["price"]


def test_gumroad_resumes_after_a_failure_without_a_second_product(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad(fail_on={"set_files": gumroad.GumroadError("Gumroad answered 422 for PUT /products/gid1==")})
    mk.publish_approved(conn, cfg, G(fake))
    row = _row(conn, pid, "gumroad")
    assert row["state"] == "approved" and row["attempts"] == 1 and row["external_key"] == "gid1=="
    assert "PUBLISH-ON-GUMROAD.md" in row["last_error"]  # the by-hand route is offered
    mk.publish_approved(conn, cfg, G(fake))
    assert fake.kinds().count("create") == 1 and fake.kinds().count("upload") == FILES  # uploads not repeated
    assert _row(conn, pid, "gumroad")["state"] == "published"


def test_gumroad_adopts_an_existing_draft_and_records_a_live_one(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad([{"id": "mine==", "name": "  moving house   CHECKLIST ", "published": False}])
    mk.publish_approved(conn, cfg, G(fake))
    assert "create" not in fake.kinds() and ("enable", "mine==") in fake.log
    assert _row(conn, pid, "gumroad")["external_key"] == "mine=="

    pid2 = "second-product"
    _ready(cfg, conn, pid2)
    mk.approve(conn, cfg, pid2, "gumroad")
    fake2 = FakeGumroad([{"id": "live==", "name": OWN_TITLE, "published": True, "short_url": "https://roy.gumroad.com/l/live"}])
    mk.publish_approved(conn, cfg, G(fake2))
    # the brief fixture gives every product the same title, so the second one finds the live one and creates nothing
    assert fake2.log == []


def test_gumroad_duplicate_titles_payout_method_and_price_mismatch_wait_for_owner(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad([{"id": "a", "name": TITLE, "published": False}, {"id": "b", "name": TITLE, "published": False}])
    mk.publish_approved(conn, cfg, G(fake))
    row = _row(conn, pid, "gumroad")
    assert row["state"] == "waiting_owner" and "won't guess" in row["last_error"] and fake.log == []

    fake = FakeGumroad(fail_on={"enable": gumroad.GumroadNeedsOwner("Gumroad won't publish until your account has a payout method")})
    _age(conn, pid, "gumroad")
    mk.publish_approved(conn, cfg, G(fake))
    row = _row(conn, pid, "gumroad")
    assert row["state"] == "waiting_owner" and "payout method" in row["last_error"]
    _age(conn, pid, "gumroad")
    mk.publish_approved(conn, cfg, G(fake))  # rechecked after 10 minutes, carries on from the draft
    assert _row(conn, pid, "gumroad")["state"] == "published" and fake.kinds().count("create") == 1


def test_gumroad_price_mismatch_is_not_published(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad(price_echo=4)
    mk.publish_approved(conn, cfg, G(fake))
    row = _row(conn, pid, "gumroad")
    assert row["state"] == "waiting_owner" and "did not publish" in row["last_error"] and "enable" not in fake.kinds()


def test_gumroad_cover_comes_from_the_own_store_when_it_is_there(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    cfg.pages_project = "roy-printables"
    with conn:
        conn.execute("UPDATE products SET store_published_at = '2026-12-19T00:00:00+00:00' WHERE id = ?", (pid,))
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad()
    mk.publish_approved(conn, cfg, G(fake, fetch=lambda url: (200, PNG)))
    at = f"https://roy-printables.pages.dev/img/{pid}"
    assert [e[2] for e in fake.log if e[0] == "cover"] == [f"{at}.png", f"{at}-inside-1.png", f"{at}-inside-2.png"], "the cover comes first"
    assert fake.kinds().index("cover") < fake.kinds().index("enable")


def test_gumroad_pictures_are_added_once_whatever_happens(cfg, conn):
    """The website has the cover but not the rest yet, then the line drops, then everything is there."""
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    cfg.pages_project = "roy-printables"
    mk.approve(conn, cfg, pid, "gumroad")
    fake, online = FakeGumroad(), {f"/img/{pid}.png"}
    def fetch(url): return (200, PNG if url.removeprefix("https://roy-printables.pages.dev") in online else "<!doctype html>")
    def sent(): return [e[2].rsplit("/", 1)[1] for e in fake.log if e[0] == "cover"]
    mk.publish_approved(conn, cfg, G(fake, fetch=fetch))
    assert sent() == [f"{pid}.png"] and _row(conn, pid, "gumroad")["state"] == "published"
    online.add(f"/img/{pid}-inside-1.png")
    real, fake.add_cover = fake.add_cover, lambda *a: (_ for _ in ()).throw(urllib.error.URLError("offline"))
    mk.verify_published(conn, cfg, G(fake, fetch=fetch), fetch=no_fetch)
    assert _row(conn, pid, "gumroad")["state"] == "verified" and len(sent()) == 1, "a missing picture is no reason to doubt the listing"
    fake.add_cover = real
    online.add(f"/img/{pid}-inside-2.png")
    for _ in range(3):
        with conn:
            conn.execute("UPDATE listings SET checked_at = '2000-01-01T00:00:00+00:00'")     # a day later
        mk.verify_published(conn, cfg, G(fake, fetch=fetch), fetch=no_fetch)
    assert sent() == [f"{pid}.png", f"{pid}-inside-1.png", f"{pid}-inside-2.png"]


def test_a_draft_that_already_has_a_cover_keeps_it_in_front(cfg, conn):
    """Roy's camping draft of 21 December already shows its cover."""
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    cfg.pages_project = "roy-printables"
    mk.approve(conn, cfg, pid, "gumroad")
    draft = {"id": "old==", "name": "Moving House Checklist", "published": False, "price": 400, "covers": [{"id": "c1"}],
             "short_url": "https://roy.gumroad.com/l/old", "description": "A list I wrote.", "tags": ["moving"]}
    fake = FakeGumroad(products=[draft])
    mk.publish_approved(conn, cfg, G(fake, fetch=lambda url: (200, PNG)))
    assert [e[2].rsplit("/", 1)[1] for e in fake.log if e[0] == "cover"] == [f"{pid}-inside-1.png", f"{pid}-inside-2.png"]
    assert "create" not in fake.kinds() and _row(conn, pid, "gumroad")["state"] == "published"


def test_gumroad_missing_cover_is_added_later_by_verification(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    fake = FakeGumroad()
    mk.publish_approved(conn, cfg, G(fake))
    assert "cover" not in fake.kinds()
    cfg.pages_project = "roy-printables"
    with conn:
        conn.execute("UPDATE products SET store_published_at = '2026-12-19T00:00:00+00:00' WHERE id = ?", (pid,))
    mk.verify_published(conn, cfg, G(fake, fetch=lambda url: (200, PNG)), fetch=no_fetch)
    assert fake.kinds().count("cover") == 3 and fake.log[-3][2].endswith(f"/{pid}.png")


def test_gumroad_offline_costs_nothing_and_bad_token_asks_owner(cfg, conn):
    _gumroad_on(cfg)
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid, "gumroad")
    mk.publish_approved(conn, cfg, G(FakeGumroad(fail=urllib.error.URLError("offline"))))
    row = _row(conn, pid, "gumroad")
    assert row["state"] == "approved" and row["attempts"] == 0
    with pytest.raises(ops.OwnerNeeded):
        mk.publish_approved(conn, cfg, G(FakeGumroad(fail=gumroad.GumroadNeedsOwner("Gumroad refused the access token"))))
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
    fake = FakeGumroad([{"id": "kUx==", "name": OWN_TITLE, "published": True, "short_url": "https://roy.gumroad.com/l/m"}])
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
    assert (usd["gross"], usd["fees"], usd["refunded"], usd["net"]) == (798, 90, 399, 309)     # Gumroad gives its fee back on a refund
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
    # refunds, deleting/disabling products, offer codes, payouts: refused in code
    for method, path in (("PUT", "/sales/s1/refund"), ("GET", "/offer_codes"), ("GET", "/payouts"),
                         ("PUT", "/products/1/disable"), ("DELETE", "/products/1"), ("POST", "/products/1/enable")):
        with pytest.raises(gumroad.GumroadError, match="does not call"):
            c._call(method, path)
    assert len(seen) == 1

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
    assert "on sale on Ko-fi" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="SETUP_CHECKLIST"):
        cli.main(["gumroad"])
    with pytest.raises(SystemExit):
        cli.main(["listed", "no-such-product", "kofi", "https://ko-fi.com/s/1a2b3c4d5e"])


class _Resp(io.BytesIO):
    def __init__(self, body=b"", headers=None):
        super().__init__(body)
        self.headers = headers or {}


def test_gumroad_file_upload_goes_to_s3_then_completes(tmp_path):
    f = tmp_path / "list.pdf"
    f.write_bytes(b"%PDF-1.4 test fixture")
    seen = []

    def opener(req, timeout):
        seen.append((req.get_method(), req.full_url, req.data))
        if req.full_url.endswith("/files/presign"):
            return _Resp(json.dumps({"success": True, "upload_id": "U1", "key": "attachments/me/g/original/list.pdf",
                                     "parts": [{"part_number": 1, "presigned_url": "https://bucket.s3.amazonaws.com/k?sig=1"}]}).encode())
        if "amazonaws.com" in req.full_url:
            assert req.get_header("Authorization") is None  # the Gumroad token never goes to S3
            return _Resp(b"", {"ETag": '"abc"'})
        if req.full_url.endswith("/files/complete"):
            return _Resp(json.dumps({"success": True, "file_url": "https://files/attachments/me/g/list.pdf"}).encode())
        raise AssertionError(req.full_url)

    c = gumroad.GumroadClient("t", opener=opener)
    assert c.upload_file(f) == "https://files/attachments/me/g/list.pdf"
    assert [m for m, _, _ in seen] == ["POST", "PUT", "POST"]
    assert seen[1][2] == f.read_bytes()
    assert b"parts%5B%5D%5Betag%5D=%22abc%22" in seen[2][2]

    def bad_host(req, timeout):
        return _Resp(json.dumps({"success": True, "upload_id": "U", "key": "k",
                                 "parts": [{"part_number": 1, "presigned_url": "https://evil.example/upload"}]}).encode())

    with pytest.raises(gumroad.GumroadError, match="not on Amazon S3"):
        gumroad.GumroadClient("t", opener=bad_host).upload_file(f)


def test_gumroad_payout_refusal_is_for_the_owner():
    def opener(req, timeout):
        return _Resp(json.dumps({"success": False, "message":
                                 "You must connect at least one payment method before you can publish this product for sale."}).encode())

    with pytest.raises(gumroad.GumroadNeedsOwner, match="Settings -> Payments"):
        gumroad.GumroadClient("t", opener=opener).enable("gid1==")


def test_description_html_is_escaped():
    out = gumroad.description_html("Intro <b>\n\nWhat's inside:\n- one & two\n- three")
    assert out == "<p>Intro &lt;b&gt;</p><p>What&#x27;s inside:</p><ul><li>one &amp; two</li><li>three</li></ul>"
