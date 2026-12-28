"""The central product catalogue.

One record per product (title, text, lists, files, images, price) and, for
each marketplace, exactly what that marketplace is told about it: title,
description, keywords, category, price. The second part is stored in
``listing_details`` with a version number, so there is always an answer to
"what did we tell Gumroad?" and "does the live listing still match?".

``details()`` builds a marketplace's listing from the product
(publishing/discovery.py for downloads, publishing/books.py for books), lays
the owner's own wording on top (``set_override``) and saves it. Every changed
field is written to ``listing_log``. ``pending_changes()`` compares that with
what the marketplace last confirmed; adapters with an API push the difference,
and for the others the owner is told what to change.
"""
from __future__ import annotations

import json
import re
import sqlite3

from ..config import Config
from ..db import now

DIGITAL = ("gumroad", "payhip", "store", "kofi")   # sold as downloads
BOOKS = ("kdp", "google_books")                    # sold as books
EDITABLE = ("title", "subtitle", "description", "summary", "tags", "category", "price")
LOCKED = {"kdp": ("title", "subtitle", "author")}  # what can't change once it is on sale there (KDP help G200736410)
# What each action in the publication log means, for the owner.
LOG_TEXT = {
    "prepared": "listing written", "changed": "listing text changed", "edited": "wording set", "adopted": "took over a draft that was already there",
    "approved": "approved", "rejected": "you said no", "not_selected": "you didn't pick it", "refused": "the marketplace said no",
    "published": "on sale", "submitted": "you sent it in", "waiting": "waits for you", "to_upload": "ready for you to upload", "delayed": "busy or offline, tries again later",
    "error": "didn't work, tries again", "failed": "gave up", "updated": "live listing updated",
    "update_failed": "an update didn't go through, tries again", "verified": "checked: it's live", "taken_down": "no longer found there",
}


def record(conn: sqlite3.Connection, pid: str, mp: str, action: str, detail: str = "", actor: str = "yieldflow") -> None:
    """Add a line to the append-only publication log."""
    conn.execute("INSERT INTO listing_log (product_id, marketplace, action, detail, actor, at) VALUES (?, ?, ?, ?, ?, ?)",
                 (pid, mp, action, detail[:1000] or None, actor, now()))


def product(conn: sqlite3.Connection, cfg: Config, pid: str) -> dict:
    """The central record of one finished product. Only facts from the
    database and the files on disk."""
    row = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
    if row is None:
        raise KeyError(f"no product {pid!r}")
    if not row["content_json"]:
        raise ValueError(f"{pid} has no content yet")
    from ..pipeline import product_files

    files = product_files(cfg, pid)
    return from_content(pid, json.loads(row["content_json"]), json.loads(row["brief_json"]), row["price"], cfg.currency,
                        price_source=row["price_source"], stage=row["stage"], has_bundle=files["zip"].is_file(),
                        has_planner=files["planner_letter"].is_file(), files=files)


def from_content(pid: str, content: dict, brief: dict, price: float | None, currency: str, **extra) -> dict:
    listing = content.get("listing", {})
    out = {
        "id": pid, "title": content["title"], "subtitle": content["subtitle"], "intro": content["intro"],
        "sections": content["sections"], "items": sum(len(s["items"]) for s in content["sections"]),
        "description": listing.get("description", ""), "bullets": list(listing.get("bullet_points", [])),
        "tags": list(listing.get("tags", [])), "topic": brief.get("topic", ""), "audience": brief.get("audience", ""),
        "price": price, "currency": currency, "has_bundle": False, "has_planner": False, "files": {},
    }
    out.update(extra)
    return out


def _row(conn, pid: str, mp: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM listing_details WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()


def build(conn, cfg: Config, pid: str, mp: str) -> dict:
    """A marketplace's listing, freshly worked out (without the owner's changes)."""
    p = product(conn, cfg, pid)
    if mp in BOOKS:
        from . import books

        return books.build_details(cfg, p, mp)
    from . import discovery

    return discovery.build(p, mp)


def _brief(v) -> str:
    text = ", ".join(str(x) for x in v) if isinstance(v, (list, tuple)) else str(v)
    return text if len(text) <= 160 else text[:157] + "..."


def changes(old: dict, new: dict) -> list[tuple[str, object, object]]:
    return [(k, old.get(k), new.get(k)) for k in EDITABLE if k in new and old.get(k) != new.get(k)]


def _locked(conn: sqlite3.Connection, row: sqlite3.Row | None, pid: str, mp: str) -> dict:
    """The wording a book keeps from the moment the owner sends it in, because the marketplace doesn't let anyone change it later."""
    if mp not in LOCKED or row is None or not row["pushed_json"]:
        return {}
    if not conn.execute("SELECT 1 FROM listings WHERE product_id = ? AND marketplace = ? AND state IN ('submitted', 'published', 'verified')",
                        (pid, mp)).fetchone():
        return {}
    shown = json.loads(row["pushed_json"])
    return {k: shown[k] for k in LOCKED[mp] if shown.get(k)}


def details(conn: sqlite3.Connection, cfg: Config, pid: str, mp: str) -> dict:
    """What this marketplace is told about this product, saved and versioned."""
    row = _row(conn, pid, mp)
    overrides = json.loads(row["overrides_json"]) if row else {}
    new = {**build(conn, cfg, pid, mp), **overrides, **_locked(conn, row, pid, mp)}
    if row is None:
        with conn:
            conn.execute("INSERT INTO listing_details (product_id, marketplace, details_json, updated_at) VALUES (?, ?, ?, ?)",
                         (pid, mp, json.dumps(new), now()))
            record(conn, pid, mp, "prepared", f"listing written: {new['title']}")
        return new
    diff = changes(json.loads(row["details_json"]), new)
    if diff or json.loads(row["details_json"]) != new:
        with conn:
            conn.execute("UPDATE listing_details SET details_json = ?, version = version + ?, updated_at = ?"
                         " WHERE product_id = ? AND marketplace = ?", (json.dumps(new), 1 if diff else 0, now(), pid, mp))
            for field, old, value in diff:
                record(conn, pid, mp, "changed", f"{field}: {_brief(old)} -> {_brief(value)}")
    return new


def set_override(conn: sqlite3.Connection, cfg: Config, pid: str, mp: str, field: str, value, actor: str = "owner") -> dict:
    """The owner's own wording for one field on one marketplace. None goes back to the automatic text."""
    if field not in EDITABLE:
        raise ValueError(f"'{field}' can't be changed here (choose from {', '.join(EDITABLE)})")
    details(conn, cfg, pid, mp)
    row = _row(conn, pid, mp)
    overrides = json.loads(row["overrides_json"])
    if value is None:
        overrides.pop(field, None)
    else:
        overrides[field] = value
    with conn:
        conn.execute("UPDATE listing_details SET overrides_json = ?, updated_at = ? WHERE product_id = ? AND marketplace = ?",
                     (json.dumps(overrides), now(), pid, mp))
        record(conn, pid, mp, "edited", f"{field} set by the {actor}" if value is not None else f"{field} back to automatic", actor)
    return details(conn, cfg, pid, mp)


def adopt(conn: sqlite3.Connection, cfg: Config, pid: str, mp: str, live: dict) -> dict:
    """A product that already exists on the marketplace (an earlier draft)
    keeps the wording it has there; only empty fields are filled in. The price
    is always YieldFlow's, because that is the one the owner approved, and a
    description that doesn't mention AI gets the note added."""
    from .discovery import AI_NOTE

    kept = {k: live[k] for k in EDITABLE if k != "price" and live.get(k) not in (None, "", [])}
    if kept.get("description") and not re.search(r"\bAI\b", kept["description"]):
        kept["description"] += "\n\n" + AI_NOTE
    details(conn, cfg, pid, mp)
    row = _row(conn, pid, mp)
    overrides = {**kept, **json.loads(row["overrides_json"])}
    with conn:
        conn.execute("UPDATE listing_details SET overrides_json = ?, pushed_json = ?, pushed_at = ?, updated_at = ?"
                     " WHERE product_id = ? AND marketplace = ?",
                     (json.dumps(overrides), json.dumps({k: live.get(k) for k in EDITABLE if k in live}), now(), now(), pid, mp))
        record(conn, pid, mp, "adopted", f"kept from the existing draft: {', '.join(kept) or 'nothing'}")
    return details(conn, cfg, pid, mp)


def mark_pushed(conn: sqlite3.Connection, pid: str, mp: str, sent: dict) -> None:
    """The marketplace now shows these fields (confirmed by it, or by the owner)."""
    row = _row(conn, pid, mp)
    shown = json.loads(row["pushed_json"]) if row and row["pushed_json"] else {}
    conn.execute("UPDATE listing_details SET pushed_json = ?, pushed_at = ? WHERE product_id = ? AND marketplace = ?",
                 (json.dumps({**shown, **{k: sent[k] for k in (*EDITABLE, "author") if k in sent}}), now(), pid, mp))


def pending_changes(conn: sqlite3.Connection, cfg: Config, pid: str, mp: str) -> list[tuple[str, object, object]]:
    """Fields where the live listing differs from what it should say. Empty if
    nothing was ever confirmed as live (nothing to compare with)."""
    new = details(conn, cfg, pid, mp)
    row = _row(conn, pid, mp)
    if not row["pushed_json"]:
        return []
    return changes(json.loads(row["pushed_json"]), new)


def chosen(conn: sqlite3.Connection, pid: str, mp: str) -> set[str]:
    """Fields whose wording the owner fixed himself, or accepted from a suggestion."""
    row = _row(conn, pid, mp)
    return set(json.loads(row["overrides_json"])) if row else set()


def copy_fields(d: dict, mp: str) -> list[dict]:
    """The fields the owner pastes by hand, in the order the marketplace asks for them."""
    if mp in BOOKS:
        from . import books

        return books.copy_fields(d, mp)
    out = [("Title", d["title"]), ("Price", f"{d['price']:.2f}"), ("Description", d["description"]), ("Tags", ", ".join(d["tags"]))]
    if d.get("summary"):
        out.insert(3, ("Summary", d["summary"]))
    return [{"label": k, "value": v} for k, v in out if v]
