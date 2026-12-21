"""Free organic marketing.

Posting is outward-facing, so it is an owner switch (``[marketing] enabled``,
default off). Only products that can really be bought are promoted: ones on
Gumroad, Payhip or Ko-fi, or on the own store once it takes live payments
(``links.live_links``). A sandbox (test money) store is never advertised.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from .. import control
from ..config import Config
from ..db import log_event, now

MAX_POST = 300


def _buy_url(conn: sqlite3.Connection, cfg: Config, row: sqlite3.Row, source: str = "bluesky") -> str | None:
    """The product's preferred live listing (Gumroad, Payhip, live own store,
    Ko-fi), tagged with UTM parameters for ``source``. None when it can't be
    bought anywhere."""
    from .links import best_link, utm

    best = best_link(conn, cfg, row["id"])
    return utm(best[1], source, "social", row["id"]) if best else None


def compose(cfg: Config, row: sqlite3.Row, url: str) -> str:
    """Post text from QA-checked promo copy, labelled as coming from the shop."""
    content = json.loads(row["content_json"])
    tags = " ".join("#" + "".join(w.capitalize() for w in t.split()) for t in content["listing"].get("tags", [])[:3])
    lead = f"New in the {cfg.store_name} shop: " if cfg.store_name else "New in our shop: "
    body = content["promo"]["short_post"].strip()
    price = f" {row['price']:.2f} {cfg.currency}." if row["price"] else ""
    text = f"{lead}{body}{price}"
    if len(text) + 1 + len(tags) <= MAX_POST:
        text = f"{text}\n{tags}" if tags else text
    if len(text) > MAX_POST:
        text = text[: MAX_POST - 1].rsplit(" ", 1)[0] + "…"
    return text


def pick(conn: sqlite3.Connection, cfg: Config, today: datetime | None = None) -> sqlite3.Row | None:
    """Next product to promote: never-posted first, then the least recently
    posted one if it is at least ``repost_days`` old. At most
    ``posts_per_day`` posts in any 24 hours."""
    today = today or datetime.now(timezone.utc)
    since = (today - timedelta(days=1)).isoformat(timespec="seconds")
    recent = conn.execute("SELECT COUNT(*) n FROM marketing_posts WHERE platform = 'bluesky' AND posted_at > ?", (since,)).fetchone()["n"]
    if recent >= cfg.marketing_posts_per_day:
        return None
    cutoff = (today - timedelta(days=cfg.marketing_repost_days)).isoformat(timespec="seconds")
    rows = conn.execute(
        """SELECT p.*, (SELECT MAX(posted_at) FROM marketing_posts m WHERE m.product_id = p.id AND m.platform = 'bluesky') AS last_post
           FROM products p WHERE p.stage IN ('awaiting_publish', 'published') ORDER BY last_post IS NOT NULL, last_post, p.updated_at DESC"""
    ).fetchall()
    for r in rows:
        if not _buy_url(conn, cfg, r):
            continue
        if r["last_post"] is None or r["last_post"] < cutoff:
            return r
    return None


def run_marketing(conn: sqlite3.Connection, cfg: Config, client=None, dry_run: bool = False, today: datetime | None = None) -> dict:
    out: dict = {"posted": None}
    if control.is_paused(conn):
        return {"skipped": "paused"}
    if not cfg.marketing_enabled and not dry_run:
        return {"skipped": "marketing is off (owner switch: [marketing] enabled = true)"}
    row = pick(conn, cfg, today)
    if row is None:
        return {"skipped": "nothing to post right now"}
    url = _buy_url(conn, cfg, row)
    text = compose(cfg, row, url)
    content = json.loads(row["content_json"])
    out["preview"] = {"product": row["id"], "text": text, "link": url}
    if dry_run:
        return out
    if client is None:
        from .bluesky import Bluesky

        bs = cfg.secrets.get("bluesky", {})
        if not bs.get("handle") or not bs.get("app_password"):
            return {"skipped": "Bluesky not connected (SETUP_CHECKLIST.md)"}
        client = Bluesky(bs["handle"], bs["app_password"])
    client.ensure_bot_label()
    thumb = None
    square = cfg.work_dir / row["id"] / "square.png"
    if square.exists() and square.stat().st_size <= 1_000_000:
        thumb = client.upload_image(square.read_bytes())
    uri = client.post_link(text, url, content["title"], content["subtitle"], thumb)
    with conn:
        conn.execute(
            "INSERT INTO marketing_posts (platform, product_id, uri, text, link, posted_at) VALUES ('bluesky', ?, ?, ?, ?, ?)",
            (row["id"], uri, text, url, now()),
        )
        log_event(conn, row["id"], "marketing:bluesky", uri)
    out["posted"] = uri
    return out
