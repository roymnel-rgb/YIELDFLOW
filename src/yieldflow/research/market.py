"""What similar products cost, how many there are, and whether anyone buys them.

Two kinds of evidence, never mixed up:

- **Similar products seen for sale** (``market_observations``): each row is a
  real listing with its date and link. They come from ``observations.toml``
  (searches made during development) and from what the owner types in
  (``yieldflow observe``). An asking price shows what sellers hope to get. Only
  buyer ratings show that people paid, and even those are a floor, because most
  buyers never leave one.
- **The owner's own sales** (improve.family_results), the best evidence there is.

A search older than ``MAX_AGE_DAYS`` is ignored. A product idea is compared
with products on the same topic; if none were ever looked up, products on the
same shelf (publishing/discovery.py) are used instead, for half the points.
"""
from __future__ import annotations

import re
import sqlite3
import statistics
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from importlib import resources

from ..config import Config
from ..db import now
from ..publishing import discovery
from .sources import Evidence

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

MAX_AGE_DAYS = 365
SOURCE = "Marketplace search"                       # name used for this evidence in reports and briefs
BUNDLED = "gumroad search, read during development"
MARKETS = {"gumroad": "Gumroad", "kdp": "Amazon", "payhip": "Payhip", "google_books": "Google Play Books", "kofi": "Ko-fi"}
IGNORE = {"a", "an", "and", "the", "for", "of", "to", "in", "on", "your", "my", "with", "how", "from"}


@dataclass
class Market:
    """What is known about one idea's competition."""
    scope: str = "none"                              # topic | shelf | none
    topic: str = ""
    shelf: str = ""
    paid: int = 0
    free: int = 0
    prices: list[float] = field(default_factory=list)  # asking prices in the owner's currency
    ratings: int | None = None                       # buyer ratings on paid ones, all together; None = never shown
    shown: int | None = None                         # results the searches returned in all
    where: list[str] = field(default_factory=list)
    seen: str = ""                                   # newest date
    url: str = ""

    @property
    def similar(self) -> int:
        return self.paid + self.free

    @property
    def median(self) -> float | None:
        return round(statistics.median(self.prices), 2) if self.prices else None


def stem(word: str) -> str:
    """"camping", "campers" and "camp" are the same word here."""
    w = word.lower()
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    while True:
        for end in ("ing", "er", "es", "s", "e"):
            if w.endswith(end) and len(w) - len(end) >= 3:
                w = w[: -len(end)]
                break
        else:
            return w


def words(text: str) -> set[str]:
    return {stem(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in IGNORE and len(w) > 1}


def sync(conn: sqlite3.Connection) -> int:
    """Copy the bundled searches into the database (once each)."""
    data = tomllib.loads(resources.files("yieldflow.research").joinpath("observations.toml").read_text())
    n = 0
    with conn:
        for s in data["search"]:
            for title, price, currency, url in s["products"]:
                n += conn.execute(
                    "INSERT OR IGNORE INTO market_observations (topic, marketplace, title, price_cents, currency, ratings, url, source, shown, observed_at)"
                    " VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)",
                    (s["topic"], s["marketplace"], title, round(price * 100), currency, url, BUNDLED, s["shown"], s["seen"])).rowcount
    return n


def observe(conn: sqlite3.Connection, cfg: Config, topic: str, marketplace: str, title: str, price: float, ratings: int | None = None,
            url: str = "", currency: str = "") -> None:
    """Something the owner saw for sale himself."""
    topic, title = " ".join(topic.lower().split()), " ".join(title.split())
    if not words(topic) or not title:
        raise ValueError("Give the topic and the product's title as you saw it.")
    if marketplace not in MARKETS:
        raise ValueError(f"unknown marketplace {marketplace!r} (choose from {', '.join(MARKETS)})")
    if price < 0 or (ratings is not None and ratings < 0):
        raise ValueError("The price and the number of ratings can't be below 0.")
    if url and not re.match(r"https?://", url):
        raise ValueError("The link must start with https://")
    with conn:
        conn.execute(
            "INSERT INTO market_observations (topic, marketplace, title, price_cents, currency, ratings, url, source, shown, observed_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'seen by you', NULL, ?)"
            " ON CONFLICT (topic, marketplace, title, observed_at) DO UPDATE SET price_cents = excluded.price_cents, ratings = excluded.ratings,"
            " url = excluded.url",
            (topic, marketplace, title[:300], round(price * 100), (currency or cfg.currency).upper(), ratings, url[:500], now()[:10]))


def shelf_of(opp: dict) -> discovery.Family:
    return discovery.family_for({"topic": opp["title"], "title": opp.get("query") or ""})


def _current(conn: sqlite3.Connection, today: date) -> list[sqlite3.Row]:
    """This year's observations; of repeated searches only the newest."""
    rows = conn.execute("SELECT * FROM market_observations WHERE observed_at >= ? ORDER BY observed_at",
                        ((today - timedelta(days=MAX_AGE_DAYS)).isoformat(),)).fetchall()
    newest = {(r["topic"], r["marketplace"]): r["observed_at"] for r in rows if r["shown"] is not None}
    return [r for r in rows if r["shown"] is None or r["observed_at"] == newest[(r["topic"], r["marketplace"])]]


def look(conn: sqlite3.Connection, cfg: Config, opp: dict, today: date | None = None) -> Market:
    """The competition for one idea, from what is recorded."""
    mine, shelf = words(f"{opp['title'].split(':')[0]} {opp.get('query') or ''}"), shelf_of(opp)
    rows = [r for r in _current(conn, today or date.today()) if discovery.family_for({"topic": r["topic"]}) is shelf]
    hits, scope = [r for r in rows if words(r["topic"]) <= mine], "topic"
    if not hits and shelf is not discovery.DEFAULT_FAMILY:
        hits, scope = rows, "shelf"
    if not hits:
        return Market(shelf=shelf.key)
    paid = [r for r in hits if r["price_cents"]]
    rated = [r["ratings"] for r in paid if r["ratings"] is not None]
    searches = {(r["topic"], r["marketplace"]): r["shown"] for r in hits if r["shown"] is not None}
    return Market(scope=scope, topic=", ".join(sorted({r["topic"] for r in hits})), shelf=shelf.key, paid=len(paid),
                  free=sum(r["price_cents"] == 0 for r in hits), prices=[r["price_cents"] / 100 for r in paid if r["currency"] == cfg.currency],
                  ratings=sum(rated) if rated else None, shown=sum(searches.values()) if searches else None,
                  where=sorted({MARKETS.get(r["marketplace"], r["marketplace"]) for r in hits}), seen=max(r["observed_at"] for r in hits),
                  url=next((r["url"] for r in reversed(hits) if r["url"]), ""))


def rival_prices(conn: sqlite3.Connection, cfg: Config, topic: str) -> list[float]:
    """Real asking prices for this very topic, for setting a price (pricing.py)."""
    m = look(conn, cfg, {"title": topic}) if topic else Market()
    return m.prices if m.scope == "topic" else []


def describe(m: Market, currency: str) -> str:
    """The same facts in one or two sentences."""
    if m.scope == "none":
        return "Nobody has looked up similar products for this topic yet."
    text = f"{m.similar} similar product(s) seen on {' and '.join(m.where)} by {m.seen}: {m.paid} paid, {m.free} free."
    if m.prices:
        text += f" Asking {min(m.prices):.2f} to {max(m.prices):.2f} {currency}, middle price {m.median:.2f}."
    if m.ratings is not None:
        text += f" The paid ones have {m.ratings:,} buyer rating(s) between them."
    if m.scope == "shelf":
        text += f" These are on the same shelf ({m.topic}), not on this exact topic."
    return text


def evidence(m: Market, cfg: Config) -> list[Evidence]:
    """The observations as evidence lines, with their own date and link."""
    if m.scope == "none":
        return []
    sure = "medium" if m.scope == "topic" else "low"
    out = [Evidence(SOURCE, "observed", "similar_products", m.similar, describe(m, cfg.currency), m.url, m.seen, sure)]
    if m.median is not None:
        out.append(Evidence(SOURCE, "observed", "asking_price", m.median,
                            f"Middle asking price {m.median:.2f} {cfg.currency} across {len(m.prices)} paid product(s). An asking price is not a sale.",
                            m.url, m.seen, sure))
    return out
