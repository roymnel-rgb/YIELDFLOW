"""Research scoring by proof that people pay, prices from real observations,
and suggestions from real sales. All sales and products here are TEST DATA."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from conftest import finished, gumroad_known, on_sale, sold, write_brief
from test_finance import load, payhip

from yieldflow import autopilot, improve, pipeline, sales_import
from yieldflow.publishing import catalogue, distribution
from yieldflow.research import engine, market
from yieldflow.research.evaluate import LEVELS, RANK, evaluate
from yieldflow.research.sources import Evidence

SEEN = date(2026, 12, 28)          # when the bundled searches were made


def opp(title, query=None):
    return {"title": title, "query": query or title, "problem": "x", "product_type": "printable_checklist"}


def interest(views=150, books=300, threads=20):
    """TEST DATA: what the interest sources might return."""
    return [Evidence("Wikimedia Pageviews", "observed", "daily_views_60d", views, f"{views} a day.", "https://example.test", "t"),
            Evidence("Wikimedia Pageviews", "observed", "momentum", 1.0, "flat"),
            Evidence("Wikimedia Pageviews", "observed", "seasonality", 1.1, "1.1x"),
            Evidence("Open Library", "observed", "books_found", books, f"{books:,} books."),
            Evidence("Hacker News", "observed", "forum_threads_12m", threads, f"{threads} threads.")]


def points(ev, name):
    return next(f for f in ev.factors if f.name.startswith(name))


# ------------------------------------------------------------ what was seen

def test_bundled_observations_are_real_dated_and_copied_once(conn):
    n = market.sync(conn)
    assert n > 50 and market.sync(conn) == 0
    for r in conn.execute("SELECT * FROM market_observations"):
        assert r["title"].strip() and r["price_cents"] >= 0 and r["url"].startswith("https://") and "?" not in r["url"]
        assert date.fromisoformat(r["observed_at"]) <= date.today() and r["ratings"] is None and r["shown"] > 0
        assert r["marketplace"] in market.MARKETS


def test_look_prefers_the_same_topic_then_the_same_shelf(cfg, conn):
    market.sync(conn)
    m = market.look(conn, cfg, opp("Moving house checklist: from 8 weeks before to the first week in the new home"), SEEN)
    assert (m.scope, m.paid, m.free, m.median) == ("topic", 4, 0, 33.0) and m.seen == "2026-12-28"
    hike = market.look(conn, cfg, opp("Day hike preparation checklist"), SEEN)
    assert hike.scope == "shelf" and hike.similar == 6            # camping products: same shelf, not the same thing
    # Shares two words with "home maintenance" but belongs in the garden.
    compost = market.look(conn, cfg, opp("Home composting setup and maintenance checklist"), SEEN)
    assert compost.scope == "shelf" and compost.topic == "garden"
    nothing = market.look(conn, cfg, opp("Starting volunteering checklist"), SEEN)
    assert nothing.scope == "none" and market.evidence(nothing, cfg) == [] and "Nobody has looked" in market.describe(nothing, "USD")


def test_a_year_old_search_no_longer_counts(cfg, conn):
    market.sync(conn)
    assert market.look(conn, cfg, opp("Camping trip checklist"), SEEN + timedelta(days=364)).similar == 6
    assert market.look(conn, cfg, opp("Camping trip checklist"), SEEN + timedelta(days=400)).scope == "none"


def test_a_newer_search_replaces_the_older_one(cfg, conn):
    market.sync(conn)
    with conn:
        conn.execute("INSERT INTO market_observations (topic, marketplace, title, price_cents, currency, url, source, shown, observed_at)"
                     " VALUES ('camping', 'gumroad', 'New one', 900, 'USD', 'https://example.test', 'test', 10, '2027-02-01')")
    m = market.look(conn, cfg, opp("Camping trip checklist"), date(2027, 2, 2))
    assert m.similar == 1 and m.prices == [9.0]


def test_owner_observations(cfg, conn):
    market.observe(conn, cfg, "Beekeeping", "kdp", "The Beekeeper's  Log", 12.99, ratings=840, url="https://www.amazon.com/dp/TEST")
    market.observe(conn, cfg, "beekeeping", "kdp", "The Beekeeper's Log", 11.99, ratings=850)     # typed again the same day: corrected
    m = market.look(conn, cfg, opp("Beekeeping checklist"))
    assert m.similar == 1 and m.ratings == 850 and m.prices == [11.99] and m.where == ["Amazon"]
    assert "850 buyer rating(s)" in market.describe(m, "USD")
    for bad in (("", "kdp", "x", 1), ("bees", "etsy", "x", 1), ("bees", "kdp", "", 1), ("bees", "kdp", "x", -1)):
        with pytest.raises(ValueError):
            market.observe(conn, cfg, *bad)
    with pytest.raises(ValueError):
        market.observe(conn, cfg, "bees", "kdp", "x", 1, url="javascript:alert(1)")


# ------------------------------------------------------------------ scoring

def test_interest_is_never_proof_that_people_pay(cfg):
    huge = evaluate(opp("Volunteering checklist"), interest(views=90_000, books=1_900, threads=5_000), [], cfg)
    pay = points(huge, "People pay")
    assert pay.points == 0 and pay.basis == "no data" and huge.level == "interest"
    assert huge.assessments["Does anyone pay for this?"]["value"] == "Interest only: nothing shows that people pay."
    # books, borrowing and forum threads can't add up to a buying signal either
    assert "not proof" in points(huge, "Demand").explanation
    more = evaluate(opp("Volunteering checklist"), interest(views=90_000, books=1_900, threads=0), [], cfg)
    assert more.score == huge.score


def test_interest_alone_needs_to_be_very_strong_to_qualify(cfg, conn):
    market.sync(conn)
    usual = interest(views=150)
    assert evaluate(opp("House viewing checklist"), usual, [], cfg).status == "evaluated"
    sellers = evaluate(opp("Moving house checklist"), usual, [], cfg, market.look(conn, cfg, opp("Moving house checklist"), SEEN))
    assert sellers.status == "qualified" and sellers.level == "asking"
    assert points(sellers, "People pay").points == 8               # sellers asking a price earn 8 of 20 at most


def test_buyer_ratings_count_more_than_asking_prices(cfg, conn):
    for i in range(4):
        market.observe(conn, cfg, "beekeeping", "kdp", f"Log {i}", 9.99)
    asking = evaluate(opp("Beekeeping checklist"), interest(), [], cfg, market.look(conn, cfg, opp("Beekeeping checklist")))
    market.observe(conn, cfg, "beekeeping", "kdp", "Log 0", 9.99, ratings=400)
    rated = evaluate(opp("Beekeeping checklist"), interest(), [], cfg, market.look(conn, cfg, opp("Beekeeping checklist")))
    assert asking.level == "asking" and rated.level == "buyers"
    assert points(rated, "People pay").points > 15 > points(asking, "People pay").points == 8
    assert rated.score > asking.score


def test_evidence_from_the_same_shelf_counts_half(cfg, conn):
    market.sync(conn)
    hike = evaluate(opp("Day hike checklist"), interest(), [], cfg, market.look(conn, cfg, opp("Day hike checklist"), SEEN))
    assert points(hike, "People pay").points == 4 and points(hike, "Room").basis == "estimate"


def test_free_rivals_leave_less_room(cfg):
    paid = evaluate(opp("Camping checklist"), interest(), [], cfg, market.Market(scope="topic", shelf="outdoors", paid=4, free=0, prices=[9.0] * 4))
    free = evaluate(opp("Camping checklist"), interest(), [], cfg, market.Market(scope="topic", shelf="outdoors", paid=1, free=3, prices=[9.0]))
    assert points(paid, "Room").points - points(free, "Room").points >= 4


def test_own_sales_raise_and_silence_lowers_the_score(cfg):
    idea = opp("Day hike checklist")
    neutral = evaluate(idea, interest(), [], cfg, None, None)
    sells = evaluate(idea, interest(), [], cfg, None, {"products": 1, "days": 40, "units": 6})
    silent = evaluate(idea, interest(), [], cfg, None, {"products": 2, "days": 240, "units": 0})
    early = evaluate(idea, interest(), [], cfg, None, {"products": 1, "days": 20, "units": 0})
    assert sells.level == "own_sales" and sells.score > neutral.score == early.score > silent.score
    assert "without a sale" in points(silent, "Your own sales").explanation
    assert set(RANK) == set(LEVELS)


def test_every_factor_explains_itself_and_adds_up(cfg):
    ev = evaluate(opp("Day hike checklist"), interest(), [], cfg)
    assert sum(f.max_points for f in ev.factors) == 100
    assert abs(sum(f.points for f in ev.factors) - ev.score) < 0.01
    assert all(f.explanation and f.basis in ("observed", "estimate", "no data") for f in ev.factors)


# ------------------------------------------------------ results of a shelf

def test_family_results_use_real_sales_only(cfg, conn):
    finished(conn, "camp", "Camping trip checklist")
    finished(conn, "hike", "Day hike checklist")
    finished(conn, "clean", "Cleaning routine checklist")
    on_sale(conn, "camp", "gumroad", days=50)
    on_sale(conn, "camp", "kdp", days=80)
    on_sale(conn, "hike", "gumroad", days=20)
    on_sale(conn, "clean", "store", days=300)                      # the test store: nobody can pay there
    sold(conn, "camp", units=2)
    sold(conn, "camp", env="sandbox", units=50)                    # test money
    sold(conn, "hike", status="refunded", refunded=399)
    assert improve.family_results(conn, cfg) == {"outdoors": {"products": 2, "days": 0, "units": 2}}    # Gumroad's sales aren't known yet
    gumroad_known(conn, cfg)
    assert improve.family_results(conn, cfg) == {"outdoors": {"products": 2, "days": 20, "units": 2}}   # only days without a sale


def idea(conn, oid, title, score, level="asking", status="qualified"):
    """TEST DATA: a researched idea."""
    ev = {"level": level, "factors": [{"name": "Evergreen (sells all year)", "points": 15}]}
    with conn:
        conn.execute("INSERT INTO opportunities (id, dedupe_key, title, query, article, problem, audience, problem_basis, product_type, origin, status,"
                     " score, confidence, evaluation_json, first_seen) VALUES (?, ?, ?, ?, ?, 'p', 'a', 'curated', 'printable_checklist', 'seed', ?, ?,"
                     " 'high', ?, 't')", (oid, oid, title, title, oid, status, score, json.dumps(ev)))
    return oid


def test_best_proven_ideas_are_made_first(cfg, conn):
    cfg.max_new_products_per_week = 2
    idea(conn, "a", "Garden checklist", 95, "interest")
    idea(conn, "b", "Camping checklist", 61, "own_sales")
    idea(conn, "c", "Wedding checklist", 70, "buyers")
    assert engine.advance(conn, cfg) == ["b", "c"]
    assert engine.start(conn, cfg, "b") is False                   # never twice
    assert 'id = "b"' in (cfg.briefs_dir / "b.toml").read_text()


def test_no_new_products_while_many_wait_for_approval(cfg, conn):
    cfg.max_waiting_approval = 2
    idea(conn, "a", "Garden checklist", 95)
    finished(conn, "p1")
    finished(conn, "p2")
    assert engine.advance(conn, cfg) == []
    assert conn.execute("SELECT COUNT(*) FROM events WHERE kind = 'research_waiting'").fetchone()[0] == 1
    on_sale(conn, "p1", "kdp")                                     # one of them is decided
    assert engine.advance(conn, cfg) == ["a"]


# ------------------------------------------------------------------- prices

def test_new_products_are_priced_from_real_asking_prices(cfg, conn):
    write_brief(cfg, "moving")
    brief = cfg.briefs_dir / "moving.toml"
    brief.write_text(brief.read_text().replace('price = 4.0\nprice_source = "test fixture"\n', ""))
    pipeline.ingest_briefs(conn, cfg)
    assert conn.execute("SELECT price_source FROM products").fetchone()[0].startswith("fallback")     # nothing seen yet
    market.sync(conn)
    d = pipeline.reprice(conn, cfg, "moving")
    assert d.case == "competitors" and d.price == cfg.max_price and "4 competitor prices" in d.detail
    d = pipeline.add_competitor_prices(conn, cfg, "moving", [5.0, 6.0, 7.0], "owner")
    assert "3 competitor prices" in d.detail and d.price < 5                                      # the owner's own figures win


# -------------------------------------------------------------- suggestions

def kinds(conn):
    return [(s["kind"], s["product_id"]) for s in improve.open_suggestions(conn)]


@pytest.fixture
def quiet(conn, cfg):
    """One product with its planner, so only the sales rules speak. Gumroad's sales are known."""
    gumroad_known(conn, cfg)
    return finished(conn, "camp", "Camping trip checklist", price=3.99, source="override: test")


def book_on_sale(conn, pid, known):
    """A paperback on Amazon with every report imported: its sales are known for this many days, up to the end of last month."""
    today = datetime.now(timezone.utc)
    on_sale(conn, pid, "kdp", days=today.day + known)
    month = (today - timedelta(days=today.day + known)).replace(day=1)
    while month.strftime("%Y-%m") < today.strftime("%Y-%m"):
        sales_import.nothing_sold(conn, month.strftime("%Y-%m"))
        month = (month + timedelta(days=32)).replace(day=1)


@pytest.fixture(autouse=True)
def planners_exist(monkeypatch, request):
    if "add_planner" not in request.node.name:
        monkeypatch.setattr(pipeline, "without_planner", lambda conn, cfg: [])


def test_suggestions_follow_days_without_a_sale(cfg, conn, quiet):
    idea(conn, "garden", "Garden checklist", 80)
    on_sale(conn, quiet, days=10)
    assert improve.run(conn, cfg) == {"new": 0, "withdrawn": 0}
    on_sale(conn, quiet, days=35)
    improve.run(conn, cfg)
    assert kinds(conn) == [("refresh_listing", quiet)]
    on_sale(conn, quiet, days=65)
    improve.run(conn, cfg)
    assert kinds(conn) == [("refresh_listing", quiet), ("try_price", quiet)]
    on_sale(conn, quiet, days=130)
    improve.run(conn, cfg)
    assert kinds(conn) == [("refresh_listing", quiet), ("try_price", quiet), ("replace", quiet)]
    assert improve.run(conn, cfg)["new"] == 0                       # said once
    sold(conn, quiet)                                               # a sale: none of it applies any more
    assert improve.run(conn, cfg) == {"new": 0, "withdrawn": 3} and kinds(conn) == []


def test_nothing_changes_until_accepted_and_then_it_does(cfg, conn, quiet):
    on_sale(conn, quiet, days=65)
    before = catalogue.details(conn, cfg, quiet, "gumroad")
    with conn:
        catalogue.mark_pushed(conn, quiet, "gumroad", before)       # what Gumroad shows now
    improve.run(conn, cfg)
    assert catalogue.details(conn, cfg, quiet, "gumroad") == before
    wording, price = improve.open_suggestions(conn)
    assert "next run" in improve.accept(conn, cfg, wording["id"])
    after = catalogue.details(conn, cfg, quiet, "gumroad")
    assert after["title"] != before["title"] and set(after["tags"]) - set(before["tags"])
    assert {c[0] for c in catalogue.pending_changes(conn, cfg, quiet, "gumroad")} == {"title", "tags"}
    assert "2.99" in improve.accept(conn, cfg, price["id"])
    assert conn.execute("SELECT price FROM products").fetchone()[0] == 2.99
    with pytest.raises(ValueError, match="no longer open"):
        improve.accept(conn, cfg, wording["id"])                    # not twice


def test_a_dismissed_suggestion_stays_away(cfg, conn, quiet):
    on_sale(conn, quiet, days=35)
    improve.run(conn, cfg)
    assert "won't come back" in improve.dismiss(conn, improve.open_suggestions(conn)[0]["id"])
    assert improve.run(conn, cfg)["new"] == 0
    later = datetime.now(timezone.utc) + timedelta(days=improve.NOT_AGAIN_DAYS + 1)
    improve.run(conn, cfg, today=later)
    assert ("refresh_listing", quiet) in kinds(conn)


def test_new_wording_for_a_by_hand_marketplace_asks_the_owner_to_copy_it(cfg, conn, quiet):
    (cfg.queue_dir / quiet).mkdir(parents=True)
    on_sale(conn, quiet, "payhip", days=40)
    with conn:
        catalogue.mark_pushed(conn, quiet, "payhip", catalogue.details(conn, cfg, quiet, "payhip"))
    assert improve.run(conn, cfg)["new"] == 0                       # nobody told YieldFlow about sales on Payhip
    load(conn, cfg, payhip())                                       # an export without a sale
    improve.run(conn, cfg)
    s = improve.open_suggestions(conn)[0]
    assert "yourself" in s["reason"] and "copy to Payhip" in improve.accept(conn, cfg, s["id"])
    row = conn.execute("SELECT * FROM listings WHERE marketplace = 'payhip'").fetchone()
    st = distribution.status(conn, cfg, row, distribution.situation(conn, cfg))
    assert (st["key"], st["do"]) == ("action", "changed") and "title and keyword list" in st["text"]


def test_books_get_new_keywords_but_never_a_new_title(cfg, conn, quiet, monkeypatch):
    from yieldflow.publishing import books, discovery

    d = {"title": "Camping Trip Checklist and Planner", "subtitle": "x", "tags": ["gift for campers and hikers"], "description": "d", "price": 9.99}
    monkeypatch.setattr(books, "build_details", lambda cfg, p, mp: dict(d))
    book_on_sale(conn, quiet, known=35)
    improve.run(conn, cfg)
    assert kinds(conn) == []                                        # books get twice as long
    book_on_sale(conn, quiet, known=61)
    improve.run(conn, cfg)
    row = conn.execute("SELECT payload_json FROM suggestions WHERE kind = 'refresh_listing'").fetchone()
    fields = json.loads(row[0])["fields"]
    assert set(fields) == {"tags"} and len(fields["tags"]) <= discovery.LIMITS["kdp"]["tags"]


def test_a_book_nobody_reported_on_is_never_called_unsold(cfg, conn, quiet):
    idea(conn, "garden", "Garden checklist", 80)
    on_sale(conn, quiet, "kdp", days=400)
    assert improve.run(conn, cfg)["new"] == 0
    on_sale(conn, quiet, "gumroad", days=130)                       # a price or a replacement would judge the book as well
    improve.run(conn, cfg)
    assert kinds(conn) == [("refresh_listing", quiet)]
    assert improve.family_results(conn, cfg)["outdoors"]["days"] == 0
    book_on_sale(conn, quiet, known=125)
    improve.run(conn, cfg)
    assert {k for k, _ in kinds(conn)} == {"refresh_listing", "try_price", "replace"}


def test_a_suggestion_says_which_sales_it_cannot_see(cfg, conn, quiet):
    on_sale(conn, quiet, "gumroad", days=65)
    on_sale(conn, quiet, "kofi", days=65)                           # Ko-fi has no sales report YieldFlow can read
    improve.run(conn, cfg)
    price = next(s for s in improve.open_suggestions(conn) if s["kind"] == "try_price")
    assert "65 days on sale without a sale (YieldFlow can't see your sales on Ko-fi)" in price["reason"]


def test_a_cheap_product_is_not_made_cheaper(cfg, conn, quiet):
    for i, p in enumerate((9.0, 12.0, 15.0)):
        market.observe(conn, cfg, "camping", "gumroad", f"Rival {i}", p)
    on_sale(conn, quiet, days=65)
    improve.run(conn, cfg)
    assert ("try_price", quiet) not in kinds(conn)                  # being cheap isn't what holds it back


def test_starting_price_is_questioned_once_rival_prices_are_known(cfg, conn):
    pid = finished(conn, "camp", "Camping trip checklist", price=3.99)       # still at the fallback price
    for i, p in enumerate((9.0, 12.0, 15.0)):
        market.observe(conn, cfg, "camping", "gumroad", f"Rival {i}", p)
    improve.run(conn, cfg)
    s = improve.open_suggestions(conn)[0]
    assert s["kind"] == "try_price" and "8.99" in s["text"] and "not a sale" in s["reason"]
    improve.accept(conn, cfg, s["id"])
    row = conn.execute("SELECT price, stage FROM products WHERE id = ?", (pid,)).fetchone()
    assert row["price"] == 8.99 and row["stage"] == "qa_passed"              # its listings are written again on the next run


def test_best_sellers_get_a_sibling_and_a_higher_price(cfg, conn, quiet):
    idea(conn, "hike", "Day hike checklist", 70)
    idea(conn, "garden", "Garden checklist", 99)
    on_sale(conn, quiet, days=20)
    for _ in range(5):
        sold(conn, quiet, days=3)
    improve.run(conn, cfg)
    more, price = improve.open_suggestions(conn)
    assert more["kind"] == "make_more" and "Day hike" in more["text"]        # the same shelf, not the higher score
    assert price["kind"] == "try_price" and price["text"].startswith("Raise")
    assert "next run" in improve.accept(conn, cfg, more["id"])
    assert (cfg.briefs_dir / "hike.toml").exists() and not (cfg.briefs_dir / "garden.toml").exists()


def test_old_sales_do_not_raise_the_price(cfg, conn, quiet):
    on_sale(conn, quiet, days=300)
    for _ in range(9):
        sold(conn, quiet, days=200)
    improve.run(conn, cfg)
    assert ("try_price", quiet) not in kinds(conn)


def test_never_more_than_a_handful_at_a_time(cfg, conn):
    gumroad_known(conn, cfg)
    for i in range(9):
        on_sale(conn, finished(conn, f"p{i}", f"Topic {i} checklist", source="override: test"), days=35)
    improve.run(conn, cfg)
    assert len(kinds(conn)) == improve.MAX_OPEN


def test_the_test_store_does_not_count_as_being_on_sale(cfg, conn, quiet):
    on_sale(conn, quiet, "store", days=500)
    assert improve.run(conn, cfg)["new"] == 0


def test_add_planner_is_offered_only_for_products_already_shown(cfg, conn, monkeypatch):
    finished(conn, "old", "Camping trip checklist", source="override: test")
    improve.run(conn, cfg)
    assert kinds(conn) == []                                        # nobody approved it yet: upgraded without asking
    on_sale(conn, "old", days=1)
    improve.run(conn, cfg)
    s = improve.open_suggestions(conn)[0]
    assert s["kind"] == "add_planner"
    monkeypatch.setattr(pipeline, "add_planner", lambda conn, cfg, pid: False)
    with pytest.raises(ValueError, match="nothing was changed"):
        improve.accept(conn, cfg, s["id"])
    assert kinds(conn) == [("add_planner", "old")]                  # still open, so the owner can try again


def test_the_daily_job_runs_the_suggestions(cfg, conn, quiet):
    on_sale(conn, quiet, days=35)
    cfg.research_enabled = False
    assert "improve" in autopilot.HANDLERS and any(p.kind == "improve" and p.every_s == 86400 for p in autopilot.PERIODIC)
    assert autopilot.h_improve(conn, autopilot.Ctx(cfg, None), {})["new"] == 1
