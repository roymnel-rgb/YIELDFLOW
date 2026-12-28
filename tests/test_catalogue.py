"""The central catalogue and the listing text made from it: honest, within every marketplace's limits, logged."""
from __future__ import annotations

import copy
import re

import pytest
from conftest import GOOD_CONTENT

from yieldflow.publishing import books, catalogue, discovery

TOPICS = {
    "wedding": "Wedding planning checklist", "events": "Birthday party planning checklist", "outdoors": "Family camping trip checklist",
    "travel": "Road trip packing checklist", "moving": "Moving house checklist", "property": "House viewing checklist",
    "garden": "Vegetable garden planner: month by month", "home": "Home maintenance checklist: monthly, seasonal and yearly",
    "pets": "New puppy checklist", "food": "Weekly meal planning checklist", "study": "Exam revision planner",
    "homeschool": "Homeschool lesson planner", "work": "Job interview preparation checklist",
    "productivity": "Time management planner", "family": "Babysitter information sheet", "general": "Everyday reset",
}


def made(topic="Moving house checklist", title=None, audience="First-time movers", tags=None, **extra):
    """TEST DATA: a finished product's record, without a database."""
    content = copy.deepcopy(GOOD_CONTENT)
    content["title"] = title or topic
    content["listing"] |= {"tags": tags or ["checklist", "printable"], "description": f"A clear plan for {discovery.core_topic(topic)}. "
                           + "Each part lists practical tasks so nothing gets forgotten. " * 3}
    brief = {"id": "x", "topic": topic, "audience": audience}
    return catalogue.from_content("x", content, brief, 3.99, "USD", **{"has_bundle": True, "has_planner": True, **extra})


@pytest.mark.parametrize("shelf,topic", TOPICS.items())
def test_every_shelf_gives_a_valid_honest_listing_everywhere(cfg, shelf, topic):
    p = made(topic)
    assert discovery.family_for(p).key == shelf
    for mp in (*catalogue.DIGITAL, *catalogue.BOOKS):
        d = books.build_details(cfg, p, mp) if mp in catalogue.BOOKS else discovery.build(p, mp)
        lim = discovery.LIMITS[mp]
        assert discovery.problems(d, mp) == [], (mp, d["title"])
        assert len(d["title"]) + len(d.get("subtitle", "")) < lim["title"] and len(d["description"]) <= lim["description"]
        assert len(d["tags"]) <= lim["tags"] and len(set(d["tags"])) == len(d["tags"])
        if mp != "store":                       # the store shows the product's own words
            assert all(lim["tag_min"] <= len(t) <= lim["tag_max"] for t in d["tags"]) and len(d["tags"]) >= 5
            assert discovery.AI_NOTE in d["description"], "buyers are told about the AI"
            assert re.search(r"\d+ (tasks|pages|steps|checklists)", d["description"]) and "nside" in d["description"], "it says exactly what's inside"
            assert d.get("category") or d.get("categories")
        words = [w for w in discovery.core_topic(topic).split() if w not in discovery.SMALL]
        assert discovery.names_topic(p, d["title"]), "the words people search for are in the title"
        assert any(w in re.sub("<[^>]+>", " ", d["description"])[:200].lower() for w in words), "and in the first lines"


def test_a_catchy_name_still_gets_the_words_people_search_for(cfg):
    """The local AI picks the product's name. A name that doesn't say what it is about would never be found."""
    p = made("Home maintenance checklist: monthly, seasonal and yearly tasks", title="Your House, Sorted")
    assert not discovery.names_topic(p, p["title"])
    assert discovery.digital_title(p, "gumroad") == "Home Maintenance Checklist: Your House, Sorted (Printable PDF + Excel)"
    title, subtitle = discovery.book_title(p)
    assert title == "Home Maintenance Planner" and subtitle.startswith("Your House, Sorted. 4 Checklists")
    d = books.build_details(cfg, p, "kdp")
    assert d["title"] == title and discovery.problems(d, "kdp") == []
    assert discovery.build(p, "store")["title"] == "Your House, Sorted", "your own store keeps the product's own name"
    plain = made("Home maintenance checklist", title="Home Maintenance Made Simple")
    assert discovery.digital_title(plain, "gumroad").startswith("Home Maintenance Made Simple"), "a name that says it already stays"
    long = made("Home maintenance checklist", title="Everything " * 14 + "Sorted")
    assert discovery.digital_title(long, "payhip") == "Home Maintenance Checklist (Printable PDF + Excel)"


def test_every_number_in_a_listing_is_counted_not_invented():
    p = made()
    text = discovery.digital_description(p)
    assert "24 tasks in 4 lists" in text and text.count("(6 tasks)") == 4
    assert "editable Word document" in text and "write-in planner" in text
    bare = discovery.digital_description(made(has_bundle=False, has_planner=False))
    assert "Word" not in bare and "Excel" not in bare and "write-in planner" not in bare, "only files that exist are promised"
    book = discovery.book_description(p, "T", 40, ["A record log"], as_html=False)
    assert "40-page" in book and "A record log" in book


@pytest.mark.parametrize("phrase", ["free download", "best seller", "limited time", "on sale", "Kindle", "https://x.example", "me@example.com",
                                    "hurry", "guaranteed", "discount"])
def test_phrases_marketplaces_ban_stop_a_listing(phrase):
    d = discovery.build(made(), "gumroad")
    assert discovery.problems({**d, "description": d["description"] + " " + phrase}, "gumroad"), phrase


def test_harmless_words_are_not_banned():
    d = discovery.build(made(), "gumroad")
    for ok in ("free of clutter", "free up an afternoon", "stress-free", "free time"):
        assert not discovery.problems({**d, "description": d["description"] + " " + ok}, "gumroad"), ok


def test_limits_are_enforced():
    d = discovery.build(made(), "gumroad")
    assert "too long" in discovery.problems({**d, "title": "x" * 300}, "gumroad")[0]
    assert "keywords" in discovery.problems({**d, "tags": ["t" * 5] * 11}, "gumroad")[0]
    assert "no price" in discovery.problems({**d, "price": 0}, "gumroad")[0]


@pytest.mark.parametrize("mp", ["gumroad", "payhip", "kdp"])
def test_new_wording_for_a_listing_nobody_found_is_different_and_still_true(cfg, mp):
    p = made(tags=["moving house", "checklist", "printable", "moving planner", "house move", "new home checklist"])
    now_ = books.build_details(cfg, p, mp) if mp == "kdp" else discovery.build(p, mp)
    new = discovery.alternative(p, mp, now_)
    assert set(new["tags"]) != set(now_["tags"]) and len(new["tags"]) <= discovery.LIMITS[mp]["tags"]
    assert discovery.problems({**now_, **new}, mp) == []
    if mp == "kdp":
        assert "title" not in new, "Amazon never changes a printed title"
    else:
        assert new["title"] != now_["title"] and "24 Tasks in 4 Lists" in new["title"]


def test_book_keywords_do_not_repeat_the_title_first(cfg):
    d = books.build_details(cfg, made(), "kdp")
    title = set(re.findall(r"[a-z]+", f"{d['title']} {d['subtitle']}".lower()))
    assert not title & set(d["tags"][0].split()) - discovery.SMALL and 5 <= len(d["tags"]) <= 7


# ------------------------------------------------------------- the catalogue

def test_what_a_marketplace_is_told_is_stored_versioned_and_logged(ready):
    cfg, conn, pid = ready
    first = catalogue.details(conn, cfg, pid, "gumroad")
    assert catalogue.details(conn, cfg, pid, "gumroad") == first
    row = conn.execute("SELECT * FROM listing_details WHERE product_id = ? AND marketplace = 'gumroad'", (pid,)).fetchone()
    assert row["version"] == 1
    with conn:
        conn.execute("UPDATE products SET price = 5.5")
    catalogue.details(conn, cfg, pid, "gumroad")
    row = conn.execute("SELECT * FROM listing_details WHERE product_id = ? AND marketplace = 'gumroad'", (pid,)).fetchone()
    log = [r["detail"] for r in conn.execute("SELECT * FROM listing_log WHERE action = 'changed'")]
    assert row["version"] == 2 and log == ["price: 4.0 -> 5.5"]
    with pytest.raises(KeyError):
        catalogue.details(conn, cfg, "ghost", "gumroad")


def test_the_owners_own_wording_wins_until_they_take_it_back(ready):
    cfg, conn, pid = ready
    auto = catalogue.details(conn, cfg, pid, "gumroad")
    assert catalogue.set_override(conn, cfg, pid, "gumroad", "title", "Roy's Moving Checklist")["title"] == "Roy's Moving Checklist"
    with conn:
        conn.execute("UPDATE products SET price = 5.5")
    d = catalogue.details(conn, cfg, pid, "gumroad")
    assert (d["title"], d["price"]) == ("Roy's Moving Checklist", 5.5) and catalogue.chosen(conn, pid, "gumroad") == {"title"}
    assert catalogue.details(conn, cfg, pid, "payhip")["title"] == auto["title"], "one marketplace's wording stays there"
    assert catalogue.set_override(conn, cfg, pid, "gumroad", "title", None)["title"] == auto["title"]
    with pytest.raises(ValueError):
        catalogue.set_override(conn, cfg, pid, "gumroad", "royalty", 9)


def test_an_existing_draft_keeps_its_wording_but_not_its_price(ready):
    """Roy's three Gumroad drafts from 21 December must not be rewritten."""
    cfg, conn, pid = ready
    live = {"title": "Moving House Checklist", "description": "Hand-written words.", "tags": ["moving", "home"], "price": 3.99, "category": "self-improvement"}
    d = catalogue.adopt(conn, cfg, pid, "gumroad", live)
    assert d["title"] == "Moving House Checklist" and d["tags"] == ["moving", "home"]
    assert d["description"].startswith("Hand-written words.") and discovery.AI_NOTE in d["description"], "the AI note is added when it was missing"
    assert d["price"] == 4.0 and ("price", 3.99, 4.0) in catalogue.pending_changes(conn, cfg, pid, "gumroad")
    noted = catalogue.adopt(conn, cfg, pid, "payhip", {**live, "description": "Drafted with AI help."})
    assert noted["description"] == "Drafted with AI help."


def test_copy_fields_are_what_the_form_asks_for_in_order(ready):
    cfg, conn, pid = ready
    kdp = [f["label"] for f in catalogue.copy_fields(catalogue.details(conn, cfg, pid, "kdp"), "kdp")]
    assert kdp[:5] == ["Title", "Subtitle", "Author", "Description", "Keyword 1"] and "Price" in kdp
    kofi = [f["label"] for f in catalogue.copy_fields(catalogue.details(conn, cfg, pid, "kofi"), "kofi")]
    assert kofi == ["Title", "Price", "Description", "Summary", "Tags"]
