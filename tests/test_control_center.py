"""Control Center: owner actions, safeguards and the local server.

Products, marketplaces and sales here are TEST FIXTURES, not real data.
"""
from __future__ import annotations

import dataclasses
import http.client
import json
import threading

import pytest
from conftest import FakeLLM, write_brief
from test_marketplaces import FakeMarketplace

from yieldflow import config, control, pipeline
from yieldflow import control_center as cc
from yieldflow.db import now
from yieldflow.publishing import marketplaces as mk

SECRET = "TEST-FIXTURE-ADMIN-TOKEN-0123456789"


def _ready(cfg, conn, pid="moving-house"):
    write_brief(cfg, pid)
    pipeline.run_once(conn, cfg, FakeLLM())
    mk.ensure_listings(conn, cfg)
    return pid


def _listing(conn, pid, mp="payhip"):
    return conn.execute("SELECT * FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()


@pytest.fixture
def no_systemd(monkeypatch):
    calls = []
    monkeypatch.setattr(control, "systemctl", lambda *a: calls.append(a) or False)
    return calls


# ------------------------------------------------------------------ actions

def test_start_pause_resume_stop(cfg, conn, no_systemd):
    assert "Paused" in cc.act(conn, cfg, {"action": "pause"})
    assert control.state(conn) == "paused"
    with pytest.raises(cc.ActionError, match="paused or stopped"):
        cc.act(conn, cfg, {"action": "run_now"})
    assert "Resumed" in cc.act(conn, cfg, {"action": "resume"})
    assert "Stopped" in cc.act(conn, cfg, {"action": "stop"})
    assert control.state(conn) == "stopped"
    with pytest.raises(control.ControlError):
        cc.act(conn, cfg, {"action": "resume"})  # only START undoes STOP
    assert "Started" in cc.act(conn, cfg, {"action": "start"})
    assert control.state(conn) == "running"
    assert ("enable", "--now", "yieldflow.timer") in no_systemd


def test_review_shows_what_the_owner_decides_on(cfg, conn):
    pid = _ready(cfg, conn)
    items = cc.review(conn, cfg)
    p = next(i for i in items if i["id"] == pid)
    assert p["title"] == "Moving House Checklist"
    assert p["price"] == 4.0 and p["price_source"]
    assert "moving house checklist" in p["description"].lower()
    assert any(f["kind"] == "pdf" for f in p["files"]) and any("cover" in f["name"] for f in p["files"])
    assert {x["marketplace"] for x in p["listings"]} == set(mk.distribution.enabled(conn, cfg)), "one line per switched-on marketplace"
    lst = next(x for x in p["listings"] if x["marketplace"] == "payhip")
    assert lst["state"] == "pending_approval" and lst["can_approve"] and lst["can_reject"]
    assert "You upload it" in lst["offer"]["who"] and 0 < lst["offer"]["net"] < p["price"], "what a yes means, before he says it"
    book = next(x for x in p["listings"] if x["marketplace"] == "kdp")["offer"]
    assert book["price"] > p["price"] and "Amazon's search" in book["shoppers"]
    assert p["qa"] and all(c["ok"] for c in p["qa"])


def test_approve_and_reject_from_the_center(cfg, conn):
    pid = _ready(cfg, conn)
    msg = cc.act(conn, cfg, {"action": "approve", "id": pid, "marketplace": "payhip"})
    assert "Approved for Payhip" in msg and "copy-paste helper" in msg
    row = _listing(conn, pid)
    assert (row["state"], row["needs"]) == ("waiting_owner", "upload"), "the files are ready at once, not on the next run"
    assert row["approved_by"] == "owner (Control Center)"
    assert "Rejected" in cc.act(conn, cfg, {"action": "reject", "id": pid, "marketplace": "payhip"})
    assert _listing(conn, pid)["state"] == "rejected"
    with pytest.raises(cc.ActionError):
        cc.act(conn, cfg, {"action": "approve", "id": pid, "marketplace": "ebay"})
    with pytest.raises(cc.ActionError):
        cc.act(conn, cfg, {"action": "approve", "id": "../etc"})


def test_publish_now_needs_approval_and_skips_browser_marketplaces(cfg, conn, monkeypatch):
    cfg = dataclasses.replace(cfg, pages_project="test-fixture-store")
    pid = _ready(cfg, conn)
    store_fake = FakeMarketplace(name="store", url="https://test-fixture-store.pages.dev/p/moving-house.html")
    payhip_fake = FakeMarketplace(name="payhip")
    adapters = {"store": store_fake, "payhip": payhip_fake}
    monkeypatch.setattr(pipeline, "rebuild_site", lambda *a: None)

    msg = cc.act(conn, cfg, {"action": "publish_now"}, adapters)
    assert store_fake.calls == [] and "Nothing approved" in msg, "nothing goes out without approval"

    cc.act(conn, cfg, {"action": "approve", "id": pid})  # all marketplaces
    msg = cc.act(conn, cfg, {"action": "publish_now"}, adapters)
    assert store_fake.calls == [[pid]] and "1 of 1 uploaded" in msg
    assert payhip_fake.calls == [], "Payhip is never driven by a browser from the Control Center"
    assert _listing(conn, pid, "store")["state"] == "published"
    assert _listing(conn, pid, "payhip")["needs"] == "upload"


def test_payhip_link_recorded_by_owner_updates_listing(cfg, conn, monkeypatch):
    pid = _ready(cfg, conn)
    monkeypatch.setattr("yieldflow.deploy.deploy", lambda cfg: "skipped: test")
    with pytest.raises(ValueError, match="Payhip product link"):
        cc.act(conn, cfg, {"action": "record_link", "id": pid, "marketplace": "payhip", "url": "https://evil.example/x"})
    msg = cc.act(conn, cfg, {"action": "record_link", "id": pid, "marketplace": "payhip", "url": "https://payhip.com/b/AbC1"})
    assert "live on Payhip" in msg
    row = _listing(conn, pid)
    assert (row["state"], row["url"], row["external_key"]) == ("published", "https://payhip.com/b/AbC1", "AbC1")
    assert conn.execute("SELECT stage FROM products WHERE id = ?", (pid,)).fetchone()["stage"] == "published"


def test_prices_from_the_center(cfg, conn):
    pid = _ready(cfg, conn)
    msg = cc.act(conn, cfg, {"action": "comps", "id": pid, "prices": "$5.99, 6.50 7"})
    assert "Saved 3 competitor price(s)" in msg
    assert conn.execute("SELECT COUNT(*) n FROM competitor_prices WHERE product_id = ?", (pid,)).fetchone()["n"] == 3
    for bad in ("", "abc", "-2"):
        with pytest.raises(cc.ActionError):
            cc.act(conn, cfg, {"action": "comps", "id": pid, "prices": bad})
    with pytest.raises(cc.ActionError, match="https"):
        cc.act(conn, cfg, {"action": "comps", "id": pid, "prices": "5", "url": "javascript:alert(1)"})
    assert "Price set to 4.50" in cc.act(conn, cfg, {"action": "reprice", "id": pid, "price": "4.50"})


def test_sync_sales_without_store_says_what_to_do(cfg, conn):
    with pytest.raises(cc.ActionError, match="SETUP_CHECKLIST"):
        cc.act(conn, cfg, {"action": "sync_sales"})


def test_retry_failed_product_and_job(cfg, conn):
    pid = _ready(cfg, conn)
    with conn:
        conn.execute("UPDATE products SET stage = 'failed', last_error = 'boom' WHERE id = ?", (pid,))
        conn.execute("INSERT INTO jobs (kind, key, state, next_run_at, last_error, created_at, updated_at) VALUES"
                     " ('publish', 'publish', 'waiting_owner', ?, 'Cloudflare Ray ID blocked the login', ?, ?)", (now(), now(), now()))
    ov = cc.overview(conn, cfg)
    (job,) = ov["jobs"]
    assert "security check" in job["advice"], "known problems come with what to do"
    assert "Queued again" in cc.act(conn, cfg, {"action": "retry_job", "job_id": job["id"]})
    assert "another try" in cc.act(conn, cfg, {"action": "retry_product", "id": pid})
    assert conn.execute("SELECT stage FROM products WHERE id = ?", (pid,)).fetchone()["stage"] == "new"


def test_unknown_action_and_no_switch_changes(cfg, conn):
    for a in ("go_live", "set_mode", "enable_payments", "require_approval", None):
        with pytest.raises(cc.ActionError, match="Unknown action"):
            cc.act(conn, cfg, {"action": a})


def test_overview_separates_test_and_real_sales(cfg, conn):
    with conn:
        conn.execute("INSERT INTO sales (store_sale_id, channel, external_id, product_id, gross_cents, currency, fee_cents, net_cents,"
                     " refunded_cents, status, env, created_at, updated_at, synced_at) VALUES"
                     " (1, 'paypal', 'TEST-1', 'x', 399, 'USD', 50, 349, 0, 'completed', 'sandbox', ?, ?, ?)", (now(), now(), now()))
    ov = cc.overview(conn, cfg)
    assert ov["sales"]["real"]["count"] == 0 and ov["sales"]["real"]["currencies"] == {}
    assert ov["sales"]["test"]["count"] == 1
    assert ov["settings"]["payments"] == "sandbox"


def test_hints_and_explanations_are_plain_english():
    assert "copy-paste" in cc.hint("Payhip security check: Cloudflare Ray ID a6c2")
    assert cc.hint("totally new thing") is None
    assert cc.explain(KeyError("no product 'x'")).startswith("Not found")
    assert "online" in cc.explain(TimeoutError())


# ------------------------------------------------------------------- server

def _req(port, method, path, body=None, headers=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": host or f"127.0.0.1:{port}"}
    h.update(headers or {})
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    return r.status, r.read(), dict(r.getheaders())


@pytest.fixture
def server(cfg, conn, no_systemd):
    (cfg.home / "secrets.toml").write_text(f'[store]\nadmin_token = "{SECRET}"\n')
    cfg = config.load(cfg.home)
    srv = cc.make_server(cfg, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, cfg
    srv.shutdown()
    srv.server_close()


def test_server_is_local_and_needs_the_token(server, conn):
    srv, cfg = server
    _ready(cfg, conn)
    port, token = srv.server_address[1], srv.token
    assert srv.server_address[0] == "127.0.0.1"
    status, page, headers = _req(port, "GET", "/")
    assert status == 200 and b"YieldFlow Control Center" in page and token.encode() in page
    assert b"innerHTML" not in page, "values must be set with textContent"
    assert "frame-ancestors 'self'" in headers["Content-Security-Policy"]
    assert "Access-Control-Allow-Origin" not in headers
    assert _req(port, "GET", "/", host="evil.example")[0] == 403, "DNS rebinding refused"
    assert _req(port, "GET", "/api/overview")[0] == 403, "no token, no data"
    assert _req(port, "GET", "/api/overview", headers={cc.TOKEN_HEADER: "wrong"})[0] == 403

    auth = {cc.TOKEN_HEADER: token}
    status, body, _ = _req(port, "GET", "/api/overview", headers=auth)
    assert status == 200 and json.loads(body)["monitor"]["state"] == "running"
    status, body, _ = _req(port, "GET", "/api/products", headers=auth)
    products = json.loads(body)
    assert status == 200 and products[0]["title"] == "Moving House Checklist"
    for path in ("/", "/api/overview", "/api/products"):
        assert SECRET.encode() not in _req(port, "GET", path, headers=auth)[1], "secrets never reach the page"

    # product files: only with the token, only inside the product's folder
    pdf = next(f for f in products[0]["files"] if f["kind"] == "pdf")
    url = f"/file/moving-house/{pdf['path']}"
    assert _req(port, "GET", url)[0] == 403
    status, body, headers = _req(port, "GET", f"{url}?t={token}")
    assert status == 200 and body.startswith(b"%PDF") and headers["Content-Type"] == "application/pdf"
    for bad in ("/file/moving-house/queue/../../secrets.toml", "/file/..%2F/queue/x.pdf", "/file/moving-house/queue/listing.json",
                "/file/moving-house/etc/passwd"):
        assert _req(port, "GET", f"{bad}?t={token}")[0] == 404


def test_actions_need_token_json_and_same_origin(server, conn):
    srv, cfg = server
    port, token = srv.server_address[1], srv.token
    body = json.dumps({"action": "pause"}).encode()
    good = {cc.TOKEN_HEADER: token, "Content-Type": "application/json"}
    # a form post from another website: no token, wrong type, foreign origin
    assert _req(port, "POST", "/api/action", body, {"Content-Type": "text/plain"})[0] == 403
    assert _req(port, "POST", "/api/action", body, {**good, "Origin": "https://evil.example"})[0] == 403
    assert _req(port, "POST", "/api/action", body, {**good, "Content-Type": "text/plain"})[0] == 415
    assert _req(port, "POST", "/api/action", body, good, host="evil.example")[0] == 403
    assert control.state(conn) == "running", "none of those changed anything"

    status, resp, _ = _req(port, "POST", "/api/action", body, {**good, "Origin": f"http://127.0.0.1:{port}"})
    assert status == 200 and json.loads(resp)["ok"] and control.state(conn) == "paused"
    status, resp, _ = _req(port, "POST", "/api/action", json.dumps({"action": "nope"}).encode(), good)
    assert status == 400 and json.loads(resp) == {"ok": False, "message": "Unknown action."}
    status, resp, _ = _req(port, "POST", "/api/action", json.dumps({"action": "reprice", "id": "ghost", "price": 3}).encode(), good)
    assert status == 200 and not json.loads(resp)["ok"] and "Not found" in json.loads(resp)["message"]


def test_cli_has_center_command():
    from yieldflow import cli

    with pytest.raises(SystemExit) as e:
        cli.main(["center", "--help"])
    assert e.value.code == 0
