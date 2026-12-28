"""Does the work on each marketplace: approve, publish, update, check.

Every finished (QA-passed) product gets one ``listings`` row per marketplace
that is switched on (distribution.py):

    pending_approval --approve--> approved --> publishing --> published --> verified
            \\--reject--> rejected     |              \\--> failed (after retries)
                                       \\--> waiting_owner --> submitted (Amazon is checking it) --> published, or failed if it says no

- Nothing is published before the owner approves it (``[publishing]
  require_approval = true``, the default). The owner approves once and ticks the
  marketplaces (``decide``). The own store's existing ``auto_publish`` switch
  counts as approval for the own store only.
- Duplicates are prevented by: one row per product and marketplace (primary
  key); a row is claimed ("publishing") before anything is sent; a live
  listing is never published again; the Gumroad adapter adopts a draft with
  the same title instead of making a second one; and the same link or
  marketplace id can't be recorded for two products.
- A temporary problem (the site is busy or offline) waits longer each time and
  gives up after ``MAX_TEMPORARY`` tries. Anything else fails after
  ``MAX_TRIES``. One marketplace's problem never holds up the others.
- PAUSE/STOP is the global emergency stop. It is checked before every product
  and before every write, so a pause takes effect in the middle of a pass.
- Live listings are looked at again (``verify_published``), so a product that
  was taken down is noticed. Every step is written to ``listing_log``.

Gumroad and the own store are published through official APIs. Payhip, Amazon
KDP, Google Play Books and Ko-fi have no way for software to add products, so
those listings wait for the owner with everything prepared. None of these
sites is ever opened in a browser (docs/MARKETPLACES.md).

Adding a marketplace: a class with ``name``, ``available(cfg)``,
``publish(conn, cfg, ids)`` and ``public_url(cfg, pid)`` registered in
``ADAPTERS``, a line in ``distribution.NAMES``, and its rules in
``capabilities.PLATFORMS``. Optional: ``update(conn, cfg, pid)`` for changing
a live listing, ``verify_listings(conn, cfg, rows)`` to check through an API
instead of fetching the public page, ``auto_verify = False`` when even
fetching the page isn't allowed, and ``recheck_waiting_s`` to look again at
listings waiting for the owner. Use an official API if there is one; browser
automation only where the API lacks the feature and the terms allow it (see
docs/BROWSER_AUTOMATION.md).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import sqlite3
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import control, ops, progress
from ..config import Config
from ..db import log_event, now
from . import catalogue, distribution
from .distribution import LIVE, NAMES, NOT_SELECTED

MAX_TRIES = 3                  # problems that look permanent
MAX_TEMPORARY = 8              # busy or offline: about two days in all
BACKOFF_S, BACKOFF_MAX_S = 1800, 12 * 3600
MAX_VERIFY_ATTEMPTS = 6
LOOK_AGAIN = {"api": timedelta(days=1), "page": timedelta(days=7)}   # how often a live listing is checked


@dataclass
class Outcome:
    product_id: str
    state: str                        # published | waiting_owner | failed | unchanged
    url: str | None = None
    detail: str = ""
    external_key: str | None = None   # the marketplace's own product id, when known
    needs: str | None = None          # waiting_owner: sign_in | upload | decision
    temporary: bool = False           # failed, but nothing is wrong with the product: try again later


class Halted(RuntimeError):
    """PAUSE or STOP was pressed while work was going on."""


def go(conn: sqlite3.Connection) -> None:
    """The emergency stop, checked before every write to a marketplace."""
    if control.is_paused(conn):
        raise Halted("YieldFlow is paused, so nothing more was sent.")


def is_temporary(exc: BaseException) -> bool:
    """Busy or offline, as opposed to something being wrong."""
    from . import gumroad

    if isinstance(exc, (FileNotFoundError, PermissionError, IsADirectoryError, NotADirectoryError)):
        return False   # a file on this laptop
    return isinstance(exc, (gumroad.GumroadBusy, OSError)) or re.search(r"HTTP (?:429|5\d\d)\b|unreachable", str(exc)) is not None


def taken_by(conn: sqlite3.Connection, mp: str, pid: str, key: str | None = None, url: str | None = None) -> str | None:
    """The title of another product already recorded with this marketplace id or link."""
    row = conn.execute(
        "SELECT l.product_id, json_extract(p.content_json, '$.title') t FROM listings l LEFT JOIN products p ON p.id = l.product_id"
        " WHERE l.marketplace = ? AND l.product_id != ? AND ((? != '' AND l.external_key = ?) OR (? != '' AND l.url = ?))",
        (mp, pid, key or "", key, url or "", url)).fetchone()
    return (row["t"] or row["product_id"]) if row else None


# ---------------------------------------------------------------- the adapters

class OwnStoreMarketplace:
    """YieldFlow's own store (Cloudflare + PayPal). Official admin API, no browser."""
    name = "store"

    def __init__(self, client=None):
        self.client = client

    def available(self, cfg: Config) -> bool:
        from .. import store

        return self.client is not None or store.ready(cfg)

    def publish(self, conn, cfg: Config, ids: list[str], log=print) -> list[Outcome]:
        from .. import store

        client = self.client or store.StoreClient.from_config(cfg)
        out = []
        for pid in ids:
            try:
                go(conn)
                store.push_product(conn, cfg, pid, client)
                confirm_shown(conn, cfg, pid, "store")
                out.append(Outcome(pid, "published", self.public_url(cfg, pid)))
            except Halted as exc:
                out.append(Outcome(pid, "unchanged", detail=str(exc)))
            except Exception as exc:
                out.append(Outcome(pid, "failed", detail=str(exc)[:500], temporary=is_temporary(exc)))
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
            return [Outcome(pid, "waiting_owner", detail=pb.manual_steps(pid), needs="upload") for pid in ids]
        try:
            results = pb.upload_queue(conn, cfg, ids=ids, mode="auto", uploader=self.uploader, log=log)
        except pb.PayhipOwnerNeeded as exc:
            raise ops.OwnerNeeded(str(exc)) from exc
        out = []
        for r in results:
            if r.status == "uploaded":
                out.append(Outcome(r.product_id, "published", r.url))
            elif r.status == "duplicate":
                out.append(Outcome(r.product_id, "waiting_owner", detail=r.detail, needs="decision"))
            else:
                out.append(Outcome(r.product_id, "failed", detail=r.detail + (f" (screenshot: {r.screenshot})" if r.screenshot else "")))
        return out

    @staticmethod
    def public_url(cfg: Config, pid: str) -> str | None:
        return None  # read from the listing row (Payhip assigns the link)


class BookMarketplace:
    """A bookshop without an upload route for software (Amazon KDP, Google
    Play Books). YieldFlow makes and checks the whole book package; the owner
    uploads it. Neither site is ever opened or fetched."""
    name = ""
    auto_verify = False

    def available(self, cfg: Config) -> bool:
        return True

    def publish(self, conn, cfg: Config, ids: list[str], log=print) -> list[Outcome]:
        from . import books

        out = []
        for pid in ids:
            try:
                sheet = books.prepare_package(conn, cfg, pid, self.name)
            except (books.NotReady, OSError, KeyError, ValueError) as exc:
                out.append(Outcome(pid, "failed", detail=str(exc.args[0] if exc.args else exc)[:500]))
                continue
            out.append(Outcome(pid, "waiting_owner", needs="upload", detail=(
                f"Upload it on {NAMES[self.name]} yourself, following {sheet}. When it's on sale, run: yieldflow listed {pid} {self.name} <link>")))
        return out

    @staticmethod
    def public_url(cfg: Config, pid: str) -> str | None:
        return None


class KdpMarketplace(BookMarketplace):
    name = "kdp"


class GoogleBooksMarketplace(BookMarketplace):
    name = "google_books"


class GumroadMarketplace:
    """Gumroad through its official API (publishing/gumroad.py), after approval:
    create a draft, upload the files, set category, tags and summary, add the
    cover, publish, change it later, check it, count sales. No browser:
    Gumroad's terms forbid automated use of its pages.

    Resumable: the steps done so far are kept in the listing row, and an
    unpublished Gumroad product with this title is adopted rather than
    created again, so a power cut never makes a second product. An adopted
    draft keeps the wording it already has."""
    name = "gumroad"
    recheck_waiting_s = 600   # retry things that waited for the owner every 10 minutes

    def __init__(self, client=None, fetch=None):
        self.client = client
        self.fetch = fetch
        self._known: set[str] | None = None

    def available(self, cfg: Config) -> bool:
        return self.client is not None or distribution.connected(cfg, "gumroad")

    def _client(self, cfg):
        from . import gumroad

        return self.client or gumroad.GumroadClient.from_config(cfg)

    def _add_pictures(self, conn, cfg: Config, client, pid: str, gid: str, steps: dict, save) -> None:
        """The cover, then the pictures of the inside; each once, in this order,
        because the first one is the picture shoppers see in lists.

        Gumroad fetches pictures from a public address, so they come from the
        owner's own website, which carries those of every product approved for
        Gumroad (pipeline.rebuild_site). What isn't there yet is added later."""
        from ..pipeline import PUBLIC_PICTURES, product_files

        made = product_files(cfg, pid)
        for key, end in PUBLIC_PICTURES.items():
            url = f"{cfg.store_url}/img/{pid}{end}"
            if steps.get(key) or not made[key].is_file():
                continue
            if not cfg.store_url or not picture_online(url, self.fetch):
                return
            go(conn)
            client.add_cover(gid, url)
            save(**{key: url})

    # -- pieces shared by publishing and updating
    def _category(self, client, path: str | None) -> str | None:
        """The category if Gumroad still has it, else the nearest one above it.
        None when Gumroad's list can't be read now (set on a later run)."""
        from . import gumroad

        if self._known is None:
            try:
                self._known = client.categories()
            except (gumroad.GumroadError, urllib.error.URLError, OSError):
                return None
        while path and path not in self._known:
            path = path.rpartition("/")[0]
        return path or None

    def _send(self, conn, client, pid: str, gid: str, d: dict, fields: set[str]) -> list[str]:
        """Change these fields on Gumroad and check that it took them. Returns what was sent."""
        from . import gumroad

        category = self._category(client, d.get("category")) if "category" in fields else None
        args = {"name": d["title"] if "title" in fields else None,
                "price_cents": round(d["price"] * 100) if "price" in fields else None,
                "description": gumroad.description_html(d["description"]) if "description" in fields else None,
                "summary": d.get("summary") if "summary" in fields else None,
                "tags": d["tags"] if "tags" in fields else None, "category": category}
        args = {k: v for k, v in args.items() if v is not None}
        if not args:
            return []
        go(conn)
        client.update(gid, **args)
        wrong = self._differs(client.product(gid), d, fields)
        if wrong:
            raise gumroad.GumroadNeedsOwner(f"Gumroad did not take the new {wrong}. Change it in Gumroad yourself to "
                                            f"{d['title'] if wrong == 'title' else format(d['price'], '.2f')}; YieldFlow then carries on.")
        sent = [f for f in ("title", "price", "description", "summary", "tags", "category") if f in fields and (f != "category" or category)]
        with conn:
            catalogue.mark_pushed(conn, pid, "gumroad", {k: d[k] for k in sent})
        return sent

    @staticmethod
    def _differs(product: dict, d: dict, fields=("title", "price")) -> str | None:
        from . import gumroad

        if "price" in fields and product.get("price") is not None and int(product["price"]) != round(d["price"] * 100):
            return "price"
        if "title" in fields and product.get("name") and not gumroad.find_products([product], d["title"]):
            return "title"
        return None

    def _send_files(self, conn, client, gid: str, folder: Path, names: list[str], steps: dict, save) -> bool:
        """Upload new or changed files and attach exactly these. Each upload
        happens once, even across power cuts."""
        want = {n: hashlib.sha256((folder / "upload-these-files" / n).read_bytes()).hexdigest() for n in names}
        if steps.get("attached") == want:
            return False
        done = dict(steps.get("files", {}))
        for name, sha in want.items():
            if done.get(name, [""])[0] != sha:
                go(conn)
                done[name] = [sha, client.upload_file(folder / "upload-these-files" / name)]
                save(files=done)
        go(conn)
        client.set_files(gid, [(done[n][1], n) for n in names])
        save(attached=want)
        return True

    def _steps(self, conn, pid: str):
        """(steps done so far, function that saves more of them)."""
        row = conn.execute("SELECT steps FROM listings WHERE product_id = ? AND marketplace = 'gumroad'", (pid,)).fetchone()
        steps = json.loads(row["steps"]) if row and row["steps"] else {}

        def save(**changes):
            steps.update(changes)
            with conn:
                conn.execute("UPDATE listings SET steps = ?, external_key = COALESCE(?, external_key), updated_at = ?"
                             " WHERE product_id = ? AND marketplace = 'gumroad'", (json.dumps(steps), steps.get("id"), now(), pid))
        return steps, save

    # -- publishing
    @staticmethod
    def _lookup(client, gid: str | None) -> list[dict]:
        """A product YieldFlow made earlier that the list left out. Asked for
        by id before a new one is made, so a gap in the list can't cause a twin."""
        from . import gumroad

        if not gid:
            return []
        try:
            p = client.product(gid)
        except gumroad.GumroadError as exc:
            if re.search(r"\b404\b|not found", str(exc)):
                return []
            raise
        return [p] if p else []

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
                go(conn)
                out.append(self._publish_product(conn, cfg, client, products, pid, log))
            except Halted as exc:
                out.append(Outcome(pid, "unchanged", detail=str(exc)))
            except gumroad.GumroadNeedsOwner as exc:
                out.append(Outcome(pid, "waiting_owner", detail=str(exc), needs=exc.needs))
            except (gumroad.GumroadError, urllib.error.URLError, OSError, KeyError, ValueError) as exc:
                hint, temporary = "", is_temporary(exc)
                if not temporary:
                    try:  # the by-hand route always works; YieldFlow then finds the product by its title
                        sheet = manual_listing.write_sheet(cfg, pid, "gumroad", catalogue.details(conn, cfg, pid, "gumroad"))
                        hint = f" You can also upload it yourself following {sheet}."
                    except (OSError, KeyError, ValueError):
                        pass
                out.append(Outcome(pid, "failed", detail=f"Gumroad: {exc}.{hint}", temporary=temporary))
        return out

    def _publish_product(self, conn, cfg, client, products, pid, log) -> Outcome:
        from . import discovery, gumroad

        steps, save = self._steps(conn, pid)
        d = catalogue.details(conn, cfg, pid, "gumroad")
        own_title = catalogue.product(conn, cfg, pid)["title"]
        folder = cfg.queue_dir / pid
        files = json.loads((folder / "listing.json").read_text())["files"]

        found = [p for p in products if steps.get("id") and str(p.get("id")) == steps["id"]] or self._lookup(client, steps.get("id"))
        found = [p for p in found if not p.get("deleted")]
        if not found:
            steps.clear()      # never started, or that product is gone: begin at the beginning
            # A draft made earlier may carry the product's own title or the one written for Gumroad.
            by_id = {str(p.get("id")): p for t in (d["title"], own_title) for p in gumroad.find_products(products, t)}
            found = list(by_id.values())
        if len(found) > 1:
            return Outcome(pid, "waiting_owner", needs="decision", detail=(
                f"Gumroad has {len(found)} products called '{found[0].get('name')}'. YieldFlow won't guess which is the real one: "
                "delete the extra ones on Gumroad and it will carry on with the one that's left."))
        if found:
            gid = str(found[0]["id"])
            if other := taken_by(conn, "gumroad", pid, key=gid):
                return Outcome(pid, "waiting_owner", needs="decision", detail=(
                    f"The Gumroad product with this title already belongs to '{other}'. Two products can't share one listing: "
                    "change this one's title, or reject it for Gumroad."))
            if steps.get("id") != gid:
                d = catalogue.adopt(conn, cfg, pid, "gumroad", gumroad.listing_fields(found[0]))
                save(id=gid, adopted=True, **({"cover": "already there"} if gumroad.has_cover(found[0]) else {}))
            if gumroad.is_live(found[0]):
                if steps.get("attached"):              # YieldFlow published it just before a power cut
                    save(published=True)               # so that verify_listings adds any picture still missing
                return Outcome(pid, "published", found[0].get("short_url"), external_key=gid)
        if bad := discovery.problems(d, "gumroad"):
            return Outcome(pid, "failed", detail="The listing can't go out: " + "; ".join(bad))

        # 1. a draft, unless there is one already
        if not found:
            category = self._category(client, d.get("category"))
            go(conn)
            created = client.create_draft(d["title"], round(d["price"] * 100), gumroad.description_html(d["description"]), d["tags"],
                                          category=category, summary=d.get("summary"))
            if not created.get("id"):
                raise gumroad.GumroadError("Gumroad created no product id")
            gid = str(created["id"])
            save(id=gid)
            with conn:
                catalogue.mark_pushed(conn, pid, "gumroad", {k: v for k, v in d.items() if k != "category" or category})
                catalogue.record(conn, pid, "gumroad", "draft", f"created a draft: {d['title']}")
            log(f"Gumroad: created a draft for '{d['title']}'")
        # 2. files, then any wording or price that changed since the draft was made
        self._send_files(conn, client, gid, folder, files, steps, save)
        self._send(conn, client, pid, gid, d, {c[0] for c in catalogue.pending_changes(conn, cfg, pid, "gumroad")})
        # 3. pictures, when there is a public copy of them
        self._add_pictures(conn, cfg, client, pid, gid, steps, save)
        # 4. never at a price the owner didn't approve
        if self._differs(shown := client.product(gid), d, ("price",)):
            return Outcome(pid, "waiting_owner", needs="decision", detail=(
                f"Gumroad has the draft '{d['title']}' at {int(shown['price']) / 100:.2f} instead of {d['price']:.2f}, so YieldFlow did not "
                "publish it. Set the price in Gumroad, or change it here in the Prices tab; YieldFlow then carries on by itself."))
        # 5. publish (approved by the owner: only approved listings reach here)
        go(conn)
        p = client.enable(gid)
        if not gumroad.is_live(p):
            return Outcome(pid, "failed", detail="Gumroad did not confirm the product as published")
        save(published=True)
        if not steps.get("cover"):
            with conn:
                log_event(conn, pid, "listing:gumroad:no_cover",
                          "On Gumroad without a cover picture for now: Gumroad only takes covers from a web address. YieldFlow adds it as soon "
                          f"as the picture is on your website, or add {folder / 'images' / 'cover-1600x1200.png'} in Gumroad yourself.")
        return Outcome(pid, "published", p.get("short_url"), external_key=gid)

    # -- after publishing
    def update(self, conn, cfg: Config, pid: str) -> list[str]:
        """Bring a live listing in line with the catalogue. Returns what was changed."""
        steps, save = self._steps(conn, pid)
        d = catalogue.details(conn, cfg, pid, "gumroad")
        diff = {c[0] for c in catalogue.pending_changes(conn, cfg, pid, "gumroad")}
        folder = cfg.queue_dir / pid
        client, out = None, []
        if steps.get("attached") and (folder / "listing.json").is_file():   # only files YieldFlow itself put there
            names = json.loads((folder / "listing.json").read_text())["files"]
            client = self._client(cfg)
            if self._send_files(conn, client, steps["id"], folder, names, steps, save):
                out.append("files")
        gid = steps.get("id") or conn.execute("SELECT external_key FROM listings WHERE product_id = ? AND marketplace = 'gumroad'",
                                              (pid,)).fetchone()["external_key"]
        if diff and gid:
            out += self._send(conn, client or self._client(cfg), pid, gid, d, diff)
        return out

    def verify_listings(self, conn, cfg: Config, rows) -> dict:
        """Verified = Gumroad's API says the product exists and is published.
        Also adds missing pictures once a public copy exists."""
        from . import gumroad

        try:
            client = self._client(cfg)
            products = [p for p in client.products() if not p.get("deleted")]
        except (gumroad.GumroadError, urllib.error.URLError, OSError):
            return {r["product_id"]: None for r in rows}   # can't tell: try next time, no penalty
        by_id = {str(p.get("id")): p for p in products}
        by_url = {str(p.get("short_url")).rstrip("/"): p for p in products if p.get("short_url")}
        out = {}
        for r in rows:
            pid, p = r["product_id"], by_id.get(r["external_key"] or "") or by_url.get((r["url"] or "").rstrip("/"))
            ok = bool(p and gumroad.is_live(p))
            out[pid] = (True, "") if ok else (False, "Gumroad's API no longer lists this product as published")
            if not ok:
                continue
            if not r["external_key"]:                      # recorded by hand before Gumroad was connected
                with conn:
                    conn.execute("UPDATE listings SET external_key = ? WHERE product_id = ? AND marketplace = 'gumroad'", (str(p["id"]), pid))
            steps, save = self._steps(conn, pid)
            if steps.get("published"):
                try:
                    self._add_pictures(conn, cfg, client, pid, steps["id"], steps, save)
                except (Halted, gumroad.GumroadError, urllib.error.URLError, OSError):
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
                sheet = manual_listing.write_sheet(cfg, pid, "kofi", catalogue.details(conn, cfg, pid, "kofi"))
            except FileNotFoundError:
                out.append(Outcome(pid, "failed", detail="the product's listing-queue folder is missing"))
                continue
            out.append(Outcome(pid, "waiting_owner", needs="upload", detail=(
                f"Upload it on Ko-fi yourself (Ko-fi doesn't allow robots), following {sheet}, "
                f"then run: yieldflow listed {pid} kofi <link>")))
        return out

    @staticmethod
    def public_url(cfg: Config, pid: str) -> str | None:
        return None


ADAPTERS = {"kdp": KdpMarketplace, "gumroad": GumroadMarketplace, "payhip": PayhipMarketplace, "google_books": GoogleBooksMarketplace,
            "store": OwnStoreMarketplace, "kofi": KofiMarketplace}


# --------------------------------------------------------- rows and decisions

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
    markets = distribution.enabled(conn, cfg)
    with conn:
        for r in rows:
            for mp in markets:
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
                if approved_by:
                    catalogue.record(conn, r["id"], mp, state, approved_by)
                created += 1
    return created


def _targets(conn, cfg, pid: str, marketplace: str | list[str] | None) -> list[str]:
    if not conn.execute("SELECT 1 FROM products WHERE id = ?", (pid,)).fetchone():
        raise KeyError(f"no product {pid!r}")
    ensure_listings(conn, cfg)
    if marketplace and marketplace != "all":
        names = [marketplace] if isinstance(marketplace, str) else list(marketplace)
        for mp in names:
            if mp not in ADAPTERS:
                raise ValueError(f"unknown marketplace {mp!r} (choose from {', '.join(ADAPTERS)})")
            if not conn.execute("SELECT 1 FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone() \
                    and not distribution.is_enabled(conn, cfg, mp):
                raise ValueError(f"{NAMES[mp]} is switched off. Switch it on first (Marketplaces tab, or: yieldflow marketplaces on {mp}).")
        return names
    on = distribution.enabled(conn, cfg)
    return [r["marketplace"] for r in conn.execute("SELECT marketplace FROM listings WHERE product_id = ?", (pid,)) if r["marketplace"] in on]


def approve(conn, cfg: Config, pid: str, marketplace: str | list[str] | None = None, by: str = "owner") -> list[str]:
    """The owner says yes, for one marketplace, several, or all that are
    switched on. Also how a failed listing gets a fresh set of tries."""
    done = []
    targets = _targets(conn, cfg, pid, marketplace)
    with conn:
        for mp in targets:
            n = conn.execute(
                "UPDATE listings SET state = 'approved', approved_at = ?, approved_by = ?, last_error = NULL, attempts = 0, waits = 0,"
                " needs = NULL, next_attempt_at = NULL, updated_at = ?"
                " WHERE product_id = ? AND marketplace = ? AND state IN ('pending_approval', 'rejected', 'failed', 'waiting_owner')",
                (now(), by, now(), pid, mp),
            ).rowcount
            if n:
                log_event(conn, pid, f"listing:{mp}:approved", by)
                catalogue.record(conn, pid, mp, "approved", by, "yieldflow" if by.startswith("automatic") else "owner")
                done.append(mp)
    return done


def reject(conn, cfg: Config, pid: str, marketplace: str | list[str] | None = None) -> list[str]:
    done = []
    targets = _targets(conn, cfg, pid, marketplace)
    with conn:
        for mp in targets:
            n = conn.execute(
                "UPDATE listings SET state = 'rejected', last_error = NULL, needs = NULL, updated_at = ? WHERE product_id = ? AND marketplace = ?"
                " AND state IN ('pending_approval', 'approved', 'waiting_owner', 'failed')",
                (now(), pid, mp),
            ).rowcount
            if n:
                log_event(conn, pid, f"listing:{mp}:rejected")
                catalogue.record(conn, pid, mp, "rejected", "", "owner")
                done.append(mp)
    return done


def decide(conn, cfg: Config, pid: str, chosen: list[str], by: str = "owner") -> list[str]:
    """Approve a product once, for exactly the ticked marketplaces. The others
    are noted as "not selected", so the owner isn't asked about them again."""
    if not chosen:
        raise ValueError("Tick at least one marketplace, or press Reject.")
    done = approve(conn, cfg, pid, chosen, by)
    with conn:
        for r in conn.execute("SELECT marketplace FROM listings WHERE product_id = ? AND state = 'pending_approval'", (pid,)).fetchall():
            if r["marketplace"] not in chosen and distribution.is_enabled(conn, cfg, r["marketplace"]):
                _upsert(conn, pid, r["marketplace"], "rejected", last_error=NOT_SELECTED)
                catalogue.record(conn, pid, r["marketplace"], "not_selected", "", "owner")
    return done


def approved_elsewhere(conn, mp: str) -> list[str]:
    """Products the owner has approved for another marketplace but not decided on for this one."""
    return [r["product_id"] for r in conn.execute(
        "SELECT product_id FROM listings l WHERE marketplace = ? AND state = 'pending_approval' AND EXISTS"
        " (SELECT 1 FROM listings o WHERE o.product_id = l.product_id AND o.marketplace != l.marketplace AND o.approved_at IS NOT NULL"
        " AND o.state NOT IN ('rejected', 'pending_approval')) ORDER BY product_id", (mp,))]


def approve_everywhere_approved(conn, cfg: Config, mp: str, by: str = "owner") -> list[str]:
    """After switching a marketplace on: also list there every product the
    owner has already approved for another marketplace."""
    ensure_listings(conn, cfg)
    return [pid for pid in approved_elsewhere(conn, mp) if approve(conn, cfg, pid, mp, by)]


# -------------------------------------------------------------------- publishing

def publish_approved(conn, cfg: Config, adapters: dict | None = None, log=print, only=None) -> dict:
    """Publish every approved listing. Raises ops.OwnerNeeded at the end if a
    marketplace needs the owner; the others have already been done by then.

    Run by one process at a time (``pipeline.single_instance``), because a
    listing found half-way ("publishing") is taken to be a power cut's leftover."""
    from . import books

    ensure_listings(conn, cfg)
    adapters = adapters or {}
    with conn:
        conn.execute("UPDATE listings SET state = 'approved' WHERE state = 'publishing'")
    summary: dict = {}
    if control.is_paused(conn):
        return summary
    owner_needed = None
    work: dict[str, list[str]] = {}
    for mp in distribution.enabled(conn, cfg):
        if only is not None and mp not in only:
            continue
        recheck = getattr(adapters.get(mp) or ADAPTERS[mp], "recheck_waiting_s", None)
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=recheck)).isoformat(timespec="seconds") if recheck else ""
        ids = [r["product_id"] for r in conn.execute(
            "SELECT l.product_id FROM listings l JOIN products p ON p.id = l.product_id"
            " WHERE l.marketplace = ? AND p.stage IN ('awaiting_publish', 'published')"
            " AND ((l.state = 'approved' AND COALESCE(l.next_attempt_at, '') <= ?)"
            "  OR (? AND l.state = 'waiting_owner' AND l.approved_at IS NOT NULL AND l.updated_at <= ?))"
            " ORDER BY l.approved_at, l.product_id", (mp, now(), 1 if recheck else 0, cutoff))]
        if mp in catalogue.BOOKS:                # not uploaded yet, and the title, wording, price or author has changed since
            ids += [r["product_id"] for r in conn.execute(
                "SELECT l.product_id FROM listings l JOIN products p ON p.id = l.product_id WHERE l.marketplace = ? AND l.state = 'waiting_owner'"
                " AND l.needs = 'upload' AND p.stage IN ('awaiting_publish', 'published')", (mp,)) if not books.package_current(conn, cfg, r["product_id"], mp)]
        if mp in distribution.AUTOMATIC:
            left = distribution.left_today(conn, cfg, mp, "new_listings_per_day")
            if len(ids) > left:
                summary[mp] = f"{len(ids) - left} product(s) wait for tomorrow (daily limit)"
                ids = ids[:left]
        if ids:
            work[mp] = ids
    if not work:
        return summary
    total = sum(len(v) for v in work.values())
    progress.begin(conn, "publish", "Uploading approved products" if any(mp in distribution.AUTOMATIC for mp in work) else "Getting your uploads ready", total)
    done = 0
    try:
        for mp, ids in work.items():
            if control.is_paused(conn):
                break
            progress.update(conn, "publish", detail=f"{NAMES.get(mp, mp)}: {len(ids)} product(s)")
            owner_needed = _publish_one(conn, cfg, mp, ids, adapters, log, summary) or owner_needed
            done += len(ids)
            progress.update(conn, "publish", done=done)
    finally:
        progress.finish(conn, "publish", "waiting for you" if owner_needed else f"{done} of {total} handled")
    if owner_needed is not None:
        raise owner_needed
    return summary


def _wait_s(waits: int) -> int:
    return min(BACKOFF_MAX_S, BACKOFF_S * 2 ** max(0, waits - 1))


def _later(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(timespec="seconds")


def _settle(conn, mp: str, o: Outcome, before: sqlite3.Row) -> None:
    """Write one product's outcome. Caller holds the transaction."""
    pid, detail = o.product_id, o.detail[:1000]
    if o.state == "unchanged" or (o.state == "waiting_owner" and before["state"] == "waiting_owner" and before["last_error"] == detail):
        # Nothing new (offline, paused, or still waiting for the same thing): note the check, no event spam.
        _upsert(conn, pid, mp, before["state"])
        return
    event = o.state
    if o.state == "published":
        key = o.external_key or (o.url.rstrip("/").rsplit("/", 1)[-1] if o.url and mp == "payhip" else None)
        _upsert(conn, pid, mp, "published", url=o.url, external_key=key or before["external_key"], published_at=now(), last_error=None,
                needs=None, attempts=0, waits=0, next_attempt_at=None, checked_at=None)
        catalogue.record(conn, pid, mp, "published", o.url or "")
    elif o.state == "waiting_owner":
        _upsert(conn, pid, mp, "waiting_owner", last_error=detail, needs=o.needs or "decision")
        event = "to_upload" if o.needs == "upload" else event
        catalogue.record(conn, pid, mp, *((event, "") if o.needs == "upload" else ("waiting", detail)))
    elif o.temporary and before["waits"] + 1 < MAX_TEMPORARY:
        waits = before["waits"] + 1
        _upsert(conn, pid, mp, "approved", waits=waits, last_error=detail, next_attempt_at=_later(_wait_s(waits)))
        catalogue.record(conn, pid, mp, "delayed", f"try {waits} of {MAX_TEMPORARY}: {detail}")
        event = "delayed"
    else:
        attempts = before["attempts"] + (0 if o.temporary else 1)
        gave_up = o.temporary or attempts >= MAX_TRIES
        _upsert(conn, pid, mp, "failed" if gave_up else "approved", attempts=attempts, last_error=detail, next_attempt_at=None)
        catalogue.record(conn, pid, mp, "failed" if gave_up else "error", detail)
    log_event(conn, pid, f"listing:{mp}:{event}", o.url or o.detail[:300])


def _publish_one(conn, cfg: Config, mp: str, ids: list[str], adapters: dict, log, summary: dict):
    """Publish one marketplace's approved listings; returns OwnerNeeded if it needs the owner."""
    adapter = adapters.get(mp) or ADAPTERS[mp]()
    if not adapter.available(cfg):
        summary[mp] = "skipped: not set up yet"
        return None
    before: dict[str, sqlite3.Row] = {}
    with conn:   # claim them: nobody else may start on a row that is already "publishing"
        for pid in ids:
            row = conn.execute("SELECT * FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()
            if conn.execute("UPDATE listings SET state = 'publishing' WHERE product_id = ? AND marketplace = ?"
                            " AND state IN ('approved', 'waiting_owner')", (pid, mp)).rowcount:
                before[pid] = row
    owner_needed = None
    try:
        outcomes = adapter.publish(conn, cfg, list(before), log=log)
    except ops.OwnerNeeded as exc:
        owner_needed = exc
        outcomes = [Outcome(pid, "waiting_owner", detail=str(exc), needs="sign_in") for pid in before]
    except Exception as exc:   # a fault in one marketplace's code must not stop the others
        outcomes = [Outcome(pid, "failed", detail=f"{type(exc).__name__}: {exc}", temporary=is_temporary(exc)) for pid in before]
    seen = {o.product_id for o in outcomes}
    outcomes += [Outcome(pid, "unchanged", detail="not handled this time") for pid in before if pid not in seen]
    with conn:
        for o in outcomes:
            if o.product_id in before:
                _settle(conn, mp, o, before[o.product_id])
    summary[mp] = f"waiting for you: {owner_needed}" if owner_needed else [o.__dict__ for o in outcomes]
    return owner_needed


# ------------------------------------------------------------ live listings

def push_updates(conn, cfg: Config, adapters: dict | None = None, log=print) -> dict:
    """Send changed prices, texts and files to live listings through official
    APIs. (The own store is kept in step by store.sync_products.)"""
    adapters, out = adapters or {}, {"updated": {}, "problems": {}}
    for mp in distribution.enabled(conn, cfg):
        adapter = adapters.get(mp) or ADAPTERS[mp]()
        if not hasattr(adapter, "update") or not adapter.available(cfg):
            continue
        left = distribution.left_today(conn, cfg, mp, "listing_updates_per_day")
        for r in conn.execute("SELECT * FROM listings WHERE marketplace = ? AND state IN ('published', 'verified')"
                              " AND COALESCE(next_attempt_at, '') <= ? ORDER BY updated_at, product_id", (mp, now())).fetchall():
            if left <= 0 or control.is_paused(conn):
                break
            pid = r["product_id"]
            try:
                changed = adapter.update(conn, cfg, pid)
            except Halted:
                return out
            except Exception as exc:
                waits = r["waits"] + 1
                with conn:
                    conn.execute("UPDATE listings SET waits = ?, last_error = ?, next_attempt_at = ? WHERE product_id = ? AND marketplace = ?",
                                 (waits, str(exc)[:1000], _later(_wait_s(waits)), pid, mp))
                    catalogue.record(conn, pid, mp, "update_failed", str(exc))
                    if waits == 1:
                        log_event(conn, pid, f"listing:{mp}:update_failed", str(exc)[:300])
                out["problems"][f"{mp}:{pid}"] = str(exc)[:300]
                continue
            if changed or r["waits"]:
                with conn:
                    conn.execute("UPDATE listings SET waits = 0, last_error = NULL, next_attempt_at = NULL WHERE product_id = ? AND marketplace = ?",
                                 (pid, mp))
                    if changed:
                        catalogue.record(conn, pid, mp, "updated", ", ".join(changed))
                        log_event(conn, pid, f"listing:{mp}:updated", ", ".join(changed))
            if changed:
                out["updated"][f"{mp}:{pid}"] = changed
                left -= 1
    return out


def picture_online(url: str, fetch=None) -> bool:
    """Whether a PNG picture really is at this address. The owner's website
    answers "200" with its home page for anything that doesn't exist, so the
    status alone proves nothing."""
    try:
        status, body = (fetch or fetch_page)(url)
    except (urllib.error.URLError, OSError):
        return False
    return status == 200 and "PNG" in body[:8]


class _Follow308(urllib.request.HTTPRedirectHandler):
    """Cloudflare Pages answers 308 for every .html address, and Python 3.10
    (Ubuntu 22.04, Zorin OS 17) doesn't follow that by itself."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, 307 if code == 308 else code, msg, headers, newurl)

    http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302


def fetch_page(url: str, timeout: float = 30) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "YieldFlow listing check"})
    try:
        with urllib.request.build_opener(_Follow308).open(req, timeout=timeout) as resp:
            return resp.status, resp.read(2_000_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""


def _due_for_check(conn, cfg: Config, adapters: dict) -> list[sqlite3.Row]:
    """Listings to look at now: new ones every time, checked ones now and then."""
    on, t = distribution.enabled(conn, cfg), datetime.now(timezone.utc)
    out = []
    for r in conn.execute(
            "SELECT l.*, json_extract(p.content_json, '$.title') AS title FROM listings l JOIN products p ON p.id = l.product_id"
            " WHERE l.state IN ('published', 'verified') AND l.url IS NOT NULL"):
        if r["marketplace"] not in on:
            continue
        if r["state"] == "verified":
            adapter = adapters.get(r["marketplace"]) or ADAPTERS.get(r["marketplace"])
            wait = LOOK_AGAIN["api" if hasattr(adapter, "verify_listings") else "page"]
            last = r["checked_at"] or r["verified_at"]
            if last and t - datetime.fromisoformat(last) < wait:
                continue
        out.append(r)
    return out


def verify_published(conn, cfg: Config, adapters=None, fetch=fetch_page) -> dict:
    """Check that each live listing is really there: through the marketplace's
    API, or by looking for the title on its public page. A checked listing is
    looked at again later, so one that was taken down doesn't go unnoticed."""
    out = {"verified": [], "unverified": [], "unreachable": []}
    adapters = adapters or {}
    rows = _due_for_check(conn, cfg, adapters)
    api_results: dict = {}
    for mp in {r["marketplace"] for r in rows}:
        adapter = adapters.get(mp) or (ADAPTERS[mp]() if mp in ADAPTERS else None)
        if adapter is not None and hasattr(adapter, "verify_listings"):
            api_results[mp] = adapter.verify_listings(conn, cfg, [r for r in rows if r["marketplace"] == mp])
        elif adapter is not None and getattr(adapter, "auto_verify", True) is False:
            api_results[mp] = "skip"
    for r in rows:
        pid, mp = r["product_id"], r["marketplace"]
        if api_results.get(mp) == "skip":
            continue  # this marketplace forbids robots, so not even its public page is fetched
        if mp in api_results:
            res = api_results[mp].get(pid)
            if res is None:
                out["unreachable"].append(pid)
                continue
            ok, why = res
        else:
            try:
                status, body = fetch(r["url"])
            except (urllib.error.URLError, OSError):  # offline: try next time, no penalty
                out["unreachable"].append(pid)
                continue
            if status in (403, 429, 503):  # the site refuses automated checks (Payhip does): says nothing about the listing
                out["unreachable"].append(pid)
                continue
            ok = status == 200 and bool(r["title"]) and (r["title"] in body or html.escape(r["title"]) in body)
            why = f"public page answered {status}" + ("" if status != 200 else " but did not show the title")
        with conn:
            if ok:
                _upsert(conn, pid, mp, "verified", verified_at=r["verified_at"] or now(), checked_at=now(), attempts=0,
                        last_error=r["last_error"] if r["waits"] else None)     # a change that still has to go through
                if r["state"] == "published":
                    log_event(conn, pid, f"listing:{mp}:verified", r["url"])
                    catalogue.record(conn, pid, mp, "verified", r["url"])
                out["verified"].append(f"{mp}:{pid}")
            else:
                attempts = (0 if r["state"] == "verified" else r["attempts"]) + 1
                gone = attempts >= MAX_VERIFY_ATTEMPTS
                _upsert(conn, pid, mp, "failed" if gone else "published", attempts=attempts, last_error=why, checked_at=now())
                if gone:
                    was_live = r["verified_at"] is not None
                    log_event(conn, pid, f"listing:{mp}:not_live", why)
                    catalogue.record(conn, pid, mp, "taken_down" if was_live else "failed", why)
                out["unverified"].append(f"{mp}:{pid}")
    return out


def summary(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT l.product_id, l.marketplace, l.state, l.url, l.last_error, l.updated_at,"
        " json_extract(p.content_json, '$.title') AS title, p.price"
        " FROM listings l JOIN products p ON p.id = l.product_id ORDER BY l.updated_at DESC")]


# -------------------------------------------------- what the owner did by hand

def _owner_row(conn, pid: str, mp: str) -> sqlite3.Row:
    """The listing row for something the owner did by hand, which is also their approval."""
    if not conn.execute("SELECT 1 FROM products WHERE id = ?", (pid,)).fetchone():
        raise KeyError(f"no product {pid!r}")
    conn.execute("INSERT OR IGNORE INTO listings (product_id, marketplace, state, updated_at) VALUES (?, ?, 'pending_approval', ?)", (pid, mp, now()))
    conn.execute("UPDATE listings SET approved_at = COALESCE(approved_at, ?), approved_by = COALESCE(approved_by, 'owner (uploaded it by hand)')"
                 " WHERE product_id = ? AND marketplace = ?", (now(), pid, mp))
    return conn.execute("SELECT * FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()


def record_manual(conn, cfg: Config, pid: str, mp: str, url: str) -> str:
    """The owner uploaded a product by hand (Amazon, Google Play, Ko-fi, or
    Gumroad without a token) and gives its link. That counts as approval."""
    from . import books, manual_listing

    key = None
    if mp in catalogue.BOOKS:
        url, key = books.clean_link(mp, url)
    elif mp in manual_listing.VENUES:
        url = manual_listing.check_link(mp, url)
    else:
        raise ValueError(f"`listed` is for marketplaces you upload to by hand: {', '.join([*catalogue.BOOKS, *manual_listing.VENUES])}")
    if other := taken_by(conn, mp, pid, key=key, url=url):
        raise ValueError(f"That link already belongs to '{other}'. Each product needs its own listing.")
    with conn:
        row = _owner_row(conn, pid, mp)
        if row["state"] in LIVE and row["url"] and row["url"] != url:
            raise ValueError(f"{pid} is already recorded on {NAMES[mp]} at {row['url']}. "
                             "If you listed it twice, delete the extra one on the site.")
        _upsert(conn, pid, mp, "published", url=url, external_key=key or row["external_key"], published_at=row["published_at"] or now(),
                last_error=None, needs=None, attempts=0, waits=0, next_attempt_at=None)
        log_event(conn, pid, f"listing:{mp}:published", f"{url} (recorded by owner)")
        catalogue.record(conn, pid, mp, "published", url, "owner")
    confirm_shown(conn, cfg, pid, mp)
    return url


def mark_submitted(conn, cfg: Config, pid: str, mp: str) -> str:
    """The owner uploaded a book and the bookshop is checking it."""
    from . import books

    if mp not in catalogue.BOOKS:
        raise ValueError("Only Amazon and Google check a book before it goes on sale. For the others, paste the link once it's live.")
    with conn:
        row = _owner_row(conn, pid, mp)
        if row["state"] in LIVE:
            raise ValueError(f"It's already on sale on {NAMES[mp]}.")
        again = row["state"] == "submitted"
        if not again:
            _upsert(conn, pid, mp, "submitted", last_error=None, needs=None, attempts=0, waits=0, next_attempt_at=None)
            log_event(conn, pid, f"listing:{mp}:submitted", "")
            catalogue.record(conn, pid, mp, "submitted", "", "owner")
    confirm_shown(conn, cfg, pid, mp)
    text = "Already noted." if again else f"Noted. {NAMES[mp]} checks it now; when its email says the book is live, paste the link here."
    if mp == "kdp":
        slots = books.kdp_slots(conn)
        text += f" Amazon takes {slots['left']} more new paperback(s) from you this week." if slots["left"] else " That's Amazon's weekly limit used up."
    return text


def mark_refused(conn, pid: str, mp: str) -> str:
    """The bookshop said no to a book the owner sent in. The other marketplaces aren't affected."""
    with conn:
        row = conn.execute("SELECT state FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()
        if row is None or row["state"] != "submitted":
            raise ValueError(f"{NAMES.get(mp, mp)} isn't checking that one, so there is nothing to refuse.")
        _upsert(conn, pid, mp, "failed", needs="refused", last_error=f"{NAMES[mp]} refused it")
        log_event(conn, pid, f"listing:{mp}:refused", "said by the owner")
        catalogue.record(conn, pid, mp, "refused", "", "owner")
    return f"Noted. {NAMES[mp]}'s email says why. If it asks for a small change, make it there, or press Try again to get the files once more."


def confirm_shown(conn, cfg: Config, pid: str, mp: str) -> None:
    """The owner copied the listing across, so the marketplace now shows what the catalogue says."""
    if not (cfg.queue_dir / pid).is_dir():
        return
    try:
        d = catalogue.details(conn, cfg, pid, mp)
    except (KeyError, ValueError):
        return
    with conn:
        catalogue.mark_pushed(conn, pid, mp, d)


def confirm_change(conn, cfg: Config, pid: str, mp: str) -> list[str]:
    """The owner changed a live listing by hand to match."""
    diff = catalogue.pending_changes(conn, cfg, pid, mp)
    confirm_shown(conn, cfg, pid, mp)
    if diff:
        with conn:
            catalogue.record(conn, pid, mp, "updated", ", ".join(c[0] for c in diff), "owner")
    return [c[0] for c in diff]


def sold_there(conn, mp: str, pid: str, key: str) -> bool:
    """A marketplace's own report shows this product selling, so it is live
    even if the owner never pasted its link. Returns True if that was news."""
    row = conn.execute("SELECT state, external_key FROM listings WHERE product_id = ? AND marketplace = ?", (pid, mp)).fetchone()
    if row is None or row["state"] in LIVE or not key or taken_by(conn, mp, pid, key=key):
        return False
    url = {"kdp": f"https://www.amazon.com/dp/{key}"}.get(mp)
    _upsert(conn, pid, mp, "published", url=url, external_key=key, published_at=now(), last_error=None, needs=None)
    log_event(conn, pid, f"listing:{mp}:published", "found in the imported sales report")
    catalogue.record(conn, pid, mp, "published", "found in the imported sales report")
    return True
