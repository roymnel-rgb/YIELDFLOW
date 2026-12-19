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

Gumroad is published through its official API (create draft, files,
cover, publish). Ko-fi forbids robots and has no product API, so it gets a
step-by-step upload sheet and waits for the owner ("waiting_owner"), who
then runs ``yieldflow listed``. Neither site is ever opened in a browser
(see docs/MARKETPLACES.md).

Adding a marketplace = writing a class with ``name``, ``publish(conn, cfg,
ids)`` and ``public_url(cfg, row)``, and registering it in ``ADAPTERS``.
Optional: ``verify_listings(conn, cfg, rows)`` to verify through an API
instead of fetching the public page, ``auto_verify = False`` when even
fetching the page is not allowed, and ``recheck_waiting_s`` to look again
at listings waiting for the owner. Use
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
from datetime import datetime, timedelta, timezone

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
    external_key: str | None = None   # the marketplace's own product id, when known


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


def _title(conn, pid: str) -> str:
    row = conn.execute("SELECT json_extract(content_json, '$.title') AS t FROM products WHERE id = ?", (pid,)).fetchone()
    return (row["t"] if row else "") or ""


class GumroadMarketplace:
    """Gumroad through its official API (publishing/gumroad.py), after approval:
    create a draft, upload the files, add the cover, publish, verify, count
    sales. No browser: Gumroad's terms forbid automated use of its pages.

    Resumable: the steps done so far are kept in the listing row, and an
    unpublished Gumroad product with exactly this title is adopted rather
    than created again, so a power cut never makes a second product."""
    name = "gumroad"
    recheck_waiting_s = 600   # retry things that waited for the owner every 10 minutes

    def __init__(self, client=None, fetch=None):
        self.client = client
        self.fetch = fetch

    def available(self, cfg: Config) -> bool:
        from . import gumroad

        return self.client is not None or bool(gumroad.token(cfg))

    def _client(self, cfg):
        from . import gumroad

        return self.client or gumroad.GumroadClient.from_config(cfg)

    def cover_url(self, conn, cfg: Config, pid: str) -> str | None:
        """Gumroad fetches covers from a public address. The only public copy
        YieldFlow has is on the owner's own store, once the product is on it."""
        row = conn.execute("SELECT store_published_at FROM products WHERE id = ?", (pid,)).fetchone()
        if not (cfg.store_url and row and row["store_published_at"]):
            return None
        url = f"{cfg.store_url}/img/{pid}.png"
        try:
            status, _ = (self.fetch or fetch_page)(url)
        except (urllib.error.URLError, OSError):
            return None
        return url if status == 200 else None

    def publish(self, conn, cfg: Config, ids: list[str], log=print) -> list[Outcome]:
        from . import gumroad, manual_listing

        client = self._client(cfg)
        try:
            products = client.products()
        except gumroad.GumroadNeedsOwner as exc:
            raise ops.OwnerNeeded(str(exc)) from exc
        except (gumroad.GumroadError, urllib.error.URLError, OSError) as exc:  # offline: try later, no penalty
            return [Outcome(pid, "unchanged", detail=f"Gumroad not reachable: {exc}") for pid in ids]
        out = []
        for pid in ids:
            try:
                out.append(self._publish_product(conn, cfg, client, products, pid, log))
            except gumroad.GumroadNeedsOwner as exc:
                out.append(Outcome(pid, "waiting_owner", detail=str(exc)))
            except (gumroad.GumroadError, urllib.error.URLError, OSError, KeyError, ValueError) as exc:
                hint = ""
                try:  # the by-hand route always works; YieldFlow then finds the product by its title
                    hint = f" You can also upload it yourself following {manual_listing.write_sheet(cfg, pid, 'gumroad')}."
                except (OSError, KeyError, ValueError):
                    pass
                out.append(Outcome(pid, "failed", detail=f"Gumroad: {exc}.{hint}"))
        return out

    def _publish_product(self, conn, cfg, client, products, pid, log) -> Outcome:
        from . import gumroad

        row = conn.execute("SELECT steps, external_key FROM listings WHERE product_id = ? AND marketplace = 'gumroad'",
                           (pid,)).fetchone()
        steps = json.loads(row["steps"]) if row and row["steps"] else {}
        folder = cfg.queue_dir / pid
        listing = json.loads((folder / "listing.json").read_text())
        title = listing["title"]
        price_cents = int(round(float(listing["price"]) * 100))

        def save(**changes):
            steps.update(changes)
            with conn:
                conn.execute("UPDATE listings SET steps = ?, external_key = COALESCE(?, external_key), updated_at = ?"
                             " WHERE product_id = ? AND marketplace = 'gumroad'",
                             (json.dumps(steps), steps.get("id"), now(), pid))

        found = gumroad.find_products(products, title)
        if steps.get("id"):
            found = [p for p in products if str(p.get("id")) == steps["id"]] or found
        if len(found) > 1:
            return Outcome(pid, "waiting_owner", detail=(
                f"Gumroad has {len(found)} products called '{title}'. YieldFlow won't guess which is the real one: "
                "delete the extra ones on Gumroad and it will carry on with the one that's left."))
        if found and gumroad.is_live(found[0]):
            p = found[0]
            return Outcome(pid, "published", p.get("short_url"), external_key=str(p.get("id")))

        # 1. a draft: adopt the unpublished one with this title, or create it
        if found:
            gid = str(found[0]["id"])
            if steps.get("id") != gid:
                save(id=gid, adopted=True)
        else:
            created = client.create_draft(title, price_cents, gumroad.description_html(listing["description"]),
                                          listing.get("tags", [])[:5])
            if not created.get("id"):
                raise gumroad.GumroadError("Gumroad created no product id")
            gid = str(created["id"])
            save(id=gid)
            log(f"Gumroad: created a draft for '{title}'")
            if created.get("price") is not None and int(created["price"]) != price_cents:
                return Outcome(pid, "waiting_owner", detail=(
                    f"Gumroad saved the draft '{title}' at {int(created['price']) / 100:.2f} instead of "
                    f"{price_cents / 100:.2f}, so YieldFlow did not publish it. Fix the price in Gumroad and publish it "
                    "yourself; YieldFlow will then record it."))
        # 2. files (each upload completes once; the list is set in one call)
        if not steps.get("files_attached"):
            uploaded = dict(steps.get("files", {}))
            for name in listing["files"]:
                if name not in uploaded:
                    uploaded[name] = client.upload_file(folder / "upload-these-files" / name)
                    save(files=uploaded)
            client.set_files(gid, [(uploaded[n], n) for n in listing["files"]])
            save(files_attached=True)
        # 3. cover, when there is a public copy of it
        if not steps.get("cover"):
            url = self.cover_url(conn, cfg, pid)
            if url:
                client.add_cover(gid, url)
                save(cover=url)
        # 4. publish (approved by the owner: only approved listings reach here)
        p = client.enable(gid)
        if not gumroad.is_live(p):
            return Outcome(pid, "failed", detail="Gumroad did not confirm the product as published")
        save(published=True)
        if not steps.get("cover"):
            with conn:
                log_event(conn, pid, "listing:gumroad:no_cover",
                          "On Gumroad without a cover picture: Gumroad only takes covers from a web address, and this "
                          "product isn't on your own store yet. YieldFlow adds it once it is, or add "
                          f"{folder / listing['cover_image']} in Gumroad yourself.")
        return Outcome(pid, "published", p.get("short_url"), external_key=gid)

    def verify_listings(self, conn, cfg: Config, rows) -> dict:
        """Verified = Gumroad's API says the product exists and is published.
        Also adds a missing cover once a public copy exists."""
        from . import gumroad

        try:
            client = self._client(cfg)
            live = {str(p.get("id")): p for p in client.products()}
        except (gumroad.GumroadError, urllib.error.URLError, OSError):
            return {r["product_id"]: None for r in rows}   # can't tell: try next time, no penalty
        out = {}
        for r in rows:
            p = live.get(r["external_key"] or "")
            ok = bool(p and gumroad.is_live(p))
            out[r["product_id"]] = (True, "") if ok else (False, "Gumroad's API no longer lists this product as published")
            steps = json.loads(r["steps"]) if r["steps"] else {}
            if ok and steps.get("published") and not steps.get("cover"):
                url = self.cover_url(conn, cfg, r["product_id"])
                if url:
                    try:
                        client.add_cover(r["external_key"], url)
                        steps["cover"] = url
                        with conn:
                            conn.execute("UPDATE listings SET steps = ? WHERE product_id = ? AND marketplace = 'gumroad'",
                                         (json.dumps(steps), r["product_id"]))
                    except (gumroad.GumroadError, urllib.error.URLError, OSError):
                        pass
        return out

    @staticmethod
    def public_url(cfg: Config, pid: str) -> str | None:
        return None


class KofiMarketplace:
    """Ko-fi: no product API and its terms say "Bots or other automatic means
    must not be used to interact with Ko-fi" (ko-fi.com terms, July 2026).
    YieldFlow writes the upload sheet; the owner uploads and runs
    ``yieldflow listed``. YieldFlow never opens or fetches Ko-fi pages."""
    name = "kofi"
    auto_verify = False

    def available(self, cfg: Config) -> bool:
        return True

    def publish(self, conn, cfg: Config, ids: list[str], log=print) -> list[Outcome]:
        from . import manual_listing

        out = []
        for pid in ids:
            try:
                sheet = manual_listing.write_sheet(cfg, pid, "kofi")
            except FileNotFoundError:
                out.append(Outcome(pid, "failed", detail="the product's listing-queue folder is missing"))
                continue
            out.append(Outcome(pid, "waiting_owner", detail=(
                f"Upload it on Ko-fi yourself (Ko-fi doesn't allow robots), following {sheet}, "
                f"then run: yieldflow listed {pid} kofi <link>")))
        return out

    @staticmethod
    def public_url(cfg: Config, pid: str) -> str | None:
        return None


ADAPTERS = {"store": OwnStoreMarketplace, "payhip": PayhipMarketplace,
            "gumroad": GumroadMarketplace, "kofi": KofiMarketplace}


def enabled(cfg: Config) -> list[str]:
    from . import gumroad

    names = [m for m in cfg.marketplaces if m in ADAPTERS]
    if "gumroad" not in names and gumroad.token(cfg):
        names.append("gumroad")  # the owner added a Gumroad token: that is his switch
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
        recheck = getattr(adapters.get(mp) or ADAPTERS[mp], "recheck_waiting_s", None)
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=recheck)).isoformat(timespec="seconds") if recheck else ""
        ids = [r["product_id"] for r in conn.execute(
            "SELECT l.product_id FROM listings l JOIN products p ON p.id = l.product_id"
            " WHERE l.marketplace = ? AND p.stage IN ('awaiting_publish', 'published')"
            " AND (l.state = 'approved' OR (? AND l.state = 'waiting_owner' AND l.approved_at IS NOT NULL AND l.updated_at <= ?))"
            " ORDER BY l.approved_at, l.product_id", (mp, 1 if recheck else 0, cutoff))]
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


MARKET_NAMES = {"payhip": "Payhip", "store": "Your own store", "gumroad": "Gumroad", "kofi": "Ko-fi"}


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
            prev = conn.execute("SELECT state, last_error FROM listings WHERE product_id = ? AND marketplace = ?",
                                (o.product_id, mp)).fetchone()
            if o.state == "unchanged" or (o.state == "waiting_owner" and prev and prev["state"] == "waiting_owner"
                                          and prev["last_error"] == o.detail[:1000]):
                # Nothing new (offline, or still waiting for the same thing): note the check, no event spam.
                conn.execute("UPDATE listings SET updated_at = ? WHERE product_id = ? AND marketplace = ?",
                             (now(), o.product_id, mp))
                continue
            if o.state == "published":
                key = o.external_key or (o.url.rstrip("/").rsplit("/", 1)[-1] if o.url and mp == "payhip" else None)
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
    adapters = adapters or {}
    rows = conn.execute(
        "SELECT l.*, json_extract(p.content_json, '$.title') AS title FROM listings l JOIN products p ON p.id = l.product_id"
        " WHERE l.state = 'published' AND l.url IS NOT NULL"
    ).fetchall()
    api_results: dict = {}
    for mp in {r["marketplace"] for r in rows}:
        adapter = adapters.get(mp) or (ADAPTERS[mp]() if mp in ADAPTERS else None)
        if adapter is not None and hasattr(adapter, "verify_listings"):
            api_results[mp] = adapter.verify_listings(conn, cfg, [r for r in rows if r["marketplace"] == mp])
        elif adapter is not None and getattr(adapter, "auto_verify", True) is False:
            api_results[mp] = "skip"
    for r in rows:
        mp = r["marketplace"]
        if api_results.get(mp) == "skip":
            continue  # this marketplace forbids robots, so not even its public page is fetched
        if mp in api_results:
            res = api_results[mp].get(r["product_id"])
            if res is None:
                out["unreachable"].append(r["product_id"])
                continue
            ok, why = res
            status = 200
        else:
            try:
                status, body = fetch(r["url"])
            except (urllib.error.URLError, OSError) as exc:  # offline: try next time, no penalty
                out["unreachable"].append(r["product_id"])
                continue
            ok = status == 200 and bool(r["title"]) and (r["title"] in body or html.escape(r["title"]) in body)
            why = f"public page answered {status}" + ("" if status != 200 else " but did not show the title")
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
                detail = why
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


def record_manual(conn, cfg: Config, pid: str, mp: str, url: str) -> str:
    """The owner uploaded a product by hand (Ko-fi, or Gumroad without a token)
    and gives its link. Doing the upload himself is his approval."""
    from . import manual_listing

    if mp not in manual_listing.VENUES:
        raise ValueError(f"`listed` is for marketplaces you upload to by hand: {', '.join(manual_listing.VENUES)}")
    url = manual_listing.check_link(mp, url)
    if not conn.execute("SELECT 1 FROM products WHERE id = ?", (pid,)).fetchone():
        raise KeyError(f"no product {pid!r}")
    row = conn.execute("SELECT * FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()
    if row and row["state"] in ("published", "verified") and row["url"] and row["url"] != url:
        raise ValueError(f"{pid} is already recorded on {MARKET_NAMES[mp]} at {row['url']}. "
                         "If you listed it twice, delete the extra one on the site.")
    with conn:
        if row is None:
            conn.execute(
                "INSERT INTO listings (product_id, marketplace, state, updated_at) VALUES (?, ?, 'pending_approval', ?)",
                (pid, mp, now()))
        conn.execute(
            "UPDATE listings SET approved_at = COALESCE(approved_at, ?), approved_by = COALESCE(approved_by, 'owner (uploaded it himself)')"
            " WHERE product_id = ? AND marketplace = ?", (now(), pid, mp))
        _upsert(conn, pid, mp, "published", url=url, published_at=now(), last_error=None)
        log_event(conn, pid, f"listing:{mp}:published", f"{url} (recorded by owner)")
    return url
