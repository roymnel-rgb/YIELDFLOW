"""Marketing (Bluesky) and storefront SEO. Bluesky responses come from
FakeBlueskyHTTP, a TEST FIXTURE; nothing is posted anywhere."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from conftest import FakeLLM, write_brief

from yieldflow import config, control, marketing, pipeline
from yieldflow.marketing.bluesky import Bluesky


class FakeBlueskyHTTP:
    """TEST FIXTURE standing in for bsky.social's XRPC endpoints."""

    def __init__(self, labelled=False):
        self.calls = []
        self.profile = {"displayName": "Test Shop", "labels": {"values": [{"val": "bot"}]}} if labelled else {"displayName": "Test Shop"}

    def __call__(self, req, timeout=None):
        nsid = req.full_url.split("/xrpc/")[1].split("?")[0]
        body = req.data
        self.calls.append((nsid, req.headers, body))
        if nsid == "com.atproto.server.createSession":
            out = {"did": "did:plc:test", "accessJwt": "TEST-JWT"}
        elif nsid == "com.atproto.repo.getRecord":
            out = {"value": dict(self.profile)}
        elif nsid == "com.atproto.repo.putRecord":
            self.profile = json.loads(body)["record"]
            out = {"uri": "at://did:plc:test/app.bsky.actor.profile/self"}
        elif nsid == "com.atproto.repo.uploadBlob":
            out = {"blob": {"$type": "blob", "ref": {"$link": "bafytest"}, "mimeType": "image/png", "size": len(body)}}
        elif nsid == "com.atproto.repo.createRecord":
            out = {"uri": "at://did:plc:test/app.bsky.feed.post/TEST1", "cid": "c"}
        else:
            raise AssertionError(nsid)

        class R:
            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

            def read(s):
                return json.dumps(out).encode()

        return R()


def _published(cfg, conn, payhip=True):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    if payhip:
        pipeline.mark_published(conn, cfg, "moving-house", "https://payhip.com/b/AbC1")
    return "moving-house"


def _on(home, extra=""):
    (home / "config.toml").write_text("[marketing]\nenabled = true\n" + extra)
    return config.load(home)


def test_off_by_default_and_preview_needs_no_account(cfg, conn):
    _published(cfg, conn)
    assert "off" in marketing.run_marketing(conn, cfg)["skipped"]
    prev = marketing.run_marketing(conn, cfg, dry_run=True)["preview"]
    assert prev["link"] == "https://payhip.com/b/AbC1?utm_source=bluesky&utm_medium=social&utm_campaign=moving-house"
    assert prev["text"].startswith("New in the YieldFlow Printables shop: ")
    assert len(prev["text"]) <= 300


def test_posts_with_link_card_image_and_bot_label(home, conn):
    cfg = _on(home)
    _published(cfg, conn)
    http = FakeBlueskyHTTP()
    client = Bluesky("shop.test", "app-pass-test", opener=http)
    out = marketing.run_marketing(conn, cfg, client)
    assert out["posted"] == "at://did:plc:test/app.bsky.feed.post/TEST1"
    nsids = [c[0] for c in http.calls]
    assert nsids == ["com.atproto.server.createSession", "com.atproto.repo.getRecord", "com.atproto.repo.putRecord",
                     "com.atproto.repo.uploadBlob", "com.atproto.repo.createRecord"]
    assert http.profile["labels"]["values"] == [{"val": "bot"}] and http.profile["displayName"] == "Test Shop"
    post = json.loads(http.calls[-1][2])["record"]
    assert post["embed"]["external"]["uri"] == "https://payhip.com/b/AbC1?utm_source=bluesky&utm_medium=social&utm_campaign=moving-house"
    assert post["embed"]["external"]["thumb"]["ref"]["$link"] == "bafytest"
    assert "shop" in post["text"]
    # second run within a day: rate limit, nothing posted
    assert "nothing to post" in marketing.run_marketing(conn, cfg, client)["skipped"]
    assert conn.execute("SELECT COUNT(*) n FROM marketing_posts").fetchone()["n"] == 1


def test_already_labelled_profile_is_left_alone(home, conn):
    cfg = _on(home)
    _published(cfg, conn)
    http = FakeBlueskyHTTP(labelled=True)
    marketing.run_marketing(conn, cfg, Bluesky("shop.test", "x", opener=http))
    assert "com.atproto.repo.putRecord" not in [c[0] for c in http.calls]


def test_sandbox_store_products_are_never_promoted(home, conn):
    cfg = _on(home)
    _published(cfg, conn, payhip=False)
    with conn:
        conn.execute("UPDATE products SET stage = 'published', store_published_at = '2026-12-17' WHERE id = 'moving-house'")
    assert cfg.paypal_env == "sandbox"
    assert "nothing to post" in marketing.run_marketing(conn, cfg, Bluesky("a", "b", opener=FakeBlueskyHTTP()))["skipped"]


def test_reposts_only_after_repost_days(home, conn):
    cfg = _on(home, "repost_days = 30\n")
    _published(cfg, conn)
    client = Bluesky("shop.test", "x", opener=FakeBlueskyHTTP())
    marketing.run_marketing(conn, cfg, client)
    later = datetime.now(timezone.utc) + timedelta(days=10)
    assert "nothing" in marketing.run_marketing(conn, cfg, client, today=later)["skipped"]
    much_later = datetime.now(timezone.utc) + timedelta(days=31)
    assert marketing.run_marketing(conn, cfg, client, today=much_later)["posted"]


def test_pause_stops_marketing(home, conn):
    cfg = _on(home)
    _published(cfg, conn)
    control.pause(conn, "test")
    assert marketing.run_marketing(conn, cfg, Bluesky("a", "b", opener=FakeBlueskyHTTP())) == {"skipped": "paused"}


def test_storefront_seo_live_vs_test_store(home, conn):
    (home / "config.toml").write_text('[site]\npages_project = "seo-shop"\n')
    (home / "secrets.toml").write_text('[paypal]\nsandbox_client_id = "PUB"\n')
    cfg = config.load(home)
    _published(cfg, conn)
    site = pipeline.rebuild_site(conn, cfg)
    page = (site / "p" / "moving-house.html").read_text()
    assert '<meta property="og:title" content="Moving House Checklist">' in page
    ld = json.loads(page.split('<script type="application/ld+json">')[1].split("</script>")[0])
    assert ld["offers"]["price"] == "4.00" and ld["url"] == "https://seo-shop.pages.dev/p/moving-house.html"
    # sandbox store: search engines kept out, no sitemap
    assert (site / "robots.txt").read_text() == "User-agent: *\nDisallow: /\n"
    assert not (site / "sitemap.xml").exists()

    # without PayPal configured there is no test banner: Payhip-only public site gets a sitemap
    (home / "secrets.toml").write_text("")
    site = pipeline.rebuild_site(conn, config.load(home))
    assert "https://seo-shop.pages.dev/p/moving-house.html" in (site / "sitemap.xml").read_text()
    assert "Sitemap: https://seo-shop.pages.dev/sitemap.xml" in (site / "robots.txt").read_text()
