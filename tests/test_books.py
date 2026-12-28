"""The book package for Amazon KDP and Google Play Books: right measurements, honest answers, checks that stop a bad file."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import pytest
from conftest import _ago, finished
from PIL import Image
from test_catalogue import TOPICS, made

from yieldflow.publishing import books, catalogue, discovery, distribution, fees
from yieldflow.publishing import marketplaces as mk
from yieldflow.render import bookcover, planner


def failing(cfg, p, d):
    return {c["name"].removeprefix("book: ") for c in books.check(cfg, p, d) if not c["ok"]}


@pytest.fixture
def book(cfg):
    """A finished book from TEST DATA: (cfg, product, listing)."""
    p = made()
    d = books.build_details(cfg, p, "kdp")
    books.ensure_files(cfg, p, d)
    return cfg, p, d


# -------------------------------------------------------------- the files

def test_the_book_meets_kdps_published_measurements(book):
    cfg, p, d = book
    assert failing(cfg, p, d) == set()
    f = books.files(cfg, "x")
    inside, cover = books._pdf_facts(f["interior"]), books._pdf_facts(f["cover"])
    n = inside["pages"]
    assert 24 <= n <= 110 and n % 2 == 0 and n == d["pages"]
    assert inside["boxes"] == {(0.0, 0.0, 612.0, 792.0)}, "8.5 x 11 in"
    assert inside["embedded"] and not inside["encrypted"]
    w, h = (2 * 8.5 + n * 0.002252 + 0.25) * 72, 11.25 * 72       # KDP help G201857950, white paper
    assert cover["boxes"] == {(0.0, 0.0, round(w, 1), round(h, 1))} and cover["pages"] == 1
    front = Image.open(f["front"])
    assert front.format == "JPEG" and min(front.size) >= 640 and front.height > front.width


@pytest.mark.parametrize("topic", TOPICS.values())
def test_every_topic_makes_a_book_kdp_would_measure_as_correct(cfg, topic):
    p = made(topic)
    pages = planner.layout(p, discovery.family_for(p).key)
    assert planner.MIN_PAGES <= len(pages) <= planner.MAX_PAGES and len(pages) % 2 == 0
    assert "of Content" not in {x.heading for x in pages}
    # Each checklist sits on a left-hand page with its planning page on the right.
    for i, x in enumerate(pages):
        if x.kind == "checklist":
            assert (i + 1) % 2 == 0 and pages[i + 1].kind == "plan"
    said = " ".join(planner.contents_list(p, discovery.family_for(p).key))
    for kind in ("month", "week", "notes"):
        n = sum(1 for x in pages if x.kind == kind)
        assert (f"{n} undated {kind} pages" in said or f"{n} lined notes pages" in said) if n else f"{kind} pages" not in said


def test_the_files_are_remade_only_when_the_words_change(book):
    cfg, p, d = book
    f = books.files(cfg, "x")
    before = f["interior"].stat().st_mtime_ns
    books.ensure_files(cfg, p, d)
    assert f["interior"].stat().st_mtime_ns == before
    new = {**d, "title": "Another Title Planner"}
    assert not books.current(cfg, p, new)
    books.ensure_files(cfg, p, new)
    assert f["interior"].stat().st_mtime_ns != before and json.loads(f["meta"].read_text())["title"] == "Another Title Planner"


def test_an_interrupted_book_does_not_look_finished(book, monkeypatch):
    cfg, p, d = book
    new = {**d, "title": "Another Title Planner"}

    def power_cut(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(bookcover, "render_print_cover", power_cut)
    with pytest.raises(KeyboardInterrupt):
        books.ensure_files(cfg, p, new)
    assert not books.current(cfg, p, new) and not books.current(cfg, p, d)


@pytest.mark.parametrize("change,caught", [
    ({"pages": 99}, "page count matches the listing"),
    ({"price": 4.0}, "price leaves you a royalty"),
    ({"tags": ["a b"] * 8}, "up to 7 keywords of 50 characters"),
    ({"tags": ["long " * 12]}, "up to 7 keywords of 50 characters"),
    ({"title": "Moving " * 30}, "title and subtitle under 200 characters"),
    ({"description": "The best selling planner on Amazon"}, "listing text follows the rules"),
    ({"description_html": "<script>x</script>"}, "description uses only allowed formatting"),
    ({"subtitle": "引っ越し"}, "every character prints"),
])
def test_what_kdp_would_refuse_is_caught_before_upload(book, change, caught):
    cfg, p, d = book
    assert caught in failing(cfg, p, {**d, **change})


def test_a_damaged_or_missing_file_is_caught(book):
    cfg, p, d = book
    f = books.files(cfg, "x")
    f["cover"].write_bytes(f["interior"].read_bytes())
    assert "cover fits the page count" in failing(cfg, p, d)
    Image.new("RGB", (970, 300)).save(f["inside2"])
    assert "pictures of the inside fit Amazon's rules" in failing(cfg, p, d)
    f["cover"].unlink()
    assert failing(cfg, p, d) == {"files made"}


def test_a_task_too_long_for_its_page_is_reported(cfg):
    p = made()
    p["sections"][0]["items"] = ["word " * 900] * 3
    d = books.build_details(cfg, p, "kdp")
    books.ensure_files(cfg, p, d)
    assert "every task fits on its page" in failing(cfg, p, d)


# ------------------------------------------------------------ the package

def test_the_kdp_package_has_everything_and_answers_the_ai_question(ready):
    cfg, conn, pid = ready
    sheet = books.prepare_package(conn, cfg, pid, "kdp")
    out = cfg.queue_dir / pid / "amazon-kdp"
    assert {x.name for x in out.iterdir()} == {f"{pid}-interior.pdf", f"{pid}-cover.pdf", "listing.json", "inside-1.jpg", "inside-2.jpg", "inside-3.jpg"}
    text, d = sheet.read_text(), json.loads((out / "listing.json").read_text())
    assert "AI-generated content: Yes" in text and "drafted by AI" in text, "Amazon requires this answer"
    assert "Low-content book" in text and "without an ISBN" in text and "Rights and Pricing" in text
    for value in (d["title"], d["subtitle"], d["description"], *d["tags"], f"{d['price']:.2f} USD", f"yieldflow submitted {pid} kdp"):
        assert value in text
    assert "PayPal" in text, "the owner is told that Amazon doesn't pay to PayPal"
    assert set(re.findall(r"</?([a-z0-9]+)", d["description_html"])) <= books.KDP_HTML_TAGS
    after = text.partition(f"## {books.INSIDE_HEADING}")[2].partition("\n---\n")[0]
    assert "Standard Image & Text Overlay" in after and all(f"`amazon-kdp/{x['file']}`: {x['alt']}" in after for x in d["pictures"])


def test_the_google_package_uses_the_colour_planner(ready):
    cfg, conn, pid = ready
    sheet = books.prepare_package(conn, cfg, pid, "google_books")
    out = cfg.queue_dir / pid / "google-play-books"
    assert {x.name for x in out.iterdir()} == {f"{pid}.pdf", f"{pid}-cover.jpg", "listing.json"}
    mine, download = out / f"{pid}.pdf", cfg.work_dir / pid / f"{pid}-planner-us-letter.pdf"
    assert books._pdf_facts(mine) == books._pdf_facts(download), "the same pages and fonts as the download"
    assert b"(YieldFlow Printables)" in mine.read_bytes() and b"(YieldFlow Printables)" in download.read_bytes()
    assert "copy protection" in sheet.read_text().lower() and "off" in sheet.read_text()


@pytest.mark.parametrize("mp", catalogue.BOOKS)
def test_a_book_that_waits_for_its_upload_is_made_again_when_something_changes(ready, mp):
    cfg, conn, pid = ready
    distribution.set_enabled(conn, cfg, mp, True)
    mk.approve(conn, cfg, pid, mp)
    mk.publish_approved(conn, cfg)
    pdf = cfg.queue_dir / pid / books.FOLDERS[mp] / (f"{pid}-interior.pdf" if mp == "kdp" else f"{pid}.pdf")
    before, log = pdf.stat().st_mtime_ns, conn.execute("SELECT COUNT(*) FROM listing_log").fetchone()[0]
    mk.publish_approved(conn, cfg)
    assert books.package_current(conn, cfg, pid, mp) and pdf.stat().st_mtime_ns == before, "nothing changed, so nothing is made again"
    cfg.kdp_author = "Test Author"
    assert not books.package_current(conn, cfg, pid, mp)
    mk.publish_approved(conn, cfg)
    assert books.package_current(conn, cfg, pid, mp) and b"(Test Author)" in pdf.read_bytes()
    assert "Test Author" in (cfg.queue_dir / pid / books.SHEETS[mp]).read_text()
    assert conn.execute("SELECT state FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()[0] == "waiting_owner"
    assert conn.execute("SELECT COUNT(*) FROM listing_log").fetchone()[0] == log, "still waiting for the same upload: no news"


def test_the_title_and_author_of_a_paperback_on_sale_never_change(ready):
    cfg, conn, pid = ready
    cfg.kdp_author = "First Name"
    first = catalogue.details(conn, cfg, pid, "kdp")
    mk.mark_submitted(conn, cfg, pid, "kdp")

    def rename(title):
        content = json.loads(conn.execute("SELECT content_json FROM products").fetchone()[0])
        content["title"], content["subtitle"] = title, "Another subtitle for the same tasks"
        with conn:
            conn.execute("UPDATE products SET content_json = ?", (json.dumps(content),))

    cfg.kdp_author = "Second Name"
    rename("Relocation Day Checklist")                                # while Amazon is still checking the book
    mk.record_manual(conn, cfg, pid, "kdp", "https://www.amazon.com/dp/B0ABCDEFGH")
    rename("Third Title Checklist")
    now_ = catalogue.details(conn, cfg, pid, "kdp")
    assert [now_[k] for k in ("title", "subtitle", "author")] == [first[k] for k in ("title", "subtitle", "author")], (
        "what was sent in is what Amazon shows for good")
    assert not {"title", "subtitle"} & {c[0] for c in catalogue.pending_changes(conn, cfg, pid, "kdp")}
    assert "Third Title" in catalogue.details(conn, cfg, pid, "gumroad")["title"], "elsewhere it can change"


def test_products_made_before_books_existed_get_one_without_ai(ready):
    """Roy's three products from December have no planner file yet."""
    cfg, conn, pid = ready
    for f in (cfg.work_dir / pid).glob("*planner*"):
        f.unlink()
    assert not catalogue.product(conn, cfg, pid)["has_planner"]
    books.prepare_package(conn, cfg, pid, "kdp")
    assert catalogue.product(conn, cfg, pid)["has_planner"]
    assert (cfg.queue_dir / pid / "amazon-kdp" / f"{pid}-interior.pdf").is_file()


def test_a_book_that_fails_its_check_never_reaches_the_owner(ready):
    cfg, conn, pid = ready
    (cfg.queue_dir / pid / books.SHEETS["kdp"]).unlink()              # written when the product was made
    catalogue.set_override(conn, cfg, pid, "kdp", "price", 4.0)
    mk.approve(conn, cfg, pid, "kdp")
    mk.publish_approved(conn, cfg, only=["kdp"])
    row = conn.execute("SELECT * FROM listings WHERE product_id = ? AND marketplace = 'kdp'", (pid,)).fetchone()
    assert row["state"] != "awaiting_owner" and "royalty" in (row["last_error"] or "")
    assert not (cfg.queue_dir / pid / books.SHEETS["kdp"]).exists()
    catalogue.set_override(conn, cfg, pid, "kdp", "price", None)      # put right: the next run carries on
    with conn:
        conn.execute("UPDATE listings SET state = 'approved', next_attempt_at = NULL WHERE product_id = ? AND marketplace = 'kdp'", (pid,))
    mk.publish_approved(conn, cfg, only=["kdp"])
    assert (cfg.queue_dir / pid / books.SHEETS["kdp"]).is_file()


def test_a_missing_folder_is_explained(ready):
    import shutil

    cfg, conn, pid = ready
    shutil.rmtree(cfg.queue_dir / pid)
    with pytest.raises(books.NotReady, match="listing folder is missing"):
        books.prepare_package(conn, cfg, pid, "kdp")


# -------------------------------------------------------------- the money

def test_kdp_royalties_match_amazons_own_examples():
    """KDP help G201834330/G201834340: 60% from $9.99, 50% below, minus printing."""
    assert fees.kdp_printing(24) == fees.kdp_printing(110) == 2.84 and fees.kdp_printing(110, large=False) == 2.30
    assert fees.kdp_printing(200) == round(1.00 + 200 * 0.017, 2)
    assert fees.kdp_royalty(9.99, 38) == 3.15 and fees.kdp_royalty(9.98, 38) == 2.15, "one cent less costs a dollar"
    low = fees.kdp_lowest_price(38)
    assert low == 5.69 and fees.kdp_royalty(low, 38) >= 0 > fees.kdp_royalty(low - 0.05, 38)


@pytest.mark.parametrize("mp,price,kept", [("gumroad", 9.99, 7.90), ("google_books", 9.99, 6.99), ("kdp", 9.99, 3.15)])
def test_what_one_sale_leaves(cfg, mp, price, kept):
    assert fees.net_per_sale(cfg, mp, price, pages=38) == pytest.approx(kept, abs=0.01)


def test_a_sale_through_discover_costs_a_flat_30_percent(cfg):
    assert fees.net_per_sale(cfg, "gumroad", 10.0, discover=True) == 7.0
    assert fees.net_per_sale(cfg, "gumroad", 0) is None and fees.net_per_sale(cfg, "nowhere", 5) is None


# ------------------------------------------------------- KDP's weekly limit

def test_kdp_takes_two_new_books_a_week_counted_from_sunday(conn):
    sunday = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
    assert books.week_start(datetime(2026, 12, 28, 9, tzinfo=timezone.utc)) == sunday == books.week_start(sunday)
    assert books.week_start(datetime(2026, 12, 26, 23, 59, tzinfo=timezone.utc)).day == 20

    def said(pid, action, at):
        with conn:
            conn.execute("INSERT INTO listing_log (product_id, marketplace, action, actor, at) VALUES (?, 'kdp', ?, 'owner', ?)", (pid, action, at))

    for pid in "abcd":
        finished(conn, pid, title=pid)
    said("a", "submitted", "2026-12-26T20:00:00+00:00")        # last week
    said("a", "published", "2026-12-28T10:00:00+00:00")        # accepted this week: not a new title
    said("b", "submitted", "2026-12-27T01:00:00+00:00")
    said("b", "published", "2026-12-28T11:00:00+00:00")        # the same title, not a second one
    at = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)
    assert (books.kdp_slots(conn, at)["used"], books.kdp_slots(conn, at)["left"]) == (1, 1)
    said("c", "published", "2026-12-28T11:30:00+00:00")        # nobody said it was submitted
    slots = books.kdp_slots(conn, at)
    assert slots["left"] == 0 and slots["resets_at"].startswith("2027-01-03T00:00:00")


# -------------------------------------------------------------- the links

@pytest.mark.parametrize("text,want", [
    ("https://www.amazon.com/dp/B0ABCDEFGH", "https://www.amazon.com/dp/B0ABCDEFGH"),
    ("  https://www.amazon.com/Moving-House-Planner/dp/B0ABCDEFGH/ref=sr_1_1?crid=1&tag=x ", "https://www.amazon.com/dp/B0ABCDEFGH"),
    ("https://www.amazon.co.uk/gp/product/1234567890", "https://www.amazon.com/dp/1234567890"),
    ("B0ABCDEFGH", "https://www.amazon.com/dp/B0ABCDEFGH"),
])
def test_amazon_links_are_cleaned(text, want):
    assert books.clean_link("kdp", text)[0] == want


@pytest.mark.parametrize("bad", ["", "hello", "http://www.amazon.com/dp/B0ABCDEFGH", "https://amazon.com.evil.example/dp/B0ABCDEFGH",
                                 "https://evil.example/dp/B0ABCDEFGH", "https://www.amazon.com/s?k=planner", "javascript:alert(1)//dp/B0ABCDEFGH",
                                 "https://user@www.amazon.com.evil.example/dp/B0ABCDEFGH"])
def test_other_links_are_refused_for_amazon(bad):
    with pytest.raises(ValueError, match="Amazon"):
        books.clean_link("kdp", bad)


def test_google_links_are_cleaned_or_refused():
    want = ("https://play.google.com/store/books/details?id=AbCdEfGhIjKl", "AbCdEfGhIjKl")
    for text in ("https://play.google.com/store/books/details?id=AbCdEfGhIjKl", "https://play.google.com/store/books/details/Roy_Planner?id=AbCdEfGhIjKl&hl=en",
                 "https://books.google.com/books?id=AbCdEfGhIjKl"):
        assert books.clean_link("google_books", text) == want
    for bad in ("https://play.google.com/store/apps/details?id=AbCdEfGhIjKl", "https://play.google.com.evil.example/store/books/details?id=AbCdEfGhIjKl", "x"):
        with pytest.raises(ValueError, match="Google"):
            books.clean_link("google_books", bad)
