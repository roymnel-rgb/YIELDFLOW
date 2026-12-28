"""The product as a book: Amazon KDP paperback and Google Play Books PDF.

Neither site has a way for software to upload a book, and KDP's terms allow
nobody but the owner to use the account. So YieldFlow does everything up to
the upload: print-ready interior and cover, title, description, keywords,
categories, price, the AI answers, and a check of each against the published
rules. The owner then copies the fields across (about 10 minutes a book).
Nothing here opens a website.

Files, in ``work/<product>/book/`` and copied to the listing queue:

    interior.pdf   8.5 x 11 in, black ink, fonts embedded
    cover.pdf      back + spine + front, sized for the page count
    front.jpg      front cover picture (Google Play Books)
    inside-1..3    pictures of the inside for Amazon's free A+ Content, because
                   Amazon shows no sample pages for planners without an ISBN
    meta.json      what the files were made from, so a new title remakes them

The rules checked in ``check()`` are KDP's own, with sources in
publishing/capabilities.py. Passing them is not a promise that Amazon accepts
the book: a person at Amazon can still say no.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image
from reportlab.lib.pagesizes import LETTER

from ..config import Config
from ..render import bookcover, images, planner, previews
from . import discovery, fees

TRIM = LETTER                                   # 8.5 x 11 in
KDP_TITLES_PER_WEEK = 2                         # per format, from 2026-09-21 (KDP help G202172740)
KDP_HTML_TAGS = {"br", "p", "b", "em", "i", "u", "h4", "h5", "h6", "ol", "ul", "li"}
FOLDERS = {"kdp": "amazon-kdp", "google_books": "google-play-books"}
SHEETS = {"kdp": "PUBLISH-ON-AMAZON-KDP.md", "google_books": "PUBLISH-ON-GOOGLE-PLAY-BOOKS.md"}
STRIPS = ("inside1", "inside2", "inside3")
INSIDE_HEADING = "After it's on sale: show shoppers the inside"      # a part of the KDP sheet, shown by itself in the Control Center


def author(cfg: Config) -> str:
    return cfg.kdp_author or cfg.store_name


def files(cfg: Config, pid: str) -> dict[str, Path]:
    d = cfg.work_dir / pid / "book"
    return {"interior": d / "interior.pdf", "cover": d / "cover.pdf", "front": d / "front.jpg", "meta": d / "meta.json",
            **{k: d / f"inside-{i}.jpg" for i, k in enumerate(STRIPS, 1)}}


def page_count(product: dict) -> int:
    return len(planner.layout(product, discovery.family_for(product).key))


def build_details(cfg: Config, product: dict, mp: str) -> dict:
    """Everything the marketplace's form asks for."""
    title, subtitle = discovery.book_title(product)
    fam = discovery.family_for(product)
    pages = page_count(product)
    inside = planner.contents_list(product, fam.key)
    d = {"title": title, "subtitle": subtitle, "author": author(cfg),
         "description": discovery.book_description(product, title, pages, inside, as_html=False),
         "tags": discovery.book_keywords(product, title, subtitle), "category": fam.shelves[0], "categories": list(fam.shelves),
         "pages": pages, "currency": "USD",
         "ai_text": f"Yes. The words were drafted by AI ({cfg.llm_model}, run on our own computer with Ollama), then checked.",
         "ai_images": "None. The cover and pages are drawn by ordinary code, not by an AI.",
         "ai_translations": "None."}
    if mp == "kdp":
        d["price"] = round(cfg.kdp_price, 2)
        d["description_html"] = discovery.book_description(product, title, pages, inside, as_html=True)
        d["low_content"] = True
        d["royalty"] = fees.kdp_royalty(d["price"], pages)
        d["lowest_price"] = fees.kdp_lowest_price(pages)
        d["pictures"] = [{"file": s["file"], "alt": s["alt"]} for s in previews.strips(product, fam.key)]
    else:
        d["price"] = round(float(product["price"] or 0), 2)
        d["royalty"] = fees.net_per_sale(cfg, mp, d["price"])
    return d


def _fingerprint(product: dict, d: dict) -> str:
    made_from = {"v": 2, "title": d["title"], "subtitle": d["subtitle"], "author": d["author"], "intro": product["intro"],
                 "sections": product["sections"], "topic": product["topic"]}
    return hashlib.sha256(json.dumps(made_from, sort_keys=True).encode()).hexdigest()


def current(cfg: Config, product: dict, d: dict) -> bool:
    """True if the files on disk were made from exactly this title and content."""
    f = files(cfg, product["id"])
    try:
        meta = json.loads(f["meta"].read_text())
    except (OSError, ValueError):
        return False
    return meta.get("fingerprint") == _fingerprint(product, d) and all(f[k].is_file() for k in ("interior", "cover", "front", *STRIPS))


def render(cfg: Config, product: dict, d: dict) -> dict:
    """Make the interior, the cover and the pictures (about a second)."""
    pid, f, fam = product["id"], files(cfg, product["id"]), discovery.family_for(product)
    f["meta"].unlink(missing_ok=True)       # an interrupted run must not look finished
    out = planner.render(product, fam.key, f["interior"], title=d["title"], subtitle=d["subtitle"], author=d["author"], size=TRIM)
    tasks = [t for s in product["sections"] for t in s["items"]][:9]
    kw = {"trim": TRIM, "slug": pid, "title": d["title"], "subtitle": d["subtitle"], "author": d["author"], "tasks": tasks}
    bookcover.render_print_cover(f["cover"], pages=out["pages"], inside=planner.contents_list(product, fam.key), **kw)
    bookcover.render_front_picture(f["front"], **kw)
    previews.render_strips(product, fam.key, f["meta"].parent, slug=pid, title=d["title"], subtitle=d["subtitle"], author=d["author"])
    meta = {"fingerprint": _fingerprint(product, d), "pages": out["pages"], "overflow": out["overflow"], "title": d["title"]}
    tmp = f["meta"].with_suffix(".tmp")
    tmp.write_text(json.dumps(meta))
    tmp.replace(f["meta"])
    return meta


def ensure_files(cfg: Config, product: dict, d: dict) -> dict:
    if current(cfg, product, d):
        return json.loads(files(cfg, product["id"])["meta"].read_text())
    return render(cfg, product, d)


# --------------------------------------------------------------------- checks

def _pdf_facts(path: Path) -> dict:
    """Page sizes and fonts, read from the PDF itself."""
    data = path.read_bytes()
    boxes = {tuple(round(float(x), 1) for x in m.split()) for m in re.findall(rb"/MediaBox\s*\[\s*([\d. ]+)\]", data)}
    fonts = {m.decode() for m in re.findall(rb"/BaseFont\s*/([^\s/>]+)", data)}
    return {"pages": len(re.findall(rb"/Type\s*/Page[^s]", data)), "boxes": boxes, "fonts": fonts,
            "embedded": bool(fonts) and all("+" in x for x in fonts) and b"/FontFile2" in data,
            "encrypted": b"/Encrypt" in data}


def _strip_ok(path: Path) -> bool:
    with Image.open(path) as img:
        return img.size == previews.STRIP and img.mode == "RGB" and img.format == "JPEG" and path.stat().st_size < previews.STRIP_MAX_BYTES


def check(cfg: Config, product: dict, d: dict) -> list[dict]:
    """The book against KDP's published rules. Each: name, ok, detail."""
    f = files(cfg, product["id"])
    out = []

    def add(name, ok, detail=""):
        out.append({"name": f"book: {name}", "ok": bool(ok), "detail": str(detail)})

    if not all(f[k].is_file() for k in ("interior", "cover", "front", "meta", *STRIPS)):
        add("files made", False, "interior, cover or a picture is missing")
        return out
    meta = json.loads(f["meta"].read_text())
    inside, cover = _pdf_facts(f["interior"]), _pdf_facts(f["cover"])
    n = inside["pages"]
    add("24 to 110 pages, even number", planner.MIN_PAGES <= n <= planner.MAX_PAGES and n % 2 == 0, f"{n} pages")
    add("page count matches the listing", n == d["pages"] == meta["pages"], f"{n} in the file, {d['pages']} in the listing")
    add("pages are 8.5 x 11 in", inside["boxes"] == {(0.0, 0.0, round(TRIM[0], 1), round(TRIM[1], 1))}, inside["boxes"])
    add("fonts are embedded", inside["embedded"] and cover["embedded"], ", ".join(sorted(inside["fonts"] | cover["fonts"])))
    add("not locked", not inside["encrypted"] and not cover["encrypted"])
    want = tuple(round(x, 1) for x in (0.0, 0.0, *bookcover.full_size(n, TRIM)))
    add("cover fits the page count", cover["boxes"] == {want} and cover["pages"] == 1, f"{cover['boxes']} expected {want}")
    add("cover file under 40 MB", f["cover"].stat().st_size < 40_000_000, f"{f['cover'].stat().st_size // 1000} kB")
    add("every task fits on its page", not meta["overflow"], "; ".join(meta["overflow"][:3]))
    text = " ".join([d["title"], d["subtitle"], d["author"], product["intro"], *(s["heading"] for s in product["sections"]),
                     *(t for s in product["sections"] for t in s["items"])])
    odd = planner.unsupported(text)
    add("every character prints", not odd, "can't print: " + " ".join(odd) if odd else "")
    add("title and subtitle under 200 characters", len(d["title"]) + len(d["subtitle"]) < 200, len(d["title"]) + len(d["subtitle"]))
    add("up to 7 keywords of 50 characters", 1 <= len(d["tags"]) <= 7 and all(len(t) <= 50 for t in d["tags"]), len(d["tags"]))
    if "description_html" in d:
        tags = {t.lower() for t in re.findall(r"</?([a-zA-Z0-9]+)", d["description_html"])}
        add("description uses only allowed formatting", tags <= KDP_HTML_TAGS and len(d["description_html"]) <= 4000,
            f"{len(d['description_html'])} characters")
        add("price leaves you a royalty", d["price"] >= d["lowest_price"], f"{d['price']:.2f}, lowest possible {d['lowest_price']:.2f}")
        add("pictures of the inside fit Amazon's rules", all(_strip_ok(f[k]) for k in STRIPS), "3 JPEG pictures, 1940 x 600, under 2 MB")
    bad = discovery.problems(d, "kdp" if "description_html" in d else "google_books")
    add("listing text follows the rules", not bad, "; ".join(bad))
    return out


# -------------------------------------------------------------- upload package

def week_start(at: datetime | None = None) -> datetime:
    """KDP's weekly limit starts again on Sunday at 00:00 UTC."""
    at = (at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return (at - timedelta(days=(at.weekday() + 1) % 7)).replace(hour=0, minute=0, second=0, microsecond=0)


def kdp_slots(conn, at: datetime | None = None) -> dict:
    """How many new paperbacks KDP would still take from the owner this week."""
    start = week_start(at)
    used = conn.execute(
        "SELECT COUNT(DISTINCT product_id) n FROM listing_log WHERE marketplace = 'kdp' AND at >= ? AND (action = 'submitted'"
        " OR (action = 'published' AND product_id NOT IN (SELECT product_id FROM listing_log WHERE marketplace = 'kdp'"
        " AND action = 'submitted' AND at < ?)))", (start.isoformat(timespec="seconds"), start.isoformat(timespec="seconds"))).fetchone()["n"]
    return {"used": used, "left": max(0, KDP_TITLES_PER_WEEK - used), "limit": KDP_TITLES_PER_WEEK,
            "resets_at": (start + timedelta(days=7)).isoformat(timespec="seconds")}


def copy_fields(d: dict, mp: str) -> list[dict]:
    out = [("Title", d["title"]), ("Subtitle", d["subtitle"]), ("Author", d["author"]), ("Description", d["description"])]
    if mp == "kdp":
        out += [(f"Keyword {i}", k) for i, k in enumerate(d["tags"], 1)]
    out.append(("Price", f"{d['price']:.2f}"))
    if d.get("description_html"):
        out.append(("Description with formatting (only for the editor's Source view)", d["description_html"]))
    return [{"label": k, "value": v} for k, v in out if v]


def _kdp_sheet(pid: str, d: dict) -> str:
    keywords = "\n".join(f"{i}. {k}" for i, k in enumerate(d["tags"], 1))
    pictures = "\n".join(f"   - `amazon-kdp/{x['file']}`: {x['alt']}" for x in d["pictures"])
    return f"""# Put "{d['title']}" on Amazon as a paperback

About 10 minutes, and free. Amazon has no way for software to upload books and allows only you to use your account, so this
part is yours. Everything is ready in this folder. The Control Center has a copy button for each field.

You need a free account at https://kdp.amazon.com first (tax details and a bank account; Amazon doesn't pay to PayPal).
Amazon takes 2 new paperbacks a week from each account, counted from Sunday 00:00 UTC.

Start: https://kdp.amazon.com/en_US/bookshelf, then **Create** and **Paperback**.

## Page 1: Paperback Details

1. Language: English. Title, subtitle, author, description: copy from below, exactly as they are printed on the cover. Amazon locks
   title, subtitle and author 72 hours after the book goes on sale. To use another author name, change it in the Control Center first.
2. Publishing rights: you own the rights (not public domain). Adult content: No.
3. Primary marketplace: Amazon.com. Categories: pick up to 3, the closest you can find to: {'; '.join(d['categories'])}.
4. Tick **Low-content book**. Planners must have this, or Amazon rejects them.
5. Keywords: one phrase in each box, from the list below.

## Page 2: Paperback Content

1. ISBN: choose to publish **without an ISBN** (allowed for low-content books, and free).
2. Print options: **black and white interior, white paper**; trim size **8.5 x 11 in**; bleed **No Bleed**; cover finish: either.
3. Manuscript: upload `amazon-kdp/{pid}-interior.pdf` ({d['pages']} pages).
4. Cover: choose to upload a cover you already have, then `amazon-kdp/{pid}-cover.pdf`. Leave the "has a barcode" box empty.
5. **AI-generated content: Yes.** Amazon requires this answer. It then asks about three things:
   - Text: {d['ai_text']} Choose the option closest to "entire work, with minimal or no editing".
   - Images: {d['ai_images']}
   - Translations: {d['ai_translations']}
6. Open the previewer, look through the pages, and approve.

## Page 3: Rights and Pricing

1. Territories: all. Primary marketplace: Amazon.com.
2. Price: **{d['price']:.2f} USD**. Amazon then pays about **{d['royalty']:.2f}** a copy after printing.
   The lowest price that pays anything is {d['lowest_price']:.2f}.
3. Leave Expanded Distribution off. Don't order proof copies unless you want to: they cost money.
4. Press **Publish Your Paperback Book**.

## Tell YieldFlow

- In the Control Center press **I've submitted it**, or run `yieldflow submitted {pid} kdp`.
- Amazon checks the book: usually up to 72 hours, longer for your first one, and sometimes 3 to 4 weeks for planners.
- When it is on sale, paste its Amazon address, or run `yieldflow listed {pid} kdp https://www.amazon.com/dp/...`.

## {INSIDE_HEADING}

About 5 minutes, free, and worth doing. Amazon shows no sample pages for planners without an ISBN, so people see only the cover
until you add pictures of the inside. Amazon calls this A+ Content. The three pictures are ready in this folder. They show real pages.

1. On KDP open **Marketing**, go to **A+ Content**, choose Amazon.com and press **Manage A+ Content**, then **Start creating A+ content**.
2. Content name: anything, for example the book's title. Language: English.
3. Press **Add module** and choose **Standard Image & Text Overlay** (light or dark, it doesn't matter). Do this three times, with one
   picture in each. Leave the text boxes empty. If it asks you to describe a picture, use these words:
{pictures}
4. **Next: Apply ASINs**, search for this book, **Apply ASINs**, **Next: Review and Submit**, then **Submit for approval**.
5. Amazon checks it, usually within 8 business days. Press **Done** in the Control Center, or run
   `yieldflow eligibility --confirm kdp inside_shown --product {pid}`.

---

## Title

{d['title']}

## Subtitle

{d['subtitle']}

## Author

{d['author']}

## Description

{d['description']}

## Keywords

{keywords}
"""


def _google_sheet(pid: str, d: dict) -> str:
    return f"""# Put "{d['title']}" on Google Play Books

About 5 minutes, and free. Google has no upload route for software without ISBNs, so this part is yours. Everything is ready in this folder.

You need a free partner account at https://play.google.com/books/publish first (bank account and US tax details). Google
reviews new accounts, which can take weeks. Ask your accountant who has to collect US sales tax there: Google doesn't say clearly.

1. **Book Catalog**, then **Add book**. Say you don't have an ISBN: Google gives the book its own number.
2. Title, subtitle, description: copy from below. Contributor: {d['author']} (author). Language: English. Genre: the closest you
   can find to: {'; '.join(d['categories'])}.
3. Content: upload `google-play-books/{pid}.pdf` and the cover `google-play-books/{pid}-cover.jpg`.
4. Copy protection (DRM): **off**. Google requires this for books people write in or print.
5. Price: **{d['price']:.2f} USD**, all countries. Google pays 70%, about {d['royalty']:.2f} a copy.
6. Publish.

When it is on sale, paste its Google Play address in the Control Center, or run
`yieldflow listed {pid} google_books https://play.google.com/store/books/details?id=...`.

---

## Title

{d['title']}

## Subtitle

{d['subtitle']}

## Description

{d['description']}
"""


class NotReady(ValueError):
    """The book can't be uploaded as it is; the message says why."""


def prepare_package(conn, cfg: Config, pid: str, mp: str) -> Path:
    """Make sure the upload package in the listing queue is complete and says
    what the catalogue says, then return its instruction sheet. Also makes the
    book for products finished before books existed (no AI needed)."""
    from .. import pipeline
    from . import catalogue

    folder = cfg.queue_dir / pid
    if not folder.is_dir():
        raise NotReady("Its listing folder is missing. Press Retry on the product, or run: yieldflow run")
    product = catalogue.product(conn, cfg, pid)
    if not product["has_planner"]:
        row = conn.execute("SELECT content_json, brief_json, price FROM products WHERE id = ?", (pid,)).fetchone()
        pipeline.render_planner(conn, cfg, pid, json.loads(row["content_json"]), json.loads(row["brief_json"]), row["price"])
        product = catalogue.product(conn, cfg, pid)
    d = catalogue.details(conn, cfg, pid, mp)
    ensure_files(cfg, product, d)
    bad = [f"{c['name'].removeprefix('book: ')} ({c['detail']})" for c in check(cfg, product, d) if not c["ok"]]
    if bad:
        raise NotReady("The book didn't pass its check: " + "; ".join(bad))
    return write_package(cfg, product, d, mp, folder)


def package_current(conn, cfg: Config, pid: str, mp: str) -> bool:
    """False once the title, the wording, the price or the author changed after the package was made."""
    from . import catalogue

    d = catalogue.details(conn, cfg, pid, mp)
    try:
        made = json.loads((cfg.queue_dir / pid / FOLDERS[mp] / "listing.json").read_text())
    except (OSError, ValueError):
        return False
    return made == json.loads(json.dumps(d)) and current(cfg, catalogue.product(conn, cfg, pid), d)


def write_package(cfg: Config, product: dict, d: dict, mp: str, folder: Path) -> Path:
    """Put the upload package for one bookshop into ``folder``. Returns the sheet."""
    pid, f = product["id"], files(cfg, product["id"])
    ensure_files(cfg, product, d)
    out = folder / FOLDERS[mp]
    out.mkdir(parents=True, exist_ok=True)
    if mp == "kdp":
        shutil.copy2(f["interior"], out / f"{pid}-interior.pdf")
        shutil.copy2(f["cover"], out / f"{pid}-cover.pdf")
        for k, x in zip(STRIPS, d["pictures"]):
            shutil.copy2(f[k], out / x["file"])
        text = _kdp_sheet(pid, d)
    else:
        # The colour planner buyers download, with the author's name instead of the shop's.
        planner.render(product, discovery.family_for(product).key, out / f"{pid}.pdf", title=d["title"], subtitle=d["subtitle"],
                       author=d["author"], accent=images.palette_for(pid)[0], print_book=False)
        shutil.copy2(f["front"], out / f"{pid}-cover.jpg")
        text = _google_sheet(pid, d)
    (out / "listing.json").write_text(json.dumps(d, indent=2))
    sheet = folder / SHEETS[mp]
    sheet.write_text(text)
    return sheet


# -------------------------------------------------------------- links

ASIN_RE = re.compile(r"\b(B0[A-Z0-9]{8}|\d{9}[\dX])\b")
AMAZON_RE = re.compile(r"^https://(?:www\.)?amazon\.(?:com|ca|co\.uk|de|fr|es|it|nl|pl|se|co\.jp|com\.au)/(?:[^\s?#]*/)?(?:dp|gp/product)/([A-Z0-9]{10})(?:[/?#]\S*)?$")
GOOGLE_RE = re.compile(r"^https://(?:play\.google\.com/store/books/details(?:/[^\s?#]+)?\?(?:\S*&)?id=([A-Za-z0-9_-]{6,20})\S*"
                       r"|books\.google\.com/books\?(?:\S*&)?id=([A-Za-z0-9_-]{6,20})\S*)$")


def clean_link(mp: str, text: str) -> tuple[str, str]:
    """(public link, the marketplace's own id) from what the owner pasted."""
    text = text.strip()
    if mp == "kdp":
        m = AMAZON_RE.match(text)
        asin = m.group(1) if m else (text if ASIN_RE.fullmatch(text) else None)
        if not asin:
            raise ValueError("That doesn't look like an Amazon book. Paste its address (https://www.amazon.com/dp/...) or its 10-character ASIN.")
        return f"https://www.amazon.com/dp/{asin}", asin
    m = GOOGLE_RE.match(text)
    if not m:
        raise ValueError("That doesn't look like a Google Play book (expected https://play.google.com/store/books/details?id=...).")
    vid = m.group(1) or m.group(2)
    return f"https://play.google.com/store/books/details?id={vid}", vid
