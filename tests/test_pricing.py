"""Pricing tests. All prices here are TEST FIXTURES."""
import json

import pytest

from conftest import FakeLLM, write_brief
from yieldflow import pipeline, pricing


@pytest.mark.parametrize("x,expected", [(4.37, 3.99), (4.6, 4.49), (5.0, 4.99), (3.0, 2.99), (0.3, 0.49)])
def test_price_point_rounds_down(x, expected):
    assert pricing.price_point(x) == expected


def test_competitor_pricing_undercuts_cheaper_end():
    d = pricing.from_competitors([5.0, 6.0, 7.0, 8.0, 12.0], floor=2.99, ceiling=9.99)
    # lower quartile 6.00, 85% of median (7.00) = 5.95 -> target 5.95 -> 5.49
    assert d.price == 5.49 and d.case == "competitors" and "5 competitor prices" in d.detail


def test_competitor_pricing_respects_floor_and_needs_three_prices():
    assert pricing.from_competitors([2.0, 2.5, 3.0], floor=2.99, ceiling=9.99).price == 2.99
    assert pricing.from_competitors([5.0, 6.0], floor=2.99, ceiling=9.99) is None


def test_decision_precedence():
    args = dict(owner_default=0, fallback=3.99, floor=2.99, ceiling=9.99)
    assert pricing.decide(6.5, "owner", [5, 6, 7], **args).case == "override"
    assert pricing.decide(None, "", [5, 6, 7], **args).case == "competitors"
    assert pricing.decide(None, "", [], **{**args, "owner_default": 4.5}).case == "owner-default"
    d = pricing.decide(None, "", [], **args)
    assert d.case == "fallback" and d.price == 3.99 and "no competitor data" in d.detail


def test_net_after_fees():
    assert pricing.net_after_fees(4.99, 5.0, 3.49, 0.49) == 4.08


def test_comps_reprice_queued_product_and_refresh_listing(cfg, conn):
    (cfg.briefs_dir / "b.toml").write_text(
        'id = "no-price"\nproduct_type = "printable_checklist"\ntopic = "t topic"\naudience = "a"\n'
        '[[evidence]]\nsource = "test"\ndetail = "fixture"\n'
    )
    pipeline.run_once(conn, cfg, FakeLLM())
    row = conn.execute("SELECT price, price_source FROM products").fetchone()
    assert row["price"] == 3.99 and row["price_source"].startswith("fallback")

    d = pipeline.add_competitor_prices(conn, cfg, "no-price", [6.0, 7.0, 8.0], "owner-observed")
    assert d.case == "competitors" and d.price == 5.49
    pipeline.run_once(conn, cfg, FakeLLM())
    listing = json.loads((cfg.queue_dir / "no-price" / "listing.json").read_text())
    assert listing["price"] == 5.49 and listing["price_source"].startswith("competitors")
    assert "etsy.com/search" in listing["competitor_search"]["etsy"]

    # owner override wins and sticks, even when more comps arrive
    pipeline.reprice(conn, cfg, "no-price", 4.25, "owner override")
    d = pipeline.add_competitor_prices(conn, cfg, "no-price", [10.0, 11.0, 12.0], "owner-observed")
    assert d.case == "override" and d.price == 4.25


def test_comps_do_not_change_live_price(cfg, conn):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    pipeline.mark_published(conn, cfg, "moving-house", "https://payhip.com/b/AbC1")
    pipeline.add_competitor_prices(conn, cfg, "moving-house", [9.0, 9.5, 9.9], "owner-observed")
    assert conn.execute("SELECT price FROM products").fetchone()["price"] == 4.0
