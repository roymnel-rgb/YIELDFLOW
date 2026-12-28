"""Live business monitor: what YieldFlow is doing right now, and how it is going.

Two views of the same snapshot:

- ``yieldflow monitor``        live view in the terminal (refreshes every 2 s)
- ``yieldflow monitor --web``  live page in the browser, served only to this
                               laptop (127.0.0.1), refreshing every 3 s

Both read the local database and nothing else: no internet, no paid service.
Everything shown is a real record: a job that is running, a product's actual
stage, research scores computed from named sources, real sales from the store
ledger. Where nothing has happened yet the monitor says "no data"; it never
shows sample numbers.

The monitor only reads. It cannot start, stop or approve anything; it shows
the command that does.
"""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import finance, store
from .config import Config
from .publishing import distribution, eligibility

JOB_TEXT = {
    "research": "Checking market demand",
    "produce": "Making products",
    "publish": "Uploading approved products",
    "verify_listings": "Checking listings are live",
    "store_sync": "Updating your store and fetching sales",
    "gumroad_sales": "Fetching Gumroad sales",
    "marketing": "Posting free promotion",
    "metricool_export": "Writing the Metricool posting plan",
    "promotions": "Preparing posts for you to publish",
    "deploy_site": "Updating the website",
    "dashboards": "Refreshing dashboards",
}
STATE_TEXT = {
    "running": "RUNNING",
    "paused": "PAUSED (no new work starts; shops keep selling)",
    "stopped": "STOPPED (nothing runs until `yieldflow start`; shops keep selling)",
}
# A product's journey, as the owner sees it.
JOURNEY = ["Written", "Designed", "Checked", "Listing ready", "Approved by you", "Uploaded", "Live"]
NEXT_STEP = [
    "Next: writing the content with local AI",
    "Next: designing the PDF, images and files",
    "Next: quality check",
    "Next: preparing the listing",
    "Waiting for your approval",
    "Approved: uploads on the next run",
    "Uploaded: checking it is live",
    "Live and for sale",
]
STAGE_STEP = {"new": 0, "generated": 1, "rendered": 2, "qa_passed": 3, "awaiting_publish": 4, "published": 6,
              "qa_failed": 2, "failed": 0}
OPP_TEXT = {"queued": "in production", "qualified": "worth making", "evaluated": "not strong enough yet",
            "rejected": "rejected", "new": "waiting to be checked", "error": "could not be checked"}
ERROR_KINDS = {"error", "job_error", "research_error", "store_sync_failed", "deploy_failed", "marketing_failed",
               "brief_rejected", "store:error", "pass_with_errors", "llm_unavailable"}
ATTENTION_KINDS = {"owner_needed"}
RECENT_FINISHED = timedelta(hours=2)
CENTER = "yieldflow center (Marketplaces tab)"
SALES = "yieldflow center (Sales tab)"


# --------------------------------------------------------------------- data

def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def worker_running(cfg: Config) -> bool | None:
    """True if a YieldFlow pass holds the run lock now; None if unknown.

    Takes a shared lock for an instant and releases it at once; it never
    creates the lock file."""
    path = cfg.lock_path
    if not path.exists():
        return False
    try:
        fh = open(path)
    except OSError:
        return None
    try:
        fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return None
    else:
        fcntl.flock(fh, fcntl.LOCK_UN)
        return False
    finally:
        fh.close()


def next_timer_run() -> str | None:
    """When systemd will start the next pass (the installer's yieldflow.timer)."""
    if not shutil.which("systemctl"):
        return None
    try:
        out = subprocess.run(["systemctl", "--user", "show", "yieldflow.timer", "--property=NextElapseUSecRealtime", "--value"],
                             capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    value = out.stdout.strip()
    return value if out.returncode == 0 and value and value != "n/a" else None


def _titles(conn: sqlite3.Connection) -> dict[str, str]:
    titles = {}
    for r in conn.execute("SELECT id, brief_json, json_extract(content_json, '$.title') t FROM products"):
        t = r["t"]
        if not t:
            try:
                t = json.loads(r["brief_json"]).get("topic")
            except (ValueError, TypeError, AttributeError):
                t = None
        titles[r["id"]] = t or r["id"]
    if _has_table(conn, "opportunities"):
        for r in conn.execute("SELECT id, title FROM opportunities"):
            titles.setdefault(r["id"], r["title"])
    return titles


def describe_event(kind: str, message: str | None, title: str | None) -> tuple[str, str]:
    """Plain-English line and level (info | attention | error) for an event."""
    msg = (message or "").strip()
    who = f"{title}: " if title else ""
    level = "error" if kind in ERROR_KINDS or kind.endswith(":failed") or kind.endswith(":not_live") else (
        "attention" if kind in ATTENTION_KINDS or kind.endswith((":waiting_owner", ":to_upload", ":pending_approval", ":refused")) else "info")
    stage_text = {
        "generated": "content written by local AI", "rendered": "PDF, images and editable files made",
        "qa_passed": "passed the quality check", "qa_failed": "failed the quality check",
        "awaiting_publish": "listing prepared", "published": "published on Payhip", "failed": "gave up after repeated errors",
    }
    if kind.startswith("stage:"):
        st = kind.split(":", 1)[1]
        return who + stage_text.get(st, st), ("error" if st in ("qa_failed", "failed") else "info")
    if kind.startswith("listing:"):
        _, mp, st = (kind.split(":") + ["", ""])[:3]
        where = distribution.NAMES.get(mp, mp)
        text = {
            "not_live": f"{who}no longer found on {where}",
            "delayed": f"{who}{where} was busy or offline; trying again later",
            "updated": f"{who}{where} listing updated ({msg})",
            "update_failed": f"{who}{where} didn't take an update; trying again later",
            "no_cover": f"{who}on {where} without a cover picture for now",
            "to_upload": f"{who}ready for you to upload on {where}", "refused": f"{who}{where} said no to it",
        }.get(st, f"{who}{where} listing {distribution.SHORT.get(st, st)}")
        return text + (f" ({msg})" if msg and level != "info" and st != "to_upload" else ""), level
    if kind == "research_run":
        try:
            d = json.loads(msg)
            return (f"Market research finished: {d.get('evaluated', 0)} idea(s) checked, {d.get('qualified', 0)} worth making, "
                    f"{d.get('rejected', 0)} rejected"), "info"
        except ValueError:
            return "Market research finished", "info"
    simple = {
        "ingested": "new product started",
        "opportunity_advanced": f"idea sent to production ({msg})" if msg else "idea sent to production",
        "repriced": f"price set ({msg})",
        "store:published": "added to your own store",
        "job_recovered": "picked up work interrupted by a shutdown",
        "paused": "you paused YieldFlow", "resumed": "you resumed YieldFlow",
        "sell_on": "you turned Sell mode on", "sell_off": "you turned Sell mode off",
        "auto_approved": f"approved automatically ({msg})",
        "gumroad_connected": "Gumroad connected", "author_set": f"name on your books: {msg}",
        "marketplace_on": f"you switched {msg} on", "marketplace_off": f"you switched {msg} off",
        "planner_added": "write-in planner and paperback added",
        "suggestions": f"{msg} (Sales tab)", "suggestion_accepted": f"you accepted a suggestion: {msg}",
        "sales_imported": f"sales report imported, {msg}",
        "research_waiting": f"new products on hold: {msg}",
        "retry_requested": "you asked for another try",
        "eligibility": f"marketplace condition {msg.partition(': ')[2] or 'updated'}",
        "started": "you started YieldFlow", "stopped": "you stopped YieldFlow",
        "metricool:exported": "Metricool posting plan written",
        "llm_unavailable": "local AI (Ollama) is not answering; will retry",
    }
    if kind in simple:
        return who + simple[kind], level
    if kind.startswith("payhip_helper:"):
        st = kind.split(":", 1)[1]
        return f"{who}Payhip upload {st}" + (f" ({msg})" if msg else ""), "error" if st == "failed" else level
    if kind.startswith("promotion:") and kind.count(":") == 2:
        _, channel, st = kind.split(":")
        what = {"prepared": "post ready for you", "published": "post published", "reported": "you posted it",
                "skipped": "post skipped"}.get(st, st)
        return f"{who}{channel.title()} {what}", level
    if kind.startswith("marketing:"):
        return f"{who}promotion posted on {kind.split(':', 1)[1].title()}", level
    if kind == "owner_needed":
        return f"Needs you: {msg}", level
    if kind == "job_error":
        return f"Problem (will retry): {msg}", level
    if kind == "error":
        return f"{who}problem: {msg}", level
    return f"{who}{kind.replace('_', ' ')}" + (f": {msg}" if msg else ""), level


def _qa_reasons(report_json: str | None) -> str:
    try:
        checks = json.loads(report_json or "{}").get("checks", [])
        return "; ".join(str(c.get("name", "check")) for c in checks if not c.get("ok"))[:200]
    except (ValueError, AttributeError):
        return ""


def _money(cents: int) -> str:
    return f"{cents / 100:,.2f}"


def snapshot(conn: sqlite3.Connection, cfg: Config, timer: bool = False, lock_probe: bool = True) -> dict:
    """Everything the monitor shows, read from the database at this moment."""
    now = datetime.now(timezone.utc)
    titles = _titles(conn)
    row = conn.execute("SELECT paused, state, reason FROM control WHERE id = 1").fetchone()
    keys = row.keys()
    st = (row["state"] if "state" in keys else None) or "running"
    if row["paused"] and st == "running":
        st = "paused"

    # Worker and current job
    running = [dict(r) for r in conn.execute("SELECT id, kind, started_at FROM jobs WHERE state = 'running' ORDER BY started_at")]
    alive = worker_running(cfg) if lock_probe else None
    current = None
    if running:
        j = running[-1]
        started = _parse(j["started_at"])
        current = {"kind": j["kind"], "label": JOB_TEXT.get(j["kind"], j["kind"]), "started_at": j["started_at"],
                   "elapsed_s": int((now - started).total_seconds()) if started else None,
                   "interrupted": alive is False}
    last = conn.execute("SELECT MAX(finished_at) t FROM jobs WHERE state IN ('done', 'failed')").fetchone()["t"]
    queued = conn.execute("SELECT COUNT(*) n FROM jobs WHERE state = 'queued'").fetchone()["n"]

    # Progress bars
    bars = []
    if _has_table(conn, "progress"):
        for r in conn.execute("SELECT * FROM progress ORDER BY started_at DESC"):
            d = dict(r)
            if d["state"] == "running" and alive is False:
                d["state"] = "interrupted"  # its worker is gone (shutdown); resumes next pass
            if d["state"] != "running":
                when = _parse(d["finished_at"] or d["updated_at"])
                if not when or now - when > RECENT_FINISHED:
                    continue
            d["percent"] = (round(100 * d["done"] / d["total"]) if d["total"] else
                            (100 if d["total"] == 0 else None))
            bars.append(d)

    # Products and their journey
    listings: dict[str, list] = {}
    for r in conn.execute("SELECT * FROM listings"):
        listings.setdefault(r["product_id"], []).append(r)
    products, one_line = [], set()
    for r in conn.execute("SELECT id, stage, price, last_error, qa_report_json, updated_at FROM products ORDER BY updated_at DESC LIMIT 12"):
        step = STAGE_STEP.get(r["stage"], 0)
        mine = listings.get(r["id"], [])
        ls = {x["state"] for x in mine}
        if step >= 4:
            if ls & {"approved", "publishing", "submitted", "waiting_owner", "published", "verified"}:
                step = max(step, 5)
            if ls & {"published"}:
                step = max(step, 6)
            if ls & {"verified"}:
                step = 7
        problem = None
        if r["stage"] == "qa_failed":
            problem = "failed the quality check" + (f" ({_qa_reasons(r['qa_report_json'])})" if _qa_reasons(r["qa_report_json"]) else "")
        elif r["stage"] == "failed":
            problem = "stopped after repeated errors" + (f": {r['last_error'][:160]}" if r["last_error"] else "")
        elif places := [distribution.NAMES.get(x["marketplace"], x["marketplace"]) for x in mine
                        if x["state"] == "failed" or (x["state"] == "waiting_owner" and x["needs"] not in ("upload", "sign_in"))]:
            problem = f"couldn't be put on {' and '.join(places)} without you"
        elif places := [distribution.NAMES.get(x["marketplace"], x["marketplace"]) for x in mine if x["state"] == "waiting_owner" and x["needs"] == "sign_in"]:
            problem = "waiting for you to connect " + " and ".join(places)
            one_line.add(r["id"])       # listed once per marketplace under "needs you", not once per product
        command = None
        if problem:
            command = CENTER if step >= 4 else f"yieldflow show {r['id']}"
        elif "pending_approval" in ls:
            command = f"yieldflow approve {r['id']}"
        products.append({
            "id": r["id"], "title": titles.get(r["id"], r["id"]), "stage": r["stage"], "step": step, "steps": len(JOURNEY),
            "now": NEXT_STEP[step] if not problem else "Problem: " + problem, "problem": bool(problem), "command": command,
            "price": f"{r['price']:.2f} {cfg.currency}" if r["price"] else None,
            "where": {distribution.NAMES.get(x["marketplace"], x["marketplace"]): distribution.short(x) for x in mine},
            "updated_at": r["updated_at"],
        })
    stage_counts = {r["stage"]: r["n"] for r in conn.execute("SELECT stage, COUNT(*) n FROM products GROUP BY stage")}

    # Market demand (research engine)
    research = {"last_run_at": None, "counts": {}, "top": []}
    lr = conn.execute("SELECT at FROM events WHERE kind = 'research_run' ORDER BY id DESC LIMIT 1").fetchone()
    research["last_run_at"] = lr["at"] if lr else None
    if _has_table(conn, "opportunities"):
        research["counts"] = {OPP_TEXT.get(r["status"], r["status"]): r["n"]
                              for r in conn.execute("SELECT status, COUNT(*) n FROM opportunities GROUP BY status")}
        for r in conn.execute("SELECT id, title, status, score, confidence, last_evaluated FROM opportunities"
                              " WHERE score IS NOT NULL AND status != 'rejected' ORDER BY score DESC LIMIT 5"):
            ev = conn.execute("SELECT source, metric, value FROM opportunity_evidence WHERE opportunity_id = ? AND kind = 'observed'"
                              " AND run_at = (SELECT MAX(run_at) FROM opportunity_evidence WHERE opportunity_id = ?)", (r["id"], r["id"])).fetchall()
            views = next((e["value"] for e in ev if e["metric"] == "daily_views_60d" and e["value"] is not None), None)
            research["top"].append({
                "title": r["title"], "score": round(r["score"]), "confidence": r["confidence"] or "n/a",
                "status": OPP_TEXT.get(r["status"], r["status"]), "checked_at": r["last_evaluated"],
                "sources": sorted({e["source"] for e in ev}),
                "wikipedia_views_per_day": round(views) if views is not None else None,
            })

    # Uploads
    uploads = []
    for r in conn.execute("SELECT * FROM listings WHERE state != 'pending_approval' AND COALESCE(last_error, '') != ?"
                          " ORDER BY updated_at DESC LIMIT 8", (distribution.NOT_SELECTED,)):
        uploads.append({"title": titles.get(r["product_id"], r["product_id"]),
                        "where": distribution.NAMES.get(r["marketplace"], r["marketplace"]), "status": distribution.short(r),
                        "url": r["url"] if r["url"] and r["url"].startswith("https://") else None,
                        "problem": (r["last_error"] or "")[:200] if r["state"] in ("failed", "waiting_owner") and r["needs"] != "upload" else None,
                        "at": r["updated_at"]})

    # Sales (real money only; test money counted separately)
    live = store.report(conn, "live")
    sales = {"count": live["count"], "currencies": {c: {"sales": t["sales"], "gross": _money(t["gross"]), "fees": _money(t["fees"]),
                                                       "fees_unknown": t["fees_unknown"], "refunded": _money(t["refunded"]), "net": _money(t["net"])}
                                                   for c, t in live["currencies"].items()},
             "attention": len(live["attention"]), "test_sales": store.report(conn, "sandbox")["count"],
             "recent_test_sales": store.test_sales(conn)}

    # Needs you
    needs = []
    for r in conn.execute("SELECT id, kind, last_error FROM jobs WHERE state = 'waiting_owner' ORDER BY id"):
        needs.append({"what": JOB_TEXT.get(r["kind"], r["kind"]) + " is waiting for you", "detail": (r["last_error"] or "")[:200],
                      "command": f"yieldflow jobs retry {r['id']}"})
    for r in conn.execute("SELECT id, kind, last_error FROM jobs WHERE state = 'failed' AND finished_at > ? ORDER BY id DESC LIMIT 5",
                          ((now - timedelta(days=2)).isoformat(timespec="seconds"),)):
        needs.append({"what": JOB_TEXT.get(r["kind"], r["kind"]) + " failed", "detail": (r["last_error"] or "")[:200],
                      "command": f"yieldflow jobs retry {r['id']}"})
    undecided = distribution.undecided(conn, cfg)
    if undecided:
        needs.append({"what": f"{len(undecided)} product(s) waiting for your approval before anything is published",
                      "detail": ", ".join(titles.get(i, i) for i in undecided[:3]), "command": "yieldflow listings"})
    for p in products:
        if p["problem"] and p["id"] not in one_line:
            needs.append({"what": p["title"], "detail": p["now"], "command": p["command"]})
    waiting: dict[tuple[str, str], list[sqlite3.Row]] = {}
    for r in conn.execute("SELECT * FROM listings WHERE state = 'waiting_owner' AND needs IN ('upload', 'sign_in') ORDER BY approved_at, product_id"):
        if distribution.is_enabled(conn, cfg, r["marketplace"]):
            waiting.setdefault((r["marketplace"], r["needs"]), []).append(r)
    for (mp, what), rows in waiting.items():
        name = distribution.NAMES.get(mp, mp)
        if what == "sign_in":
            needs.append({"what": f"{name} needs you once: {len(rows)} product(s) wait for it", "detail": (rows[0]["last_error"] or "")[:200],
                          "command": CENTER})
        else:
            needs.append({"what": f"{len(rows)} product(s) ready for you to upload on {name} "
                                  f"({distribution.BY_HAND.get(mp, ('a few minutes',))[0]} each)",
                          "detail": ", ".join(titles.get(r["product_id"], r["product_id"]) for r in rows[:3]), "command": CENTER})
    needs += [{**step, "command": CENTER} for step in eligibility.next_steps(conn, cfg)]
    needs += [{**report, "command": SALES} for report in finance.reports_due(conn, cfg, now)]

    # Activity feed
    activity = []
    for r in conn.execute("SELECT product_id, kind, message, at FROM events ORDER BY id DESC LIMIT 20"):
        text, level = describe_event(r["kind"], r["message"], titles.get(r["product_id"]) if r["product_id"] else None)
        activity.append({"at": r["at"], "text": text[:300], "level": level})
    since = (now - timedelta(days=1)).isoformat(timespec="seconds")
    errors_24h = sum(1 for _ in conn.execute(
        "SELECT kind FROM events WHERE at > ? AND (kind IN ('error', 'job_error', 'stage:qa_failed', 'stage:failed')"
        " OR kind LIKE 'listing:%:failed' OR kind LIKE 'payhip_helper:failed')", (since,)))

    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "state": st, "state_text": STATE_TEXT.get(st, st), "reason": row["reason"],
        "worker": {"busy": bool(alive) if alive is not None else bool(running), "current": current,
                   "last_job_finished_at": last, "jobs_queued": queued,
                   "next_scheduled_run": next_timer_run() if timer else None},
        "progress": bars,
        "products": products, "product_counts": stage_counts, "journey": JOURNEY,
        "research": research, "uploads": uploads, "sales": sales,
        "needs_you": needs, "undecided": len(undecided), "activity": activity, "errors_24h": errors_24h,
    }


# ----------------------------------------------------------------- terminal

class _Style:
    def __init__(self, on: bool):
        self.on = on

    def __call__(self, text: str, code: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if self.on else text


def _ago(ts: str | None, now: datetime) -> str:
    dt = _parse(ts)
    if not dt:
        return "never"
    s = int((now - dt).total_seconds())
    if s < 60:
        return f"{max(s, 0)} s ago"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h {s % 3600 // 60} min ago"
    return f"{s // 86400} day(s) ago"


def _local(ts: str | None) -> str:
    dt = _parse(ts)
    return dt.astimezone().strftime("%d %b %H:%M") if dt else ""


def _bar(done: int, total: int | None, width: int, tick: int = 0) -> str:
    if not total:
        # Unknown amount of work: a moving marker, not a made-up percentage.
        pos = tick % max(1, width - 3)
        return "[" + " " * pos + "<=>" + " " * (width - 3 - pos) + "]"
    filled = round(width * min(done, total) / total)
    return "[" + "█" * filled + "░" * (width - filled) + "]"


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[: max(0, n - 1)] + "…"


def render_text(snap: dict, width: int = 100, color: bool = False, tick: int = 0) -> str:
    c = _Style(color)
    now = _parse(snap["generated_at"]) or datetime.now(timezone.utc)
    w = max(60, width)
    out = []
    state_col = {"running": "1;32", "paused": "1;33", "stopped": "1;31"}.get(snap["state"], "1")
    out.append(c("YieldFlow monitor", "1;36") + f"   {now.astimezone().strftime('%a %d %b %H:%M:%S')}   " + c(snap["state_text"], state_col))
    wk = snap["worker"]
    if wk["current"] and not wk["current"]["interrupted"]:
        el = wk["current"]["elapsed_s"]
        out.append(f"Now: {c(wk['current']['label'], '1')} (started {el // 60} min {el % 60} s ago)" if el is not None
                   else f"Now: {wk['current']['label']}")
    elif wk["current"]:
        out.append("Now: " + c(f"{wk['current']['label']} was interrupted (laptop off or restarted); it resumes on the next run", "33"))
    elif wk["busy"]:
        out.append("Now: starting a run")
    else:
        out.append("Now: idle, waiting for the next run")
    line = f"Last job finished {_ago(wk['last_job_finished_at'], now)} · {wk['jobs_queued']} job(s) queued"
    if wk.get("next_scheduled_run"):
        line += f" · next run {wk['next_scheduled_run']}"
    out.append(c(line, "2"))
    out.append(c("Real data only. Ctrl+C closes this view; YieldFlow keeps running.", "2"))

    def head(title: str, note: str = "") -> None:
        out.append("")
        out.append(c(title.upper(), "1;36") + (c("  " + note, "2") if note else ""))

    head("Working on now")
    if not snap["progress"]:
        out.append("  nothing in progress")
    bw = max(10, min(30, w - 60))
    for p in snap["progress"]:
        pct = f"{p['percent']:>3}%" if p["percent"] is not None else " ..."
        count = f"{p['done']}/{p['total']}" if p["total"] else f"{p['done']} done"
        tag = {"finished": c(" finished " + _ago(p["finished_at"], now), "32"),
               "interrupted": c(" interrupted, resumes next run", "33")}.get(p["state"], "")
        bar = _bar(p["done"], p["total"], bw, tick) if p["state"] == "running" else _bar(p["done"], p["total"] or max(p["done"], 1), bw)
        out.append(f"  {_cut(p['label'], 30):<30} {bar} {count:>7} {pct}{tag}")
        if p["detail"]:
            out.append(c("    " + _cut(p["detail"], w - 6), "2"))

    head("Products", " > ".join(snap["journey"]))
    if not snap["products"]:
        out.append("  no products yet")
    for p in snap["products"]:
        dots = "".join("■" if i < p["step"] else "□" for i in range(p["steps"]))
        col = "31" if p["problem"] else ("33" if p["command"] else ("32" if p["step"] == p["steps"] else "0"))
        out.append(f"  {_cut(p['title'], 34):<34} {dots} {p['step']}/{p['steps']}  " + c(_cut(p["now"], w - 52), col))
        extra = []
        if p["price"]:
            extra.append(p["price"])
        extra += [f"{k}: {v}" for k, v in p["where"].items()]
        if p["command"]:
            extra.append("→ " + p["command"])
        if extra:
            out.append(c("    " + _cut(" · ".join(extra), w - 6), "2"))

    r = snap["research"]
    head("Market demand")
    counts = ", ".join(f"{n} {k}" for k, n in r["counts"].items()) or "no ideas yet"
    out.append(f"  Last research: {_ago(r['last_run_at'], now)} · {counts}")
    if not r["top"]:
        out.append("  no data: no idea has been scored yet")
    for o in r["top"]:
        views = f" · {o['wikipedia_views_per_day']:,} Wikipedia views/day" if o["wikipedia_views_per_day"] is not None else ""
        out.append(f"  {o['score']:>3}/100  {_cut(o['title'], 34):<34} {o['status']}, confidence {o['confidence']}")
        out.append(c(f"          from {', '.join(o['sources']) or 'no source'}{views} · checked {_local(o['checked_at'])}", "2"))

    head("Uploads")
    if not snap["uploads"]:
        out.append("  nothing uploaded yet")
    for u in snap["uploads"]:
        col = "31" if u["problem"] else ("32" if "live" in u["status"] else "0")
        out.append(f"  {_cut(u['title'], 34):<34} {u['where']:<10} " + c(u["status"], col) + c(f"  {_ago(u['at'], now)}", "2"))
        if u["problem"]:
            out.append(c("    " + _cut(u["problem"], w - 6), "31"))
        elif u["url"]:
            out.append(c("    " + u["url"], "2"))

    s = snap["sales"]
    head("Sales (real money)")
    if not s["count"]:
        out.append("  no data: no real sales recorded yet")
    for ccy, t in s["currencies"].items():
        fees = t["fees"] + (" + unknown" if t["fees_unknown"] else "")
        out.append(f"  {ccy}: {t['sales']} sale(s) · gross {t['gross']} · fees {fees} · refunded {t['refunded']} · " + c(f"net {t['net']}", "1;32"))
    if s["attention"]:
        out.append(c(f"  {s['attention']} sale(s) need attention: yieldflow sales", "33"))
    if s["test_sales"]:
        out.append(c(f"  plus {s['test_sales']} PayPal sandbox test sale(s): test money, not counted", "2"))
        for t in s["recent_test_sales"]:
            out.append(c("    TEST " + _cut(store.test_sale_text(t), w - 10), "2"))

    head(f"Needs you ({len(snap['needs_you'])})")
    if not snap["needs_you"]:
        out.append("  nothing right now")
    for n in snap["needs_you"][:8]:
        out.append("  " + c(_cut(n["what"], w - 4), "33"))
        if n["detail"]:
            out.append(c("    " + _cut(n["detail"], w - 6), "2"))
        if n["command"]:
            out.append("    → " + n["command"])

    head("Recent activity", f"{snap['errors_24h']} problem(s) in the last 24 h")
    if not snap["activity"]:
        out.append("  nothing has happened yet")
    for a in snap["activity"][:12]:
        col = {"error": "31", "attention": "33"}.get(a["level"], "0")
        out.append(f"  {_local(a['at']):<13} " + c(_cut(a["text"], w - 17), col))
    return "\n".join(out) + "\n"


def run_terminal(cfg: Config, interval: float = 2.0, once: bool = False, out=None) -> None:
    out = out or sys.stdout
    color = out.isatty() and os.environ.get("NO_COLOR") is None
    conn = _ro_connect(cfg)
    tick, timer_at, timer_val = 0, 0.0, None
    try:
        while True:
            if time.monotonic() - timer_at > 30:
                timer_val, timer_at = next_timer_run(), time.monotonic()
            snap = snapshot(conn, cfg)
            snap["worker"]["next_scheduled_run"] = timer_val
            size = shutil.get_terminal_size((100, 40))
            text = render_text(snap, size.columns, color, tick)
            if once:
                out.write(text)
                return
            out.write("\x1b[H\x1b[2J" + text)
            out.flush()
            tick += 1
            time.sleep(interval)
    except KeyboardInterrupt:
        out.write("\nMonitor closed. YieldFlow itself keeps running.\n")
    finally:
        conn.close()


def _ro_connect(cfg: Config) -> sqlite3.Connection:
    """Read-only connection: the monitor never writes to YieldFlow's database."""
    conn = sqlite3.connect(f"file:{cfg.db_path}?mode=ro", uri=True, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------- web

PAGE = Path(__file__).with_name("monitor_page.html")
SIGNATURE = "yieldflow-monitor"


def make_server(cfg: Config, port: int = 8765, idle_s: float = 600) -> ThreadingHTTPServer:
    """A read-only page for this laptop only (127.0.0.1)."""
    page = PAGE.read_bytes()
    allowed_hosts: set[str] = set()
    state = {"last": time.monotonic(), "timer": None, "timer_at": 0.0}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        server_version = "YieldFlowMonitor"

        def log_message(self, *args):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            # Refuse other host names so a web page can't read this via DNS tricks.
            if self.headers.get("Host") not in allowed_hosts:
                return self._send(403, b"forbidden", "text/plain")
            state["last"] = time.monotonic()
            path = self.path.split("?", 1)[0]
            if path == "/":
                return self._send(200, page, "text/html; charset=utf-8")
            if path == "/health":
                return self._send(200, SIGNATURE.encode(), "text/plain")
            if path == "/snapshot.json":
                with lock:
                    if time.monotonic() - state["timer_at"] > 30:
                        state["timer"], state["timer_at"] = next_timer_run(), time.monotonic()
                    conn = _ro_connect(cfg)
                    try:
                        snap = snapshot(conn, cfg)
                    except sqlite3.Error as exc:
                        return self._send(503, json.dumps({"error": str(exc)}).encode(), "application/json")
                    finally:
                        conn.close()
                    snap["worker"]["next_scheduled_run"] = state["timer"]
                return self._send(200, json.dumps(snap, default=str).encode(), "application/json")
            return self._send(404, b"not found", "text/plain")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    bound = server.server_address[1]
    allowed_hosts.update({f"127.0.0.1:{bound}", f"localhost:{bound}"})
    server.daemon_threads = True
    server.idle_state = state  # type: ignore[attr-defined]
    server.idle_s = idle_s  # type: ignore[attr-defined]
    return server


def _ours(port: int) -> bool:
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
            return r.read().decode() == SIGNATURE
    except OSError:
        return False


def run_web(cfg: Config, port: int = 8765, open_browser: bool = True, idle_s: float = 600) -> None:
    url = f"http://127.0.0.1:{port}/"
    try:
        server = make_server(cfg, port, idle_s)
    except OSError:
        if _ours(port):
            print(f"The monitor is already running: {url}")
            if open_browser:
                _open(url)
            return
        sys.exit(f"Port {port} is in use by another program. Try: yieldflow monitor --web --port {port + 1}")

    def watchdog():
        # Close by itself once the page has been closed for a while, so a
        # monitor started from the app menu doesn't run forever.
        while True:
            time.sleep(5)
            if time.monotonic() - server.idle_state["last"] > server.idle_s:
                server.shutdown()
                return

    threading.Thread(target=watchdog, daemon=True).start()
    print(f"YieldFlow live monitor: {url}  (only this laptop can open it; Ctrl+C to close)")
    if open_browser:
        _open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    print("Monitor closed. YieldFlow itself keeps running.")


def _open(url: str) -> None:
    try:
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        import webbrowser

        webbrowser.open(url)
