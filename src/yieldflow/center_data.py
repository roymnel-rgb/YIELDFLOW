"""What the Control Center's pages show, as plain data.

control_center.py serves this and carries out the owner's actions; nothing
here publishes, sends or decides anything. Statuses, fees, discovery progress
and sales come from the same functions the background runs and the
``yieldflow`` commands use (distribution.py, eligibility.py, finance.py), so
the window can't tell a different story. No secret is ever included, only
whether one is saved.
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections import Counter

from . import finance, improve, monitor, sell, store
from .config import Config
from .plain import hint
from .publishing import books, capabilities, catalogue, distribution, eligibility, fees, manual_listing
from .publishing import marketplaces as mk

# Where the owner starts an upload, in their own browser.
START_AT = {
    "kdp": "https://kdp.amazon.com/en_US/bookshelf",
    "google_books": "https://play.google.com/books/publish",
    "payhip": "https://payhip.com/",
    "kofi": "https://ko-fi.com/shop/settings",
}
# Who can find a brand-new product there: (before, after) the account meets the
# marketplace's own conditions. The full rules are in the Marketplaces tab.
SHOPPERS = {
    "kdp": ("In Amazon's search within about 3 days of going on sale",) * 2,
    "google_books": ("In Google Play's search once it's live",) * 2,
    "gumroad": ("Only people with the link find it until you've sold $100 on Gumroad", "Can be shown in Gumroad's Discover"),
    "payhip": ("Only people with the link find it until you've sold $50 on Payhip", "Can be shown in Payhip's marketplace"),
    "store": ("Only people with the link find it",) * 2,
    "kofi": ("Only people with the link find it",) * 2,
}
# What each PDF is, by the end of its file name; the first match counts.
FILE_LABELS = [("planner-us-letter", "Planner, US Letter"), ("planner-a4", "Planner, A4"), ("us-letter", "Checklist, US Letter"), ("a4", "Checklist, A4"),
               ("interior", "Paperback, inside pages"), ("cover", "Paperback, cover"), ("", "E-book for Google Play")]
# The labels copy_fields() gives each catalogue field.
FIELD_LABELS = {"title": "Title", "subtitle": "Subtitle", "description": "Description", "summary": "Summary", "tags": ("Tags", "Keyword"),
                "price": "Price"}
# The reports the owner can download where software isn't allowed to read sales.
REPORT_HELP = [
    {"name": "Amazon KDP", "text": "On KDP, open Reports, then Prior Months' Royalties, choose the month and download it. Amazon has it ready around the "
                                   "15th of the next month.",
     "url": "https://kdp.amazon.com/en_US/help/topic/G200641190"},
    {"name": "Google Play Books", "text": "In the Partner Center, download the sales report with all dates up to today. Sales you imported before "
                                          "aren't counted twice.",
     "url": "https://support.google.com/books/partner/answer/3323314?hl=en"},
    {"name": "Payhip", "text": "On Payhip, open Customers and export them. Names and email addresses are dropped, never saved.",
     "url": "https://help.payhip.com/article/83-export-customers"},
    {"name": "Gumroad", "text": "Only needed if you haven't connected Gumroad: export your sales from its Sales page.",
     "url": "https://gumroad.com/help/article/74-the-analytics-dashboard"},
]


def _plain(markdown: str) -> str:
    """capabilities.py is written in Markdown; the page shows plain text."""
    return re.sub(r"\*\*|`", "", re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", markdown))


def _https(url: str | None) -> str | None:
    return url if url and url.startswith("https://") else None


# ------------------------------------------------------------ review & approve

# Finished products, also in the moments after a price change, while the listing folder is written again.
FINISHED = "(stage IN ('awaiting_publish', 'published') OR (stage = 'qa_passed' AND id IN (SELECT product_id FROM listings)))"


def _content(row: sqlite3.Row) -> dict:
    try:
        return json.loads(row["content_json"] or "{}")
    except (ValueError, TypeError):
        return {}


def _listing_json(cfg: Config, pid: str) -> dict:
    try:
        return json.loads((cfg.queue_dir / pid / "listing.json").read_text())
    except (OSError, ValueError):
        return {}


def _product_files(cfg: Config, pid: str) -> list[dict]:
    """Files the owner can open: the buyer's PDFs, the book and the pictures."""
    out = []
    for base_name, base in (("queue", cfg.queue_dir / pid), ("work", cfg.work_dir / pid)):
        if not base.is_dir():
            continue
        for f in sorted(base.rglob("*")):
            if f.is_file() and f.suffix.lower() in (".pdf", ".png", ".jpg", ".jpeg") and not f.name.startswith("."):
                rel = f.relative_to(base).as_posix()
                kind = "pdf" if f.suffix.lower() == ".pdf" else "image"
                label = next((text for end, text in FILE_LABELS if f.stem.endswith(end)), f.name) if kind == "pdf" else f.name
                out.append({"name": f.name, "path": f"{base_name}/{rel}", "kind": kind, "label": label})
        if out:
            break  # the listing-queue copy is what gets uploaded; fall back to the work folder only if it is missing
    order = [text for _, text in sorted(FILE_LABELS, key=lambda x: (x[1].startswith(("Paperback", "E-book")), x[1].endswith("A4")))]
    return sorted(out, key=lambda f: order.index(f["label"]) if f["label"] in order else len(order))


def _place(conn: sqlite3.Connection, cfg: Config, row: sqlite3.Row, now_: dict) -> dict:
    """One product on one marketplace: where it stands and what the owner can press."""
    st = row["state"]
    return {
        "marketplace": row["marketplace"], "name": distribution.NAMES.get(row["marketplace"], row["marketplace"]), "state": st,
        "status": distribution.status(conn, cfg, row, now_), "url": _https(row["url"]),
        "can_approve": st in ("pending_approval", "rejected", "failed", "waiting_owner"),
        "can_reject": st in ("pending_approval", "approved", "waiting_owner", "failed"),
        "automatic": row["marketplace"] in distribution.AUTOMATIC,
    }


def _offer(conn: sqlite3.Connection, cfg: Config, pid: str, mp: str, now_: dict) -> dict:
    """What saying yes to this marketplace means: who uploads, the price, what
    a sale leaves, and whether shoppers there can find it."""
    d = catalogue.details(conn, cfg, pid, mp)
    if mp in distribution.AUTOMATIC:
        who = "YieldFlow publishes it" if now_["connected"].get(mp) else "YieldFlow publishes it, once you've connected it"
    else:
        who = f"You upload it, {distribution.BY_HAND[mp][0]}"
    test = mp == "store" and now_["test_store"]
    net = None if test else d["royalty"] if mp in catalogue.BOOKS else fees.net_per_sale(cfg, mp, d["price"])
    ready = all(r.state == eligibility.DONE for r in now_["discovery"].account(mp))
    return {"who": who, "price": d["price"], "net": net, "shoppers": "Test money only, nobody can really buy it there yet" if test else SHOPPERS[mp][ready]}


def review(conn: sqlite3.Connection, cfg: Config) -> list[dict]:
    """Finished products with everything needed to decide on them."""
    mk.ensure_listings(conn, cfg)
    now_ = distribution.situation(conn, cfg)
    undecided = set(distribution.undecided(conn, cfg))
    rows: dict[str, list[sqlite3.Row]] = {}
    for r in conn.execute("SELECT * FROM listings"):
        rows.setdefault(r["product_id"], []).append(r)
    order = list(distribution.NAMES)
    out = []
    for r in conn.execute(f"SELECT *, {FINISHED} AS finished FROM products WHERE finished OR stage IN ('qa_failed', 'failed') ORDER BY updated_at DESC, id"):
        pid, content, lj = r["id"], _content(r), _listing_json(cfg, r["id"])
        listing = content.get("listing") or {}
        places = []
        for row in sorted(rows.get(pid, []), key=lambda x: order.index(x["marketplace"]) if x["marketplace"] in order else 99):
            if not r["finished"] or not now_["on"].get(row["marketplace"]):
                continue
            place = _place(conn, cfg, row, now_)
            place["offer"] = _offer(conn, cfg, pid, row["marketplace"], now_)
            places.append(place)
        qa = []
        try:
            qa = [{"name": c.get("name"), "ok": bool(c.get("ok")), "detail": str(c.get("detail", ""))[:300]}
                  for c in json.loads(r["qa_report_json"] or "{}").get("checks", [])]
        except (ValueError, AttributeError):
            pass
        comps = [{"price": c["price"], "source": c["source"], "at": c["observed_at"]} for c in conn.execute(
            "SELECT price, source, observed_at FROM competitor_prices WHERE product_id = ? ORDER BY observed_at DESC LIMIT 20", (pid,))]
        failed = r["stage"] in ("failed", "qa_failed")
        out.append({
            "id": pid, "stage": r["stage"], "new": pid in undecided,
            "title": content.get("title") or lj.get("title") or pid,
            "price": r["price"], "currency": cfg.currency, "price_source": r["price_source"],
            "description": listing.get("description") or lj.get("description", ""),
            "bullets": listing.get("bullet_points", []), "tags": listing.get("tags") or lj.get("tags", []),
            "files": _product_files(cfg, pid), "listings": places, "qa": qa, "competitor_prices": comps,
            "problem": (r["last_error"] or "It didn't pass its checks.")[:400] if failed else None,
            "advice": hint(r["last_error"]) if failed else None,
        })
    return out


# -------------------------------------------------------------- marketplaces

def _steps(cfg: Config, pid: str, mp: str, do: str = "upload") -> str:
    """The instructions for one job, without the copy-paste part at the end (the page has a button for each field)."""
    if mp in books.SHEETS:
        path = cfg.queue_dir / pid / books.SHEETS[mp]
    elif mp in manual_listing.VENUES:
        path = manual_listing.sheet_path(cfg, pid, mp)
    else:
        path = cfg.queue_dir / pid / f"PUBLISH-ON-{mp.upper()}.md"
    try:
        text = path.read_text(encoding="utf-8", errors="replace").split("\n---\n")[0]
    except OSError:
        return ""
    upload, _, inside = text.partition(f"## {books.INSIDE_HEADING}\n")
    text = inside if do == "inside" else upload
    text = re.sub(r"(?<=\S)\n(?!\s*(?:\d+\.|[-#`]|\n)) *", " ", text)          # the sheet's line breaks; the page makes its own
    return _plain(re.sub(r"^#+ +", "", text, flags=re.MULTILINE)).strip()[:12000]


def _turn(conn: sqlite3.Connection, cfg: Config, pid: str, title: str, mp: str, st: dict) -> dict:
    """Something only the owner can do on a marketplace, with what they need for it."""
    out = {"id": pid, "title": title, "marketplace": mp, "name": distribution.NAMES[mp], "do": st["do"], "text": st["text"],
           "start": START_AT.get(mp), "submit": mp in catalogue.BOOKS and st["do"] == "upload", "fields": [], "steps": ""}
    if st["do"] == "link":
        return out
    d = catalogue.details(conn, cfg, pid, mp)
    if st["do"] == "inside":
        out["steps"] = _steps(cfg, pid, mp, "inside")
        out["fields"] = [{"label": f"Words for picture {i}", "value": x["alt"]} for i, x in enumerate(d["pictures"], 1)]
        return out
    fields = catalogue.copy_fields(d, mp)
    if st["do"] == "changed":
        names = tuple(FIELD_LABELS[c[0]] for c in catalogue.pending_changes(conn, cfg, pid, mp) if c[0] in FIELD_LABELS)
        fields = [f for f in fields if any(f["label"].startswith(n) for n in names)]
    else:
        out["steps"] = _steps(cfg, pid, mp)
    out["fields"] = fields
    return out


def _limits(conn: sqlite3.Connection, cfg: Config, mp: str, now_: dict) -> str:
    if mp == "kdp":
        s = now_["slots"]
        return f"Amazon takes {s['limit']} new paperbacks a week from each account; {s['left']} left this week."
    if mp not in distribution.AUTOMATIC:
        return ""
    new, changes = (int(distribution.limit(cfg, mp, k)) for k in ("new_listings_per_day", "listing_updates_per_day"))
    return f"YieldFlow adds at most {new} new products a day here ({now_['left'][mp]} left today) and makes at most {changes} changes a day."


def _card(conn: sqlite3.Connection, cfg: Config, mp: str, now_: dict, found: dict) -> dict:
    p, by_hand = capabilities.BY_KEY[mp], distribution.BY_HAND.get(mp)
    refused = conn.execute("SELECT 1 FROM listings WHERE marketplace = ? AND state = 'waiting_owner' AND needs = 'sign_in'", (mp,)).fetchone()
    on, connected = now_["on"][mp], now_["connected"][mp]
    return {
        "key": mp, "name": distribution.NAMES[mp], "on": on, "connected": connected,
        "connect": distribution.CONNECT.get(mp) if on and not connected else None,
        "token": mp == "gumroad" and (not connected or refused is not None),
        "author": (cfg.kdp_author or cfg.store_name) if mp == "kdp" and on else "", "author_chosen": bool(cfg.kdp_author),
        "who": (f"You upload each product, {by_hand[0]}: {by_hand[1]}. YieldFlow gets everything ready." if by_hand else
                "YieldFlow publishes and updates approved products here by itself."),
        "first_sale": _plain(p.first_sale), "fees": _plain(p.facts["fees"]), "sales": _plain(p.facts["sales"]), "tax": _plain(p.facts["tax"]), "tested": p.tested,
        "limits": _limits(conn, cfg, mp, now_) if on else "",
        "discovery": found[mp],
        "add": len(mk.approved_elsewhere(conn, mp)) if on else 0,
    }


def _log(conn: sqlite3.Connection, titles: dict[str, str], n: int = 30) -> list[dict]:
    """The publication log, newest first."""
    out = []
    for r in conn.execute("SELECT * FROM listing_log ORDER BY id DESC LIMIT ?", (n,)):
        out.append({"at": r["at"], "title": titles.get(r["product_id"], r["product_id"]), "name": distribution.NAMES.get(r["marketplace"], r["marketplace"]),
                    "text": catalogue.LOG_TEXT.get(r["action"], r["action"].replace("_", " ")), "detail": (r["detail"] or "")[:200], "actor": r["actor"]})
    return out


def marketplaces(conn: sqlite3.Connection, cfg: Config) -> dict:
    """The Marketplaces tab: what waits for the owner, where each product is,
    each marketplace's switch and rules, and what happened."""
    mk.ensure_listings(conn, cfg)
    now_, found = distribution.situation(conn, cfg), eligibility.report(conn, cfg)
    rows: dict[str, dict[str, sqlite3.Row]] = {}
    for r in conn.execute("SELECT * FROM listings"):
        rows.setdefault(r["product_id"], {})[r["marketplace"]] = r
    products, turns, counts, titles = [], [], Counter(), {}
    for p in conn.execute(f"SELECT id, {FINISHED} AS finished, json_extract(content_json, '$.title') t FROM products ORDER BY created_at DESC, id"):
        titles[p["id"]] = p["t"] or p["id"]
        if not p["finished"]:
            continue
        cells = {}
        for mp in distribution.NAMES:
            row = rows.get(p["id"], {}).get(mp)
            if row is None:
                continue
            cells[mp] = place = _place(conn, cfg, row, now_)
            st = place["status"]
            if st["key"] not in ("off", "not_selected"):
                counts[st["key"]] += 1
            if st["do"] in ("upload", "link", "changed", "inside"):
                turns.append((list(distribution.NAMES).index(mp), row["approved_at"] or "", _turn(conn, cfg, p["id"], titles[p["id"]], mp, st)))
        products.append({"id": p["id"], "title": titles[p["id"]], "cells": cells})
    turns.sort(key=lambda t: t[:2])
    return {
        "state": now_["state"],
        "counts": [{"key": k, "label": label, "n": counts[k]} for k, label in distribution.LABELS.items() if counts[k]],
        "your_turn": [t[2] for t in turns],
        "columns": [{"key": mp, "name": name, "on": now_["on"][mp]} for mp, name in distribution.NAMES.items()
                    if now_["on"][mp] or any(mp in p["cells"] for p in products)],
        "products": products,
        "cards": [_card(conn, cfg, mp, now_, found) for mp in distribution.NAMES],
        "log": _log(conn, titles),
    }


# --------------------------------------------------------------------- sales

def _totals(cur: str, t: dict) -> dict:
    """One currency, from what buyers paid down to the estimated profit."""
    m = finance.money
    lines = [{"label": "Gross revenue (what buyers paid)", "amount": m(t["gross"])},
             {"label": "Refunds", "amount": m(-t["refunded"])},
             {"label": "Marketplace fees and shares", "amount": m(-t["fees"]),
              "note": f"{t['fees_unknown']} sale(s) came without a fee" if t["fees_unknown"] else ""}]
    if t["held"]:
        lines.append({"label": "In dispute, not counted yet", "amount": m(-t["held"])})
    lines.append({"label": "Net revenue", "amount": m(t["net"]), "sum": True, "note": finance.too_high_text(t["too_high"]) if t["too_high"] else ""})
    lines.append({"label": "Fees nobody reported (estimate)", "amount": m(-t["estimated_fees"])})
    lines.append({"label": "Costs you entered", "amount": m(-t["costs"])})
    lines.append({"label": "Estimated profit before tax", "amount": m(t["profit"]), "sum": True})
    return {"currency": cur, "units": t["units"], "sales": t["sales"], "refunds": t["refunds"], "gross": m(t["gross"]), "net": m(t["net"]),
            "profit": m(t["profit"]), "royalties": m(t["royalties"]) if t["royalties"] else None, "lines": lines}


def _amounts(money: dict) -> str:
    return ", ".join(f"{finance.money(v)} {c}" for c, v in sorted(money.items())) or "0.00"


def _import_text(i: sqlite3.Row) -> str:
    name = distribution.NAMES.get(i["marketplace"], i["marketplace"])
    if i["report"] == finance.NOTHING_SOLD:
        return f"you said nothing sold on {name} in {finance.month_text(i['period_start'][:7])}"
    return f"{i['file_name']} ({name}), {i['added']} new, {i['updated']} updated" + (f", {i['skipped']} skipped" if i["skipped"] else "")


def sales(conn: sqlite3.Connection, cfg: Config) -> dict:
    """The Sales tab. Real money only, except ``test``, which is labelled."""
    rep, m = finance.report(conn, cfg), finance.money
    markets = []
    for mp, name in distribution.NAMES.items():
        f, per = rep["freshness"][mp], rep["marketplaces"].get(mp, {})
        if per or f["how"] or f["import"] or f["live"]:
            markets.append({"name": name, "source": finance.source_text(f), "how": "imported" if f["import"] and not f["how"] else f["how"],
                            "rows": [{"currency": c, "units": t["units"], "gross": m(t["gross"]), "refunded": m(t["refunded"]), "fees": m(t["fees"]),
                                      "net": m(t["net"]), "royalties": m(t["royalties"]) if t["royalties"] else ""} for c, t in sorted(per.items())]})
    return {
        "count": rep["count"],
        "currencies": [_totals(c, t) for c, t in sorted(rep["currencies"].items())],
        "marketplaces": markets,
        "months": [{"month": x["month"], "units": x["units"], "net": _amounts(x["net"])} for x in rep["months"]],
        "best": [{"title": p["title"], "units": p["units"], "refunds": p["refunds"], "net": _amounts({c: t["net"] for c, t in p["money"].items()})}
                 for p in rep["products"][:10]],
        "no_sales": rep["no_sales"][:20],
        "attention": [{"name": distribution.NAMES.get(a["marketplace"], a["marketplace"]), "id": a["id"], "status": a["status"]} for a in rep["attention"]],
        "recent": [{"title": r["title"], "name": distribution.NAMES.get(r["marketplace"], r["marketplace"]), "units": r["units"], "at": r["at"],
                    "net": f"{m(r['net'])} {r['currency']}", "status": r["status"], "source": r["source"]} for r in rep["recent"][:10]],
        "costs": [{"at": c["at"], "note": c["note"], "amount": f"{m(c['amount_cents'])} {c['currency']}"}
                  for c in conn.execute("SELECT * FROM costs ORDER BY id DESC LIMIT 10")],
        "imports": [{"at": i["imported_at"], "text": _import_text(i)} for i in conn.execute("SELECT * FROM sales_imports ORDER BY id DESC LIMIT 5")],
        "reports": REPORT_HELP, "missing": [{"month": x, "text": finance.month_text(x)} for x in finance.amazon_months_missing(conn, cfg)],
        "suggestions": improve.open_suggestions(conn),
        "test": [store.test_sale_text(t) for t in store.test_sales(conn)],
    }


# ------------------------------------------------------------------ overview

def _sales_summary(conn: sqlite3.Connection) -> dict:
    def shape(rep: dict) -> dict:
        m = finance.money
        return {"count": rep["count"], "units": sum(t["units"] for t in rep["currencies"].values()),
                "currencies": {c: {"sales": t["sales"], "gross": m(t["gross"]), "fees": m(t["fees"]),
                                   "fees_unknown": t["fees_unknown"], "refunded": m(t["refunded"]), "net": m(t["net"])}
                               for c, t in rep["currencies"].items()},
                "products": rep["products"],
                "attention": [{"id": a["store_sale_id"], "channel": a["channel"], "status": a["status"]} for a in rep["attention"]]}
    last = conn.execute("SELECT MAX(synced_at) t FROM sales").fetchone()["t"]
    return {"real": shape(store.report(conn, "live")), "test": shape(store.report(conn, "sandbox")), "last_synced_at": last}


def overview(conn: sqlite3.Connection, cfg: Config, timer: str | None = None) -> dict:
    """Everything on the first page, built from the live monitor's snapshot
    plus jobs, sales and problems."""
    snap = monitor.snapshot(conn, cfg)
    snap["worker"]["next_scheduled_run"] = timer
    jobs = [{"id": r["id"], "what": monitor.JOB_TEXT.get(r["kind"], r["kind"]), "state": r["state"],
             "problem": (r["last_error"] or "")[:400], "advice": hint(r["last_error"])}
            for r in conn.execute("SELECT * FROM jobs WHERE state IN ('failed', 'waiting_owner') ORDER BY id DESC LIMIT 20")]
    titles = monitor._titles(conn)
    problems = []
    for r in conn.execute("SELECT product_id, kind, message, at FROM events ORDER BY id DESC LIMIT 200"):
        text, level = monitor.describe_event(r["kind"], r["message"], titles.get(r["product_id"]) if r["product_id"] else None)
        if level == "error" or r["kind"] == "owner_needed":
            problems.append({"at": r["at"], "text": text[:400], "advice": hint(f"{r['kind']} {r['message']}"), "level": level})
        if len(problems) >= 25:
            break
    return {
        "monitor": snap,
        "jobs": jobs,
        "sales": _sales_summary(conn),
        "problems": problems,
        "sell": sell.status(conn, cfg, timer),
        "settings": {  # read-only: the center never changes these
            "payments": cfg.paypal_env,  # "sandbox" unless the owner set mode = "live" AND go_live = true
            "require_approval": cfg.require_approval,
            "store_ready": store.ready(cfg),
            "marketplaces": [distribution.NAMES[m] for m in distribution.enabled(conn, cfg)],
            "currency": cfg.currency,
            "daily_pin": cfg.marketing_daily_pin,
        },
    }
