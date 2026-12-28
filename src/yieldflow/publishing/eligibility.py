"""Progress towards each marketplace's own discovery programme.

Being on sale isn't the same as being found. Payhip and Gumroad show a
product to their own shoppers only after rules about earlier sales and a
review; Amazon and Google list a book in their search as soon as it is live.
This module keeps score, so the owner sees how far each one is and never has
to guess. Rules and sources: publishing/capabilities.py.

Evidence is one of three things, and every line says which:

- YieldFlow's own sales ledger and publication records;
- something the owner confirmed (``confirm()``), because no API reports it;
- nothing, in which case the line says "not known", never "done".
"""
from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass

from ..config import Config
from ..db import log_event, now

PAYHIP_SALES = 50_00           # cents, "at least $50 (USD) in total sales"
GUMROAD_BALANCE = 100_00       # cents, "a balance of at least $100 USD from enough genuine sales"
DONE, OPEN, UNKNOWN = "done", "open", "unknown"

# What the owner may confirm: (marketplace, key) -> (about the whole account?, question)
CONFIRMABLE = {
    ("payhip", "store_reviewed"): (True, "Payhip has reviewed and accepted my store"),
    ("payhip", "listed"): (False, "Payhip's Marketplace button shows this product as listed"),
    ("gumroad", "payout_set"): (True, "Gumroad knows how to pay me"),
    ("gumroad", "risk_review"): (True, "Gumroad's risk review is finished"),
    ("gumroad", "ratings_on"): (False, "Ratings are switched on for this product"),
    ("kdp", "account_ready"): (True, "My KDP account has my tax and bank details"),
    ("kdp", "inside_shown"): (False, "I added the pictures of the inside on Amazon"),
    ("google_books", "account_approved"): (True, "Google has approved my partner account"),
}
OPTIONAL = {("kdp", "inside_shown")}        # worth doing, but he may skip it, and then he isn't asked again


@dataclass
class Rule:
    key: str
    text: str
    state: str                 # done | open | unknown
    progress: str = ""         # "$12.40 of $100.00"
    share: float | None = None  # 0..1, for a progress bar
    source: str = ""           # how this is known
    confirm: str = ""          # the question the owner can answer, if any


def confirm(conn: sqlite3.Connection, mp: str, key: str, yes: bool, pid: str = "", skip: bool = False) -> str:
    """Record what the owner says about a rule no API reports: done, not done
    after all, or (``skip``, for an optional step) not wanted."""
    if (mp, key) not in CONFIRMABLE or (skip and (mp, key) not in OPTIONAL):
        raise ValueError("That isn't something to confirm.")
    account, question = CONFIRMABLE[(mp, key)]
    if account:
        pid = ""
    elif not conn.execute("SELECT 1 FROM products WHERE id = ?", (pid,)).fetchone():
        raise KeyError(f"no product {pid!r}")
    value = "skipped" if skip else "yes" if yes else None
    with conn:
        if value:
            conn.execute("INSERT INTO eligibility_facts (marketplace, product_id, key, value, source, at) VALUES (?, ?, ?, ?, 'owner', ?)"
                         " ON CONFLICT (marketplace, product_id, key) DO UPDATE SET value = excluded.value, source = 'owner', at = excluded.at",
                         (mp, pid, key, value, now()))
        else:
            conn.execute("DELETE FROM eligibility_facts WHERE marketplace = ? AND product_id = ? AND key = ?", (mp, pid, key))
        said = {"yes": "confirmed", "skipped": "skipped", None: "taken back"}[value]
        log_event(conn, pid or None, "eligibility", f"{mp} {key}: {said} by the owner")
    if skip:
        return "Skipped. You won't be asked about this one again."
    return f"Noted: {question if question.startswith('I ') else question[0].lower() + question[1:]}." if yes else "Taken back."


def _usd(cents: int) -> str:
    return f"${cents / 100:,.2f}"


class Discovery:
    """One reading of everything that decides who can be found where."""

    def __init__(self, conn: sqlite3.Connection, cfg: Config):
        from .. import finance

        self.conn, self.cfg = conn, cfg
        self.facts, self.skipped = {}, {}
        for r in conn.execute("SELECT * FROM eligibility_facts"):
            (self.facts if r["value"] == "yes" else self.skipped)[(r["marketplace"], r["product_id"], r["key"])] = r["at"]
        self.sold: dict[tuple[str, str], int] = {}
        self.payhip_sales = self.gumroad_balance = 0
        for r in finance.ledger(conn, "live"):
            if r["status"] in finance.NOT_COUNTED:
                continue
            kept = r["gross"] - r["refunded"]
            if kept > 0 and r["product_id"]:
                key = (r["marketplace"], r["product_id"])
                self.sold[key] = self.sold.get(key, 0) + r["units"]
            if r["currency"] == "USD" and r["marketplace"] == "payhip":
                self.payhip_sales += max(0, kept)
            if r["currency"] == "USD" and r["marketplace"] == "gumroad":
                self.gumroad_balance += r["net"]
        self.live = {(r["marketplace"], r["product_id"]) for r in conn.execute(
            "SELECT marketplace, product_id FROM listings WHERE state IN ('published', 'verified')")}

    # -- one rule each
    def _said(self, mp: str, key: str, text: str, pid: str = "") -> Rule:
        account, question = CONFIRMABLE[(mp, key)]
        about = (mp, "" if account else pid, key)
        if at := self.facts.get(about):
            return Rule(key, text, DONE, source=f"you confirmed it on {at[:10]}", confirm=question)
        if at := self.skipped.get(about):
            return Rule(key, text, OPEN, source=f"you skipped it on {at[:10]}", confirm=question)
        return Rule(key, text, UNKNOWN, source="only you can see this", confirm=question)

    def _money(self, key: str, text: str, have: int, need: int) -> Rule:
        have = max(0, have)
        return Rule(key, text, DONE if have >= need else OPEN, f"{_usd(have)} of {_usd(need)}", min(1.0, have / need), "YieldFlow's sales records, US dollars only")

    def account(self, mp: str) -> list[Rule]:
        """What the marketplace asks of the whole account, in order."""
        if mp == "payhip":
            return [self._money("sales", "$50 of sales in your store (buying your own products doesn't count)", self.payhip_sales, PAYHIP_SALES),
                    self._said("payhip", "store_reviewed", "Payhip reviews your store after that")]
        if mp == "gumroad":
            payout = self._said("gumroad", "payout_set", "Payout details filled in")
            if payout.state != DONE and any(m == "gumroad" for m, _ in self.live):
                payout.state, payout.source = DONE, "Gumroad publishes your products, which it refuses without payout details"
            return [payout,
                    self._money("balance", "A $100 balance from real sales, after Gumroad's fees", self.gumroad_balance, GUMROAD_BALANCE),
                    self._said("gumroad", "risk_review", "Gumroad's risk review, about 3 weeks after you pass $100")]
        if mp == "kdp":
            return [self._said("kdp", "account_ready", "A KDP account with your tax and bank details (Amazon doesn't pay to PayPal)")]
        if mp == "google_books":
            return [self._said("google_books", "account_approved", "A Google Play Books partner account, reviewed by Google")]
        return []

    def product(self, mp: str, pid: str) -> list[Rule]:
        """What the marketplace asks of one product."""
        if mp == "payhip":
            return [self._said("payhip", "listed", "Submitted from Payhip's Category & Tags tab and accepted (about 10 days)", pid)]
        if mp == "gumroad":
            n = self.sold.get(("gumroad", pid), 0)
            row = self.conn.execute("SELECT json_extract(COALESCE(pushed_json, details_json), '$.category') c FROM listing_details"
                                    " WHERE product_id = ? AND marketplace = 'gumroad'", (pid,)).fetchone()
            return [Rule("sale", "One sale of this product that wasn't refunded", DONE if n else OPEN, f"{n} sold", source="YieldFlow's sales records"),
                    Rule("category", "A category", DONE if row and row["c"] else OPEN, source="YieldFlow sets it"),
                    self._said("gumroad", "ratings_on", "Ratings switched on (Gumroad: the product's Share tab)", pid)]
        if mp == "kdp":
            return [self._said("kdp", "inside_shown", "Pictures of the inside on the book's page. It's in search without them, but shoppers see "
                               "only the cover", pid)]
        return []

    def inside_missing(self, pid: str) -> bool:
        """A paperback on sale whose shoppers can't look inside, as far as the owner has said."""
        about = ("kdp", pid, "inside_shown")
        return ("kdp", pid) in self.live and about not in self.facts and about not in self.skipped

    def open_for(self, mp: str, pid: str) -> bool | None:
        """True: its shoppers can find it. False: not yet. None: this place has no shoppers of its own."""
        if mp in ("store", "kofi"):
            return None
        if mp in ("kdp", "google_books"):
            return (mp, pid) in self.live
        return all(r.state == DONE for r in self.account(mp) + self.product(mp, pid))

    def waiting(self, pid: str, mp: str) -> str | None:
        """Why a live product isn't shown to the marketplace's own shoppers yet, or None."""
        if self.open_for(mp, pid) is not False:
            return None
        first = next((r for r in self.account(mp) + self.product(mp, pid) if r.state != DONE), None)
        if first is None:
            return None
        where = "Payhip's marketplace" if mp == "payhip" else "Gumroad's Discover"
        step = first.text + (f" ({first.progress})" if first.progress else "")
        return f"People with the link can buy it. {where} doesn't show it to shoppers yet. Still needed: {step[0].lower() + step[1:] if step[1:2].islower() else step}."


def next_steps(conn: sqlite3.Connection, cfg: Config) -> list[dict]:
    """What the owner can do now to be found, and picked, by more shoppers.
    Nothing about Payhip or Gumroad until their own threshold is really reached."""
    from . import distribution

    d, out = Discovery(conn, cfg), []
    live = {mp: [pid for m, pid in sorted(d.live) if m == mp] for mp in ("payhip", "gumroad", "kdp")}
    todo = [pid for pid in live["kdp"] if d.inside_missing(pid)]
    if todo and distribution.is_enabled(conn, cfg, "kdp"):
        out.append({"what": f"Show Amazon's shoppers the inside of {len(todo)} book(s) (about 5 minutes each, free)",
                    "detail": "Amazon shows no sample pages for planners without an ISBN, so people see only the cover. The pictures are ready: "
                              "see Your turn in the Marketplaces tab."})
    if live["payhip"] and d.payhip_sales >= PAYHIP_SALES and distribution.is_enabled(conn, cfg, "payhip"):
        todo = [pid for pid in live["payhip"] if ("payhip", pid, "listed") not in d.facts]
        if todo:
            out.append({"what": f"Payhip's marketplace is open to you now: submit {len(todo)} product(s) once",
                        "detail": f"Your Payhip store has {_usd(d.payhip_sales)} of sales. On Payhip, open each product's Category & Tags tab and submit it. "
                                  "Then tick it off in the Marketplaces tab."})
    if d.gumroad_balance >= GUMROAD_BALANCE and distribution.is_enabled(conn, cfg, "gumroad"):
        todo = [pid for pid in live["gumroad"] if d.sold.get(("gumroad", pid)) and ("gumroad", pid, "ratings_on") not in d.facts]
        if todo:
            out.append({"what": f"Gumroad's Discover needs ratings switched on for {len(todo)} product(s)",
                        "detail": "On Gumroad, open each product's Share tab and switch ratings on. Then tick it off in the Marketplaces tab."})
    return out


HEADLINES = {
    "kdp": "In Amazon search within about 3 days of a book going on sale. No sales needed first.",
    "google_books": "In Google Play and Google Books search once a book is live. No sales needed first.",
    "store": "No shoppers of its own.",
    "kofi": "No shoppers of its own that we know of.",
}


def report(conn: sqlite3.Connection, cfg: Config) -> dict[str, dict]:
    """Every marketplace: is its own discovery open, and what is missing."""
    d = Discovery(conn, cfg)
    titles = {r["id"]: r["t"] or r["id"] for r in conn.execute("SELECT id, json_extract(content_json, '$.title') t FROM products")}
    out = {}
    for mp in ("kdp", "gumroad", "payhip", "google_books", "store", "kofi"):
        account = d.account(mp)
        products = [{"id": pid, "title": titles.get(pid, pid), "open": d.open_for(mp, pid), "rules": [asdict(r) for r in d.product(mp, pid)]}
                    for m, pid in sorted(d.live) if m == mp]
        if mp in HEADLINES:
            headline, ready = HEADLINES[mp], mp in ("kdp", "google_books")
        else:
            ready = all(r.state == DONE for r in account)
            left = sum(r.state != DONE for r in account)
            headline = ("Your account is ready. Each product still needs its own steps." if ready else
                        f"Not open yet: {left} of {len(account)} account steps left. Until then only people with the link find your products.")
        out[mp] = {"ready": ready, "headline": headline, "rules": [asdict(r) for r in account], "products": products}
    return out
