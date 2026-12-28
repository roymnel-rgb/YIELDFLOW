"""Marketplace Distribution Engine: switches, speed limits and statuses.

Everything that is true of a *marketplace* rather than of one listing lives
here: whether the owner has it switched on, whether it is connected, how much
YieldFlow may do there in a day, and what the owner is told about each
product on it. The parts around it:

    catalogue.py      what each marketplace is told about each product
    marketplaces.py   does the work: approve, publish, update, check
    capabilities.py   what each marketplace officially allows, with sources
    eligibility.py    progress towards each marketplace's own discovery
    distribution.py   this file

The global emergency stop is PAUSE/STOP (control.py). It is checked before
every product and before every write, for every marketplace.

``status()`` answers in the owner's own nine words (``LABELS``), each with one
sentence saying what is going on and what, if anything, is theirs to do.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone

from .. import control
from ..config import Config
from ..db import log_event, now
from ..plain import hint

# Shown in this order: the best route to a first sale comes first.
NAMES = {
    "kdp": "Amazon KDP",
    "gumroad": "Gumroad",
    "payhip": "Payhip",
    "google_books": "Google Play Books",
    "store": "Your own store",
    "kofi": "Ko-fi",
}
AUTOMATIC = ("gumroad", "store")      # YieldFlow publishes here itself, through an official API
LIVE = ("published", "verified")

LABELS = {
    "waiting": "Waiting for approval",
    "approved": "Approved for publication",
    "publishing": "Publishing",
    "published": "Published successfully",
    "failed": "Publication failed",
    "sign_in": "Awaiting account authentication",
    "eligibility": "Awaiting marketplace eligibility",
    "sold": "Sales detected",
    "action": "Action required",
    # Nothing is happening, by the owner's choice:
    "rejected": "Rejected by you",
    "not_selected": "Not selected",
    "off": "Switched off",
}
NOT_SELECTED = "not selected"         # listings.last_error of a marketplace the owner left unticked

# One short phrase per listing, for the monitor and the operations page.
# ``status()`` is the full version.
SHORT = {
    "pending_approval": "waiting for your approval",
    "approved": "approved, goes out on the next run",
    "publishing": "uploading now",
    "submitted": "sent in, being checked there",
    "published": "uploaded, being checked",
    "verified": "live (checked)",
    "waiting_owner": "needs you",
    "rejected": "rejected by you",
    "failed": "upload failed",
}


def short(row: sqlite3.Row) -> str:
    """``SHORT`` for one ``listings`` row, a little more exact where the row knows more."""
    st = row["state"]
    if st == "waiting_owner" and row["needs"] == "upload":
        return "ready for you to upload"
    if st == "waiting_owner" and row["needs"] == "sign_in":
        return "needs you to connect it"
    if st == "rejected" and row["last_error"] == NOT_SELECTED:
        return "not selected"
    return SHORT.get(st, st)

# Uploads only the owner can do: how long, and why.
BY_HAND = {
    "kdp": ("about 10 minutes", "Amazon has no way for software to upload books and allows only you to use your account"),
    "google_books": ("about 5 minutes", "Google has no upload route for software"),
    "payhip": ("about 3 minutes", "Payhip has no way for software to add products"),
    "kofi": ("about 3 minutes", "Ko-fi doesn't allow robots"),
}
CONNECT = {
    "gumroad": "YieldFlow needs your Gumroad access token once. Paste it in the Marketplaces tab.",
    "store": "Your own store isn't set up yet (SETUP_CHECKLIST.md).",
}
# Said once, when the owner switches one on: places where sales tax may be their own job.
TAX_FIRST = {
    "google_books": "Before you sell there, ask your accountant about sales tax: Google says it may not be the seller of books.",
    "kofi": "You are the seller there, so sales tax and VAT are yours to handle. Ask your accountant first.",
}


# ------------------------------------------------------------------ switches

def connected(cfg: Config, mp: str) -> bool:
    """Whether what YieldFlow itself needs for this marketplace is in place."""
    if mp == "gumroad":
        from . import gumroad

        return bool(gumroad.token(cfg))
    if mp == "store":
        from .. import store

        return store.ready(cfg)
    return True


def switch(conn: sqlite3.Connection, mp: str) -> bool | None:
    """The owner's switch in the Control Center, or None if they never touched it."""
    row = conn.execute("SELECT enabled FROM marketplace_settings WHERE marketplace = ?", (mp,)).fetchone()
    return bool(row["enabled"]) if row else None


def is_enabled(conn: sqlite3.Connection, cfg: Config, mp: str) -> bool:
    if mp == "store" and not cfg.pages_project:
        return False                         # there is no own store to publish to
    chosen = switch(conn, mp)
    if chosen is not None:
        return chosen
    if mp == "kdp":                          # newer than most config.toml files, so its absence there says nothing
        return True
    if mp == "gumroad" and connected(cfg, mp):
        return True                          # saving a token is switching it on
    return mp in cfg.marketplaces


def enabled(conn: sqlite3.Connection, cfg: Config) -> list[str]:
    return [mp for mp in NAMES if is_enabled(conn, cfg, mp)]


def set_enabled(conn: sqlite3.Connection, cfg: Config, mp: str, on: bool) -> str:
    """The owner's switch. Off means no publishing, updates or checks there;
    what is already on sale stays on sale, and its sales are still counted."""
    if mp not in NAMES:
        raise ValueError(f"unknown marketplace {mp!r} (choose from {', '.join(NAMES)})")
    if on and mp == "store" and not cfg.pages_project:
        raise ValueError(CONNECT["store"])
    with conn:
        conn.execute("INSERT INTO marketplace_settings (marketplace, enabled, changed_at) VALUES (?, ?, ?)"
                     " ON CONFLICT (marketplace) DO UPDATE SET enabled = excluded.enabled, changed_at = excluded.changed_at",
                     (mp, 1 if on else 0, now()))
        log_event(conn, None, "marketplace_on" if on else "marketplace_off", NAMES[mp])
    if not on:
        return f"{NAMES[mp]} is off. YieldFlow leaves it alone; anything already on sale there stays on sale."
    said = [f"{NAMES[mp]} is on."]
    if not connected(cfg, mp):
        said.append(CONNECT[mp])
    if mp in TAX_FIRST:
        said.append(TAX_FIRST[mp])
    return " ".join(said)


def undecided(conn: sqlite3.Connection, cfg: Config) -> list[str]:
    """Finished products the owner hasn't said yes or no to anywhere yet,
    oldest first. A yes for the test store doesn't count: nobody can buy there."""
    return [r["id"] for r in conn.execute(
        "SELECT id FROM products p WHERE stage = 'awaiting_publish' AND NOT EXISTS (SELECT 1 FROM listings l WHERE l.product_id = p.id"
        " AND l.state != 'pending_approval' AND (l.marketplace != 'store' OR ?)) ORDER BY created_at, id",
        (1 if cfg.paypal_env == "live" else 0,))]


# -------------------------------------------------------------- speed limits

LIMITS = {"new_listings_per_day": 3, "listing_updates_per_day": 20, "seconds_between_requests": 1}
# What the marketplace itself allows; config.toml can only go lower.
CEILING = {"gumroad": {"new_listings_per_day": 10}}
_COUNTED = {"new_listings_per_day": "published", "listing_updates_per_day": "updated"}


def limit(cfg: Config, mp: str, name: str) -> float:
    """[limits.<marketplace>] wins over [limits], which wins over the default."""
    own = cfg.limits.get(mp)
    value = LIMITS[name]
    for source in (own if isinstance(own, dict) else {}, cfg.limits):
        v = source.get(name)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
            value = v
            break
    return min(value, CEILING.get(mp, {}).get(name, value))


def left_today(conn: sqlite3.Connection, cfg: Config, mp: str, name: str) -> int:
    """How much more YieldFlow may do there in this rolling 24 hours."""
    since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    used = conn.execute("SELECT COUNT(*) n FROM listing_log WHERE marketplace = ? AND action = ? AND actor = 'yieldflow' AND at > ?",
                        (mp, _COUNTED[name], since)).fetchone()["n"]
    return max(0, int(limit(cfg, mp, name)) - used)


# ------------------------------------------------------------------ statuses

def _day(ts: str | None) -> str:
    return datetime.fromisoformat(ts).astimezone().strftime("%d %b").lstrip("0") if ts else ""


def _clock(ts: str) -> str:
    at = datetime.fromisoformat(ts).astimezone()
    return at.strftime("%H:%M") if at.date() == datetime.now().astimezone().date() else at.strftime("%d %b, %H:%M").lstrip("0")


def situation(conn: sqlite3.Connection, cfg: Config) -> dict:
    """What every status depends on, read once per page."""
    from .. import finance
    from . import books, eligibility

    return {
        "state": control.state(conn),
        "on": {mp: is_enabled(conn, cfg, mp) for mp in NAMES},
        "connected": {mp: connected(cfg, mp) for mp in NAMES},
        "test_store": cfg.paypal_env != "live",
        "left": {mp: left_today(conn, cfg, mp, "new_listings_per_day") for mp in AUTOMATIC},
        "slots": books.kdp_slots(conn),
        "units": finance.units_by_listing(conn),
        "discovery": eligibility.Discovery(conn, cfg),
    }


def _and(words: list[str]) -> str:
    words = ["keyword list" if w == "tags" else w for w in words]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _said(problem: str, gave_up: bool = False) -> str:
    """A recorded problem in plain words."""
    text = hint(problem) or problem.strip()
    if gave_up:                              # the advice for passing problems promises another try
        text = re.sub(r"[;.]? *YieldFlow (?:waits|retries)[^.]*by itself", "", text).rstrip(".") + ". YieldFlow has stopped trying"
    text = text[:300]
    return text if text.endswith((".", "!", "?")) else text + "."


def status(conn: sqlite3.Connection, cfg: Config, row: sqlite3.Row, now_: dict) -> dict:
    """Where one product stands on one marketplace.

    ``key``/``label``: one of ``LABELS``. ``text``: what is going on. ``do``:
    what the owner can press (approve | upload | link | connect | retry |
    changed | inside), or None. ``also``: a second label, when two things are
    true at once (on sale, but not in the marketplace's own search yet)."""
    from . import catalogue

    pid, mp, st = row["product_id"], row["marketplace"], row["state"]
    name, problem = NAMES.get(mp, mp), (row["last_error"] or "").strip()

    def say(key: str, text: str, do: str | None = None, also: dict | None = None) -> dict:
        return {"key": key, "label": LABELS[key], "text": text, "do": do, "also": also}

    if st in LIVE:
        sold = now_["units"].get((pid, mp), 0)
        since = f"On sale since {_day(row['published_at'])}." if row["published_at"] else "On sale."
        text = (f"{sold} sold on {name}. " if sold else "") + since
        if st == "verified":
            text += " Checked: it's live."
        if mp == "store" and now_["test_store"]:
            return say("published", "In your test store. Nobody can really buy it there: it takes only PayPal test money until you switch on "
                                    "live payments.")
        diff = catalogue.pending_changes(conn, cfg, pid, mp) if now_["on"].get(mp) else []
        if row["waits"] and row["next_attempt_at"] and now_["on"].get(mp):
            text += f" The last change hasn't gone through yet. {_said(problem)} Next try after {_clock(row['next_attempt_at'])}."
        elif diff and mp in AUTOMATIC:
            text += " An update goes out on the next run."
        elif diff:
            price = next((d for d in diff if d[0] == "price"), None)
            if price:
                return say("action", f"The price here is {price[2]:.2f} but {name} still has {price[1]:.2f}. Change it on {name}, then press "
                                     "\"I've changed it\".", "changed")
            if mine := [d[0] for d in diff if d[0] in catalogue.chosen(conn, pid, mp)]:
                return say("action", f"You chose a new {_and(mine)}. Copy it to {name}, then press \"I've changed it\".", "changed")
        if mp == "kdp" and now_["on"].get(mp) and now_["discovery"].inside_missing(pid):
            return say("sold" if sold else "published", text + " Shoppers see only its cover so far. Add the pictures of the inside once: "
                       "about 5 minutes, and free.", "inside")
        hold = now_["discovery"].waiting(pid, mp)
        also = {"key": "eligibility", "label": LABELS["eligibility"], "text": hold} if hold else None
        return say("sold" if sold else "published", text, None, also)
    if st == "rejected":
        if problem == NOT_SELECTED:
            return say("not_selected", f"You didn't pick {name} for this product. You can still add it.", "approve")
        return say("rejected", "You said no. Approve it if you change your mind.", "approve")
    if not now_["on"].get(mp):
        return say("off", f"{name} is switched off, so nothing happens here.")
    if st == "pending_approval":
        return say("waiting", "Finished and checked. Nothing is published until you approve it.", "approve")
    if st == "publishing":
        return say("publishing", "YieldFlow is uploading it now.")
    if st == "submitted":
        return say("publishing", f"You sent it to {name} on {_day(row['updated_at'])}. Amazon checks new books, usually within 72 hours and "
                                 "sometimes for weeks. When Amazon emails you that it's live, paste the link here.", "link")
    if st == "failed" and row["needs"] == "refused":
        return say("failed", f"{name} said no on {_day(row['updated_at'])}. Its email gives the reason. If you can put it right, press Try again "
                             "to get the files once more. If not, leave it: your other marketplaces aren't affected.", "retry")
    if st == "failed":
        return say("failed", _said(problem or "It didn't work and no reason was given", gave_up=True), "retry")
    if st == "waiting_owner" and row["needs"] == "sign_in":
        return say("sign_in", _said(problem or CONNECT.get(mp, f"Sign in to {name}.")), "connect")
    if st == "waiting_owner" and row["needs"] != "upload":
        return say("action", _said(problem) if problem else f"{name} needs you.", "retry")

    # Approved, or waiting for an upload that only the owner can do.
    if now_["state"] != "running" and (mp in AUTOMATIC or st == "approved"):
        press = "Start" if now_["state"] == "stopped" else "Resume"
        return say("approved", f"YieldFlow is {now_['state']}, so nothing goes out. Press {press} to carry on.")
    if not now_["connected"].get(mp):
        return say("sign_in", CONNECT.get(mp, f"Connect {name} first."), "connect")
    if mp in BY_HAND:
        minutes, why = BY_HAND[mp]
        if mp == "kdp" and not now_["slots"]["left"]:
            return say("approved", f"Amazon takes {now_['slots']['limit']} new paperbacks a week from each account and you've sent that many. "
                                   f"This one can go in from {_day(now_['slots']['resets_at'])}.")
        if st == "approved":
            return say("approved", "YieldFlow gets the upload files ready on its next run. Then it's your turn.")
        return say("action", f"Your turn, {minutes}: {why}. Everything is ready to copy across.", "upload")
    if row["next_attempt_at"] and row["next_attempt_at"] > now():
        return say("approved", f"{_said(problem)} Next try after {_clock(row['next_attempt_at'])}.")
    if not now_["left"].get(mp, 1):
        return say("approved", f"Waiting its turn: YieldFlow adds at most {int(limit(cfg, mp, 'new_listings_per_day'))} new products a day to "
                               f"{name} (your safety limit in config.toml).")
    if row["attempts"] and problem:
        return say("approved", f"The last try didn't work. {_said(problem)}")
    return say("approved", "Goes on sale on the next run, within 30 minutes.")
