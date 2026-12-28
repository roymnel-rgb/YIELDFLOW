"""Sell mode, automatic approval and the daily pin.

Products, marketplaces, tokens and links here are TEST FIXTURES, not real data.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import stat
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import GOOD_CONTENT, FakeLLM, write_brief
from PIL import Image
from test_marketplaces import FakeMarketplace

from yieldflow import autopilot, config, control, ops, pipeline, sell
from yieldflow import control_center as cc
from yieldflow.db import connect, now
from yieldflow.marketing import pins, promotions
from yieldflow.publishing import gumroad
from yieldflow.publishing import marketplaces as mk

TOKEN = "TEST-FIXTURE-gumroad-token-000"
GUMROAD_URL = "https://royalmanor.gumroad.com/l/test-fixture"


@pytest.fixture
def gcfg(cfg):
    return dataclasses.replace(cfg, secrets={"gumroad": {"access_token": TOKEN}}, marketplaces=["payhip"])


@pytest.fixture
def pcfg(cfg):
    """The owner asked for the daily pin (off by default)."""
    return dataclasses.replace(cfg, marketing_daily_pin=True)


@pytest.fixture
def quiet(monkeypatch):
    runs = []
    monkeypatch.setattr(control, "systemctl", lambda *a: False)
    monkeypatch.setattr(cc, "_run_now", lambda cfg: runs.append(1) or "run")
    return runs


def _product(cfg, conn, pid="moving-house", content=None):
    write_brief(cfg, pid)
    pipeline.run_once(conn, cfg, FakeLLM([content] if content else None))
    mk.ensure_listings(conn, cfg)
    return pid


def _state(conn, pid, mp="gumroad"):
    return conn.execute("SELECT state FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()["state"]


def _go_live(conn, pid, mp="gumroad", url=GUMROAD_URL):
    with conn:
        conn.execute("INSERT OR REPLACE INTO listings (product_id, marketplace, state, url, updated_at) VALUES (?, ?, 'published', ?, ?)",
                     (pid, mp, url, now()))


# --------------------------------------------------------------- sell mode

def test_sell_is_off_by_default_and_needs_approval_even_when_on(gcfg, conn, quiet):
    pid = _product(gcfg, conn)
    assert not sell.is_on(conn) and not sell.auto_on(conn)
    assert sell.auto_approve(conn, gcfg) == []
    control.stop(conn)
    msg = cc.act(conn, gcfg, {"action": "sell_on"})
    assert "once you approve" in msg and quiet == [1]
    assert control.state(conn) == "running", "the one button also starts YieldFlow"
    assert sell.is_on(conn) and not sell.auto_on(conn)
    assert sell.auto_approve(conn, gcfg) == [] and _state(conn, pid) == "pending_approval"
    cc.act(conn, gcfg, {"action": "sell_on", "auto_approve": "yes"})
    assert not sell.auto_on(conn), "only a real tick counts"


def test_auto_approve_covers_gumroad_only_and_publishes_in_a_background_pass(gcfg, conn, quiet):
    pid = _product(gcfg, conn)
    cc.act(conn, gcfg, {"action": "sell_on", "auto_approve": True})
    fake = FakeMarketplace(name="gumroad", url=GUMROAD_URL)
    ctx = autopilot.Ctx(gcfg, FakeLLM(), log=lambda *a: None, extra={"marketplaces": {"gumroad": fake}})
    autopilot.h_publish(conn, ctx, {})
    assert fake.calls == [[pid]] and _state(conn, pid) == "published"
    assert _state(conn, pid, "payhip") == "pending_approval", "by-hand sites are never approved for him"
    by = conn.execute("SELECT approved_by FROM listings WHERE product_id = ? AND marketplace = 'gumroad'", (pid,)).fetchone()[0]
    assert "automatic" in by


def test_auto_approve_never_touches_a_live_money_store(gcfg, conn):
    live = dataclasses.replace(gcfg, marketplaces=["store"], pages_project="fixture", payments_mode="live", go_live=True)
    pid = _product(live, conn)
    sell.turn_on(conn, True)
    assert sell.auto_approve(conn, live) == [pid]
    assert _state(conn, pid, "store") == "pending_approval"


@pytest.mark.parametrize("line", ["Test the carbon monoxide alarm", "Ask your doctor about the dose", "File your tax return",
                                  "Pack a first aid kit for the kids"])
def test_careful_topics_wait_for_the_owner(gcfg, conn, line):
    content = copy.deepcopy(GOOD_CONTENT)
    content["sections"][0]["items"][0] = line
    pid = _product(gcfg, conn, content=content)
    sell.turn_on(conn, True)
    assert sell.auto_approve(conn, gcfg) == [] and _state(conn, pid) == "pending_approval"
    (held,) = sell.status(conn, gcfg)["held"]
    assert held["id"] == pid and "could cause harm" in held["reason"]


def test_rejected_or_paused_means_no_auto_approval(gcfg, conn):
    pid = _product(gcfg, conn)
    sell.turn_on(conn, True)
    control.pause(conn)
    assert sell.auto_approve(conn, gcfg) == []
    control.resume(conn)
    mk.reject(conn, gcfg, pid, "payhip")
    assert sell.auto_approve(conn, gcfg) == [] and _state(conn, pid) == "pending_approval"


def test_turning_sell_off_forgets_auto_approve(gcfg, conn, quiet):
    sell.turn_on(conn, True)
    cc.act(conn, gcfg, {"action": "sell_off"})
    assert not sell.is_on(conn)
    sell.turn_on(conn, False)
    assert not sell.auto_on(conn)


def test_social_posts_have_their_own_switch_and_nothing_depends_on_them(gcfg, conn, monkeypatch):
    seen = []
    monkeypatch.setattr("yieldflow.marketing.run_marketing", lambda conn, cfg, client=None: seen.append(cfg.marketing_enabled))
    sell.turn_on(conn, True)
    assert "off" in autopilot.h_marketing(conn, autopilot.Ctx(gcfg, None), {}) and seen == [], "Sell mode doesn't post"
    assert not {"marketing", "promotions", "metricool_export"} & {p.kind for p in autopilot.wanted(gcfg)}, "not even queued"
    assert not any(c["name"] == "Bluesky" for c in sell.status(conn, gcfg)["checks"]), "and not mentioned"
    on = dataclasses.replace(gcfg, marketing_enabled=True)
    autopilot.h_marketing(conn, autopilot.Ctx(on, None), {})
    assert seen == [True] and "marketing" in {p.kind for p in autopilot.wanted(on)}
    assert any(c["name"] == "Bluesky" and not c["ok"] for c in sell.status(conn, on)["checks"])


def test_status_reports_missing_gumroad_and_payout(cfg, gcfg, conn):
    assert sell.status(conn, cfg)["needs_token"]
    pid = _product(gcfg, conn)
    with conn:
        conn.execute("UPDATE listings SET state = 'waiting_owner', last_error = 'account has a payout method. add one'"
                     " WHERE product_id = ? AND marketplace = 'gumroad'", (pid,))
    st = sell.status(conn, gcfg)
    assert not st["needs_token"] and any(c["name"] == "Gumroad payout" and not c["ok"] for c in st["checks"])
    assert TOKEN not in json.dumps(cc.overview(conn, gcfg)), "the token never reaches the page"


# ------------------------------------------------------------ Gumroad token

class GoodClient:
    def __init__(self, token):
        pass

    def user(self):
        return {"name": "TEST FIXTURE"}


class BadClient(GoodClient):
    def user(self):
        raise gumroad.GumroadNeedsOwner("Gumroad refused the access token.")


def test_connect_gumroad_checks_then_saves_and_unblocks(cfg, conn):
    path = cfg.home / "secrets.toml"
    path.write_text('# mine\n[bluesky]\nhandle = "a.bsky.social"\n\n[gumroad]\naccess_token = "old"\n\n[store]\nadmin_token = "keep"\n')
    before = path.read_text()
    for body, clients in (({"token": 'x"\n[store]'}, GoodClient), ({"token": TOKEN}, BadClient)):
        with pytest.raises(cc.ActionError):
            cc.act(conn, cfg, {"action": "connect_gumroad", **body}, {"gumroad_client": clients})
        assert path.read_text() == before
    ops.enqueue(conn, "publish", "periodic:publish")
    ops.wait_for_owner(conn, ops.claim(conn), "Gumroad refused the access token")
    msg = cc.act(conn, cfg, {"action": "connect_gumroad", "token": TOKEN}, {"gumroad_client": GoodClient})
    assert "connected" in msg and TOKEN not in msg
    assert path.read_text() == before.replace('"old"', f'"{TOKEN}"'), "every other line is untouched"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert gumroad.token(cfg) == TOKEN == gumroad.token(config.load(cfg.home))
    assert conn.execute("SELECT state FROM jobs").fetchone()["state"] == "queued"


def test_token_is_added_to_a_file_without_gumroad_and_odd_files_are_left_alone(cfg):
    path = cfg.home / "secrets.toml"
    path.write_text('[store]\nadmin_token = "keep"')
    sell.save_gumroad_token(cfg, TOKEN)
    assert config.load(cfg.home).secrets == {"store": {"admin_token": "keep"}, "gumroad": {"access_token": TOKEN}}
    for odd in ('gumroad = { access_token = "x" }\n', "not toml ["):
        path.write_text(odd)
        with pytest.raises(ValueError, match="by hand"):
            sell.save_gumroad_token(cfg, TOKEN)
        assert path.read_text() == odd


# ------------------------------------------------------------------- pins

NOT_FOUND = lambda url: (404, "")  # noqa: E731


def test_pins_are_off_unless_the_owner_asks_for_them(cfg, conn):
    pid = _product(cfg, conn)
    _go_live(conn, pid)
    out = cc.todays_pin(conn, cfg, NOT_FOUND)
    assert out["off"] and out["pin"] is None and not out["due"]
    assert "off" in autopilot.h_promotions(conn, autopilot.Ctx(cfg, None), {})
    promotions.ensure_schema(conn)
    assert conn.execute("SELECT COUNT(*) FROM promotions").fetchone()[0] == 0, "nothing is prepared behind his back"


def test_no_pin_until_something_is_really_on_sale(pcfg, conn):
    cfg = pcfg
    pid = _product(cfg, conn)
    _go_live(conn, pid, "store", "https://fixture.pages.dev/p/x.html")  # sandbox store: not a real sale
    out = pins.today(conn, cfg, NOT_FOUND)
    assert out["pin"] is None and not out["due"] and "on sale" in out["why"]


def test_one_fresh_pin_a_day_from_real_content_until_they_run_out(pcfg, conn, quiet):
    cfg = pcfg
    pid = _product(cfg, conn)
    _go_live(conn, pid)
    content = json.loads(conn.execute("SELECT content_json FROM products").fetchone()[0])
    expected = [v.key for v in pins.variants(content)]
    assert expected == ["cover", "section-1", "inside", "section-2", "section-3", "section-4"]
    pictures, links_seen = set(), set()
    for i in range(len(expected)):
        out = pins.today(conn, cfg, NOT_FOUND)
        assert out["due"] and out["pin"]["save_url"] is None
        assert pins.today(conn, cfg, NOT_FOUND)["pin"]["id"] == out["pin"]["id"], "the same pin waits until it is dealt with"
        p = out["pin"]
        assert len(p["title"]) <= 100 and len(p["text"]) <= 500 and "utm_source=pinterest" in p["link"]
        f = cc._resolve_file(cfg, p["product"], p["image"])
        with Image.open(f) as im:
            assert im.size == (1000, 1500)
        pictures.add(f.read_bytes())
        links_seen.add(p["link"])
        cc.act(conn, cfg, {"action": "pin_done", "pin_id": p["id"], "url": ""})
        after = pins.today(conn, cfg, NOT_FOUND)
        assert after["posted_today"] and not after["due"], "one a day"
        with conn:  # next day
            conn.execute("UPDATE promotions SET published_at = '2026-01-01T12:00:00+00:00' WHERE id = ?", (p["id"],))
    assert len(pictures) == len(links_seen) == len(expected), "every pin has its own picture and tracked link"
    out = pins.today(conn, cfg, NOT_FOUND)
    assert out["pin"] is None and not out["due"] and "been used" in out["why"]


def test_products_take_turns(cfg, conn):
    conn_ids = []
    for pid in ("moving-house", "garden-plan"):
        content = copy.deepcopy(GOOD_CONTENT)
        content["title"] = pid
        write_brief(cfg, pid)
        pipeline.run_once(conn, cfg, FakeLLM([content]))
        with conn:
            conn.execute("UPDATE products SET stage = 'awaiting_publish' WHERE id = ?", (pid,))
        _go_live(conn, pid, url=f"https://royalmanor.gumroad.com/l/{pid}")
    for i in range(4):
        row = pins.ensure_next(conn, cfg)
        conn_ids.append(row["product_id"])
        promotions.report(conn, row["id"])
        with conn:
            conn.execute("UPDATE promotions SET prepared_at = ? WHERE id = ?", (f"2026-01-0{i + 1}T00:00:00+00:00", row["id"]))
    assert conn_ids[0] != conn_ids[1] and conn_ids[:2] == conn_ids[2:]


def test_not_today_lasts_one_day_and_skip_offers_another(pcfg, conn, quiet):
    cfg = pcfg
    pid = _product(cfg, conn)
    _go_live(conn, pid)
    first = cc.todays_pin(conn, cfg, NOT_FOUND)
    assert first["due"]
    cc.act(conn, cfg, {"action": "pin_later"})
    assert not cc.todays_pin(conn, cfg, NOT_FOUND)["due"]
    tomorrow = date.fromisoformat(first["day"]) + timedelta(days=1)
    assert pins.today(conn, cfg, NOT_FOUND, sell.get(conn, "pin_snoozed"), tomorrow)["due"]
    cc.act(conn, cfg, {"action": "pin_skip", "pin_id": first["pin"]["id"]})
    assert cc.todays_pin(conn, cfg, NOT_FOUND)["pin"]["id"] != first["pin"]["id"]


def test_only_a_real_address_counts_as_published(pcfg, conn, quiet):
    cfg = pcfg
    pid = _product(cfg, conn)
    _go_live(conn, pid)
    pin = cc.todays_pin(conn, cfg, NOT_FOUND)["pin"]["id"]
    with pytest.raises(ValueError):
        cc.act(conn, cfg, {"action": "pin_done", "pin_id": pin, "url": "https://example.com/pin/1"})
    cc.act(conn, cfg, {"action": "pin_done", "pin_id": pin})
    assert conn.execute("SELECT state FROM promotions").fetchone()["state"] == "reported"
    with pytest.raises(ValueError):
        promotions.report(conn, pin)
    promotions.record(conn, pin, "https://www.pinterest.com/pin/123/")
    assert conn.execute("SELECT state FROM promotions").fetchone()["state"] == "published"


def test_pin_picture_goes_on_the_site_and_fills_in_pinterests_save_page(pcfg, conn):
    cfg = dataclasses.replace(pcfg, pages_project="fixture", secrets={"paypal": {"sandbox_client_id": "TEST"}})
    pid = _product(cfg, conn)
    _go_live(conn, pid)
    pin = pins.ensure_next(conn, cfg)
    site = pipeline.rebuild_site(conn, cfg)
    assert (site / "pins" / f"{pid}-cover.png").is_file()
    robots = (site / "robots.txt").read_text()
    assert robots.startswith("User-agent: *\nDisallow: /\n") and "Pinterestbot\nAllow: /pins/\nDisallow: /" in robots
    out = pins.today(conn, cfg, lambda url: (200, "\ufffdPNG") if url == f"https://fixture.pages.dev/pins/{pid}-cover.png" else (200, "<!doctype html>"))
    u = urlsplit(out["pin"]["save_url"])
    q = parse_qs(u.query)
    assert u.netloc == "www.pinterest.com" and q["url"] == [pin["link"]] and q["description"] == [pin["text"]]
    assert q["media"][0].endswith(f"/pins/{pid}-cover.png")


def test_old_promotions_table_is_upgraded_without_losing_rows(cfg, conn):
    old = promotions.SCHEMA.replace("    variant TEXT NOT NULL DEFAULT 'cover',\n", "").replace(", marketplace, variant)", ", marketplace)")
    conn.executescript(old)
    with conn:
        conn.execute("INSERT INTO promotions (id, product_id, channel, state, link, marketplace, text, file, prepared_at)"
                     " VALUES (7, 'p', 'pinterest', 'published', 'https://l', 'gumroad', 't', 'f', ?)", (now(),))
    other = connect(cfg.db_path)
    promotions.ensure_schema(conn)
    promotions.ensure_schema(other)
    row = other.execute("SELECT * FROM promotions").fetchone()
    assert (row["id"], row["variant"], row["state"]) == (7, "cover", "published")
    with conn:
        conn.execute("INSERT INTO promotions (product_id, channel, variant, state, link, marketplace, text, file, prepared_at)"
                     " VALUES ('p', 'pinterest', 'inside', 'prepared', 'https://l', 'gumroad', 't', 'f', ?)", (now(),))
