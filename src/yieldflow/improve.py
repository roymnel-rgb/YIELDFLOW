"""Learning from real sales: what to change, what to make more of, what to replace.

Once a day this looks at how long each product has been on sale and how many
copies were really sold (finance.py), and writes *suggestions*. Each one says
which numbers it comes from. Nothing changes until the owner accepts it.

    a product made before planners existed        add the planner edition
    still at the starting price, rivals ask more  a price just below theirs
    30 days on a marketplace, nothing sold        new title words and keywords
    60 days on sale, nothing sold anywhere        a lower price, unless it is
                                                  already as cheap as its rivals
    5 or more sold in 60 days                     a higher price
    3 or more sold on one shelf                   make another one like it
    120 days on sale, nothing sold anywhere       make something different instead

Only days with known sales figures count as days without a sale
(``finance.Known``). Amazon and Google don't let software read sales, so a
book may be selling there unseen until the owner imports a report.

The same results feed product research (``family_results``): a shelf that
sells scores higher there, a shelf that doesn't sell scores lower.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import finance, pricing
from .config import Config
from .db import log_event, now
from .publishing import catalogue, discovery, distribution, fees

REFRESH_AFTER, PRICE_AFTER, REPLACE_AFTER = 30, 60, 120     # days on sale without a sale
WINNER_UNITS, WINNER_DAYS, SHELF_UNITS = 5, 60, 3
NOT_AGAIN_DAYS = 90        # a suggestion the owner decided on isn't repeated for this long
MAX_OPEN = 5               # never more than this many at a time

# In order of importance.
KINDS = {
    "add_planner": "Add the planner",
    "make_more": "Make another one",
    "refresh_listing": "Try new wording",
    "try_price": "Try another price",
    "replace": "Make something different",
}


@dataclass
class Place:
    """One marketplace a product is on sale at, and up to when its sales there are known."""
    since: datetime
    until: datetime | None

    @property
    def days(self) -> int:
        return max(0, (self.until - self.since).days) if self.until else 0


def _on_sale(conn: sqlite3.Connection, cfg: Config, today: datetime) -> dict[str, dict[str, Place]]:
    """Each product people can really buy, and where. A store in test mode
    doesn't count, because nobody can pay there."""
    out: dict[str, dict[str, Place]] = {}
    known = finance.Known(conn, cfg)
    for r in conn.execute("SELECT product_id, marketplace, published_at FROM listings"
                          " WHERE state IN ('published', 'verified') AND published_at IS NOT NULL"):
        if r["marketplace"] == "store" and cfg.paypal_env != "live":
            continue
        until = known.until(r["marketplace"], r["published_at"])
        out.setdefault(r["product_id"], {})[r["marketplace"]] = Place(datetime.fromisoformat(r["published_at"]), min(until, today) if until else None)
    return out


def _unsold_days(places: dict[str, Place]) -> int:
    """For a product without a sale: how many days on sale that is really
    known for, everywhere. 0 while a bookshop's figures are missing: shoppers
    find books there, so it may well be selling."""
    books = [p for mp, p in places.items() if mp in catalogue.BOOKS]
    others = [p for mp, p in places.items() if mp not in catalogue.BOOKS and p.until]
    if any(p.until is None for p in books) or not (books or others):
        return 0
    # The books are only known up to the last report; of the others one with fresh figures is enough,
    # because the rest have no shoppers of their own.
    end = min([p.until for p in books] + ([max(p.until for p in others)] if others else []))
    return max(0, (end - min(p.since for p in books + others)).days)


def _unseen(places: dict[str, Place]) -> str:
    names = [distribution.NAMES[mp] for mp, p in places.items() if p.until is None]
    return f" (YieldFlow can't see your sales on {' and '.join(names)})" if names else ""


def _products(conn: sqlite3.Connection) -> dict[str, dict]:
    return {r["id"]: {"title": r["t"] or r["id"], "topic": r["topic"] or "", "price": r["price"]} for r in conn.execute(
        "SELECT id, price, json_extract(content_json, '$.title') t, json_extract(brief_json, '$.topic') topic FROM products")}


def family_results(conn: sqlite3.Connection, cfg: Config, today: datetime | None = None) -> dict[str, dict]:
    """What each shelf (discovery.FAMILIES) has really done: products on sale,
    copies sold, and for the products without a sale the days that is known for."""
    today = today or datetime.now(timezone.utc)
    products, live = _products(conn), _on_sale(conn, cfg, today)
    sold: dict[str, int] = {}
    for (pid, _), n in finance.units_by_listing(conn).items():
        sold[pid] = sold.get(pid, 0) + n
    out: dict[str, dict] = {}
    for pid in set(live) | set(sold):
        key = discovery.family_for(products.get(pid, {"topic": "", "title": ""})).key
        f = out.setdefault(key, {"products": 0, "days": 0, "units": 0})
        f["products"] += 1
        f["days"] += 0 if sold.get(pid) else _unsold_days(live.get(pid, {}))
        f["units"] += sold.get(pid, 0)
    return out


# ------------------------------------------------------------- the suggestions

def _idea(conn: sqlite3.Connection, shelf: str, same: bool) -> sqlite3.Row | None:
    """The best idea nobody has made yet, on this shelf or on any other one."""
    from .research import engine, market

    for r in engine.ranked(conn, "status IN ('qualified', 'evaluated') AND score IS NOT NULL"):
        if (market.shelf_of(dict(r)).key == shelf) is same and not conn.execute("SELECT 1 FROM products WHERE id = ?", (r["id"],)).fetchone():
            return r
    return None


def _candidates(conn: sqlite3.Connection, cfg: Config, today: datetime) -> list[dict]:
    """Everything the numbers call for right now, most important first."""
    from . import pipeline
    from .research import market

    products, live, units = _products(conn), _on_sale(conn, cfg, today), finance.units_by_listing(conn)
    recent: dict[str, int] = {}
    since = (today - timedelta(days=WINNER_DAYS)).isoformat(timespec="seconds")
    for s in finance.ledger(conn, "live"):
        if s["product_id"] and str(s["at"]) >= since and s["status"] not in finance.NOT_COUNTED + finance.LOST:
            recent[s["product_id"]] = recent.get(s["product_id"], 0) + s["units"]
    total: dict[str, int] = {}
    for (pid, _), n in units.items():
        total[pid] = total.get(pid, 0) + n
    out: dict[tuple, dict] = {}

    def add(kind, pid, text, reason, mp="", **payload):    # one of each kind per product and marketplace: the first one stands
        out.setdefault((kind, pid, mp), {"kind": kind, "product_id": pid, "marketplace": mp, "text": text, "reason": reason, "payload": payload})

    def makes(price):                                      # what one direct Gumroad sale leaves
        return fees.net_per_sale(cfg, "gumroad", price)

    for r in pipeline.without_planner(conn, cfg):
        if r["shown"]:       # nobody approved the others yet, so they are upgraded without asking
            add("add_planner", r["id"], f"Add the write-in planner to \"{products[r['id']]['title']}\".",
                "It was made before planners existed. Buyers get far more for the same price, and it makes an Amazon paperback possible. "
                "On Gumroad the new files go up by themselves; elsewhere you replace them.")

    for shelf, f in sorted(family_results(conn, cfg, today).items(), key=lambda kv: -kv[1]["units"]):
        if f["units"] < SHELF_UNITS or shelf == discovery.DEFAULT_FAMILY.key:
            continue
        idea = _idea(conn, shelf, same=True)
        best = max((p for p in total if discovery.family_for(products.get(p, {"title": "", "topic": ""})).key == shelf), key=total.get, default=None)
        if idea and best:
            add("make_more", best, f"Make another product like your best seller on this shelf: \"{idea['title']}\".",
                f"{f['units']} sold from {f['products']} product(s) on this shelf.", idea=idea["id"])

    # Finished products still at the fallback price, although rivals' prices are known by now.
    for r in conn.execute("SELECT id, price, price_source FROM products WHERE stage IN ('awaiting_publish', 'published') ORDER BY created_at, id"):
        rivals = market.rival_prices(conn, cfg, products[r["id"]]["topic"])
        better = pricing.from_competitors(rivals, cfg.min_price, cfg.max_price)
        if (r["price_source"] or "").startswith("fallback") and better and better.price >= r["price"] * 1.25 and not total.get(r["id"]):
            add("try_price", r["id"], f"Raise \"{products[r['id']]['title']}\" from {r['price']:.2f} to {better.price:.2f} {cfg.currency}.",
                f"Similar products ask {min(rivals):.2f} to {max(rivals):.2f}, and {r['price']:.2f} was only YieldFlow's starting price. A sale on Gumroad "
                f"would leave about {makes(better.price):.2f} instead of {makes(r['price']):.2f}. An asking price is not a sale, so watch how it does.",
                price=better.price)

    for pid, where in live.items():
        p, unsold = products[pid], 0 if total.get(pid) else _unsold_days(where)
        for mp, place in where.items():
            if mp == "store" or units.get((pid, mp), 0) or place.days < REFRESH_AFTER * (2 if mp in catalogue.BOOKS else 1):
                continue
            try:
                now_ = catalogue.details(conn, cfg, pid, mp)
                new = discovery.alternative(catalogue.product(conn, cfg, pid), mp, now_)
            except (KeyError, ValueError):
                continue
            if new:
                parts = [f"title \"{new['title']}\""] if "title" in new else []
                parts += ["keywords " + ", ".join(new["tags"])] if "tags" in new else []
                by_hand = "" if mp in distribution.AUTOMATIC else " You copy the new wording across yourself."
                add("refresh_listing", pid, f"Try new search words for \"{p['title']}\" on {distribution.NAMES[mp]}.",
                    f"{place.days} days on sale there without a sale. New: {'; '.join(parts)}.{by_hand}", mp, fields=new)
        if unsold >= PRICE_AFTER and p["price"]:
            rivals = market.rival_prices(conn, cfg, p["topic"] or p["title"])
            lower = max(cfg.min_price, pricing.price_point(p["price"] * 0.8))
            if lower < p["price"] and (not rivals or p["price"] > min(rivals)):
                add("try_price", pid, f"Lower \"{p['title']}\" from {p['price']:.2f} to {lower:.2f} {cfg.currency}.",
                    f"{unsold} days on sale without a sale{_unseen(where)}. A sale on Gumroad would then leave about {makes(lower):.2f} after fees.",
                    price=lower)
        if recent.get(pid, 0) >= WINNER_UNITS and p["price"] and p["price"] < cfg.max_price:
            higher = min(cfg.max_price, round(pricing.price_point(p["price"] * 1.25), 2))
            if higher > p["price"]:
                add("try_price", pid, f"Raise \"{p['title']}\" from {p['price']:.2f} to {higher:.2f} {cfg.currency}.",
                    f"It sells: {recent[pid]} in the last {WINNER_DAYS} days. You can put the price back at any time.", price=higher)
        if unsold >= REPLACE_AFTER:
            idea = _idea(conn, discovery.family_for(p).key, same=False)
            if idea:
                add("replace", pid, f"Make something different next: \"{idea['title']}\".",
                    f"\"{p['title']}\" has been on sale for {unsold} days without a sale{_unseen(where)}. It can stay on sale, because that costs nothing.",
                    idea=idea["id"])
    order = list(KINDS)
    return sorted(out.values(), key=lambda c: order.index(c["kind"]))


def _same(row, c: dict) -> bool:
    return (row["kind"], row["product_id"], row["marketplace"]) == (c["kind"], c["product_id"], c["marketplace"])


def run(conn: sqlite3.Connection, cfg: Config, today: datetime | None = None) -> dict:
    """Bring the list of suggestions up to date: withdraw what no longer
    applies (it sold, say) and add what is new."""
    today = today or datetime.now(timezone.utc)
    wanted = _candidates(conn, cfg, today)
    open_ = conn.execute("SELECT * FROM suggestions WHERE state = 'open'").fetchall()
    gone = [r["id"] for r in open_ if not any(_same(r, c) for c in wanted)]
    cutoff = (today - timedelta(days=NOT_AGAIN_DAYS)).isoformat(timespec="seconds")
    decided = conn.execute("SELECT * FROM suggestions WHERE state IN ('accepted', 'dismissed') AND decided_at >= ?", (cutoff,)).fetchall()
    room, added = MAX_OPEN - (len(open_) - len(gone)), 0
    with conn:
        conn.executemany("UPDATE suggestions SET state = 'expired', decided_at = ? WHERE id = ?", [(now(), i) for i in gone])
        for c in wanted:
            if room <= 0:
                break
            if any(_same(r, c) for r in open_) or any(_same(r, c) for r in decided):
                continue
            conn.execute("INSERT INTO suggestions (product_id, marketplace, kind, text, reason, payload_json, state, created_at)"
                         " VALUES (?, ?, ?, ?, ?, ?, 'open', ?)",
                         (c["product_id"], c["marketplace"], c["kind"], c["text"], c["reason"], json.dumps(c["payload"]), now()))
            room, added = room - 1, added + 1
        if added:
            log_event(conn, None, "suggestions", f"{added} new suggestion(s) from your sales figures")
    return {"new": added, "withdrawn": len(gone)}


def open_suggestions(conn: sqlite3.Connection) -> list[dict]:
    order = list(KINDS)
    rows = [{"id": r["id"], "kind": r["kind"], "button": KINDS.get(r["kind"], "Accept"), "text": r["text"], "reason": r["reason"],
             "product_id": r["product_id"], "at": r["created_at"]} for r in conn.execute("SELECT * FROM suggestions WHERE state = 'open' ORDER BY id")]
    return sorted(rows, key=lambda r: order.index(r["kind"]) if r["kind"] in order else 99)


def _open(conn: sqlite3.Connection, sid: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM suggestions WHERE id = ? AND state = 'open'", (sid,)).fetchone()
    if row is None:
        raise ValueError("That suggestion is no longer open.")
    return row


def _close(conn: sqlite3.Connection, sid: int, state: str) -> None:
    conn.execute("UPDATE suggestions SET state = ?, decided_at = ? WHERE id = ?", (state, now(), sid))


def dismiss(conn: sqlite3.Connection, sid: int) -> str:
    _open(conn, sid)
    with conn:
        _close(conn, sid, "dismissed")
    return f"Dismissed. It won't come back for {NOT_AGAIN_DAYS} days."


def accept(conn: sqlite3.Connection, cfg: Config, sid: int) -> str:
    """Do what the suggestion says. Uses only steps the owner could also take
    by hand, so everything stays reversible."""
    from . import pipeline
    from .research import engine

    r = _open(conn, sid)
    pid, mp, data = r["product_id"], r["marketplace"], json.loads(r["payload_json"])
    if r["kind"] == "add_planner":
        if not pipeline.add_planner(conn, cfg, pid):
            raise ValueError("The planner didn't pass its checks, so nothing was changed.")
        text = "The planner is made and added to the product's files."
    elif r["kind"] == "refresh_listing":
        for field, value in data["fields"].items():
            catalogue.set_override(conn, cfg, pid, mp, field, value)
        text = (f"{distribution.NAMES[mp]} gets the new wording on the next run." if mp in distribution.AUTOMATIC
                else f"Ready. The Marketplaces tab shows the new wording to copy to {distribution.NAMES[mp]}.")
    elif r["kind"] == "try_price":
        pipeline.reprice(conn, cfg, pid, override=data["price"], override_source="owner accepted a suggestion")
        text = f"The price is {data['price']:.2f} from now on. Gumroad and your own store change by themselves; the others ask you to."
    elif r["kind"] in ("make_more", "replace"):
        made = engine.start(conn, cfg, data["idea"])
        text = "YieldFlow makes it on the next run and asks for your approval when it's finished." if made else "That one is already being made."
    else:
        raise ValueError("YieldFlow doesn't know how to do that.")
    with conn:
        _close(conn, sid, "accepted")
        log_event(conn, pid, "suggestion_accepted", r["text"])
    return text
