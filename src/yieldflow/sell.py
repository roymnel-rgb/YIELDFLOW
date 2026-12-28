"""Sell mode: the one switch behind the Control Center's "Sell!" button.

Turning it on starts YieldFlow and lets it do every step it is allowed to do
by itself: make products, put approved ones on sale on Gumroad through the
official API, get the Amazon books ready to upload and copy the sales back.
The switch lives in the database (table ``settings``), so the 30-minute
background runs follow it without the window being open. It has nothing to do
with social media: posts have their own switch, ``[marketing] enabled``.

A second switch, off unless the owner ticks it, approves finished products
for him. It is deliberately narrow:

- it only works while Sell mode is on;
- only products that passed every quality check, and only for Gumroad and the
  own store while that store is in test mode (its public copy of the cover is
  what Gumroad fetches). A store taking live payments keeps its own switch,
  ``[site] auto_publish``;
- the quality check cannot tell whether a fact is right, so products that
  touch safety, health, legal or money topics (``CAREFUL_RE``) always wait for
  the owner, and so does anything he rejected somewhere.

Neither switch touches payments, payouts, ``mode``, ``go_live`` or
``require_approval``. PAUSE and STOP override both.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from pathlib import Path

from . import control
from .config import Config
from .db import log_event, now

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

SELL, AUTO = "sell_mode", "auto_approve"

# Topics where a wrong line could hurt someone or cost them money. Wide on
# purpose: a false alarm costs the owner one click.
CAREFUL_RE = re.compile(
    r"\b(gas|propane|carbon monoxide|smoke (?:alarm|detector)s?|fire|campfires?|stoves?|furnaces?|boilers?|chimneys?|"
    r"electric\w*|wiring|circuit\w*|outlets?|generators?|ladders?|roof\w*|gutters?|asbestos|mou?ld|radon|"
    r"bleach|ammonia|chemicals?|pesticides?|poison\w*|toxic|batter(?:y|ies)|"
    r"medic\w*|doses?|dosage|doctor|health|symptoms?|allerg\w*|first aid|emergenc\w*|pregnan\w*|bab(?:y|ies)|infants?|toddlers?|"
    r"child(?:ren)?|kids?|diet\w*|fasting|calories|supplements?|vitamins?|therapy|anxiety|depression|exercise|workouts?|"
    r"wildlife|bears?|firearms?|drinking water|food safety|swim\w*|climb\w*|"
    r"legal\w*|laws?|lawyers?|attorneys?|contracts?|leases?|visas?|passports?|custody|"
    r"tax(?:es)?|irs|insurance|invest\w*|loans?|mortgages?|credit|debts?|retirement)\b", re.IGNORECASE)


def get(conn: sqlite3.Connection, key: str) -> str | None:
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):  # read-only monitor on a database from an older version
            return None
        raise
    return row["value"] if row else None


def put(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings (key, value, changed_at) VALUES (?, ?, ?)"
                 " ON CONFLICT (key) DO UPDATE SET value = excluded.value, changed_at = excluded.changed_at", (key, value, now()))


def is_on(conn: sqlite3.Connection) -> bool:
    return get(conn, SELL) == "on"


def auto_on(conn: sqlite3.Connection) -> bool:
    return is_on(conn) and get(conn, AUTO) == "on"


def turn_on(conn: sqlite3.Connection, auto: bool) -> None:
    with conn:
        put(conn, SELL, "on")
        put(conn, AUTO, "on" if auto else "off")
        log_event(conn, None, "sell_on", "approving finished products automatically" if auto else "you approve each product")
    if control.state(conn) != "running":
        control.start(conn)
    requeue_waiting(conn)


def turn_off(conn: sqlite3.Connection) -> None:
    with conn:
        put(conn, SELL, "off")
        put(conn, AUTO, "off")  # must be chosen again next time
        log_event(conn, None, "sell_off", "")


def requeue_waiting(conn: sqlite3.Connection) -> int:
    """A publishing job that stopped for the owner blocks later ones until it
    is retried; turning Sell on or connecting Gumroad is that retry."""
    from . import ops

    rows = conn.execute("SELECT id FROM jobs WHERE state = 'waiting_owner' AND kind IN ('publish', 'gumroad_sales')").fetchall()
    return sum(ops.retry(conn, r["id"]) for r in rows)


# ---------------------------------------------------------- automatic approval

def careful_words(content: dict) -> list[str]:
    from .qa import _all_text

    text = " ".join(t for where, t in _all_text(content) if where != "promo")
    return sorted({m.group(0).lower() for m in CAREFUL_RE.finditer(text)})


def _auto_marketplaces(conn: sqlite3.Connection, cfg: Config) -> list[str]:
    from .publishing import distribution

    names = ["gumroad"] + (["store"] if cfg.paypal_env != "live" else [])
    return [mp for mp in names if distribution.is_enabled(conn, cfg, mp)]


def hold_reason(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    """Why this finished product must be read by the owner first, or None."""
    try:
        content = json.loads(row["content_json"])
        passed = json.loads(row["qa_report_json"] or "{}").get("passed") is True
        words = careful_words(content)
    except (ValueError, TypeError, KeyError, AttributeError):
        return "its content could not be checked"
    if not passed:
        return "it has not passed the quality check"
    if conn.execute("SELECT 1 FROM listings WHERE product_id = ? AND state = 'rejected'", (row["id"],)).fetchone():
        return "you rejected it somewhere"
    if words:
        return "it mentions topics where a mistake could cause harm (" + ", ".join(words[:5]) + ")"
    return None


def _pending(conn: sqlite3.Connection, marketplaces: list[str]) -> list[sqlite3.Row]:
    marks = ",".join("?" * len(marketplaces))
    return conn.execute(
        "SELECT * FROM products WHERE stage IN ('awaiting_publish', 'published') AND id IN"
        f" (SELECT product_id FROM listings WHERE state = 'pending_approval' AND marketplace IN ({marks}))"
        " ORDER BY created_at, id", marketplaces).fetchall()


def auto_approve(conn: sqlite3.Connection, cfg: Config) -> list[str]:
    """Approve finished products if the owner switched that on. Only listings
    still waiting for a first decision; never one he rejected."""
    if not auto_on(conn) or control.is_paused(conn):
        return []
    from .publishing import marketplaces as mk

    mk.ensure_listings(conn, cfg)
    done, markets = [], _auto_marketplaces(conn, cfg)
    for row in _pending(conn, markets) if markets else []:
        if hold_reason(conn, row):
            continue
        for mp in markets:
            if conn.execute("SELECT 1 FROM listings WHERE product_id = ? AND marketplace = ? AND state = 'pending_approval'",
                            (row["id"], mp)).fetchone():
                mk.approve(conn, cfg, row["id"], mp, by="automatic (owner switched on auto-approve in Sell mode)")
        with conn:
            log_event(conn, row["id"], "auto_approved", "passed every quality check")
        done.append(row["id"])
    return done


# --------------------------------------------------------------------- status

def status(conn: sqlite3.Connection, cfg: Config, timer: str | None = None) -> dict:
    """What Sell mode can and can't do right now, from recorded facts only."""
    from .publishing import distribution, gumroad

    connected = bool(gumroad.token(cfg))
    n = lambda sql, *a: conn.execute(sql, a).fetchone()["n"]  # noqa: E731
    live = n("SELECT COUNT(*) n FROM listings WHERE marketplace = 'gumroad' AND state IN ('published', 'verified')")
    payout = n("SELECT COUNT(*) n FROM listings WHERE marketplace = 'gumroad' AND state = 'waiting_owner'"
               " AND last_error LIKE '%payout method%'")
    refused = n("SELECT COUNT(*) n FROM listings WHERE marketplace = 'gumroad' AND state = 'waiting_owner'"
                " AND last_error LIKE '%refused the access token%'")
    pending = _pending(conn, ["gumroad"])
    held = [{"id": r["id"], "title": _title(r), "reason": why} for r in pending if (why := hold_reason(conn, r))]
    checks = [
        {"name": "Gumroad", "ok": connected and not refused,
         "text": ("Gumroad refused the access token. Paste a new one below." if refused else
                  "Connected. Approved products go on sale there by themselves." if connected else
                  "Not connected yet. Nothing can go on sale by itself until you paste your access token below.")},
        {"name": "Runs by itself", "ok": bool(timer),
         "text": ("Yes, every 30 minutes while the laptop is on." if timer else
                  "The background timer isn't active. Run deploy/install-laptop.sh once.")},
    ]
    if distribution.is_enabled(conn, cfg, "kdp"):
        ready = n("SELECT COUNT(*) n FROM listings WHERE marketplace = 'kdp' AND state = 'waiting_owner' AND needs = 'upload'")
        checks.append({"name": "Amazon", "ok": not ready,
                       "text": (f"{ready} book(s) ready for you to upload, about 10 minutes each (Marketplaces tab)." if ready else
                                "Nothing for you to upload right now. Books you approve appear in the Marketplaces tab.")})
    if cfg.marketing_enabled:
        bs = cfg.secrets.get("bluesky", {})
        posts = n("SELECT COUNT(*) n FROM marketing_posts WHERE platform = 'bluesky'")
        bluesky = bool(bs.get("handle") and bs.get("app_password"))
        checks.append({"name": "Bluesky", "ok": bluesky,
                       "text": (f"Connected. One post a day about a product that is on sale ({posts} posted so far)." if bluesky else
                                "You switched daily posts on in config.toml, but Bluesky isn't connected. See SETUP_CHECKLIST.md.")})
    if payout:
        checks.insert(1, {"name": "Gumroad payout", "ok": False,
                          "text": "Gumroad won't publish until you add how it should pay you: Gumroad → Settings → Payments."})
    return {"on": is_on(conn), "auto_approve": auto_on(conn), "checks": checks, "live": live,
            "pending": len(pending), "held": held, "needs_token": not connected or bool(refused)}


def _title(row: sqlite3.Row) -> str:
    try:
        return json.loads(row["content_json"])["title"]
    except (ValueError, TypeError, KeyError):
        return row["id"]


# ------------------------------------------------------------- Gumroad token

TOKEN_RE = re.compile(r"[A-Za-z0-9_\-]{20,200}")


def save_gumroad_token(cfg: Config, token: str) -> None:
    """Write ``[gumroad] access_token`` into secrets.toml, leaving every other
    line as it is. The new text must parse and differ only in this value."""
    if not TOKEN_RE.fullmatch(token):
        raise ValueError("That doesn't look like a Gumroad access token (letters, numbers, - and _ only).")
    path: Path = cfg.home / "secrets.toml"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    line = f'access_token = "{token}"'
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if re.match(r"\s*\[\s*gumroad\s*\]", ln)), None)
    if start is None:
        lines += ([""] if lines else []) + ["[gumroad]", line]
    else:
        end = next((i for i in range(start + 1, len(lines)) if re.match(r"\s*\[", lines[i])), len(lines))
        old = next((i for i in range(start + 1, end) if re.match(r"\s*access_token\s*=", lines[i])), None)
        if old is None:
            lines.insert(start + 1, line)
        else:
            lines[old] = line
    new = "\n".join(lines) + "\n"
    try:
        want = tomllib.loads(text)
        want["gumroad"] = {**want.get("gumroad", {}), "access_token": token}
        safe = tomllib.loads(new) == want
    except (tomllib.TOMLDecodeError, TypeError, AttributeError):
        safe = False
    if not safe:
        raise ValueError("secrets.toml has something unusual in it, so YieldFlow left it alone. "
                         "Add the token by hand (SETUP_CHECKLIST.md, Gumroad).")
    tmp = path.with_name(".secrets.toml.tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(new)
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(path)
    cfg.secrets.setdefault("gumroad", {})["access_token"] = token
