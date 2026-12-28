"""YieldFlow Control Center: run the business from one window instead of the terminal.

``yieldflow center`` (or "YieldFlow Control Center" in the app menu) serves a
page to this laptop only (127.0.0.1) and opens it in its own window. From it
the owner can:

- press SELL (``sell.py``): one switch that makes, lists and counts sales by
  itself, with an optional second switch to approve products too;
- START, PAUSE, RESUME and STOP YieldFlow (STOP is the emergency stop for
  every marketplace), or start a run now;
- see what needs the owner and what YieldFlow is doing (the live monitor's data);
- review a finished product once and approve it for the marketplaces ticked
  there, then see where every product stands on each of them;
- switch each marketplace on or off, connect Gumroad, and see how close each
  one is to showing the products to its own shoppers;
- do the uploads no software may do (Amazon, Google, Payhip, Ko-fi) with a
  copy button for every field, and record the result;
- see sales from every marketplace in one place, import the reports of the
  ones that don't let software read sales, and act on what the figures suggest;
- set prices, and read problems in plain English with what to do about each.

It calls the same functions as the ``yieldflow`` commands, so every safeguard
still applies: nothing is published without the owner's approval (or the
approval switch in the Sell window), nothing changes payouts, billing
or the two "go live" switches (``mode`` and ``go_live`` are only ever read),
and no secret is ever sent to the page. The one secret the page can send in is
a new Gumroad access token, which goes straight into ``secrets.toml``.

What the pages show is put together in ``center_data.py``; this module holds
the actions and the server.

Why a local web page and not a native app: YieldFlow already serves its live
monitor this way with Python's standard library, so this adds no dependency,
no build step and nothing to pay for, and a browser in app mode gives a proper
window. The same page can later be reached from a phone (docs/ANDROID.md).

Protection against other websites in the same browser: the server answers only
to the host names 127.0.0.1/localhost on its own port (no DNS rebinding), every
data and action request must carry a random per-launch token that only this
page knows, actions must be JSON POSTs whose Origin (if sent) is this page
(report files are the one other type, under the same checks), and the server
sends no CORS headers, so other sites cannot read or trigger anything.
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
import urllib.parse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import control, finance, improve, monitor, ops, pipeline, sales_import, sell, store
from .center_data import marketplaces, overview, review, sales
from .config import Config, set_value
from .db import connect, log_event, now
from .plain import hint
from .publishing import distribution, eligibility
from .publishing.distribution import AUTOMATIC, NAMES

PORT = 8770
SIGNATURE = "yieldflow-control-center"
PAGE = Path(__file__).with_name("control_center_page.html")
TOKEN_HEADER = "X-YieldFlow-Token"
MAX_BODY = 64 * 1024
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,120}$")
FILE_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
              ".md": "text/plain; charset=utf-8", ".csv": "text/plain; charset=utf-8"}
BUSY = "YieldFlow is in the middle of a run, so this has to wait a few minutes. Try again then."


class ActionError(RuntimeError):
    """An owner action that could not be done; the message is plain English."""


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


def _quiet(*args, **kwargs) -> None:
    pass


def _names(keys: list[str]) -> str:
    words = [NAMES.get(k, k) for k in keys]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _market(body: dict) -> str:
    mp = str(body.get("marketplace", ""))
    if mp not in NAMES:
        raise ActionError(f"Unknown marketplace {mp!r}." if mp else "Which marketplace?")
    return mp


@contextmanager
def _alone(cfg: Config):
    """Work that a background run could be doing at this moment too."""
    try:
        with pipeline.single_instance(cfg.lock_path):
            yield
    except pipeline.AlreadyRunning:
        raise ActionError(BUSY) from None


def publish_now(conn: sqlite3.Connection, cfg: Config, adapters: dict | None = None) -> str:
    """Publish approved listings now, instead of on the next run, to the
    marketplaces with an official API. The others are never driven from here."""
    from .publishing import marketplaces as mk

    if control.state(conn) != "running":
        raise ActionError("YieldFlow is paused or stopped, so nothing is published. Press Start or Resume first.")
    mk.ensure_listings(conn, cfg)
    on = distribution.enabled(conn, cfg)
    waiting = [(r["product_id"], r["marketplace"]) for r in conn.execute(
        "SELECT l.product_id, l.marketplace FROM listings l JOIN products p ON p.id = l.product_id WHERE l.state = 'approved'"
        " AND p.stage IN ('awaiting_publish', 'published') ORDER BY l.approved_at")]
    todo = [w for w in waiting if w[1] in AUTOMATIC and w[1] in on]
    if not todo:
        by_hand = conn.execute("SELECT COUNT(*) n FROM listings WHERE state = 'waiting_owner' AND needs = 'upload'").fetchone()["n"]
        return ("Nothing approved is waiting for an automatic upload."
                + (f" {by_hand} approved listing(s) are for marketplaces you upload to by hand: see Your turn." if by_hand else ""))
    with _alone(cfg):
        with conn:  # the owner pressed the button, so don't wait for the next planned try
            conn.executemany("UPDATE listings SET next_attempt_at = NULL WHERE product_id = ? AND marketplace = ? AND state = 'approved'", todo)
        try:
            mk.publish_approved(conn, cfg, adapters, log=_quiet, only=AUTOMATIC)
        except ops.OwnerNeeded:
            pass  # said per marketplace below
        pipeline.rebuild_site(conn, cfg)
    situation, parts = distribution.situation(conn, cfg), []
    for mp in [m for m in on if any(w[1] == m for w in todo)]:
        rows = [conn.execute("SELECT * FROM listings WHERE product_id = ? AND marketplace = ?", w).fetchone() for w in todo if w[1] == mp]
        left = [r for r in rows if r["state"] not in distribution.LIVE]
        parts.append(f"{NAMES[mp]}: {len(rows) - len(left)} of {len(rows)} uploaded"
                     + (f" ({distribution.status(conn, cfg, left[0], situation)['text'].rstrip('.')})" if left else ""))
    return ". ".join(parts) + "."


def _ready_uploads(conn: sqlite3.Connection, cfg: Config) -> bool:
    """Get what the owner uploads by hand ready at once. False if a run is going on: the next one does it."""
    from .publishing import marketplaces as mk

    try:
        with pipeline.single_instance(cfg.lock_path):
            mk.publish_approved(conn, cfg, log=_quiet, only=tuple(distribution.BY_HAND))
    except pipeline.AlreadyRunning:
        return False
    except ops.OwnerNeeded:
        pass
    return True


def _approved_text(conn: sqlite3.Connection, cfg: Config, done: list[str]) -> str:
    """What happens next, after the owner said yes."""
    auto, by_hand = [m for m in done if m in AUTOMATIC], [m for m in done if m not in AUTOMATIC]
    msg = f"Approved for {_names(done)}."
    if ready := [m for m in auto if distribution.connected(cfg, m)]:
        when = "within 30 minutes" if control.state(conn) == "running" else "once you press Start or Resume"
        msg += f" YieldFlow puts it on {_names(ready)} by itself {when}."
    if missing := [m for m in auto if m not in ready]:
        msg += f" {_names(missing)} still has to be connected (Marketplaces tab)."
    if by_hand:
        msg += f" Your turn for {_names(by_hand)}: the copy-paste helper is in the Marketplaces tab."
    return msg


def approve(conn: sqlite3.Connection, cfg: Config, body: dict) -> str:
    """Yes to a product, for the ticked marketplaces ("decide"), for one, or for all."""
    from .publishing import marketplaces as mk

    pid, by = _need_id(body), "owner (Control Center)"
    if body["action"] == "decide":
        chosen = body.get("marketplaces")
        if not isinstance(chosen, list) or not all(isinstance(m, str) and m in NAMES for m in chosen):
            raise ActionError("Tick at least one marketplace.")
        done = mk.decide(conn, cfg, pid, chosen, by)
    else:
        done = mk.approve(conn, cfg, pid, _market(body) if body.get("marketplace") else None, by)
    if not done:
        return "Nothing changed (already published, or not waiting for a decision)."
    _ready_uploads(conn, cfg)
    return _approved_text(conn, cfg, done)


def switch(conn: sqlite3.Connection, cfg: Config, mp: str, on: bool) -> str:
    from .publishing import marketplaces as mk

    msg = distribution.set_enabled(conn, cfg, mp, on)
    if on:
        mk.ensure_listings(conn, cfg)
        if n := len(mk.approved_elsewhere(conn, mp)):
            msg += f" {n} product(s) you already approved for another marketplace can go there too: press the button below."
    return msg


def suggestion(conn: sqlite3.Connection, cfg: Config, body: dict) -> str:
    try:
        sid = int(body.get("suggestion_id"))
    except (TypeError, ValueError):
        raise ActionError("Which suggestion?") from None
    if body.get("accept") is not True:
        return improve.dismiss(conn, sid)
    with _alone(cfg):  # it may make files or change prices
        return improve.accept(conn, cfg, sid)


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
        msg += " Finished products that pass every check go on Gumroad without asking you."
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
    with conn:  # whatever waited for the sign-in goes out on the next run
        conn.execute("UPDATE listings SET state = 'approved', last_error = NULL, needs = NULL, attempts = 0, waits = 0, next_attempt_at = NULL"
                     " WHERE marketplace = 'gumroad' AND state = 'waiting_owner' AND approved_at IS NOT NULL"
                     " AND (needs = 'sign_in' OR last_error LIKE '%refused the access token%')")
        log_event(conn, None, "gumroad_connected", "")
    if not distribution.is_enabled(conn, cfg, "gumroad"):
        return "Gumroad is connected, but you switched it off. Switch it on in the Marketplaces tab to publish there."
    return "Gumroad is connected. Approved products now go on sale there by themselves."


AUTHOR_RE = re.compile(r"(?=.*[^\W\d_])[0-9A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff .'\u2019&-]{2,60}")


def set_author(conn: sqlite3.Connection, cfg: Config, name: str) -> str:
    """The name printed on the covers of the books ([kdp] author in config.toml)."""
    name = " ".join(name.split())
    if not AUTHOR_RE.fullmatch(name):
        raise ActionError("Use 2 to 60 letters, numbers, spaces and . ' & - only. Amazon refuses other signs in a name.")
    set_value(cfg.home / "config.toml", "kdp", "author", name)
    cfg.kdp_author = name
    with conn:
        log_event(conn, None, "author_set", name)
    text = f"Saved. Your books now say {name} on the cover."
    if not _ready_uploads(conn, cfg):
        text += " YieldFlow is busy, so books that are waiting for you are made again within the hour."
    if conn.execute("SELECT 1 FROM listings WHERE marketplace = 'kdp' AND state IN ('submitted', 'published', 'verified')").fetchone():
        text += " A book that is already on Amazon keeps the name it has."
    return text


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

    if mp == "store":
        raise ActionError("Your own store fills itself. There is no link to record.")
    if mp != "payhip":
        mk.record_manual(conn, cfg, pid, mp, url.strip())
        return f"Recorded: it's on sale on {NAMES[mp]}."
    pipeline.mark_published(conn, cfg, pid, url.strip())
    from . import deploy

    try:
        deployed = deploy.deploy(cfg)
    except Exception as exc:  # the link is recorded either way
        deployed = f"website not updated ({explain(exc)})"
    return f"Recorded: it's live on Payhip. Website: {deployed}"


def open_folder(conn: sqlite3.Connection, cfg: Config, pid: str, mp: str = "") -> str:
    from .publishing import books

    folder = cfg.queue_dir / pid
    if not folder.is_dir():
        raise ActionError("That product's listing folder doesn't exist yet (it appears after the quality check).")
    waiting = conn.execute("SELECT 1 FROM listings WHERE product_id = ? AND marketplace = ? AND state NOT IN ('published', 'verified')", (pid, mp))
    if mp in books.FOLDERS and waiting.fetchone() and not books.package_current(conn, cfg, pid, mp):
        _ready_uploads(conn, cfg)               # the title, wording or author changed: never let the owner upload the old files
        if not books.package_current(conn, cfg, pid, mp):
            raise ActionError("YieldFlow is making these files again, because something about the book changed. Try again in a few minutes.")
    if (inside := folder / books.FOLDERS.get(mp, "upload-these-files")).is_dir():
        folder = inside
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
                ". Nothing more is sent to any marketplace. Work in progress was saved, and products on sale stay on sale. Press Start to carry on.")
    if a == "run_now":
        if control.state(conn) != "running":
            raise ActionError("YieldFlow is paused or stopped. Press Start or Resume first.")
        return _run_now(cfg)
    if a == "sell_on":
        return sell_on(conn, cfg, body.get("auto_approve") is True)
    if a == "sell_off":
        sell.turn_off(conn)
        return ("Sell mode is off, so nothing is approved for you any more. Products already on sale stay on sale. "
                "To stop everything, press Emergency stop.")
    if a == "connect_gumroad":
        return connect_gumroad(conn, cfg, str(body.get("token", "")).strip(), adapters)
    if a == "author":
        return set_author(conn, cfg, str(body.get("name", "")))
    if a in ("pin_done", "pin_skip", "pin_later"):
        return pin_action(conn, a, body)
    if a in ("approve", "decide"):
        return approve(conn, cfg, body)
    if a == "reject":
        done = mk.reject(conn, cfg, _need_id(body), _market(body) if body.get("marketplace") else None)
        return f"Rejected for {_names(done)}. It won't be published there." if done else "Nothing changed (already on sale, or already rejected)."
    if a == "publish_now":
        return publish_now(conn, cfg, adapters)
    if a == "switch":
        return switch(conn, cfg, _market(body), body.get("on") is True)
    if a == "add_there":
        mp = _market(body)
        done = mk.approve_everywhere_approved(conn, cfg, mp, "owner (Control Center)")
        _ready_uploads(conn, cfg)
        return f"{len(done)} product(s) added to {NAMES[mp]}." if done else "Nothing to add there."
    if a == "record_link":
        return record_link(conn, cfg, _need_id(body), _market(body), str(body.get("url", "")))
    if a == "submitted":
        return mk.mark_submitted(conn, cfg, _need_id(body), _market(body))
    if a == "refused":
        return mk.mark_refused(conn, _need_id(body), _market(body))
    if a == "changed":
        pid, mp = _need_id(body), _market(body)
        return f"Noted: {NAMES[mp]} is up to date." if mk.confirm_change(conn, cfg, pid, mp) else "It was already up to date."
    if a == "confirm_rule":
        pid = _need_id(body) if body.get("id") else ""
        return eligibility.confirm(conn, _market(body), str(body.get("key", "")), body.get("yes") is True, pid, body.get("skip") is True)
    if a == "suggestion":
        return suggestion(conn, cfg, body)
    if a == "add_cost":
        (amount,), currency = _prices([body.get("amount", "")]), str(body.get("currency") or cfg.currency).strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise ActionError("The currency is a three-letter code, like USD.")
        finance.add_cost(conn, amount, currency, str(body.get("note", "")))
        return f"Saved: {amount:.2f} {currency}. It comes off your estimated profit."
    if a == "nothing_sold":
        return sales_import.nothing_sold(conn, str(body.get("month") or ""))
    if a == "sync_sales":
        came, wrong = finance.fetch(conn, cfg, (adapters or {}).get("gumroad_client"))
        if not came and not wrong:
            raise ActionError("Nothing to fetch yet: Gumroad isn't connected (Marketplaces tab) and your own store isn't set up "
                              "(SETUP_CHECKLIST.md). You can still import a report below.")
        if wrong and not came:
            raise ActionError(f"Couldn't fetch sales. {'. '.join(wrong)}")
        return ". ".join(came + wrong) + "."
    if a == "comps":
        pid = _need_id(body)
        prices = _prices(body.get("prices", ""))
        url = str(body.get("url", "")).strip()
        if url and not url.startswith("https://"):
            raise ActionError("The page link must start with https://")
        d = pipeline.add_competitor_prices(conn, cfg, pid, prices, "owner-observed", url)
        pipeline.refresh_listing(conn, cfg, pid)
        msg = f"Saved {len(prices)} competitor price(s). New price: {d.price:.2f} {cfg.currency} ({d.source})."
        if len(prices) < 3:
            msg += " Tip: 3 or more prices give a fairer price."
        return msg
    if a == "reprice":
        pid = _need_id(body)
        price = _prices([body.get("price", "")])[0]
        d = pipeline.reprice(conn, cfg, pid, price, "owner override")
        pipeline.refresh_listing(conn, cfg, pid)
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
        return open_folder(conn, cfg, _need_id(body), str(body.get("marketplace", "")))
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
                if path in ("/api/products", "/api/marketplaces"):
                    with action_lock:  # both may write listings that are new or changed
                        return self._json(200, (review if path == "/api/products" else marketplaces)(conn, cfg))
                if path == "/api/sales":
                    return self._json(200, sales(conn, cfg))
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
            report = self.path == "/api/import"  # a sales report the owner picked; everything else is an action
            if not (report or self.path == "/api/action") or not self._token_ok(self.headers.get(TOKEN_HEADER)):
                return self._send(403, b"forbidden", "text/plain")
            want = "application/octet-stream" if report else "application/json"
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != want:
                return self._send(415, want.encode() + b" only", "text/plain")
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > (sales_import.MAX_BYTES if report else MAX_BODY):
                return self._send(413, b"too large", "text/plain")
            raw = self.rfile.read(length)
            if report:
                body = {"action": "import"}
                name, month = urllib.parse.unquote(self.headers.get("X-File-Name", "")), self.headers.get("X-Month") or None
            else:
                try:
                    body = json.loads(raw or b"{}")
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
                    msg = sales_import.import_report(conn, cfg, name, raw, month)["message"] if report else act(conn, cfg, body, adapters)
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
