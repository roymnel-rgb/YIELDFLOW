"""Marketplace publishing with owner approval, duplicate guards and verification.

Every finished (QA-passed) product gets one ``listings`` row per marketplace:

    pending_approval --approve--> approved --publish--> published --verify--> verified
            \\--reject--> rejected      \\--> waiting_owner (sign-in, CAPTCHA, duplicate found)
                                        \\--> failed (after retries; shown on the dashboard)

- Nothing is published before the owner approves it (``[publishing]
  require_approval = true``, the default). The own store's existing
  ``auto_publish`` switch counts as approval for the own store only.
- Duplicates are prevented three ways: one row per product and marketplace
  (primary key), a published listing is never published again, and the Payhip
  adapter refuses to add a product whose exact title is already in the
  owner's Payhip product list.
- Publication is verified by fetching the public product page and checking
  that it answers and shows the title. Unverified listings are retried, then
  flagged.

Adding a marketplace = writing a class with ``name``, ``publish(conn, cfg,
ids)`` and ``public_url(cfg, row)``, and registering it in ``ADAPTERS``. Use
an official API if the marketplace has one; browser automation only where the
API lacks the feature and the terms allow it (see docs/BROWSER_AUTOMATION.md).
"""
from __future__ import annotations

import html
import json
import sqlite3
import urllib.error
import urllib.request
from dataclasses import dataclass

from .. import ops, progress
from ..config import Config
from ..db import log_event, now

MAX_VERIFY_ATTEMPTS = 6


@dataclass
class Outcome:
    product_id: str
    state: str                # published | waiting_owner | failed
    url: str | None = None
    detail: str = ""


class OwnStoreMarketplace:
    """YieldFlow's own store (Cloudflare + PayPal). Official admin API, no browser."""
    name = "store"

    def __init__(self, client=None):
        self.client = client

    def available(self, cfg: Config) -> bool:
        from .. import store

        return store.ready(cfg)

    def publish(self, conn, cfg: Config, ids: list[str], log=print) -> list[Outcome]:
        from .. import store

        client = self.client or store.StoreClient.from_config(cfg)
        out = []
        for pid in ids:
            try:
                store.push_product(conn, cfg, pid, client)
                out.append(Outcome(pid, "published", self.public_url(cfg, pid)))
            except Exception as exc:
                out.append(Outcome(pid, "failed", detail=str(exc)[:500]))
        return out

    @staticmethod
    def public_url(cfg: Config, pid: str) -> str | None:
        return f"{cfg.store_url}/p/{pid}.html" if cfg.store_url else None


class PayhipMarketplace:
    """Payhip: no API for products and it refuses automated browsers, so the owner adds them."""
    name = "payhip"

    def __init__(self, uploader=None):
        self.uploader = uploader

    def available(self, cfg: Config) -> bool:
        return True

    def publish(self, conn, cfg: Config, ids: list[str], log=print) -> list[Outcome]:
        from . import payhip_browser as pb

        if self.uploader is None:
            # Payhip refuses automated browsers (docs/PAYHIP_HELPER.md), so never open one.
            return [Outcome(pid, "waiting_owner", detail=pb.manual_steps(pid)) for pid in ids]
        try:
            results = pb.upload_queue(conn, cfg, ids=ids, mode="auto", uploader=self.uploader, log=log)
        except pb.PayhipOwnerNeeded as exc:
            raise ops.OwnerNeeded(str(exc)) from exc
        out = []
        for r in results:
            if r.status == "uploaded":
                out.append(Outcome(r.product_id, "published", r.url))
            elif r.status == "duplicate":
                out.append(Outcome(r.product_id, "waiting_owner", detail=r.detail))
            else:
                out.append(Outcome(r.product_id, "failed", detail=r.detail + (f" (screenshot: {r.screenshot})" if r.screenshot else "")))
        return out

    @staticmethod
    def public_url(cfg: Config, pid: str) -> str | None:
        return None  # read from the listing row (Payhip assigns the link)


ADAPTERS = {"store": OwnStoreMarketplace, "payhip": PayhipMarketplace}


def enabled(cfg: Config) -> list[str]:
    names = [m for m in cfg.marketplaces if m in ADAPTERS]
    if "store" in names and not cfg.pages_project:
        names.remove("store")  # no own store configured
    return names


def _upsert(conn, pid: str, mp: str, state: str, **fields) -> None:
    cols = "".join(f", {k} = ?" for k in fields)
    conn.execute(f"UPDATE listings SET state = ?, updated_at = ?{cols} WHERE product_id = ? AND marketplace = ?",
                 (state, now(), *fields.values(), pid, mp))


def ensure_listings(conn: sqlite3.Connection, cfg: Config) -> int:
    """Create listing rows for finished products; adopt ones already live."""
    created = 0
    rows = conn.execute(
        "SELECT id, stage, payhip_url, payhip_key, store_published_at FROM products WHERE stage IN ('awaiting_publish', 'published')"
    ).fetchall()
    with conn:
        for r in rows:
            for mp in enabled(cfg):
                if conn.execute("SELECT 1 FROM listings WHERE product_id = ? AND marketplace = ?", (r["id"], mp)).fetchone():
                    continue
                state, url, key, approved_by = "pending_approval", None, None, None
                if mp == "payhip" and r["payhip_url"]:
                    state, url, key, approved_by = "published", r["payhip_url"], r["payhip_key"], "published before approvals existed"
                elif mp == "store" and r["store_published_at"]:
                    state, url, approved_by = "published", OwnStoreMarketplace.public_url(cfg, r["id"]), "published before approvals existed"
                elif not cfg.require_approval:
                    state, approved_by = "approved", "config: require_approval = false"
                elif mp == "store" and cfg.auto_publish:
                    state, approved_by = "approved", "config: auto_publish = true"
                conn.execute(
                    "INSERT INTO listings (product_id, marketplace, state, url, external_key, approved_at, approved_by, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (r["id"], mp, state, url, key, now() if approved_by else None, approved_by, now()),
                )
                log_event(conn, r["id"], f"listing:{mp}:{state}")
                created += 1
    return created


def _targets(conn, cfg, pid: str, marketplace: str | None) -> list[str]:
    if not conn.execute("SELECT 1 FROM products WHERE id = ?", (pid,)).fetchone():
        raise KeyError(f"no product {pid!r}")
    ensure_listings(conn, cfg)
    if marketplace and marketplace != "all":
        if marketplace not in ADAPTERS:
            raise ValueError(f"unknown marketplace {marketplace!r} (choose from {', '.join(ADAPTERS)})")
        return [marketplace]
    return [r["marketplace"] for r in conn.execute("SELECT marketplace FROM listings WHERE product_id = ?", (pid,))]


def approve(conn, cfg: Config, pid: str, marketplace: str | None = None, by: str = "owner") -> list[str]:
    done = []
    with conn:
        for mp in _targets(conn, cfg, pid, marketplace):
            n = conn.execute(
                "UPDATE listings SET state = 'approved', approved_at = ?, approved_by = ?, last_error = NULL, updated_at = ?"
                " WHERE product_id = ? AND marketplace = ? AND state IN ('pending_approval', 'rejected', 'failed', 'waiting_owner')",
                (now(), by, now(), pid, mp),
            ).rowcount
            if n:
                log_event(conn, pid, f"listing:{mp}:approved", by)
                done.append(mp)
    return done


def reject(conn, cfg: Config, pid: str, marketplace: str | None = None) -> list[str]:
    done = []
    with conn:
        for mp in _targets(conn, cfg, pid, marketplace):
            n = conn.execute(
                "UPDATE listings SET state = 'rejected', updated_at = ? WHERE product_id = ? AND marketplace = ?"
                " AND state IN ('pending_approval', 'approved')",
                (now(), pid, mp),
            ).rowcount
            if n:
                log_event(conn, pid, f"listing:{mp}:rejected")
                done.append(mp)
    return done


def publish_approved(conn, cfg: Config, adapters: dict | None = None, log=print) -> dict:
    """Publish every approved listing. Raises ops.OwnerNeeded if a marketplace
    needs the owner (the job then waits; other marketplaces already ran)."""
    ensure_listings(conn, cfg)
    adapters = adapters or {}
    summary: dict = {}
    owner_needed = None
    work: dict[str, list[str]] = {}
    for mp in enabled(cfg):
        ids = [r["product_id"] for r in conn.execute(
            "SELECT l.product_id FROM listings l JOIN products p ON p.id = l.product_id"
            " WHERE l.marketplace = ? AND l.state = 'approved' AND p.stage IN ('awaiting_publish', 'published')"
            " ORDER BY l.approved_at, l.product_id", (mp,))]
        if ids:
            work[mp] = ids
    if not work:
        return summary
    total = sum(len(v) for v in work.values())
    progress.begin(conn, "publish", "Uploading approved products", total)
    done = 0
    try:
        for mp, ids in work.items():
            progress.update(conn, "publish", detail=f"{MARKET_NAMES.get(mp, mp)}: {len(ids)} product(s)")
            owner_needed = _publish_one(conn, cfg, mp, ids, adapters, log, summary) or owner_needed
            done += len(ids)
            progress.update(conn, "publish", done=done)
    finally:
        progress.finish(conn, "publish", "waiting for you" if owner_needed else f"{done} of {total} handled")
    if owner_needed is not None:
        raise owner_needed
    return summary


MARKET_NAMES = {"payhip": "Payhip", "store": "Your own store"}


def _publish_one(conn, cfg: Config, mp: str, ids: list[str], adapters: dict, log, summary: dict):
    """Publish one marketplace's approved listings; returns OwnerNeeded if it needs the owner."""
    adapter = adapters.get(mp) or ADAPTERS[mp]()
    if not adapter.available(cfg):
        summary[mp] = "skipped: not set up yet"
        return None
    try:
        outcomes = adapter.publish(conn, cfg, ids, log=log)
    except ops.OwnerNeeded as exc:
        with conn:
            for pid in ids:
                _upsert(conn, pid, mp, "waiting_owner", last_error=str(exc)[:1000])
        summary[mp] = f"waiting for you: {exc}"
        return exc
    with conn:
        for o in outcomes:
            if o.state == "published":
                key = o.url.rstrip("/").rsplit("/", 1)[-1] if o.url and mp == "payhip" else None
                _upsert(conn, o.product_id, mp, "published", url=o.url, external_key=key, published_at=now(), last_error=None)
            elif o.state == "waiting_owner":
                _upsert(conn, o.product_id, mp, "waiting_owner", last_error=o.detail[:1000])
            else:
                row = conn.execute("SELECT attempts FROM listings WHERE product_id = ? AND marketplace = ?", (o.product_id, mp)).fetchone()
                attempts = row["attempts"] + 1
                _upsert(conn, o.product_id, mp, "failed" if attempts >= 3 else "approved", attempts=attempts, last_error=o.detail[:1000])
            log_event(conn, o.product_id, f"listing:{mp}:{o.state}", o.url or o.detail[:300])
    summary[mp] = [o.__dict__ for o in outcomes]
    return None


def fetch_page(url: str, timeout: float = 30) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "YieldFlow listing check"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(2_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""


def verify_published(conn, cfg: Config, adapters=None, fetch=fetch_page) -> dict:
    """Check each published listing's public page shows its title."""
    out = {"verified": [], "unverified": [], "unreachable": []}
    rows = conn.execute(
        "SELECT l.*, json_extract(p.content_json, '$.title') AS title FROM listings l JOIN products p ON p.id = l.product_id"
        " WHERE l.state = 'published' AND l.url IS NOT NULL"
    ).fetchall()
    for r in rows:
        try:
            status, body = fetch(r["url"])
        except (urllib.error.URLError, OSError) as exc:  # offline: try next time, no penalty
            out["unreachable"].append(r["product_id"])
            continue
        if status in (403, 429, 503):  # the site refuses automated checks (Payhip does): says nothing about the listing
            out["unreachable"].append(r["product_id"])
            continue
        ok = status == 200 and bool(r["title"]) and (r["title"] in body or html.escape(r["title"]) in body)
        with conn:
            if ok:
                _upsert(conn, r["product_id"], r["marketplace"], "verified", verified_at=now(), last_error=None)
                log_event(conn, r["product_id"], f"listing:{r['marketplace']}:verified", r["url"])
                out["verified"].append(f"{r['marketplace']}:{r['product_id']}")
            else:
                attempts = r["attempts"] + 1
                detail = f"public page answered {status}" + ("" if status != 200 else " but did not show the title")
                state = "failed" if attempts >= MAX_VERIFY_ATTEMPTS else "published"
                _upsert(conn, r["product_id"], r["marketplace"], state, attempts=attempts, last_error=detail)
                if state == "failed":
                    log_event(conn, r["product_id"], f"listing:{r['marketplace']}:not_live", detail)
                out["unverified"].append(f"{r['marketplace']}:{r['product_id']}")
    return out


def summary(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT l.product_id, l.marketplace, l.state, l.url, l.last_error, l.updated_at,"
        " json_extract(p.content_json, '$.title') AS title, p.price"
        " FROM listings l JOIN products p ON p.id = l.product_id ORDER BY l.updated_at DESC")]
