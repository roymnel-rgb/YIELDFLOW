"""Pictures of the planner's real pages: right size, true words, and drawn by the same code as the PDF."""
from __future__ import annotations

import re

import pytest
from PIL import Image, ImageChops
from test_catalogue import TOPICS, made

from yieldflow.publishing import books, discovery
from yieldflow.render import planner, previews

NAMED = {"title": "Moving House Planner", "subtitle": "Checklists for Movers", "author": "Test Author"}


@pytest.mark.parametrize("topic", TOPICS.values())
def test_what_the_amazon_pictures_say_is_true_and_follows_amazons_rules(topic):
    p = made(topic)
    family = discovery.family_for(p).key
    kinds = [x.kind for x in planner.layout(p, family)]
    shown = previews.strips(p, family)
    assert len(shown) == 3 and all(s["kind"] in kinds for s in shown), "every picture shows a page that is in the book"
    month_or_week = shown[2]["kind"]
    count = {"Ten": 10, "Twelve": 12}[shown[2]["headline"].split()[0]]
    assert count == kinds.count(month_or_week)
    for s in shown:
        said = f"{s['headline']} {s['text']} {s['alt']}"
        assert len(s["alt"]) <= 100 and "\n" not in s["alt"]
        assert not re.search(r"\b\d\b", said), "Amazon wants numbers under 10 spelled out"
        assert not re.search(r"free|price|\$|best|new|now|review|guarantee|sale|amazon|kindle", said, re.IGNORECASE), said


def test_the_amazon_pictures_have_amazons_size_and_differ_from_each_other(tmp_path):
    p = made()
    made_ = previews.render_strips(p, discovery.family_for(p).key, tmp_path, slug="x", **NAMED)
    seen = []
    for f in made_:
        img = Image.open(f)
        assert (img.format, img.mode, img.size) == ("JPEG", "RGB", (1940, 600)) and f.stat().st_size < 2_000_000
        seen.append(img.convert("RGB"))
    assert ImageChops.difference(seen[0], seen[1]).getbbox() and ImageChops.difference(seen[1], seen[2]).getbbox()
    assert sorted(x.name for x in tmp_path.iterdir()) == ["inside-1.jpg", "inside-2.jpg", "inside-3.jpg"], "no half-written files left behind"


def test_the_pictures_for_downloads_have_the_covers_size(tmp_path):
    p = made()
    paths = [tmp_path / "a" / "inside-1.png", tmp_path / "a" / "inside-2.png"]
    previews.render_inside(p, discovery.family_for(p).key, paths, slug="x", **NAMED)
    for f in paths:
        img = Image.open(f)
        assert (img.format, img.size) == ("PNG", (1600, 1200))


def test_a_picture_shows_the_tasks_the_buyer_gets():
    """Another task on the page is another picture: nothing is a stock image."""
    p = made()
    family = discovery.family_for(p).key
    how = {**NAMED, "accent": None, "print_book": True}
    before = previews._page(p, family, "checklist", 600, **how)
    assert before.size == (600, round(600 * 11 / 8.5))
    p["sections"][0]["items"][0] = "Something else entirely"
    after = previews._page(p, family, "checklist", 600, **how)
    changed = ImageChops.difference(before, after).getbbox()
    assert changed and changed[3] - changed[1] < 60, "only that line is different"


def test_every_kind_of_page_can_be_drawn_as_a_picture(cfg):
    """The picture canvas knows every call the planner makes, for every topic
    (the contents page needs the finished book's page numbers, so it is left out)."""
    planner.register_fonts()
    for topic in TOPICS.values():
        p = made(topic)
        family = discovery.family_for(p).key
        for kind in {x.kind for x in planner.layout(p, family)} - {"contents"}:
            page = previews._page(p, family, kind, 200, **NAMED, accent="#224466", print_book=False)
            assert page.size[0] == 200 and page.getextrema() != ((255, 255),) * 3, (topic, kind)


def test_a_new_title_makes_new_pictures(cfg):
    p = made()
    d = books.build_details(cfg, p, "kdp")
    books.ensure_files(cfg, p, d)
    first = books.files(cfg, "x")["inside1"].stat().st_mtime_ns
    books.ensure_files(cfg, p, d)
    assert books.files(cfg, "x")["inside1"].stat().st_mtime_ns == first, "nothing changed, so nothing is drawn again"
    books.files(cfg, "x")["inside3"].unlink()
    assert not books.current(cfg, p, d), "a missing picture is noticed"
    books.ensure_files(cfg, p, d)
    assert books.files(cfg, "x")["inside3"].is_file()
