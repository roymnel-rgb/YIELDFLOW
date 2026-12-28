"""Control Center, marketplace side: one decision, switches, uploads by hand, sales and report import.

Products, marketplaces, reports and sales here are TEST FIXTURES, not real data.
"""
from __future__ import annotations

import dataclasses
import json
import re
import threading
import urllib.parse
from pathlib import Path

import pytest
from conftest import finished, on_sale, sold
from test_control_center import _req
from test_finance import kdp, kdp_row, payhip
from test_more_marketplaces import FakeGumroad, G

from yieldflow import config, control, improve, monitor, pipeline, sales_import
from yieldflow import control_center as cc
from yieldflow.publishing import distribution
from yieldflow.publishing import marketplaces as mk

TOKEN = "TEST-TOKEN-0123456789"


@pytest.fixture(autouse=True)
def no_systemd(monkeypatch):
    monkeypatch.setattr(control, "systemctl", lambda *a: False)
    monkeypatch.setattr(pipeline, "rebuild_site", lambda *a: None)


def do(ready, action, adapters=None, **body):
    return cc.act(ready.conn, ready.cfg, {"action": action, **body}, adapters)


def state(ready, mp):
    return ready.conn.execute("SELECT * FROM listings WHERE product_id = ? AND marketplace = ?", (ready.pid, mp)).fetchone()


def grid(ready):
    """The product's cell for each marketplace, as the window shows it."""
    return next(p for p in cc.marketplaces(ready.conn, ready.cfg)["products"] if p["id"] == ready.pid)["cells"]


def turns(ready, mp):
    return [t for t in cc.marketplaces(ready.conn, ready.cfg)["your_turn"] if t["marketplace"] == mp]


# ------------------------------------------------------------ one decision

def test_one_yes_for_the_ticked_marketplaces_and_no_for_the_rest(ready):
    ready.cfg.secrets["gumroad"] = {"access_token": TOKEN}
    mk.ensure_listings(ready.conn, ready.cfg)
    assert cc.review(ready.conn, ready.cfg)[0]["new"]
    msg = do(ready, "decide", id=ready.pid, marketplaces=["kdp", "gumroad"])
    assert msg.startswith("Approved for ") and "puts it on Gumroad by itself" in msg and "Your turn for Amazon KDP" in msg
    assert state(ready, "gumroad")["state"] == "approved" and state(ready, "kdp")["needs"] == "upload"
    assert state(ready, "payhip")["state"] == "rejected" and state(ready, "payhip")["last_error"] == distribution.NOT_SELECTED
    assert not cc.review(ready.conn, ready.cfg)[0]["new"], "asked once, not again"


@pytest.mark.parametrize("chosen", [None, "kdp", ["ebay"], [["kdp"]], [None]])
def test_a_decision_without_real_marketplaces_is_refused(ready, chosen):
    with pytest.raises(cc.ActionError, match="Tick at least one"):
        do(ready, "decide", id=ready.pid, marketplaces=chosen)
    assert state(ready, "kdp")["state"] == "pending_approval"


def test_publishing_waits_for_start_and_for_a_running_pass(ready):
    ready.cfg.secrets["gumroad"] = {"access_token": TOKEN}
    mk.ensure_listings(ready.conn, ready.cfg)
    do(ready, "decide", id=ready.pid, marketplaces=["gumroad"])
    fake = FakeGumroad()
    do(ready, "stop")
    with pytest.raises(cc.ActionError, match="nothing is published"):
        do(ready, "publish_now", G(fake))
    do(ready, "start")
    with pipeline.single_instance(ready.cfg.lock_path), pytest.raises(cc.ActionError, match="middle of a run"):
        do(ready, "publish_now", G(fake))
    assert fake.log == [], "not one request while stopped or busy"
    assert "Gumroad: 1 of 1 uploaded" in do(ready, "publish_now", G(fake))
    assert state(ready, "gumroad")["state"] in distribution.LIVE


# --------------------------------------------------------------- switches

def test_a_marketplace_can_be_switched_off_and_on(ready):
    do(ready, "approve", id=ready.pid, marketplace="kdp")
    assert do(ready, "switch", marketplace="google_books", on=True)
    assert distribution.is_enabled(ready.conn, ready.cfg, "google_books")
    assert state(ready, "google_books")["state"] == "pending_approval", "a new marketplace needs its own yes"
    assert "1 product(s) added to Google Play Books" in do(ready, "add_there", marketplace="google_books")
    assert state(ready, "google_books")["needs"] == "upload"
    do(ready, "switch", marketplace="kdp", on=False)
    assert not distribution.is_enabled(ready.conn, ready.cfg, "kdp")
    assert do(ready, "add_there", marketplace="payhip") != "", "and nothing breaks when there is nothing to add"
    with pytest.raises(cc.ActionError):
        do(ready, "switch", marketplace="ebay", on=True)


def test_the_window_can_not_turn_on_what_only_the_owner_may(ready):
    """The live payment switches and the approval switch have no action at all."""
    before, cfg = (ready.cfg.home / "config.toml").read_text(), dataclasses.replace(ready.cfg, pages_project="test-fixture-store")
    for body in ({"action": "switch", "marketplace": "store", "on": True, "go_live": True, "mode": "live"}, {"action": "start", "require_approval": False}):
        cc.act(ready.conn, cfg, body)
    assert (ready.cfg.home / "config.toml").read_text() == before
    assert ready.cfg.require_approval and ready.cfg.paypal_env == "sandbox"


# -------------------------------------------------------- uploads by hand

def test_an_amazon_upload_from_your_turn_to_on_sale(ready):
    do(ready, "decide", id=ready.pid, marketplaces=["kdp"])
    (turn,) = turns(ready, "kdp")
    assert turn["steps"] and {f["label"] for f in turn["fields"]} >= {"Title", "Subtitle", "Keyword 1", "Price"}
    assert "1 more new paperback" in do(ready, "submitted", id=ready.pid, marketplace="kdp")
    assert grid(ready)["kdp"]["status"]["key"] != "published" and turns(ready, "kdp")[0]["do"] == "link", "Amazon still has to say yes"
    with pytest.raises(ValueError, match="Amazon"):
        do(ready, "record_link", id=ready.pid, marketplace="kdp", url="https://evil.example/dp/B0ABCDEFGH")
    assert "on sale on Amazon KDP" in do(ready, "record_link", id=ready.pid, marketplace="kdp", url="https://www.amazon.com/dp/B0ABCDEFGH")
    assert state(ready, "kdp")["url"] == "https://www.amazon.com/dp/B0ABCDEFGH" and grid(ready)["kdp"]["status"]["key"] == "published"
    (turn,) = turns(ready, "kdp")
    assert turn["do"] == "inside" and not turn["submit"], "one optional thing is left"
    with pytest.raises(cc.ActionError, match="fills itself"):
        do(ready, "record_link", id=ready.pid, marketplace="store", url="https://x.pages.dev/p/x.html")


def test_pictures_of_the_inside_after_the_book_is_on_sale(ready, monkeypatch):
    monkeypatch.setattr(cc.shutil, "which", lambda cmd: None)
    do(ready, "decide", id=ready.pid, marketplaces=["kdp"])
    upload = turns(ready, "kdp")[0]["steps"]
    assert "Publish Your Paperback Book" in upload and "Standard Image" not in upload, "one job at a time"
    do(ready, "record_link", id=ready.pid, marketplace="kdp", url="https://www.amazon.com/dp/B0ABCDEFGH")
    (turn,) = turns(ready, "kdp")
    assert "Standard Image & Text Overlay" in turn["steps"] and "Publish Your Paperback Book" not in turn["steps"]
    assert [f["label"] for f in turn["fields"]] == [f"Words for picture {i}" for i in (1, 2, 3)] and all(f["value"] for f in turn["fields"])
    folder = Path(do(ready, "open_folder", id=ready.pid, marketplace="kdp").removeprefix("Folder: "))
    assert {f"inside-{i}.jpg" for i in (1, 2, 3)} <= {x.name for x in folder.iterdir()}
    ready.cfg.kdp_author = "Later Name"
    do(ready, "reprice", id=ready.pid, price="12.50")
    assert do(ready, "open_folder", id=ready.pid, marketplace="kdp").endswith("amazon-kdp"), "a book on sale never waits for new files"
    assert "won't be asked" in do(ready, "confirm_rule", marketplace="kdp", key="inside_shown", id=ready.pid, skip=True)
    assert turns(ready, "kdp") == [] and grid(ready)["kdp"]["status"]["do"] is None


def test_amazon_says_no_to_a_book(ready):
    do(ready, "decide", id=ready.pid, marketplaces=["kdp", "payhip"])
    with pytest.raises(ValueError, match="isn't checking"):
        do(ready, "refused", id=ready.pid, marketplace="kdp")
    do(ready, "submitted", id=ready.pid, marketplace="kdp")
    assert "email says why" in do(ready, "refused", id=ready.pid, marketplace="kdp")
    st = grid(ready)["kdp"]["status"]
    assert (st["key"], st["do"]) == ("failed", "retry") and "said no" in st["text"] and "other marketplaces aren't affected" in st["text"]
    assert turns(ready, "kdp") == [] and turns(ready, "payhip"), "the rest carries on"
    assert "the marketplace said no" in [x["text"] for x in cc.marketplaces(ready.conn, ready.cfg)["log"]]
    assert "Your turn for Amazon KDP" in do(ready, "approve", id=ready.pid, marketplace="kdp") and turns(ready, "kdp")[0]["do"] == "upload"


def test_the_name_on_the_covers_is_set_in_the_window(ready, monkeypatch):
    do(ready, "decide", id=ready.pid, marketplaces=["kdp"])
    card = lambda: next(c for c in cc.marketplaces(ready.conn, ready.cfg)["cards"] if c["key"] == "kdp")  # noqa: E731
    assert (card()["author"], card()["author_chosen"]) == ("YieldFlow Printables", False)
    path = ready.cfg.home / "config.toml"
    before = path.read_text()
    for bad in ("", "R", "2026", "<b>Roy</b>", "x" * 61):
        with pytest.raises(cc.ActionError, match="letters"):
            do(ready, "author", name=bad)
    assert path.read_text() == before
    said = do(ready, "author", name="  Test   O'Neill ")
    assert "say Test O'Neill on the cover" in said and "already on Amazon" not in said
    assert path.read_text() == before.replace('author = ""', 'author = "Test O\'Neill"'), "every other line is untouched"
    assert config.load(ready.cfg.home).kdp_author == ready.cfg.kdp_author == card()["author"] == "Test O'Neill"
    sheet = ready.cfg.queue_dir / ready.pid / "PUBLISH-ON-AMAZON-KDP.md"
    assert "Test O'Neill" in sheet.read_text() and {f["label"]: f["value"] for f in turns(ready, "kdp")[0]["fields"]}["Author"] == "Test O'Neill"

    # While a run is busy the files can't be made again, so the old ones aren't handed out either.
    monkeypatch.setattr(cc.shutil, "which", lambda cmd: None)
    with pipeline.single_instance(ready.cfg.lock_path):
        assert "made again within the hour" in do(ready, "author", name="Second Name")
        with pytest.raises(cc.ActionError, match="making these files again"):
            do(ready, "open_folder", id=ready.pid, marketplace="kdp")
    assert do(ready, "open_folder", id=ready.pid, marketplace="kdp").endswith("amazon-kdp") and "Second Name" in sheet.read_text()
    do(ready, "submitted", id=ready.pid, marketplace="kdp")
    assert "already on Amazon keeps the name" in do(ready, "author", name="Third Name")


def test_a_price_change_on_a_hand_made_listing_asks_the_owner_once(ready):
    do(ready, "decide", id=ready.pid, marketplaces=["payhip"])
    do(ready, "record_link", id=ready.pid, marketplace="payhip", url="https://payhip.com/b/AbC1")
    do(ready, "reprice", id=ready.pid, price="5.50")
    (turn,) = turns(ready, "payhip")
    assert turn["do"] == "changed" and turn["fields"] == [{"label": "Price", "value": "5.50"}], "only what is different"
    assert "up to date" in do(ready, "changed", id=ready.pid, marketplace="payhip") and turns(ready, "payhip") == []
    assert "already up to date" in do(ready, "changed", id=ready.pid, marketplace="payhip")


def test_confirming_a_marketplace_rule(ready):
    assert "Noted" in do(ready, "confirm_rule", marketplace="gumroad", key="risk_review", yes=True)
    assert "Taken back" in do(ready, "confirm_rule", marketplace="gumroad", key="risk_review", yes=False)
    with pytest.raises(ValueError):
        do(ready, "confirm_rule", marketplace="gumroad", key="balance", yes=True)


def test_a_product_stays_in_the_window_while_its_price_changes(ready):
    sheet = ready.cfg.queue_dir / ready.pid / "PUBLISH-ON-PAYHIP.md"
    do(ready, "reprice", id=ready.pid, price="6.50")
    assert "6.50" in sheet.read_text() and cc.review(ready.conn, ready.cfg)[0]["listings"], "the listing folder is up to date at once"
    with pipeline.single_instance(ready.cfg.lock_path):                       # a run is busy, so the folder has to wait
        do(ready, "comps", id=ready.pid, prices="9 9 9")
        do(ready, "reprice", id=ready.pid, price="7.50")
        assert "6.50" in sheet.read_text() and cc.review(ready.conn, ready.cfg)[0]["listings"] and grid(ready)["payhip"]
    pipeline.refresh_listing(ready.conn, ready.cfg, ready.pid)
    assert "7.50" in sheet.read_text()


# ------------------------------------------------------------------ sales

def test_costs_suggestions_and_fetching(conn, cfg):
    pid = finished(conn, price=5.0)
    on_sale(conn, pid, "payhip", days=70)
    sales_import.import_report(conn, cfg, "customers.csv", payhip())              # no sale in it
    improve.run(conn, cfg)
    ids = {s["kind"]: s["id"] for s in improve.open_suggestions(conn)}
    assert "try_price" in ids
    assert "price is" in cc.act(conn, cfg, {"action": "suggestion", "suggestion_id": ids["try_price"], "accept": True})
    assert conn.execute("SELECT price FROM products").fetchone()[0] < 5.0
    with pytest.raises(ValueError, match="no longer open"):
        cc.act(conn, cfg, {"action": "suggestion", "suggestion_id": ids["try_price"], "accept": True})
    with pytest.raises(cc.ActionError):
        cc.act(conn, cfg, {"action": "suggestion", "suggestion_id": "x"})
    assert "Saved: 4.50 USD" in cc.act(conn, cfg, {"action": "add_cost", "amount": "4.50", "note": "Proof copy"})
    for bad in ({"amount": "-1", "note": "x"}, {"amount": "1", "note": "x", "currency": "dollars"}):
        with pytest.raises(cc.ActionError):
            cc.act(conn, cfg, {"action": "add_cost", **bad})
    cfg.secrets["gumroad"] = {"access_token": TOKEN}
    on_sale(conn, pid, "gumroad", key="g1")

    class Down:
        def sales(self):
            raise OSError("no route to host")

    with pytest.raises(cc.ActionError, match="Couldn't fetch sales. Gumroad"):
        cc.act(conn, cfg, {"action": "sync_sales"}, {"gumroad_client": lambda t: Down()})
    fake = FakeGumroad(sales=[{"id": "s1", "product_id": "g1", "price": 399, "gumroad_fee": 90, "created_at": "2026-12-20T10:00:00Z"}])
    assert "Gumroad: 1 transaction(s) read" in cc.act(conn, cfg, {"action": "sync_sales"}, {"gumroad_client": lambda t: fake})


def test_amazons_monthly_report_is_asked_for_and_one_press_settles_it(conn, cfg):
    on_sale(conn, finished(conn, title="Moving House Planner"), "kdp", days=80)
    (need,) = [n for n in monitor.snapshot(conn, cfg)["needs_you"] if "sales report" in n["what"]]
    page = (Path(cc.__file__).parent / "control_center_page.html").read_text()
    goto = re.findall(r'\["([^"]+)","(\w+)"\]', page.split("const GOTO=")[1].split("\n")[0])
    assert next(tab for start, tab in goto if need["command"].startswith(start)) == "sales", "its button opens the Sales tab"
    s = cc.sales(conn, cfg)
    assert [(m["name"], m["rows"], m["source"]) for m in s["marketplaces"]] == [("Amazon KDP", [], "not known: no report imported yet")]
    assert s["no_sales"][0]["not_known"] == ["Amazon KDP"] and s["no_sales"][0]["none_on"] == []
    with pytest.raises(ValueError, match="Choose the month"):
        cc.act(conn, cfg, {"action": "nothing_sold", "month": ""})
    assert s["missing"] and all(m["text"] in need["what"] for m in (s["missing"][0], s["missing"][-1]))
    for m in s["missing"]:
        assert f"nothing sold on Amazon in {m['text']}" in cc.act(conn, cfg, {"action": "nothing_sold", "month": m["month"]})
    assert not [n for n in monitor.snapshot(conn, cfg)["needs_you"] if "sales report" in n["what"]]
    s = cc.sales(conn, cfg)
    assert s["missing"] == [] and "month by month" in s["marketplaces"][0]["source"]
    assert s["no_sales"][0]["not_known"] == [] and "you said nothing sold on Amazon KDP in" in s["imports"][0]["text"]


def test_the_sales_page_says_what_is_live_and_what_is_imported(conn, cfg):
    pid = finished(conn, title="Moving House Planner")
    cfg.secrets["gumroad"] = {"access_token": TOKEN}
    sold(conn, pid, cents=1000, fee=209)
    sales_import.import_report(conn, cfg, "kdp.xlsx", kdp([kdp_row("Moving House Planner")]))
    s = cc.sales(conn, cfg)
    by = {m["name"]: m for m in s["marketplaces"]}
    assert (by["Gumroad"]["how"], by["Amazon KDP"]["how"]) == ("automatic", "imported") and "not live" in by["Amazon KDP"]["source"]
    (usd,) = s["currencies"]
    assert usd["net"] == "14.21" and usd["gross"] == "29.98" and usd["royalties"] == "6.30"
    assert [x["label"] for x in usd["lines"] if x.get("sum")] == ["Net revenue", "Estimated profit before tax"], "two different lines"


# ------------------------------------------------------------- the server

@pytest.fixture
def server(cfg, conn):
    (cfg.home / "secrets.toml").write_text(f'[gumroad]\naccess_token = "{TOKEN}"\n[store]\nadmin_token = "ADMIN-{TOKEN}"\n')
    cfg = config.load(cfg.home)
    srv = cc.make_server(cfg, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, cfg
    srv.shutdown()
    srv.server_close()


def test_importing_a_report_through_the_window(server, conn):
    srv, cfg = server
    port = srv.server_address[1]
    finished(conn, title="Moving House Checklist")
    data = payhip({"Items in Cart": "Moving House Checklist"})
    good = {cc.TOKEN_HEADER: srv.token, "Content-Type": "application/octet-stream", "X-File-Name": urllib.parse.quote("Käufe December.csv")}
    count = lambda: conn.execute("SELECT COUNT(*) FROM marketplace_sales").fetchone()[0]  # noqa: E731

    assert _req(port, "POST", "/api/import", data, {k: v for k, v in good.items() if k != cc.TOKEN_HEADER})[0] == 403
    assert _req(port, "POST", "/api/import", data, {**good, "Origin": "https://evil.example"})[0] == 403
    assert _req(port, "POST", "/api/import", data, {**good, "Content-Type": "text/csv"})[0] == 415
    assert _req(port, "POST", "/api/import", b"", {**good, "Content-Length": str(sales_import.MAX_BYTES + 1)})[0] == 413
    assert count() == 0

    status, body, _ = _req(port, "POST", "/api/import", data, good)
    assert status == 200 and json.loads(body)["ok"] and "1 new row(s)" in json.loads(body)["message"] and count() == 1
    status, body, _ = _req(port, "POST", "/api/import", b"Day,Weather\n1,Rain\n", good)
    assert not json.loads(body)["ok"] and "doesn't recognise" in json.loads(body)["message"]
    assert conn.execute("SELECT file_name FROM sales_imports").fetchone()[0] == "Käufe December.csv"


def test_no_page_ever_carries_a_secret(server, conn):
    srv, cfg = server
    port, auth = srv.server_address[1], {cc.TOKEN_HEADER: srv.token}
    pid = finished(conn)
    on_sale(conn, pid)
    with conn:      # even if a marketplace echoes the token back in an error
        conn.execute("UPDATE listings SET state = 'failed', last_error = 'Gumroad refused the access token'")
    for path in ("/", "/api/overview", "/api/products", "/api/marketplaces", "/api/sales"):
        status, body, _ = _req(port, "GET", path, headers=auth)
        assert status == 200 and TOKEN.encode() not in body, path
        if path != "/":
            assert _req(port, "GET", path)[0] == 403, path
