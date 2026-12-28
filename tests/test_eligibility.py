"""Who can be found where: only the ledger, the publication records and the owner's own word count as evidence."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from conftest import finished, on_sale, sold

from yieldflow.publishing import capabilities as cap
from yieldflow.publishing import distribution, eligibility

DOC = Path(__file__).parents[1] / "docs" / "MARKETPLACE_CAPABILITY_MATRIX.md"


def rules(conn, cfg, mp):
    return {r["key"]: r for r in eligibility.report(conn, cfg)[mp]["rules"]}


# --------------------------------------------------------------- progress

def test_nothing_is_open_before_the_first_sale_except_the_bookshops(conn, cfg):
    pid = finished(conn)
    for mp in ("gumroad", "payhip", "kdp", "google_books", "store"):
        on_sale(conn, pid, mp)
    d = eligibility.Discovery(conn, cfg)
    assert {mp: d.open_for(mp, pid) for mp in ("kdp", "google_books", "gumroad", "payhip", "store")} == {
        "kdp": True, "google_books": True, "gumroad": False, "payhip": False, "store": None}
    assert d.waiting(pid, "kdp") is None and d.waiting(pid, "store") is None
    assert "Gumroad's Discover doesn't show it" in d.waiting(pid, "gumroad") and "$0.00 of $100.00" in d.waiting(pid, "gumroad")
    assert "Payhip's marketplace doesn't show it" in d.waiting(pid, "payhip") and "$0.00 of $50.00" in d.waiting(pid, "payhip")
    eligibility.confirm(conn, "kdp", "inside_shown", True, pid)
    assert eligibility.next_steps(conn, cfg) == [], "nothing for the owner to do yet"


def test_payhip_counts_what_buyers_paid_and_kept(conn, cfg):
    pid = finished(conn)
    on_sale(conn, pid, "payhip")
    for _ in range(12):
        sold(conn, pid, "payhip", cents=399, fee=40)
    sold(conn, pid, "payhip", cents=399, fee=40, status="refunded", refunded=399)
    sold(conn, pid, "payhip", cents=9900, fee=40, env="sandbox")
    sold(conn, pid, "payhip", cents=9900, fee=40, currency="EUR")
    r = rules(conn, cfg, "payhip")["sales"]
    assert r["state"] == "open" and r["progress"] == "$47.88 of $50.00" and 0.95 < r["share"] < 1
    sold(conn, pid, "payhip", cents=399, fee=40)
    assert rules(conn, cfg, "payhip")["sales"]["state"] == "done"
    todo = eligibility.next_steps(conn, cfg)
    assert len(todo) == 1 and "submit 1 product(s)" in todo[0]["what"]
    eligibility.confirm(conn, "payhip", "listed", True, pid)
    assert eligibility.next_steps(conn, cfg) == []


def test_gumroad_needs_a_balance_after_fees_a_review_and_a_sale_of_each_product(conn, cfg):
    a, b = finished(conn, "a", title="A"), finished(conn, "b", title="B")
    cfg.secrets["gumroad"] = {"access_token": "TEST-TOKEN-0123456789"}
    on_sale(conn, a)
    on_sale(conn, b)
    for _ in range(12):
        sold(conn, a, cents=999, fee=209)
    r = rules(conn, cfg, "gumroad")
    assert r["balance"]["state"] == "open" and r["balance"]["progress"] == "$94.80 of $100.00", "fees are taken off first"
    assert r["payout_set"]["state"] == "done", "a published product proves it"
    sold(conn, a, cents=999, fee=209)
    d = eligibility.Discovery(conn, cfg)
    assert rules(conn, cfg, "gumroad")["balance"]["state"] == "done"
    assert not d.open_for("gumroad", a), "the review and the ratings are still unknown"
    per = {p["id"]: {x["key"]: x["state"] for x in p["rules"]} for p in eligibility.report(conn, cfg)["gumroad"]["products"]}
    assert per["a"]["sale"] == "done" and per["b"]["sale"] == "open"
    assert "ratings switched on for 1 product(s)" in eligibility.next_steps(conn, cfg)[0]["what"], "only the one that has sold"


def test_only_the_owner_can_vouch_for_what_no_api_reports_and_can_take_it_back(conn, cfg):
    pid = finished(conn)
    r = rules(conn, cfg, "gumroad")["risk_review"]
    assert r["state"] == "unknown" and r["source"] == "only you can see this" and r["confirm"]
    assert eligibility.confirm(conn, "gumroad", "risk_review", True).startswith("Noted")
    assert rules(conn, cfg, "gumroad")["risk_review"]["source"].startswith("you confirmed it on 20")
    eligibility.confirm(conn, "gumroad", "risk_review", False)
    assert rules(conn, cfg, "gumroad")["risk_review"]["state"] == "unknown"
    for bad in (("gumroad", "balance"), ("payhip", "sales"), ("amazon", "x")):
        with pytest.raises(ValueError):
            eligibility.confirm(conn, *bad, True)            # money is counted, never confirmed
    with pytest.raises(KeyError):
        eligibility.confirm(conn, "gumroad", "ratings_on", True, "ghost")
    assert eligibility.confirm(conn, "gumroad", "ratings_on", True, pid)


def test_a_book_on_sale_asks_once_for_pictures_of_its_inside(conn, cfg):
    a, b = finished(conn, "a", title="A"), finished(conn, "b", title="B")
    on_sale(conn, a, "kdp")
    on_sale(conn, b, "google_books")                         # Google shows sample pages by itself
    (step,) = eligibility.next_steps(conn, cfg)
    assert "the inside of 1 book(s)" in step["what"] and "no sample pages" in step["detail"]
    said = lambda: eligibility.report(conn, cfg)["kdp"]["products"][0]  # noqa: E731
    assert said()["open"] and said()["rules"][0]["state"] == "unknown", "it is in Amazon's search either way"
    assert "won't be asked" in eligibility.confirm(conn, "kdp", "inside_shown", False, a, skip=True)
    assert eligibility.next_steps(conn, cfg) == [] and said()["rules"][0]["source"].startswith("you skipped it on 20")
    assert "I added the pictures" in eligibility.confirm(conn, "kdp", "inside_shown", True, a)
    assert eligibility.next_steps(conn, cfg) == [] and said()["rules"][0]["state"] == "done"
    eligibility.confirm(conn, "kdp", "inside_shown", False, a)
    assert len(eligibility.next_steps(conn, cfg)) == 1
    distribution.set_enabled(conn, cfg, "kdp", False)
    assert eligibility.next_steps(conn, cfg) == [], "switched off means left alone"
    with pytest.raises(ValueError):
        eligibility.confirm(conn, "gumroad", "ratings_on", False, a, skip=True)       # not one that can be skipped


# ------------------------------------------------------------- the matrix

def test_every_platform_answers_every_question_the_owner_asked():
    for p in cap.PLATFORMS:
        assert set(p.facts) == {k for k, _ in cap.FIELDS} and all(v.strip() for v in p.facts.values()), p.key
        assert set(p.ops) == {k for k, _ in cap.OPERATIONS}, p.key
        assert all(c in cap.CLASS_TEXT and why for c, why in p.ops.values()), p.key
        assert p.tested and p.first_sale.startswith(("Yes.", "No.", "Not by itself.", "Not assessed.")), p.key
    assert set(cap.BY_KEY) == set(distribution.NAMES)


def test_the_matrix_says_what_the_code_does():
    """A platform is called automatic only if the code really publishes there."""
    for mp in distribution.NAMES:
        by_software = cap.BY_KEY[mp].op("publish") in (cap.FULL, cap.PARTIAL)
        assert by_software == (mp in distribution.AUTOMATIC), mp


def test_the_matrix_document_is_up_to_date():
    assert DOC.read_text() == cap.matrix_markdown(), "run: yieldflow marketplaces --matrix > docs/MARKETPLACE_CAPABILITY_MATRIX.md"


@pytest.mark.parametrize("mp,official", [
    ("kdp", r"https://kdp\.amazon\.com/"), ("gumroad", r"https://(gumroad\.com|github\.com/antiwork/gumroad)/"),
    ("payhip", r"https://(help\.)?payhip\.com/"), ("google_books", r"https://support\.google\.com/(books|googleplay)/")])
def test_every_rule_we_build_on_links_to_the_marketplaces_own_page(mp, official):
    links = re.findall(r"\]\((https?://[^)\s]+)\)", " ".join(cap.BY_KEY[mp].facts.values()))
    assert len(links) >= 4 and [u for u in links if not re.match(official, u)] == []
