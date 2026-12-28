"""Daily Pinterest pins, made so posting one takes the owner a few clicks.

Off unless the owner sets ``[marketing] daily_pin = true``: since 2026-12-28
he doesn't want to post anything by hand, and nothing depends on it.

Pinterest's API keeps pins private until an app has Standard access, so a
person posts them. YieldFlow does the rest: one fresh pin is always waiting,
and the Control Center shows it when it opens.

- Each product gives a series of different pictures: its cover, one per
  section (a few of the section's real checklist lines) and "what's inside".
  A new picture counts as a fresh pin even when the link is the same; the same
  picture with new words does not
  (support.tailwindapp.com/en/articles/13853289, read 2026-12-26).
- Words and lines come only from the product's own QA-checked content.
- One pin a day, never the same picture twice. When every picture is used
  there is no pin until a new product is on sale.
- Only products that can be bought for real get pins (``links.live_links``).

Pictures of waiting pins are also put on the owner's website, because
Pinterest's own Save link (developers.pinterest.com/docs/web-features/buttons)
fills in picture, link and description from a public picture address. The
owner still picks the board and presses Save himself.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

from ..config import Config
from ..publishing.marketplaces import picture_online
from ..render import images
from . import promotions
from .links import best_link, live_links, utm

SAVE_URL = "https://www.pinterest.com/pin/create/button/"
KEEP_DAYS = 14   # how long a used pin's picture stays on the website
CHANNEL = next(c for c in promotions.CHANNELS if c.name == "pinterest")


@dataclass
class Variant:
    key: str
    title: str
    text: str
    heading: str = ""
    lines: tuple[str, ...] = ()
    more: int = 0


def variants(content: dict) -> list[Variant]:
    """Every different pin this product can give, in posting order."""
    title = content.get("title", "")
    promo, listing = content.get("promo", {}), content.get("listing", {})
    lead = promo.get("short_post") or content.get("subtitle", "")
    out = [Variant("cover", *promotions.compose(CHANNEL, content, ""))]
    bullets = tuple(listing.get("bullet_points", [])[:6])
    inside = Variant("inside", f"What's inside: {title}", f"{lead} Inside: {'; '.join(bullets)}.", "What's inside", bullets)
    for i, s in enumerate(content.get("sections", []), 1):
        items = s.get("items", [])
        if len(items) < 3:
            continue
        shown = tuple(items[:6])
        out.append(Variant(f"section-{i}", f"{s['heading']}: {title}",
                           f"{s['heading']}: {'; '.join(shown[:3])}. From the printable {title}. {lead}",
                           s["heading"], shown, len(items) - len(shown)))
    if bullets:
        out.insert(min(2, len(out)), inside)
    for v in out:
        v.title = promotions._clip(v.title, CHANNEL.max_title)
        v.text = promotions._clip(v.text, CHANNEL.max_text)
    return out


def _waiting(conn: sqlite3.Connection, cfg: Config) -> sqlite3.Row | None:
    """The prepared pin to post next; one whose listing is no longer live is passed over."""
    for r in conn.execute("SELECT * FROM promotions WHERE channel = 'pinterest' AND state = 'prepared' ORDER BY prepared_at, id"):
        if r["image"] and (_folder(cfg, r["product_id"]) / r["image"]).is_file() \
                and r["marketplace"] in live_links(conn, cfg, r["product_id"]):
            return r
    return None


def _folder(cfg: Config, pid: str) -> Path:
    return cfg.home / "promotions" / pid


def ensure_next(conn: sqlite3.Connection, cfg: Config) -> sqlite3.Row | None:
    """The pin to post next, making it if none is waiting. None when nothing
    is on sale or every picture has been used."""
    promotions.ensure_schema(conn)
    row = _waiting(conn, cfg)
    if row is not None:
        return row
    # The product whose last pin is oldest goes first, so products take turns.
    products = conn.execute(
        "SELECT id, content_json, (SELECT MAX(prepared_at) FROM promotions m WHERE m.product_id = p.id AND m.channel = 'pinterest') AS last"
        " FROM products p WHERE stage IN ('awaiting_publish', 'published') AND content_json IS NOT NULL"
        " ORDER BY last IS NOT NULL, last, created_at, id").fetchall()
    for p in products:
        best = best_link(conn, cfg, p["id"])
        if not best:
            continue
        content = json.loads(p["content_json"])
        used = {r["variant"] for r in conn.execute(
            "SELECT variant FROM promotions WHERE product_id = ? AND channel = 'pinterest'", (p["id"],))}
        for v in variants(content):
            if v.key in used:
                continue
            name = CHANNEL.image if v.key == "cover" else f"pin-{v.key}.png"
            target = _folder(cfg, p["id"]) / name
            if v.key == "cover":
                images.render_pin(content["title"], content.get("subtitle", ""), p["id"], target)
            else:
                images.render_list_pin(v.heading, list(v.lines), v.more, content["title"], f"{p['id']}:{v.key}", target)
            link = utm(best[1], "pinterest", "social", p["id"], v.key)
            try:
                promotions.add(conn, cfg, p["id"], CHANNEL, best[0], link, v.title, v.text, name, content["title"], v.key)
            except sqlite3.IntegrityError:
                pass  # the background run made the same pin a moment ago
            return _waiting(conn, cfg)
    return None


def _local_day(ts: str) -> date:
    return datetime.fromisoformat(ts).astimezone().date()


def posted_on(conn: sqlite3.Connection, day: date) -> bool:
    row = conn.execute("SELECT MAX(published_at) t FROM promotions WHERE channel = 'pinterest'"
                       " AND state IN ('published', 'verified', 'reported')").fetchone()
    return bool(row["t"]) and _local_day(row["t"]) == day


def public_name(row: sqlite3.Row) -> str:
    return f"{row['product_id']}-{row['variant']}.png"


def site_images(conn: sqlite3.Connection, cfg: Config) -> list[tuple[str, Path]]:
    """Pictures the website should carry: waiting pins and recently used ones."""
    if not cfg.store_url or not cfg.marketing_daily_pin:
        return []
    promotions.ensure_schema(conn)
    since = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat(timespec="seconds")
    out = []
    for r in conn.execute("SELECT * FROM promotions WHERE channel = 'pinterest' AND image IS NOT NULL"
                          " AND (state = 'prepared' OR (state != 'skipped' AND published_at > ?)) ORDER BY id", (since,)):
        src = _folder(cfg, r["product_id"]) / r["image"]
        if src.is_file():
            out.append((public_name(r), src))
    return out


def save_link(cfg: Config, row: sqlite3.Row, fetch) -> str | None:
    """Pinterest's Save page with this pin filled in, or None while its picture
    is not on the website yet."""
    if not cfg.store_url:
        return None
    media = f"{cfg.store_url}/pins/{public_name(row)}"
    if not picture_online(media, fetch):
        return None
    return SAVE_URL + "?" + urlencode({"url": row["link"], "media": media, "description": row["text"]})


def today(conn: sqlite3.Connection, cfg: Config, fetch, snoozed: str | None = None, day: date | None = None) -> dict:
    """Everything the Control Center's pin window shows."""
    day = day or datetime.now().astimezone().date()
    if not cfg.marketing_daily_pin:
        return {"day": day.isoformat(), "posted_today": False, "pin": None, "due": False, "off": True, "why": "Daily pins are switched off."}
    row = ensure_next(conn, cfg)
    done = posted_on(conn, day)
    out = {"day": day.isoformat(), "posted_today": done, "pin": None,
           "due": row is not None and not done and snoozed != day.isoformat()}
    if row is None:
        anything = any(live_links(conn, cfg, r["id"]) for r in conn.execute("SELECT id FROM products"))
        out["why"] = ("Every pin picture has been used. New ones come with the next product that goes on sale." if anything else
                      "Pins start once a product is really on sale, so that every pin leads somewhere people can buy.")
        return out
    out["pin"] = {"id": row["id"], "product": row["product_id"], "title": row["title"], "text": row["text"], "link": row["link"],
                  "image": f"promo/{row['image']}", "file_name": public_name(row), "save_url": save_link(cfg, row, fetch)}
    return out
