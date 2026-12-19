"""Operations dashboard: ~/yieldflow-data/operations.html (one local file).

Shows what YieldFlow is doing and has done: control state, job queue,
products, listings and approvals, marketing, sales and errors. Every number
is read from the database at build time. Where there is nothing, it says
"no data"; there are no sample figures. Sales come only from the synced
store ledger (real PayPal/Payhip transactions); test-money sales are shown
separately and never added to earnings.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

from . import control, ops, store
from .config import Config
from .db import now
from .research.dashboard import CSS

STATE_TEXT = {
    "running": ("Running", "#2F5D62"),
    "paused": ("Paused: no new work starts. Shops keep selling.", "#8A6D1F"),
    "stopped": ("Stopped: nothing runs until you START it. Shops keep selling.", "#9b4b3b"),
}
LISTING_TEXT = {
    "pending_approval": "Waiting for your approval",
    "approved": "Approved, will be published on the next run",
    "published": "Published, being checked",
    "verified": "Live (checked)",
    "waiting_owner": "Needs you",
    "rejected": "Rejected by you",
    "failed": "Failed",
}


def _table(headers: list[str], rows: list[list[str]], empty: str = "no data") -> str:
    if not rows:
        return f"<p class='muted'>{escape(empty)}</p>"
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><tr>{head}</tr>{body}</table>"


def _card(label: str, value) -> str:
    return f"<div class='card'><b>{escape(str(value))}</b>{escape(label)}</div>"


def _link(url: str | None) -> str:
    if not url or not url.startswith("https://"):
        return escape(url or "")
    return f"<a href='{escape(url)}'>{escape(url)}</a>"


def data(conn: sqlite3.Connection, cfg: Config) -> dict:
    stages = {r["stage"]: r["n"] for r in conn.execute("SELECT stage, COUNT(*) n FROM products GROUP BY stage")}
    listings = {}
    for r in conn.execute("SELECT marketplace, state, COUNT(*) n FROM listings GROUP BY marketplace, state"):
        listings.setdefault(r["marketplace"], {})[r["state"]] = r["n"]
    return {
        "state": control.state(conn),
        "jobs": ops.counts(conn),
        "stages": stages,
        "products_total": sum(stages.values()),
        "listings": listings,
        "posts": conn.execute("SELECT COUNT(*) n FROM marketing_posts").fetchone()["n"],
        "scheduled": conn.execute("SELECT COUNT(*) n FROM scheduled_posts").fetchone()["n"],
        "live": store.report(conn, "live"),
        "sandbox": store.report(conn, "sandbox"),
    }


def build(conn: sqlite3.Connection, cfg: Config, path: Path | None = None) -> Path:
    path = path or (cfg.home / "operations.html")
    d = data(conn, cfg)
    label, colour = STATE_TEXT.get(d["state"], (d["state"], "#5E6B70"))
    live_listings = sum(v.get("published", 0) + v.get("verified", 0) for v in d["listings"].values())
    pending = sum(v.get("pending_approval", 0) for v in d["listings"].values())
    since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
    errors_24h = conn.execute(
        "SELECT COUNT(*) n FROM events WHERE kind IN ('error', 'job_error') AND at > ?", (since,)
    ).fetchone()["n"]
    p = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta http-equiv='refresh' content='60'><title>YieldFlow operations</title><style>{CSS}</style></head><body>",
         f"<header><h1>YieldFlow: operations</h1><p>Updated {escape(now())} UTC. Real data only; empty means no data yet.</p></header><main>",
         "<p class='muted'>This page reloads every minute. For a live view with progress bars run "
         "<code>yieldflow monitor --web</code> (or <code>yieldflow monitor</code> in a terminal).</p>",
         f"<p class='note' style='border-color:{colour}'><b>{escape(label)}</b> &nbsp; Controls: "
         "<code>yieldflow start</code> · <code>pause</code> · <code>resume</code> · <code>stop</code></p>",
         "<div class='cards'>",
         _card("products made", d["products_total"]),
         _card("listings live", live_listings),
         _card("waiting for your approval", pending),
         _card("promotion posts made", d["posts"]),
         _card("errors in the last 24 hours", errors_24h),
         "</div>"]

    # needs you
    need = []
    for r in conn.execute("SELECT id, kind, last_error FROM jobs WHERE state = 'waiting_owner' ORDER BY id"):
        need.append([escape(r["kind"]), escape(r["last_error"] or ""), f"<code>yieldflow jobs retry {r['id']}</code>"])
    for r in conn.execute("SELECT l.product_id, l.marketplace, json_extract(p.content_json, '$.title') t FROM listings l"
                          " JOIN products p ON p.id = l.product_id WHERE l.state = 'pending_approval' ORDER BY l.updated_at"):
        need.append([f"approve {escape(r['marketplace'])} listing", escape(r["t"] or r["product_id"]),
                     f"<code>yieldflow approve {escape(r['product_id'])}</code>"])
    for r in conn.execute("SELECT id, stage, last_error FROM products WHERE stage IN ('failed', 'qa_failed')"):
        need.append([escape(r["stage"]), escape(r["id"]) + " " + escape((r["last_error"] or "")[:200]),
                     f"<code>yieldflow show {escape(r['id'])}</code>"])
    p.append("<h2>Needs you</h2>" + _table(["What", "Detail", "Command"], need, "Nothing needs you right now."))

    # products
    p.append("<h2>Products</h2>" + _table(["Stage", "Count"], [[escape(k), str(v)] for k, v in sorted(d["stages"].items())]))

    # listings
    rows = []
    for r in conn.execute("SELECT l.*, json_extract(p.content_json, '$.title') t, p.price FROM listings l"
                          " JOIN products p ON p.id = l.product_id ORDER BY l.updated_at DESC LIMIT 100"):
        rows.append([escape(r["t"] or r["product_id"]), escape(r["marketplace"]), escape(LISTING_TEXT.get(r["state"], r["state"])),
                     f"{r['price']:.2f} {escape(cfg.currency)}" if r["price"] else "", _link(r["url"]), escape((r["last_error"] or "")[:200])])
    p.append("<h2>Listings</h2>" + _table(["Product", "Where", "Status", "Price", "Link", "Problem"], rows))

    # marketing
    rows = [[escape(r["posted_at"]), escape(r["platform"]), escape(r["product_id"]), _link(r["link"])]
            for r in conn.execute("SELECT * FROM marketing_posts ORDER BY id DESC LIMIT 30")]
    sched = [[escape(r["scheduled_for"]), "Metricool (in import file; posted only after you import it)", escape(r["product_id"]), _link(r["link"])]
             for r in conn.execute("SELECT * FROM scheduled_posts WHERE scheduled_for >= date('now') ORDER BY scheduled_for LIMIT 30")]
    p.append("<h2>Advertising and promotion</h2><p>Paid advertising: <b>none</b>. YieldFlow has no way to buy ads; "
             "its browser blocks advertising and billing pages. Organic posts only.</p>")
    p.append(_table(["When", "Where", "Product", "Link"], rows + sched, "No posts yet."))

    # sales
    p.append("<h2>Sales (real money)</h2>")
    live = d["live"]
    if not live["count"]:
        p.append("<p class='muted'>no data: no real sales recorded yet</p>")
    else:
        money = lambda c: f"{c / 100:,.2f}"  # noqa: E731
        p.append(_table(["Currency", "Sales", "Gross", "Fees", "Refunded", "Net"], [
            [escape(c), str(t["sales"]), money(t["gross"]), money(t["fees"]) + (" + unknown" if t["fees_unknown"] else ""),
             money(t["refunded"]), money(t["net"])] for c, t in live["currencies"].items()]))
        if live["attention"]:
            p.append(f"<p class='note'>{len(live['attention'])} sale(s) need attention (dispute, mismatch or pending). Run <code>yieldflow sales</code>.</p>")
    if d["sandbox"]["count"]:
        p.append(f"<p class='muted'>Plus {d['sandbox']['count']} PayPal sandbox test sale(s): test money, not counted.</p>")
        p.append(_table(["Test purchase", "Product", "When", "Status"],
                        [[escape(t["amount"]), escape(t["title"]), escape(t["at"]), escape(t["status"])] for t in store.test_sales(conn)]))

    # jobs and errors
    p.append("<h2>Job queue</h2>" + _table(["State", "Jobs"], [[escape(k), str(v)] for k, v in sorted(d["jobs"].items())]))
    rows = [[escape(r["at"]), escape(r["product_id"] or ""), escape(r["kind"]), escape((r["message"] or "")[:300])]
            for r in conn.execute("SELECT * FROM events WHERE kind IN ('error', 'job_error', 'owner_needed', 'store_sync_failed',"
                                  " 'deploy_failed', 'marketing_failed', 'brief_rejected') OR kind LIKE '%:failed' OR kind LIKE '%:not_live'"
                                  " ORDER BY id DESC LIMIT 30")]
    p.append("<h2>Recent errors</h2>" + _table(["When", "Product", "Kind", "Message"], rows, "No errors recorded."))
    p.append("</main></body></html>")
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text("".join(p), encoding="utf-8")
    tmp.replace(path)
    return path


def as_json(conn: sqlite3.Connection, cfg: Config) -> str:
    return json.dumps(data(conn, cfg), indent=2, default=str)
