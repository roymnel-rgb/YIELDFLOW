"""Where a product can really be bought, and tracked links to it.

A link is "live" only when a stranger could pay real money there today:

- a Gumroad, Payhip or Ko-fi listing whose row in ``listings`` is
  ``published`` or ``verified`` and has a URL,
- the product's recorded Payhip link (``products.payhip_url``),
- the own store, but only once it takes live PayPal payments.

A sandbox (test money) store is never a live link. Nothing here invents a
link: every URL comes from a publish step or from the owner.

UTM parameters (``utm_source``, ``utm_medium``, ``utm_campaign``) are added
so visits and sales can be attributed. Gumroad records them under
Analytics → Links (gumroad.com/help/article/74-the-analytics-dashboard,
read 2026-12-21); the own store has no analytics yet, so its UTM tags are
only useful if one is added later.
"""
from __future__ import annotations

import sqlite3
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..config import Config

# Preference when promoting: marketplaces that collect sales tax for the
# owner first (Gumroad and Payhip are merchant/tax collectors), then the own
# store when live, then Ko-fi (no tax handling).
PREFERENCE = ["gumroad", "payhip", "store", "kofi"]
LIVE_STATES = ("published", "verified")


def utm(url: str, source: str, medium: str, campaign: str, content: str | None = None) -> str:
    """``url`` with UTM parameters set (existing ones of the same name are replaced)."""
    parts = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
         if k not in ("utm_source", "utm_medium", "utm_campaign", "utm_content")]
    q += [("utm_source", source), ("utm_medium", medium), ("utm_campaign", campaign)]
    if content:
        q.append(("utm_content", content))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q), parts.fragment))


def live_links(conn: sqlite3.Connection, cfg: Config, pid: str) -> dict[str, str]:
    """Marketplace → public URL, for every place this product can be bought for real today."""
    out: dict[str, str] = {}
    for r in conn.execute("SELECT marketplace, state, url FROM listings WHERE product_id = ?", (pid,)):
        if r["state"] in LIVE_STATES and r["url"] and r["url"].startswith("https://"):
            if r["marketplace"] == "store" and cfg.paypal_env != "live":
                continue  # sandbox store: test money only, never promoted
            out[r["marketplace"]] = r["url"]
    row = conn.execute("SELECT payhip_url, store_published_at FROM products WHERE id = ?", (pid,)).fetchone()
    if row is not None:
        if row["payhip_url"] and "payhip" not in out:
            out["payhip"] = row["payhip_url"]
        if row["store_published_at"] and cfg.paypal_env == "live" and cfg.store_url and "store" not in out:
            out["store"] = f"{cfg.store_url}/p/{pid}.html"
    return out


def best_link(conn: sqlite3.Connection, cfg: Config, pid: str) -> tuple[str, str] | None:
    """(marketplace, url) of the preferred live listing, or None if it can't be bought anywhere."""
    links = live_links(conn, cfg, pid)
    for mp in PREFERENCE:
        if mp in links:
            return mp, links[mp]
    return None
