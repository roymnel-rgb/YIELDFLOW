"""YieldFlow Control Center: run the business from one window instead of the terminal.

``yieldflow center`` (or "YieldFlow Control Center" in the app menu) serves a
page to this laptop only (127.0.0.1) and opens it in its own window. From it
the owner can:

- press SELL (``sell.py``): one switch that makes, lists, promotes and counts
  sales by itself, with an optional second switch to approve products too;
- post the day's Pinterest pin from a window that opens by itself
  (``marketing/pins.py``);
- START, PAUSE, RESUME and STOP YieldFlow, or start a run now;
- see what needs him and what YieldFlow is doing (the live monitor's data);
- review finished products (PDFs, cover, title, price, description) and
  approve or reject each marketplace listing;
- publish approved listings to marketplaces that have an official API
  (his own store; Gumroad once that adapter is installed), sync sales,
  record competitor prices or his own price, retry failed work;
- use the copy-paste helper for uploads he does by hand (Payhip, Ko-fi) and
  record the link afterwards;
- see real sales and PayPal sandbox test sales side by side, never mixed;
- read problems in plain English, with what to do about each.

It calls the same functions as the ``yieldflow`` commands, so every safeguard
still applies: nothing is published without his approval (or the approval
switch he ticked himself in the Sell window), nothing changes payouts, billing
or the two "go live" switches (``mode`` and ``go_live`` are only ever read),
and no secret is ever sent to the page. The one secret the page can send in is
a new Gumroad access token, which goes straight into ``secrets.toml``.

Why a local web page and not a native app: YieldFlow already serves its live
monitor this way with Python's standard library, so this adds no dependency,
no build step and nothing to pay for, and a browser in app mode gives a proper
window. The same page can later be reached from a phone (docs/ANDROID.md).

Protection against other websites in the same browser: the server answers only
to the host names 127.0.0.1/localhost on its own port (no DNS rebinding), every
data and action request must carry a random per-launch token that only this
page knows, actions must be JSON POSTs whose Origin (if sent) is this page, and
the server sends no CORS headers, so other sites cannot read or trigger
anything.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets as _secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import control, monitor, ops, pipeline, sell, store
from .config import Config
from .db import connect, log_event, now

PORT = 8770
SIGNATURE = "yieldflow-control-center"
PAGE = Path(__file__).with_name("control_center_page.html")
TOKEN_HEADER = "X-YieldFlow-Token"
MAX_BODY = 64 * 1024
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,120}$")
FILE_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
              ".md": "text/plain; charset=utf-8", ".csv": "text/plain; charset=utf-8"}
# Marketplaces published through an official API (no browser). Payhip is not
# here: its login blocks automated browsers, so it is a copy-paste upload.
API_MARKETS = ("store", "gumroad")
MARKET_NAMES = {"payhip": "Payhip", "store": "Your own store", "gumroad": "Gumroad", "kofi": "Ko-fi"}
LISTING_TEXT = {
    "pending_approval": "Waiting for your approval",
    "approved": "Approved, not uploaded yet",
    "published": "Uploaded, being checked",
    "verified": "Live (checked)",
    "waiting_owner": "Needs you",
    "rejected": "Rejected by you",
    "failed": "Upload failed",
}

# Known problems -> what to do, in plain English. Matched case-insensitively
# against an error's text; the first match wins.
HINTS = [
    (r"cloudflare|ray id|blocked|security check|captcha",
     "The website's security check stopped the automated browser. Upload this one by hand with the copy-paste helper "
     "(Publish tab), then paste the product link back here."),
    (r"ollama|local ai|llm_unavailable|connection refused.*11434",
     "The local AI (Ollama) isn't answering. Restarting the laptop usually fixes it; YieldFlow retries by itself."),
    (r"database is locked",
     "YieldFlow was busy saving something. Try again in a minute."),
    (r"not set up|not configured|store setup|admin_token",
     "Your own store isn't set up yet. Follow SETUP_CHECKLIST.md (free Cloudflare and PayPal test app), then run the store setup once."),
    (r"sign[ -]?in|log[ -]?in|session expired|2fa|two-factor",
     "A website needs you to sign in. Sign in yourself in the YieldFlow browser window, then press Retry."),
    (r"originality|original|shared 5-word",
     "The product was too similar to another one. Press Retry to have it rewritten, or Reject it."),
    (r"timed? ?out|temporarily unavailable|urlopen error|name or service not known|network is unreachable",
     "A website didn't answer. Check the laptop is online; YieldFlow retries by itself."),
    (r"duplicate|already listed|already recorded",
     "This looks like it is already listed there. Check the marketplace and delete any extra copy yourself."),
]


class ActionError(RuntimeError):
    """An owner action that could not be done; the message is plain English."""


def hint(text: str | None) -> str | None:
    if not text:
        return None
    for pattern, advice in HINTS:
        if re.search(pattern, text, re.IGNORECASE):
            return advice
    return None


def explain(exc: BaseException) -> str:
    """Turn an exception into a sentence the owner can act on."""
    if isinstance(exc, ActionError):
        return str(exc)
    if isinstance(exc, KeyError):
        return f"Not found: {exc.args[0] if exc.args else exc}"
    if isinstance(exc, (ValueError, control.ControlError)):
        return str(exc)
    if isinstance(exc, ops.OwnerNeeded):
        return f"This needs you: {exc}"
    if isinstance(exc, store.StoreError):
        return f"Your own store answered with a problem: {exc}. " + (hint(str(exc)) or "")
    if isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc):
        return hint("database is locked") or str(exc)
    if isinstance(exc, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return "Couldn't reach the internet service. Check the laptop is online and try again."
    return f"Something went wrong ({type(exc).__name__}: {str(exc)[:300]}). It is saved in Recent problems."


# ------------------------------------------------------------------ reading

def _content(row: sqlite3.Row) -> dict:
    try:
        return json.loads(row["content_json"] or "{}")
    except (ValueError, TypeError):
        return {}


def _listing_json(cfg: Config, pid: str) -> dict:
    p = cfg.queue_dir / pid / "listing.json"
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return {}


def _product_files(cfg: Config, pid: str) -> list[dict]:
    """Files the owner can open: the buyer's PDFs and the listing images."""
    out = []
    for base_name, base in (("queue", cfg.queue_dir / pid), ("work", cfg.work_dir / pid)):
        if not base.is_dir():
            continue
        for f in sorted(base.rglob("*")):
            if f.is_file() and f.suffix.lower() in (".pdf", ".png", ".jpg", ".jpeg") and not f.name.startswith("."):
                rel = f.relative_to(base).as_posix()
                out.append({"name": f.name, "path": f"{base_name}/{rel}", "kind": "pdf" if f.suffix.lower() == ".pdf" else "image"})
        if out:
            break  # the listing-queue copy is what gets uploaded; fall back to the work folder only if it is missing
    return out


def _sheets(cfg: Config, pid: str) -> list[dict]:
    """Copy-paste upload sheets (PUBLISH-ON-<NAME>.md) in the product's folder."""
    folder = cfg.queue_dir / pid
    out = []
    for f in sorted(folder.glob("PUBLISH-ON-*.md")) if folder.is_dir() else []:
        key = f.stem.split("PUBLISH-ON-", 1)[1].lower().replace("-", "")
        out.append({"marketplace": key, "name": MARKET_NAMES.get(key, key.title()), "file": f.name,
                    "text": f.read_text(encoding="utf-8", errors="replace")[:20000]})
    return out


def review(conn: sqlite3.Connection, cfg: Config) -> list[dict]:
    """Finished products with everything needed to decide on them."""
    from .publishing import marketplaces

    marketplaces.ensure_listings(conn, cfg)
    listings: dict[str, list[dict]] = {}
    for r in conn.execute("SELECT * FROM listings ORDER BY marketplace"):
        listings.setdefault(r["product_id"], []).append({
            "marketplace": r["marketplace"], "name": MARKET_NAMES.get(r["marketplace"], r["marketplace"]),
            "state": r["state"], "state_text": LISTING_TEXT.get(r["state"], r["state"]),
            "url": r["url"] if r["url"] and r["url"].startswith("https://") else None,
            "problem": (r["last_error"] or "")[:400] if r["state"] in ("failed", "waiting_owner", "approved") and r["last_error"] else None,
            "advice": hint(r["last_error"]) if r["state"] in ("failed", "waiting_owner") else None,
            "can_approve": r["state"] in ("pending_approval", "rejected", "failed", "waiting_owner"),
            "can_reject": r["state"] in ("pending_approval", "approved"),
            "automatic": r["marketplace"] in API_MARKETS,
        })
    out = []
    for r in conn.execute("SELECT * FROM products WHERE stage IN ('awaiting_publish', 'published', 'qa_failed', 'failed')"
                          " ORDER BY updated_at DESC"):
        content = _content(r)
        lj = _listing_json(cfg, r["id"])
        listing = content.get("listing") or {}
        qa = []
        try:
            qa = [{"name": c.get("name"), "ok": bool(c.get("ok")), "detail": str(c.get("detail", ""))[:300]}
                  for c in json.loads(r["qa_report_json"] or "{}").get("checks", [])]
        except (ValueError, AttributeError):
            pass
        comps = [{"price": c["price"], "source": c["source"], "at": c["observed_at"]} for c in conn.execute(
            "SELECT price, source, observed_at FROM competitor_prices WHERE product_id = ? ORDER BY observed_at DESC LIMIT 20", (r["id"],))]
        out.append({
            "id": r["id"], "stage": r["stage"],
            "title": lj.get("title") or content.get("title") or r["id"],
            "price": r["price"], "currency": cfg.currency, "price_source": r["price_source"],
            "net_estimate": lj.get("estimated_payout_per_sale"),
            "description": lj.get("description") or listing.get("description", ""),
            "bullets": listing.get("bullet_points", []), "tags": lj.get("tags") or listing.get("tags", []),
            "files": _product_files(cfg, r["id"]), "sheets": _sheets(cfg, r["id"]),
            "listings": listings.get(r["id"], []), "qa": qa, "competitor_prices": comps,
            "problem": (r["last_error"] or "")[:400] if r["stage"] in ("failed", "qa_failed") else None,
            "advice": hint(r["last_error"]) if r["stage"] in ("failed", "qa_failed") else None,
        })
    return out


def _sales(conn: sqlite3.Connection) -> dict:
    def shape(rep: dict) -> dict:
        m = lambda c: f"{c / 100:,.2f}"
        return {"count": rep["count"],
                "currencies": {c: {"sales": t["sales"], "gross": m(t["gross"]), "fees": m(t["fees"]),
                                   "fees_unknown": t["fees_unknown"], "refunded": m(t["refunded"]), "net": m(t["net"])}
                               for c, t in rep["currencies"].items()},
                "products": rep["products"],
                "attention": [{"id": a["store_sale_id"], "channel": a["channel"], "status": a["status"]} for a in rep["attention"]]}
    last = conn.execute("SELECT MAX(synced_at) t FROM sales").fetchone()["t"]
    return {"real": shape(store.report(conn, "live")), "test": shape(store.report(conn, "sandbox")), "last_synced_at": last}


def overview(conn: sqlite3.Connection, cfg: Config, timer: str | None = None) -> dict:
    """Everything the page shows apart from the product review list.

    Built from the live monitor's snapshot plus jobs, sales and problems.
    Contains no secret: only the *names* of switches, never a key or token."""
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
        "sales": _sales(conn),
        "problems": problems,
        "sell": sell.status(conn, cfg, timer),
        "settings": {  # read-only: the center never changes these
            "payments": cfg.paypal_env,  # "sandbox" unless the owner set mode = "live" AND go_live = true
            "require_approval": cfg.require_approval,
            "store_ready": store.ready(cfg),
            "marketplaces": [MARKET_NAMES.get(m, m) for m in cfg.marketplaces],
            "currency": cfg.currency,
        },
    }


# ------------------------------------------------------------------ actions

def _need_id(body: dict, key: str = "id") -> str:
    v = str(body.get(key, "")).strip()
    if not ID_RE.match(v):
        raise ActionError("Which product? (missing or invalid product id)")
    return v


def _prices(raw) -> list[float]:
    if isinstance(raw, str):
        raw = re.split(r"[\s,;]+", raw.strip())
    try:
        out = [float(str(p).replace("$", "")) for p in raw if str(p).strip()]
    except (TypeError, ValueError):
        raise ActionError("Prices must be numbers, like 4.99 3.50 6.00") from None
    if not out or any(p <= 0 or p > 10000 for p in out):
        raise ActionError("Type at least one price above 0, like 4.99 3.50 6.00")
    return out


def _run_now(cfg: Config) -> str:
    if control.systemctl("start", "--no-block", "yieldflow.service"):
        return "A run has begun in the background. Watch it under 'Working on now'."
    log = cfg.home / "logs"
    log.mkdir(exist_ok=True)
    with open(log / "center-run.log", "ab") as fh:
        subprocess.Popen([sys.executable, "-c", "from yieldflow.cli import main; main(['run'])"],
                         stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    return "A run has begun in the background (log: logs/center-run.log)."


def publish_now(conn: sqlite3.Connection, cfg: Config, adapters: dict | None = None) -> str:
    """Publish approved listings to marketplaces with an official API only.

    Approval is still required: only listings in state 'approved' are sent.
    Payhip and Ko-fi are never driven from here (copy-paste helper instead)."""
    from .publishing import marketplaces as mk

    mk.ensure_listings(conn, cfg)
    summary, needs = [], []
    for mp in mk.enabled(cfg):
        if mp not in API_MARKETS:
            continue
        ids = [r["product_id"] for r in conn.execute(
            "SELECT l.product_id FROM listings l JOIN products p ON p.id = l.product_id"
            " WHERE l.marketplace = ? AND l.state = 'approved' AND p.stage IN ('awaiting_publish', 'published')"
            " ORDER BY l.approved_at", (mp,))]
        if not ids:
            continue
        result: dict = {}
        owner = mk._publish_one(conn, cfg, mp, ids, adapters or {}, lambda *a, **k: None, result)
        if owner is not None:
            needs.append(f"{MARKET_NAMES.get(mp, mp)}: {owner}")
        r = result.get(mp)
        if isinstance(r, str):
            summary.append(f"{MARKET_NAMES.get(mp, mp)}: {r}")
        else:
            ok = sum(1 for o in r or [] if o["state"] == "published")
            summary.append(f"{MARKET_NAMES.get(mp, mp)}: {ok} of {len(ids)} uploaded")
    if not summary:
        manual = conn.execute("SELECT COUNT(*) n FROM listings WHERE state = 'approved' AND marketplace NOT IN (%s)"
                              % ",".join("?" * len(API_MARKETS)), API_MARKETS).fetchone()["n"]
        return ("Nothing approved is waiting for an automatic upload."
                + (f" {manual} approved listing(s) are for sites you upload to by hand: use the copy-paste helper." if manual else ""))
    pipeline.rebuild_site(conn, cfg)
    return ". ".join(summary + needs) + "."


def sell_on(conn: sqlite3.Connection, cfg: Config, auto: bool) -> str:
    from .publishing import marketplaces as mk

    sell.turn_on(conn, auto)
    mk.ensure_listings(conn, cfg)
    control.systemctl("enable", "--now", "yieldflow.timer")
    _run_now(cfg)
    st = sell.status(conn, cfg)
    msg = "Sell mode is on and a run has begun."
    if st["needs_token"]:
        return msg + " Nothing can go on sale by itself yet: connect Gumroad in the Sell window."
    if auto:
        msg += " Finished products that pass every check go on sale without asking you."
        if st["held"]:
            msg += f" {len(st['held'])} product(s) still need you to read them first (Review & approve)."
    elif st["pending"]:
        msg += f" {st['pending']} product(s) go on sale once you approve them (Review & approve)."
    return msg


def connect_gumroad(conn: sqlite3.Connection, cfg: Config, token: str, adapters: dict | None = None) -> str:
    """Check the owner's own Gumroad access token with Gumroad, then save it."""
    from .publishing import gumroad
    from .publishing import marketplaces as mk

    if not sell.TOKEN_RE.fullmatch(token):
        raise ActionError("That doesn't look like a Gumroad access token. Copy the whole token and paste it again.")
    make = (adapters or {}).get("gumroad_client", gumroad.GumroadClient)
    try:
        make(token).user()
    except gumroad.GumroadError as exc:
        raise ActionError(f"Not saved. {exc}") from None
    sell.save_gumroad_token(cfg, token)
    mk.ensure_listings(conn, cfg)
    sell.requeue_waiting(conn)
    with conn:
        conn.execute("UPDATE listings SET state = 'approved', last_error = NULL WHERE marketplace = 'gumroad'"
                     " AND state = 'waiting_owner' AND approved_at IS NOT NULL AND last_error LIKE '%refused the access token%'")
        log_event(conn, None, "gumroad_connected", "")
    return "Gumroad is connected. Approved products now go on sale there by themselves."


def pin_action(conn: sqlite3.Connection, a: str, body: dict) -> str:
    from .marketing import promotions

    if a == "pin_later":
        with conn:
            sell.put(conn, "pin_snoozed", _today())
        return "OK, no more reminders today. 'Today's pin' at the top opens it again."
    try:
        pin = int(body.get("pin_id"))
    except (TypeError, ValueError):
        raise ActionError("Which pin?") from None
    if a == "pin_skip":
        promotions.record(conn, pin, skip=True)
        return "Skipped. That picture won't be offered again."
    url = str(body.get("url", "")).strip()
    if url:
        promotions.record(conn, pin, url)
        return "Recorded. The next pin comes tomorrow."
    promotions.report(conn, pin)
    return "Noted. The next pin comes tomorrow. (Without its address it isn't counted as a published post.)"


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def todays_pin(conn: sqlite3.Connection, cfg: Config, fetch=None) -> dict:
    from .marketing import pins
    from .publishing.marketplaces import fetch_page

    return pins.today(conn, cfg, fetch or (lambda url: fetch_page(url, timeout=6)), sell.get(conn, "pin_snoozed"))


def record_link(conn: sqlite3.Connection, cfg: Config, pid: str, mp: str, url: str) -> str:
    """The owner uploaded a product by hand and pastes its link."""
    from .publishing import marketplaces as mk

    url = url.strip()
    if mp == "payhip":
        pipeline.mark_published(conn, cfg, pid, url)
        from . import deploy

        try:
            deployed = deploy.deploy(cfg)
        except Exception as exc:  # the link is recorded either way
            deployed = f"website not updated ({explain(exc)})"
        return f"Recorded: it's live on Payhip. Website: {deployed}"
    record = getattr(mk, "record_manual", None)  # Ko-fi / Gumroad by hand (publishing/manual_listing.py)
    if record is None:
        raise ActionError(f"Recording a link for {MARKET_NAMES.get(mp, mp)} isn't available in this version.")
    record(conn, cfg, pid, mp, url)
    return f"Recorded: it's live on {MARKET_NAMES.get(mp, mp)}."


def open_folder(cfg: Config, pid: str) -> str:
    folder = cfg.queue_dir / pid
    if not folder.is_dir():
        raise ActionError("That product's listing folder doesn't exist yet (it appears after the quality check).")
    opener = shutil.which("xdg-open")
    if not opener:
        return f"Folder: {folder}"
    subprocess.Popen([opener, str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return f"Opened {folder}"


def act(conn: sqlite3.Connection, cfg: Config, body: dict, adapters: dict | None = None) -> str:
    """Do one owner action. Returns a plain-English result; raises on failure."""
    from .publishing import marketplaces as mk

    a = body.get("action")
    if a == "start":
        control.start(conn)
        timer = control.systemctl("enable", "--now", "yieldflow.timer")
        return "Started. " + ("YieldFlow runs every 30 minutes and after every boot." if timer else
                              "(The automatic timer isn't installed: run deploy/install-laptop.sh once.)")
    if a == "pause":
        control.pause(conn, "paused from the Control Center")
        return "Paused. No new work starts; your shops keep selling."
    if a == "resume":
        control.resume(conn)
        return "Resumed. Work continues on the next run (within 30 minutes), or press Run now."
    if a == "stop":
        control.stop(conn, "stopped from the Control Center")
        ended = control.systemctl("stop", "yieldflow.service")
        return ("Stopped" + (" and the running pass was ended" if ended else "") +
                ". Work in progress was saved. Your shops keep selling. Press Start to carry on.")
    if a == "run_now":
        if control.state(conn) != "running":
            raise ActionError("YieldFlow is paused or stopped. Press Start or Resume first.")
        return _run_now(cfg)
    if a == "sell_on":
        return sell_on(conn, cfg, body.get("auto_approve") is True)
    if a == "sell_off":
        sell.turn_off(conn)
        return ("Sell mode is off: no more automatic approvals, and no Bluesky posts unless config.toml says so. "
                "Products already on sale stay on sale. To stop everything, press Stop.")
    if a == "connect_gumroad":
        return connect_gumroad(conn, cfg, str(body.get("token", "")).strip(), adapters)
    if a in ("pin_done", "pin_skip", "pin_later"):
        return pin_action(conn, a, body)
    if a in ("approve", "reject"):
        pid = _need_id(body)
        mp = body.get("marketplace") or None
        if mp is not None and mp not in mk.ADAPTERS:
            raise ActionError(f"Unknown marketplace {mp!r}.")
        done = (mk.approve(conn, cfg, pid, mp, by="owner (Control Center)") if a == "approve" else mk.reject(conn, cfg, pid, mp))
        if not done:
            return "Nothing changed (already published, or not waiting for a decision)."
        names = ", ".join(MARKET_NAMES.get(m, m) for m in done)
        if a == "reject":
            return f"Rejected for {names}. It won't be published there."
        auto = [m for m in done if m in API_MARKETS]
        manual = [m for m in done if m not in API_MARKETS]
        msg = f"Approved for {names}."
        if auto:
            msg += " Press 'Publish approved now', or it uploads on the next run."
        if manual:
            msg += " For " + ", ".join(MARKET_NAMES.get(m, m) for m in manual) + " use the copy-paste helper in the Publish tab."
        return msg
    if a == "publish_now":
        return publish_now(conn, cfg, adapters)
    if a == "sync_sales":
        if not store.ready(cfg):
            raise ActionError(hint("not set up") or "Your own store isn't set up yet.")
        n = store.sync_sales(conn, store.StoreClient.from_config(cfg))
        return f"Sales updated: {n} transaction(s) fetched from your store."
    if a == "record_link":
        pid = _need_id(body)
        mp = str(body.get("marketplace", ""))
        if mp not in MARKET_NAMES:
            raise ActionError("Which marketplace is the link for?")
        return record_link(conn, cfg, pid, mp, str(body.get("url", "")))
    if a == "comps":
        pid = _need_id(body)
        prices = _prices(body.get("prices", ""))
        url = str(body.get("url", "")).strip()
        if url and not url.startswith("https://"):
            raise ActionError("The page link must start with https://")
        d = pipeline.add_competitor_prices(conn, cfg, pid, prices, "owner-observed", url)
        msg = f"Saved {len(prices)} competitor price(s). New price: {d.price:.2f} {cfg.currency} ({d.source})."
        if len(prices) < 3:
            msg += " Tip: 3 or more prices give a fairer price."
        return msg
    if a == "reprice":
        pid = _need_id(body)
        price = _prices([body.get("price", "")])[0]
        d = pipeline.reprice(conn, cfg, pid, price, "owner override")
        return f"Price set to {d.price:.2f} {cfg.currency} ({d.source})."
    if a == "retry_job":
        try:
            job = int(body.get("job_id"))
        except (TypeError, ValueError):
            raise ActionError("Which job?") from None
        return "Queued again; it runs on the next pass." if ops.retry(conn, job) else "Only failed or waiting jobs can be retried."
    if a == "retry_product":
        pid = _need_id(body)
        with conn:
            n = conn.execute("UPDATE products SET stage = CASE WHEN stage = 'qa_failed' THEN 'rendered' ELSE 'new' END,"
                             " attempts = 0, last_error = NULL, updated_at = ? WHERE id = ? AND stage IN ('failed', 'qa_failed')",
                             (now(), pid)).rowcount
            if n:
                log_event(conn, pid, "retry_requested", "from the Control Center")
        return "Queued for another try on the next run." if n else "Only failed products can be retried."
    if a == "open_folder":
        return open_folder(cfg, _need_id(body))
    raise ActionError("Unknown action.")


# ------------------------------------------------------------------- server

def _resolve_file(cfg: Config, pid: str, rel: str) -> Path | None:
    """A product file the page may show, or None. Never leaves the product's folder."""
    if not ID_RE.match(pid):
        return None
    base_name, _, rest = rel.partition("/")
    base = {"queue": cfg.queue_dir, "work": cfg.work_dir, "promo": cfg.home / "promotions"}.get(base_name)
    if base is None or not rest:
        return None
    root = (base / pid).resolve()
    try:
        target = (root / rest).resolve()
        target.relative_to(root)
    except (ValueError, OSError):
        return None
    if target.suffix.lower() not in FILE_TYPES or not target.is_file():
        return None
    return target


def make_server(cfg: Config, port: int = PORT, idle_s: float = 900, adapters: dict | None = None) -> ThreadingHTTPServer:
    token = _secrets.token_urlsafe(32)
    page = PAGE.read_text(encoding="utf-8").replace("__TOKEN__", token).encode()
    allowed_hosts: set[str] = set()
    allowed_origins: set[str] = set()
    state = {"last": time.monotonic(), "timer": None, "timer_at": 0.0}
    action_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        server_version = "YieldFlowControlCenter"

        def log_message(self, *args):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.send_header("Referrer-Policy", "no-referrer")
            if not (extra or {}).get("Content-Disposition"):  # the browser's PDF viewer needs its own scripts
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
                                 "img-src 'self'; frame-src 'self'; frame-ancestors 'self'; form-action 'none'")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj, default=str).encode(), "application/json")

        def _host_ok(self) -> bool:
            return self.headers.get("Host") in allowed_hosts

        def _token_ok(self, given: str | None) -> bool:
            return bool(given) and hmac.compare_digest(given, token)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            state["last"] = time.monotonic()
            path, _, query = self.path.partition("?")
            if path == "/":
                return self._send(200, page, "text/html; charset=utf-8")
            if path == "/health":
                return self._send(200, SIGNATURE.encode(), "text/plain")
            if path.startswith("/file/"):
                params = dict(p.partition("=")[::2] for p in query.split("&") if p)
                if not self._token_ok(params.get("t")):
                    return self._send(403, b"forbidden", "text/plain")
                parts = path[len("/file/"):].split("/", 1)
                f = _resolve_file(cfg, parts[0], parts[1] if len(parts) > 1 else "")
                if f is None:
                    return self._send(404, b"not found", "text/plain")
                return self._send(200, f.read_bytes(), FILE_TYPES[f.suffix.lower()],
                                  {"Content-Disposition": "inline"})
            if not path.startswith("/api/"):
                return self._send(404, b"not found", "text/plain")
            if not self._token_ok(self.headers.get(TOKEN_HEADER)):
                return self._send(403, b"forbidden", "text/plain")
            try:
                conn = connect(cfg.db_path)
            except sqlite3.Error as exc:
                return self._json(503, {"error": explain(exc)})
            try:
                if path == "/api/overview":
                    if time.monotonic() - state["timer_at"] > 30:
                        state["timer"], state["timer_at"] = monitor.next_timer_run(), time.monotonic()
                    return self._json(200, overview(conn, cfg, state["timer"]))
                if path == "/api/products":
                    with action_lock:
                        return self._json(200, review(conn, cfg))
                if path == "/api/pin":
                    return self._json(200, todays_pin(conn, cfg, (adapters or {}).get("fetch")))
                return self._send(404, b"not found", "text/plain")
            except sqlite3.Error as exc:
                return self._json(503, {"error": explain(exc)})
            finally:
                conn.close()

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            origin = self.headers.get("Origin")
            if origin is not None and origin not in allowed_origins:
                return self._send(403, b"forbidden", "text/plain")
            if self.path != "/api/action" or not self._token_ok(self.headers.get(TOKEN_HEADER)):
                return self._send(403, b"forbidden", "text/plain")
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                return self._send(415, b"json only", "text/plain")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                return self._send(413, b"too large", "text/plain")
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json(400, {"ok": False, "message": "Bad request."})
            state["last"] = time.monotonic()
            with action_lock:  # one action at a time
                try:
                    conn = connect(cfg.db_path)
                except sqlite3.Error as exc:
                    return self._json(503, {"ok": False, "message": explain(exc)})
                try:
                    msg = act(conn, cfg, body, adapters)
                    return self._json(200, {"ok": True, "message": msg})
                except ActionError as exc:
                    return self._json(400, {"ok": False, "message": str(exc)})
                except Exception as exc:  # noqa: BLE001 - shown to the owner in plain English
                    if not isinstance(exc, (KeyError, ValueError, control.ControlError)):
                        try:
                            with conn:
                                log_event(conn, body.get("id") if isinstance(body.get("id"), str) else None,
                                          "error", f"Control Center {body.get('action')}: {type(exc).__name__}: {exc}"[:500])
                        except sqlite3.Error:
                            pass
                    return self._json(200, {"ok": False, "message": explain(exc)})
                finally:
                    conn.close()

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    bound = server.server_address[1]
    allowed_hosts.update({f"127.0.0.1:{bound}", f"localhost:{bound}"})
    allowed_origins.update({f"http://127.0.0.1:{bound}", f"http://localhost:{bound}"})
    server.daemon_threads = True
    server.idle_state = state  # type: ignore[attr-defined]
    server.idle_s = idle_s  # type: ignore[attr-defined]
    server.token = token  # type: ignore[attr-defined]
    return server


APP_BROWSERS = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "brave-browser", "microsoft-edge")


def open_window(url: str) -> None:
    """Open the page in its own app window where a Chromium-type browser is
    installed; otherwise in the default browser (Firefox on Zorin)."""
    for name in APP_BROWSERS:
        exe = shutil.which(name)
        if exe:
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1280,860"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                return
            except OSError:
                continue
    monitor._open(url)


def _ours(port: int) -> bool:
    import urllib.request

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
            return r.read().decode() == SIGNATURE
    except OSError:
        return False


def run(cfg: Config, port: int = PORT, open_browser: bool = True, idle_s: float = 900) -> None:
    url = f"http://127.0.0.1:{port}/"
    try:
        server = make_server(cfg, port, idle_s)
    except OSError:
        if _ours(port):
            print(f"The Control Center is already open: {url}")
            if open_browser:
                open_window(url)
            return
        sys.exit(f"Port {port} is in use by another program. Try: yieldflow center --port {port + 1}")

    def watchdog():
        # Close by itself once its window has been closed for a while.
        while True:
            time.sleep(5)
            if time.monotonic() - server.idle_state["last"] > server.idle_s:
                server.shutdown()
                return

    threading.Thread(target=watchdog, daemon=True).start()
    print(f"YieldFlow Control Center: {url}  (only this laptop can open it; Ctrl+C to close)")
    if open_browser and not os.environ.get("YIELDFLOW_NO_BROWSER"):
        open_window(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    print("Control Center closed. YieldFlow itself keeps running.")
