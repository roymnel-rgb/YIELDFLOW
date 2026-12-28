"""Approval-gated publishing, duplicate guards and verification (fake marketplaces: TEST FIXTURE)."""
from __future__ import annotations

import urllib.error

import pytest
from conftest import FakeLLM, write_brief

from yieldflow import config, ops, pipeline
from yieldflow.publishing import marketplaces as mk


class FakeMarketplace:
    """TEST FIXTURE: records publish calls, returns a fixed outcome."""

    def __init__(self, name="payhip", state="published", url="https://payhip.com/b/TeSt1", raise_owner=False):
        self.name, self.state, self.url, self.raise_owner = name, state, url, raise_owner
        self.calls = []

    def available(self, cfg):
        return True

    def publish(self, conn, cfg, ids, log=print):
        self.calls.append(list(ids))
        if self.raise_owner:
            raise ops.OwnerNeeded("sign in to Payhip")
        out = []
        for pid in ids:
            if self.state == "published" and self.name == "payhip":
                pipeline.mark_published(conn, cfg, pid, self.url)
            out.append(mk.Outcome(pid, self.state, self.url if self.state == "published" else None, "detail"))
        return out


def _ready(cfg, conn, pid="moving-house"):
    write_brief(cfg, pid)
    pipeline.run_once(conn, cfg, FakeLLM())
    mk.ensure_listings(conn, cfg)
    return pid


def _state(conn, pid, mp="payhip"):
    return conn.execute("SELECT * FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()


def test_nothing_is_published_without_approval(cfg, conn):
    pid = _ready(cfg, conn)
    fake = FakeMarketplace()
    assert mk.publish_approved(conn, cfg, {"payhip": fake}) == {}
    assert fake.calls == []
    assert _state(conn, pid)["state"] == "pending_approval"


def test_approve_publish_verify(cfg, conn):
    pid = _ready(cfg, conn)
    assert sorted(mk.approve(conn, cfg, pid)) == ["kdp", "payhip"]   # every marketplace that is switched on
    fake = FakeMarketplace()
    mk.publish_approved(conn, cfg, {"payhip": fake})
    row = _state(conn, pid)
    assert fake.calls == [[pid]]
    assert (row["state"], row["url"], row["external_key"]) == ("published", "https://payhip.com/b/TeSt1", "TeSt1")
    # never published twice
    mk.publish_approved(conn, cfg, {"payhip": fake})
    assert fake.calls == [[pid]]
    # verification reads the public page and looks for the title
    out = mk.verify_published(conn, cfg, fetch=lambda url: (200, "<h1>Moving House Checklist</h1>"))
    assert out["verified"] == [f"payhip:{pid}"]
    assert _state(conn, pid)["state"] == "verified"


def test_verification_failures_are_retried_then_flagged(cfg, conn):
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid)
    mk.publish_approved(conn, cfg, {"payhip": FakeMarketplace()})
    for _ in range(mk.MAX_VERIFY_ATTEMPTS - 1):
        mk.verify_published(conn, cfg, fetch=lambda url: (404, ""))
        assert _state(conn, pid)["state"] == "published"
    mk.verify_published(conn, cfg, fetch=lambda url: (200, "some other product"))
    row = _state(conn, pid)
    assert row["state"] == "failed" and "did not show the title" in row["last_error"]


def test_offline_verification_costs_nothing(cfg, conn):
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid)
    mk.publish_approved(conn, cfg, {"payhip": FakeMarketplace()})

    def offline(url):
        raise urllib.error.URLError("no network")

    assert mk.verify_published(conn, cfg, fetch=offline)["unreachable"] == [pid]
    assert _state(conn, pid)["attempts"] == 0


def test_reject_and_owner_needed(cfg, conn):
    pid = _ready(cfg, conn)
    assert mk.reject(conn, cfg, pid, "payhip") == ["payhip"]
    assert _state(conn, pid)["state"] == "rejected"
    mk.approve(conn, cfg, pid, "payhip")
    with pytest.raises(ops.OwnerNeeded):
        mk.publish_approved(conn, cfg, {"payhip": FakeMarketplace(raise_owner=True)})
    assert _state(conn, pid)["state"] == "waiting_owner"
    # approving again after signing in puts it back in the queue
    assert mk.approve(conn, cfg, pid, "payhip") == ["payhip"]


def test_duplicate_found_waits_for_owner(cfg, conn):
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid)
    mk.publish_approved(conn, cfg, {"payhip": FakeMarketplace(state="waiting_owner")})
    assert _state(conn, pid)["state"] == "waiting_owner"


def test_failures_retry_then_fail(cfg, conn):
    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid)
    fake = FakeMarketplace(state="failed")
    for _ in range(3):
        mk.publish_approved(conn, cfg, {"payhip": fake})
    assert len(fake.calls) == 3
    assert _state(conn, pid)["state"] == "failed"


def test_already_live_products_are_adopted_not_republished(cfg, conn):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    pipeline.mark_published(conn, cfg, "moving-house", "https://payhip.com/b/AbC1")
    mk.ensure_listings(conn, cfg)
    row = _state(conn, "moving-house")
    assert row["state"] == "published" and row["url"] == "https://payhip.com/b/AbC1"


def test_own_store_auto_publish_counts_as_approval(home, conn):
    (home / "config.toml").write_text(
        (home / "config.toml").read_text().replace('pages_project = ""', 'pages_project = "my-shop"').replace(
            "auto_publish = false", "auto_publish = true"))
    cfg = config.load(home)
    pid = _ready(cfg, conn)
    assert _state(conn, pid, "store")["state"] == "approved"
    assert _state(conn, pid, "payhip")["state"] == "pending_approval"
    fake = FakeMarketplace("store", url="https://my-shop.pages.dev/p/moving-house.html")
    mk.publish_approved(conn, cfg, {"store": fake, "payhip": FakeMarketplace()})
    assert fake.calls == [[pid]]
    assert _state(conn, pid, "payhip")["state"] == "pending_approval"


def test_unknown_marketplace_and_product(cfg, conn):
    pid = _ready(cfg, conn)
    with pytest.raises(ValueError):
        mk.approve(conn, cfg, pid, "etsy")
    with pytest.raises(KeyError):
        mk.approve(conn, cfg, "nope")


def test_payhip_never_opens_a_browser(cfg, conn, monkeypatch):
    from yieldflow.publishing import payhip_browser as pb

    pid = _ready(cfg, conn)
    mk.approve(conn, cfg, pid)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(pb, "PayhipUploader", lambda *a, **k: pytest.fail("opened the Payhip browser"))
    mk.publish_approved(conn, cfg)  # no OwnerNeeded: the job finishes instead of waiting
    row = _state(conn, pid)
    assert row["state"] == "waiting_owner" and f"yieldflow paste {pid}" in row["last_error"]
    assert mk.publish_approved(conn, cfg) == {}  # and is not tried again


def test_payhip_command_only_explains(capsys, monkeypatch):
    from yieldflow import cli
    from yieldflow.publishing import payhip_browser as pb

    monkeypatch.setattr(pb, "PayhipUploader", lambda *a, **k: pytest.fail("opened the Payhip browser"))
    cli.main(["payhip", "signin"])
    assert "yieldflow paste" in capsys.readouterr().out


def test_cli_approve_and_listings(cfg, conn, capsys):
    from yieldflow import cli

    _ready(cfg, conn)
    cli.main(["listings"])
    out = capsys.readouterr().out
    assert "Moving House Checklist  (moving-house)" in out and "Waiting for approval" in out and "Amazon KDP" in out
    cli.main(["approve", "moving-house", "--marketplace", "payhip"])
    assert "Approved for Payhip. Your turn for Payhip" in capsys.readouterr().out
    cli.main(["listings"])
    assert "Action required" in capsys.readouterr().out


def test_manual_payhip_publish_settles_listing_and_refused_check_is_no_failure(cfg, conn):
    from conftest import FakeLLM, write_brief
    from yieldflow import pipeline
    from yieldflow.publishing import marketplaces as m

    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    m.ensure_listings(conn, cfg)
    pipeline.mark_published(conn, cfg, "moving-house", "https://payhip.com/b/AbC1")
    for _ in range(m.MAX_VERIFY_ATTEMPTS + 1):
        m.verify_published(conn, cfg, fetch=lambda url: (403, ""))
    row = conn.execute("SELECT * FROM listings WHERE marketplace = 'payhip'").fetchone()
    assert row["state"] == "published" and row["url"] == "https://payhip.com/b/AbC1"


def test_pages_that_moved_for_good_are_followed_on_every_python(cfg):
    """Cloudflare Pages answers 308 for /p/x.html. Python 3.10 doesn't follow that, so live pages looked missing."""
    import http.server
    import threading

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.endswith(".html"):
                self.send_response(308)
                self.send_header("Location", self.path.removesuffix(".html"))
                self.end_headers()
                return
            self.send_response(200 if self.path == "/p/x" else 404)
            self.end_headers()
            self.wfile.write(b"<h1>Moving House Checklist</h1>")

        def log_message(self, *args):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        assert mk.fetch_page(f"{base}/p/x.html") == (200, "<h1>Moving House Checklist</h1>")
        assert mk.fetch_page(f"{base}/gone.html")[0] == 404
    finally:
        srv.shutdown()
        srv.server_close()
