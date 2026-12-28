"""Promotion approval queue for channels YieldFlow may not post to itself.

Why a queue: on most channels automated posting is forbidden, paid, or needs
an approval YieldFlow doesn't have (checked 2026-12-21, see
``docs/MARKETING.md``). So YieldFlow *prepares* each post (text from the
product's QA-checked promo copy, the right image, a UTM-tagged link to a live
listing), and the owner posts it by hand and pastes the post's public URL
back. Nothing is ever counted as published without that URL.

States (``promotions.state``)::

    prepared --owner posts it, records URL--> published --page answers--> verified
    prepared --owner posts it, gives no address--> reported
    prepared --owner skips it--> skipped

``reported`` means "the owner says they posted it": it leaves the to-do list but
is not counted as published. Pinterest gets a series of different pins per
product (``variant``, see ``pins.py``); every other channel gets one post.

Rules:

- Only products with a live listing (``links.best_link``) get promotions. A
  sandbox store is never promoted.
- Copy comes only from the product's stored, QA-checked text. No new claims,
  no prices invented, no "limited time" pressure, no fake scarcity or reviews.
- Channels are picked from the product's intended audience (``CHANNELS``).
- One promotion per product, channel, listing link and variant; re-preparing is a
  no-op, so the queue never fills with duplicates.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
from dataclasses import dataclass, field

from .. import control
from ..config import Config
from ..db import log_event, now
from .links import best_link, utm

SCHEMA = """
CREATE TABLE IF NOT EXISTS promotions (
    id INTEGER PRIMARY KEY,
    product_id TEXT NOT NULL,
    channel TEXT NOT NULL,
    variant TEXT NOT NULL DEFAULT 'cover',
    state TEXT NOT NULL,            -- prepared | published | verified | reported | skipped
    link TEXT NOT NULL,             -- the UTM-tagged listing URL the post must use
    marketplace TEXT NOT NULL,      -- where that link sells it
    title TEXT,
    text TEXT NOT NULL,
    image TEXT,                     -- file in the promotion folder, if any
    file TEXT NOT NULL,             -- the instructions sheet for the owner
    post_url TEXT,                  -- the public post, pasted by the owner
    prepared_at TEXT NOT NULL,
    published_at TEXT,
    verified_at TEXT,
    last_error TEXT,
    UNIQUE (product_id, channel, marketplace, variant)
);
"""

STATES = ("prepared", "published", "verified", "reported", "skipped")


@dataclass
class Channel:
    name: str
    label: str
    audience_words: tuple[str, ...]   # empty = suits every audience
    image: str | None                  # file in the listing-queue images folder
    how: str                           # plain-English posting steps
    rules: str                         # the platform rule that makes this manual
    max_title: int = 100
    max_text: int = 500
    post_url_re: str = r"https://"
    extra: dict = field(default_factory=dict)


# Every channel here is free. Each "rules" line says why YieldFlow does not
# post there by itself. Sources are listed in docs/MARKETING.md.
CHANNELS: list[Channel] = [
    Channel(
        "pinterest", "Pinterest", (), "promo-pin-1000x1500.png",
        "On pinterest.com (signed in as yourself), click Create → Pin. Upload the picture, paste the title, "
        "description and link below, choose a board that matches the topic, and publish. Then copy the pin's "
        "address (it looks like https://www.pinterest.com/pin/123...).",
        "Pinterest's API only makes pins public with Standard access, which needs an approved app and a demo "
        "video (developers.pinterest.com/docs/key-concepts/access-tiers). Trial-access pins are visible only to you.",
        max_title=100, max_text=500, post_url_re=r"https://([a-z]+\.)?pinterest\.[a-z.]+/pin/\d+",
    ),
    Channel(
        "facebook", "Facebook (your own profile or Page)", (), "promo-square-1080.png",
        "Post it on your own Facebook profile or your own Page with the picture. Only share in a group if that "
        "group's rules allow promotion, and say plainly that you made it. Then copy the post's address "
        "(click the post's time stamp to open it).",
        "Posting to a Page by API needs Meta's app review, and Meta removed the Groups posting API in 2024. "
        "Posting by hand needs neither.",
        max_title=0, max_text=600, post_url_re=r"https://(www\.|m\.)?facebook\.com/",
    ),
    Channel(
        "linkedin", "LinkedIn", ("professional", "business", "work", "office", "career", "manager"), "promo-square-1080.png",
        "Post it from your own LinkedIn profile with the picture. Then copy the post's link (… menu → Copy link to post).",
        "LinkedIn's free Share on LinkedIn API could post for you, but YieldFlow doesn't use it yet; "
        "one post by hand takes a minute.",
        max_title=0, max_text=700, post_url_re=r"https://(www\.)?linkedin\.com/",
    ),
    Channel(
        "reddit", "Reddit (only where the community allows it)",
        ("student", "beginner", "family", "camp", "home", "renter", "homeowner", "professional"), None,
        "Only post in a community whose rules (sidebar → Rules) allow sharing things you sell; many don't. "
        "Say that you made it. Prefer answering a question someone actually asked, with the link only if it helps. "
        "Then copy the post's or comment's address.",
        "Reddit's API terms exclude commercial use without an agreement, and its self-promotion guidance asks "
        "people to take part in a community, not just post links. So YieldFlow never posts to Reddit.",
        max_title=300, max_text=1500, post_url_re=r"https://(www\.|old\.)?reddit\.com/r/",
    ),
]

# Channels considered and not prepared yet, with the reason (shown in reports).
NOT_PREPARED = {
    "youtube_shorts": "needs a short video; YieldFlow can't make product videos yet",
    "tiktok": "needs a short video; YieldFlow can't make product videos yet",
    "instagram": "Instagram posts from a computer need Meta's app review or a phone; covered by the Metricool CSV if you use it",
    "email": "permission-based email needs subscribers first: Gumroad lets buyers follow you, then you can email them from Gumroad",
    "gumroad_discover": "Gumroad lists products in Discover only after $100 of genuine sales and a risk review (help article 79)",
    "google_search": "automatic: Gumroad product pages are public; the own store's pages are indexable only when it takes live payments",
}


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    if "variant" not in _columns(conn):
        _add_variant(conn)


def _columns(conn: sqlite3.Connection) -> list[str]:
    return [r[1] for r in conn.execute("PRAGMA table_info(promotions)")]


def _add_variant(conn: sqlite3.Connection) -> None:
    """Databases from before the daily pins: SQLite can't change a UNIQUE rule
    in place, so the table is rebuilt in one transaction, keeping every row."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        old = _columns(conn)
        if "variant" not in old:  # another YieldFlow process may just have done it
            cols = ", ".join(old)
            conn.execute("ALTER TABLE promotions RENAME TO promotions_old")
            conn.execute(SCHEMA)
            conn.execute(f"INSERT INTO promotions ({cols}) SELECT {cols} FROM promotions_old")
            conn.execute("DROP TABLE promotions_old")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def channels_for(audience: str) -> list[Channel]:
    text = (audience or "").lower()
    return [c for c in CHANNELS if not c.audience_words or any(w in text for w in c.audience_words)]


def _clip(text: str, n: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if n <= 0 or len(text) <= n:
        return text
    return text[: n - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def compose(channel: Channel, content: dict, link: str) -> tuple[str, str]:
    """(title, text) for a channel, from the product's own stored copy only."""
    promo = content.get("promo", {})
    listing = content.get("listing", {})
    title = _clip(promo.get("pin_title") or content.get("title", ""), channel.max_title) if channel.max_title else ""
    if channel.name == "pinterest":
        body = promo.get("pin_description") or listing.get("description", "")
        return title, _clip(body, channel.max_text)
    bullets = [b for b in listing.get("bullet_points", [])][:4]
    lines = [promo.get("short_post") or content.get("subtitle", "")]
    if bullets:
        lines.append("")
        lines += [f"• {b}" for b in bullets]
    if channel.name == "reddit":
        lines = ["I made a printable for this and thought it might help someone here."] + [""] + lines
    lines += ["", link]
    text = "\n".join(lines).strip()
    if len(text) > channel.max_text:
        head = _clip("\n".join(lines[:-1]), channel.max_text - len(link) - 2)
        text = f"{head}\n\n{link}"
    return title, text


def _sheet(channel: Channel, title: str, text: str, link: str, image: str | None, pid: str, pid_title: str, promo_id: int) -> str:
    parts = [f"# Post on {channel.label}: {pid_title}", "",
             "YieldFlow is not allowed to post here by itself, so this one is for you.",
             f"Why: {channel.rules}", "", "## Steps", channel.how, ""]
    if image:
        parts += [f"Picture: `{image}` (in this folder)", ""]
    if title:
        parts += ["## Title", "", title, ""]
    parts += ["## Text", "", text, "", "## Link (keep it exactly like this, it tracks visits)", "", link, "",
              "## When it's live", "",
              f"Paste the post's address into the Control Center, or type:  yieldflow promoted {promo_id} <post address>",
              f"Not posting this one?  yieldflow promoted {promo_id} --skip", "",
              "Never buy likes, followers or reviews, and never post the same thing repeatedly: platforms treat that as spam."]
    return "\n".join(parts) + "\n"


def add(conn: sqlite3.Connection, cfg: Config, pid: str, ch: Channel, marketplace: str, link: str, title: str,
        text: str, image: str | None, pid_title: str, variant: str = "cover") -> int:
    """Queue one prepared post and write its instructions sheet."""
    folder = cfg.home / "promotions" / pid
    folder.mkdir(parents=True, exist_ok=True)
    suffix = "" if variant == "cover" else f"-{variant.upper()}"
    sheet = folder / f"POST-ON-{ch.name.upper()}{suffix}.md"
    with conn:
        promo_id = conn.execute(
            "INSERT INTO promotions (product_id, channel, variant, state, link, marketplace, title, text, image, file, prepared_at)"
            " VALUES (?, ?, ?, 'prepared', ?, ?, ?, ?, ?, ?, ?)",
            (pid, ch.name, variant, link, marketplace, title, text, image, str(sheet), now())).lastrowid
        tmp = sheet.with_name("." + sheet.name + ".tmp")
        tmp.write_text(_sheet(ch, title, text, link, image, pid, pid_title, promo_id), encoding="utf-8")
        tmp.replace(sheet)
        log_event(conn, pid, f"promotion:{ch.name}:prepared", str(sheet))
    return promo_id


def prepare(conn: sqlite3.Connection, cfg: Config, log=print) -> dict:
    """Prepare a post per suitable channel for every product with a live listing."""
    ensure_schema(conn)
    out = {"prepared": [], "no_live_listing": []}
    if control.is_paused(conn):
        return {"skipped": "paused"}
    rows = conn.execute("SELECT id, brief_json, content_json FROM products WHERE stage IN ('awaiting_publish', 'published')").fetchall()
    for r in rows:
        best = best_link(conn, cfg, r["id"])
        if not best:
            out["no_live_listing"].append(r["id"])
            continue
        marketplace, url = best
        content = json.loads(r["content_json"] or "{}")
        brief = json.loads(r["brief_json"] or "{}")
        folder = cfg.home / "promotions" / r["id"]
        for ch in channels_for(brief.get("audience", "") + " " + brief.get("topic", "")):
            exists = conn.execute("SELECT id FROM promotions WHERE product_id = ? AND channel = ? AND marketplace = ? AND variant = 'cover'",
                                  (r["id"], ch.name, marketplace)).fetchone()
            if exists:
                continue
            link = utm(url, ch.name, "social", r["id"])
            title, text = compose(ch, content, link)
            image = None
            if ch.image:
                src = cfg.queue_dir / r["id"] / "images" / ch.image
                if src.exists():
                    folder.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, folder / ch.image)
                    image = ch.image
            add(conn, cfg, r["id"], ch, marketplace, link, title, text, image, content.get("title", r["id"]))
            out["prepared"].append(f"{ch.name}:{r['id']}")
    if out["prepared"]:
        log(f"Prepared {len(out['prepared'])} posts for you to publish (yieldflow promotions)")
    return out


def record(conn: sqlite3.Connection, promo_id: int, post_url: str | None = None, skip: bool = False) -> str:
    """The owner says a prepared post is live (with its public URL) or skipped."""
    ensure_schema(conn)
    row = conn.execute("SELECT * FROM promotions WHERE id = ?", (promo_id,)).fetchone()
    if row is None:
        raise ValueError(f"no promotion {promo_id} (see yieldflow promotions)")
    if skip:
        with conn:
            conn.execute("UPDATE promotions SET state = 'skipped' WHERE id = ?", (promo_id,))
            log_event(conn, row["product_id"], f"promotion:{row['channel']}:skipped", "")
        return "skipped"
    post_url = (post_url or "").strip()
    ch = next((c for c in CHANNELS if c.name == row["channel"]), None)
    if not post_url.startswith("https://") or (ch and not re.match(ch.post_url_re, post_url)):
        raise ValueError(f"that doesn't look like a {ch.label if ch else row['channel']} post address: {post_url!r}")
    with conn:
        conn.execute("UPDATE promotions SET state = 'published', post_url = ?, published_at = ?, verified_at = NULL,"
                     " last_error = NULL WHERE id = ?", (post_url, now(), promo_id))
        log_event(conn, row["product_id"], f"promotion:{row['channel']}:published", post_url)
    return "published"


def report(conn: sqlite3.Connection, promo_id: int) -> str:
    """The owner says they posted it but gives no address. It leaves the to-do
    list; without an address it is never counted as published."""
    ensure_schema(conn)
    with conn:
        row = conn.execute("SELECT product_id, channel FROM promotions WHERE id = ?", (promo_id,)).fetchone()
        n = conn.execute("UPDATE promotions SET state = 'reported', published_at = ?, last_error = NULL"
                         " WHERE id = ? AND state = 'prepared'", (now(), promo_id)).rowcount
        if not n:
            raise ValueError("that post isn't waiting to be posted")
        log_event(conn, row["product_id"], f"promotion:{row['channel']}:reported", "posted by the owner, no address given")
    return "reported"


def verify(conn: sqlite3.Connection, fetch=None) -> dict:
    """Check that each recorded post's public address answers. Many sites
    refuse automated requests (Reddit, Facebook); those stay ``published``
    (owner-reported) rather than being marked failed. Only a plain GET of the
    single public URL the owner gave, no sign-in, no scraping of content."""
    from ..publishing.marketplaces import fetch_page

    ensure_schema(conn)
    fetch = fetch or fetch_page
    out = {"verified": [], "unconfirmed": []}
    for r in conn.execute("SELECT id, product_id, channel, post_url FROM promotions WHERE state = 'published'").fetchall():
        try:
            status, _ = fetch(r["post_url"])
        except Exception as e:  # noqa: BLE001 - network refusal is normal for some sites
            status, err = 0, str(e)[:200]
        else:
            err = None if status == 200 else f"HTTP {status}"
        with conn:
            if status == 200:
                conn.execute("UPDATE promotions SET state = 'verified', verified_at = ?, last_error = NULL WHERE id = ?", (now(), r["id"]))
                out["verified"].append(r["id"])
            else:
                conn.execute("UPDATE promotions SET last_error = ? WHERE id = ?", (f"could not confirm automatically: {err}", r["id"]))
                out["unconfirmed"].append(r["id"])
    return out


def summary(conn: sqlite3.Connection) -> list[dict]:
    ensure_schema(conn)
    return [dict(r) for r in conn.execute(
        "SELECT p.*, json_extract(pr.content_json, '$.title') AS product_title FROM promotions p"
        " LEFT JOIN products pr ON pr.id = p.product_id ORDER BY p.state = 'prepared' DESC, p.prepared_at")]
