"""The owner's acceptance test (brief of 2026-12-28), from idea to net earnings, on YieldFlow's real job queue.

"Can YIELDFLOW create an original digital product, perform quality checks, prepare its marketplace listings,
publish it after owner approval, make use of legitimate organic marketplace discovery, monitor resulting sales
and calculate net earnings, without the owner personally finding customers or conducting advertising?"

Everything outside YieldFlow is a TEST FIXTURE: the research pages, the AI's text, Gumroad, the sales and
Amazon's report. This shows that the parts work together. It does not show that anyone will buy.
"""
from __future__ import annotations

import copy
import json

import test_research_engine as research
from conftest import GOOD_CONTENT, FakeLLM
from test_finance import kdp, kdp_row
from test_more_marketplaces import FakeGumroad, G

from yieldflow import autopilot, control, finance, improve, sales_import
from yieldflow import control_center as cc
from yieldflow.publishing import catalogue, distribution, eligibility
from yieldflow.research import engine

PID = "gardening-checklist"


def written_by_ai():
    c = copy.deepcopy(GOOD_CONTENT)
    c["title"] = "Vegetable Garden Checklist: A Year of Growing"
    c["subtitle"] = "From planning the beds to putting them to rest"
    c["sections"] = [{"heading": h, "items": [f"{h}: {t}" for t in ("walk the beds and note what changed", "check the tools and clean them",
                      "write down what is growing where", "look for pests under the leaves", "water early in the morning", "list what to buy")]}
                     for h in ("Winter planning", "Spring planting", "Summer care", "Autumn harvest")]
    c["listing"] = {"description": "A printable garden checklist that follows the growing year. Each part lists practical jobs in the order they come up, "
                                   "so nothing gets forgotten between planning the beds and clearing them. Print it and tick jobs off as you go.",
                    "bullet_points": ["Four parts, one for each season", "24 tick-box jobs", "Notes page"], "tags": ["vegetable garden", "garden planner", "checklist"]}
    c["promo"] = {"short_post": "A garden year in one checklist.", "pin_title": "Garden checklist", "pin_description": "A printable checklist for the garden year."}
    return c


def test_from_an_idea_to_net_earnings_without_any_marketing(home, monkeypatch):
    monkeypatch.setattr(control, "systemctl", lambda *a: False)
    cfg, conn = research.setup(home, monkeypatch, {PID})
    cfg.secrets["gumroad"] = {"access_token": "TEST-TOKEN-0123456789"}
    gum = FakeGumroad()
    ctx = autopilot.Ctx(cfg, FakeLLM([written_by_ai()]), log=lambda *a: None, extra={"marketplaces": G(gum), "gumroad": gum})
    kinds = set()

    def next_pass():
        with conn:
            conn.execute("DELETE FROM jobs")           # the next timer tick, with everything due again
        out = autopilot.run(conn, ctx)
        kinds.update(r["job"].removeprefix("periodic:") for r in out["ran"])
        assert out["failed"] == [], out
        return out

    # Research finds a topic with real signals and starts it.
    out = engine.run_research(conn, cfg, research.FixtureHttp(views={"Gardening": (3000, 2800, False)}), research.TODAY)
    assert out["advanced"] == [PID]

    # The next pass creates the product and checks it. Nothing leaves the laptop.
    next_pass()
    p = conn.execute("SELECT * FROM products WHERE id = ?", (PID,)).fetchone()
    checks = json.loads(p["qa_report_json"])["checks"]
    assert p["stage"] == "awaiting_publish" and len(checks) > 15 and all(c["ok"] for c in checks)
    assert gum.log == [], "nothing goes out before the owner has said yes"

    # Its listings are written with the words people search for.
    for mp in ("gumroad", "kdp"):
        d = catalogue.details(conn, cfg, PID, mp)
        assert "garden" in d["title"].lower() and any("garden" in t for t in d["tags"]) and d["category"]

    # The owner reviews it once and ticks two marketplaces.
    (item,) = cc.review(conn, cfg)
    assert item["new"] and item["price"] == p["price"]
    cc.act(conn, cfg, {"action": "decide", "id": PID, "marketplaces": ["kdp", "gumroad"]})

    # Gumroad needs nothing more from the owner: draft, files, category, on sale, confirmed.
    next_pass()
    (live,) = gum.product_list
    assert live["published"] and live["price"] == round(p["price"] * 100) and live["category"]
    assert gum.kinds().count("create") == 1 and gum.kinds().count("upload") >= 2
    status = lambda mp: next(x for x in cc.marketplaces(conn, cfg)["products"] if x["id"] == PID)["cells"][mp]["status"]  # noqa: E731
    assert status("gumroad")["key"] in ("published", "awaiting_eligibility")

    # Amazon needs one upload by hand; everything for it is ready.
    (turn,) = cc.marketplaces(conn, cfg)["your_turn"]
    assert turn["marketplace"] == "kdp" and turn["do"] == "upload"
    assert (cfg.queue_dir / PID / "amazon-kdp" / f"{PID}-interior.pdf").is_file()
    cc.act(conn, cfg, {"action": "submitted", "id": PID, "marketplace": "kdp"})
    cc.act(conn, cfg, {"action": "record_link", "id": PID, "marketplace": "kdp", "url": "https://www.amazon.com/dp/B0TESTBOOK"})
    (turn,) = cc.marketplaces(conn, cfg)["your_turn"]
    assert turn["do"] == "inside" and (cfg.queue_dir / PID / "amazon-kdp" / "inside-1.jpg").is_file(), "once: free pictures of the real pages"
    cc.act(conn, cfg, {"action": "confirm_rule", "id": PID, "marketplace": "kdp", "key": "inside_shown", "yes": True})
    assert cc.marketplaces(conn, cfg)["your_turn"] == []

    # Discovery: open on Amazon without a first sale, and an honest "not yet" for Gumroad.
    found = eligibility.Discovery(conn, cfg)
    assert found.open_for("kdp", PID) and not found.open_for("gumroad", PID)
    assert "$100.00" in found.waiting(PID, "gumroad")

    # Sales come in: one read from Gumroad, two in Amazon's monthly report.
    price = live["price"]
    gum.sale_list = [{"id": "s1", "product_id": live["id"], "price": price, "gumroad_fee": 150, "created_at": "2026-12-20T10:00:00Z"}]
    next_pass()
    book = catalogue.details(conn, cfg, PID, "kdp")
    msg = sales_import.import_report(conn, cfg, "Royalties.xlsx", kdp([kdp_row(book["title"], 2, 0, 6.30, **{"ASIN/ISBN": "B0TESTBOOK"})]))["message"]
    assert "1 new row(s)" in msg

    # Net earnings, after every fee, with revenue and profit kept apart.
    rep = finance.report(conn, cfg)
    usd = rep["currencies"]["USD"]
    assert usd["units"] == 3 and usd["gross"] == price + 1998
    assert usd["net"] == (price - 150) + 630 == usd["gross"] - usd["refunded"] - usd["fees"]
    assert usd["profit"] == usd["net"] - usd["estimated_fees"] - usd["costs"]
    how = {r["marketplace"]: r["source"] for r in rep["recent"]}
    assert how == {"gumroad": "automatic", "kdp": "imported"}

    # What sold is what the next products are chosen by.
    assert improve.family_results(conn, cfg)["garden"]["units"] == 3

    # Nobody advertised anything: no post, no message, and those jobs were never even queued.
    assert conn.execute("SELECT COUNT(*) FROM marketing_posts").fetchone()[0] == 0
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'promotions'").fetchone(), "the table is made by the first hand-posted promotion"
    assert not kinds & {"marketing", "promotions", "metricool_export"} and {"produce", "publish", "gumroad_sales", "improve"} <= kinds
    assert not (cfg.marketing_enabled or cfg.marketing_daily_pin or cfg.marketing_manual_promotions)
    assert distribution.enabled(conn, cfg)[0] == "kdp", "the marketplace that can bring the first buyer comes first"
    conn.close()
