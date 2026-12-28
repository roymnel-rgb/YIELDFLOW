"""Gumroad through its official API only (api.gumroad.com/v2).

Checked 2026-12-19 against Gumroad's own documentation (gumroad.com/api) and
its public source code (github.com/antiwork/gumroad: config/routes.rb,
app/controllers/api/v2/links_controller.rb, files_controller.rb,
covers_controller.rb). An earlier version of this module relied on a
third-party documentation mirror that said product creation was "not
implemented"; that was out of date. The API can:

- ``POST /v2/products``: create a product. ``draft=true`` keeps it
  unpublished (otherwise it goes on sale at once). Scope ``edit_products``.
- ``POST /v2/files/presign`` -> PUT the bytes to the returned Amazon S3
  addresses -> ``POST /v2/files/complete``: upload a file (100 MB parts,
  each address valid 15 minutes). The file is then attached with
  ``PUT /v2/products/:id`` ``files[][url]`` (the list replaces all files).
- ``POST /v2/products/:id/covers`` with ``url``: a cover image Gumroad
  fetches from a public web address. (Its other option, ``signed_blob_id``,
  needs Gumroad's website upload flow, which YieldFlow doesn't use.)
- ``PUT /v2/products/:id``: change a product. ``category`` takes a path from
  ``GET /v2/categories`` (such as ``self-improvement/outdoors``) and decides
  where Discover shows the product; ``custom_summary`` is the short line on
  the product page (both checked 2026-12-28).
- ``PUT /v2/products/:id/enable``: publish. Gumroad refuses this until the
  account has a payout method, which only the owner can add. A refusal can
  come back as a success with a ``warning``, so the product is read back.
- ``GET /v2/products``, ``GET /v2/products/:id`` and ``GET /v2/sales``: read
  products and sales.

Gumroad answers 429 when asked too fast and 5xx when it has trouble. Both are
``GumroadBusy``: nothing is wrong with the product, so the work waits and
is tried again. Requests are spaced by ``[limits] seconds_between_requests``.

This is the documented API, not browser automation: Gumroad's Terms of
Service (section 14) forbid automated software using its web *pages*, so
YieldFlow never opens gumroad.com in a browser.

Every call goes through ``GumroadClient._call``, which allows only the
method + path pairs in ``ALLOWED``. Refunds, deleting or disabling
products, offer codes and anything about payouts are refused in code,
whatever calls it. The token is the owner's own access token (Settings ->
Advanced -> Applications), kept in ``secrets.toml`` ([gumroad]
access_token) and sent only in the Authorization header.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..db import now

API = "https://api.gumroad.com/v2"
PART_SIZE = 100 * 1024 * 1024   # Gumroad's presign part size (files_controller.rb)

_ID = r"[A-Za-z0-9_=+\-]+"
ALLOWED = [
    ("GET", re.compile(r"/user")),
    ("GET", re.compile(r"/categories")),
    ("GET", re.compile(r"/products")),
    ("GET", re.compile(rf"/products/{_ID}")),
    ("GET", re.compile(r"/sales")),
    ("POST", re.compile(r"/products")),
    ("PUT", re.compile(rf"/products/{_ID}")),
    ("PUT", re.compile(rf"/products/{_ID}/enable")),
    ("POST", re.compile(rf"/products/{_ID}/covers")),
    ("POST", re.compile(r"/files/presign")),
    ("POST", re.compile(r"/files/complete")),
]
# Amazon S3 addresses returned by /files/presign are the only other place bytes go.
S3_HOST_RE = re.compile(r"^[a-z0-9.\-]+\.amazonaws\.com$")


class GumroadError(RuntimeError):
    pass


class GumroadNeedsOwner(GumroadError):
    """Something only the owner can fix in Gumroad. ``needs``: sign_in (the
    access token) or decision (anything in the owner's Gumroad settings)."""

    def __init__(self, message: str, needs: str = "decision"):
        super().__init__(message)
        self.needs = needs


class GumroadBusy(GumroadError):
    """Gumroad is busy or having trouble. Try again later; nothing is wrong."""


def token(cfg) -> str:
    return str(cfg.secrets.get("gumroad", {}).get("access_token", "")).strip()


def allowed(method: str, path: str) -> bool:
    return any(m == method and rx.fullmatch(path) for m, rx in ALLOWED)


def _refusal(msg: str) -> GumroadError:
    """Gumroad's own words, sorted into "the owner must" and "it went wrong"."""
    if "payment method" in msg.lower() or "payout" in msg.lower():
        return GumroadNeedsOwner(
            "Gumroad won't publish until your account has a payout method. In Gumroad, open Settings -> "
            f"Payments and add one (YieldFlow never touches payout settings). Gumroad said: {msg}")
    return GumroadError(f"Gumroad said: {msg}")


class GumroadClient:
    def __init__(self, access_token: str, base: str = API, opener=None, timeout: float = 60, pause_s: float = 0, sleep=time.sleep):
        if not access_token:
            raise GumroadError("no Gumroad access token (secrets.toml [gumroad] access_token)")
        self.access_token = access_token
        self.base = base.rstrip("/")
        self.opener = opener or urllib.request.urlopen
        self.timeout = timeout
        self.pause_s, self.sleep, self._last = min(60.0, max(0.0, pause_s)), sleep, 0.0

    @classmethod
    def from_config(cls, cfg) -> "GumroadClient":
        from .distribution import limit

        return cls(token(cfg), pause_s=limit(cfg, "gumroad", "seconds_between_requests"))

    def _wait_turn(self) -> None:
        due = self._last + self.pause_s - time.monotonic()
        if self._last and due > 0:
            self.sleep(due)
        self._last = time.monotonic()

    # -- transport
    def _call(self, method: str, path: str, params=None) -> dict:
        if not allowed(method, path):
            raise GumroadError(f"YieldFlow does not call Gumroad's {method} {path}")
        url = self.base + path
        data = None
        if method == "GET":
            if params:
                url += "?" + urllib.parse.urlencode(params, doseq=True)
        else:
            data = urllib.parse.urlencode(params or [], doseq=True).encode()
        headers = {"Authorization": f"Bearer {self.access_token}", "User-Agent": "YieldFlow", "Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        self._wait_turn()
        try:
            with self.opener(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise GumroadNeedsOwner(
                    "Gumroad refused the access token. Make a new one in Gumroad: Settings -> Advanced -> "
                    "Applications, and paste it in the Control Center's Marketplaces tab.", needs="sign_in") from exc
            if exc.code == 429 or exc.code >= 500:
                raise GumroadBusy(f"Gumroad answered {exc.code} for {method} {path}") from exc
            raise GumroadError(f"Gumroad answered {exc.code} for {method} {path}") from exc
        except ValueError as exc:                     # an error page instead of data
            raise GumroadBusy(f"Gumroad's answer to {method} {path} made no sense") from exc
        if not body.get("success", False):
            raise _refusal(str(body.get("message", "request failed"))[:300])
        return body

    # -- reading
    def user(self) -> dict:
        return self._call("GET", "/user").get("user", {})

    def _pages(self, path: str, field: str, params: dict | None = None):
        """Every item of a list Gumroad hands out in pages (``next_page_key``)."""
        extra = {}
        while True:
            data = self._call("GET", path, {**(params or {}), **extra})
            yield from data.get(field, [])
            key = data.get("next_page_key")
            if not key:
                return
            extra = {"page_key": key}

    def products(self) -> list[dict]:
        return list(self._pages("/products", "products"))

    def product(self, product_id: str) -> dict:
        return self._call("GET", f"/products/{product_id}").get("product", {})

    def categories(self) -> set[str]:
        """Every category path a product may use."""
        return {str(c.get("path", "")) for c in self._call("GET", "/categories").get("categories", [])} - {""}

    def sales(self, after: str | None = None):
        """Yield every sale."""
        yield from self._pages("/sales", "sales", {"after": after} if after else None)

    # -- writing (only after the owner approved the product)
    @staticmethod
    def _fields(name=None, price_cents=None, description=None, tags=None, category=None, summary=None) -> list[tuple[str, str]]:
        """The listing fields that were given, in Gumroad's names."""
        given = [("name", name), ("price", price_cents), ("description", description), ("custom_summary", summary), ("category", category)]
        return [(k, str(v)) for k, v in given if v is not None] + [("tags[]", t) for t in tags or []]

    def create_draft(self, name: str, price_cents: int, description: str, tags: list[str], **more) -> dict:
        params = self._fields(name, price_cents, description, tags, **more) + [("draft", "true")]
        return self._call("POST", "/products", params).get("product", {})

    def update(self, product_id: str, **fields) -> dict:
        """Change a product's listing: name, price_cents, description, tags, category, summary."""
        return self._call("PUT", f"/products/{product_id}", self._fields(**fields)).get("product", {})

    def upload_file(self, path: Path) -> str:
        """presign -> PUT parts to S3 -> complete. Returns Gumroad's file_url."""
        size = path.stat().st_size
        pre = self._call("POST", "/files/presign", [("filename", path.name), ("file_size", str(size))])
        etags = []
        with path.open("rb") as fh:
            for part in sorted(pre["parts"], key=lambda p: int(p["part_number"])):
                target = urllib.parse.urlsplit(part["presigned_url"])
                if target.scheme != "https" or not S3_HOST_RE.match(target.hostname or ""):
                    raise GumroadError("Gumroad's upload address was not on Amazon S3; YieldFlow stopped")
                chunk = fh.read(PART_SIZE)
                req = urllib.request.Request(part["presigned_url"], data=chunk, method="PUT",
                                             headers={"Content-Type": "application/octet-stream"})
                with self.opener(req, timeout=max(self.timeout, 300)) as resp:
                    etag = resp.headers.get("ETag")
                if not etag:
                    raise GumroadError(f"no ETag returned for part {part['part_number']} of {path.name}")
                etags.append((int(part["part_number"]), etag))
        params = [("upload_id", pre["upload_id"]), ("key", pre["key"])]
        for n, etag in etags:
            params += [("parts[][part_number]", str(n)), ("parts[][etag]", etag)]
        return self._call("POST", "/files/complete", params)["file_url"]

    def set_files(self, product_id: str, files: list[tuple[str, str]]) -> dict:
        """Attach files [(file_url, display_name)]. Replaces the product's whole file list."""
        params = []
        for url, name in files:
            params += [("files[][url]", url), ("files[][display_name]", name)]
        return self._call("PUT", f"/products/{product_id}", params).get("product", {})

    def add_cover(self, product_id: str, image_url: str) -> dict:
        return self._call("POST", f"/products/{product_id}/covers", [("url", image_url)])

    def enable(self, product_id: str) -> dict:
        body = self._call("PUT", f"/products/{product_id}/enable")
        p = body.get("product", {})
        if body.get("warning") and not is_live(p):     # a refusal that calls itself a success
            raise _refusal(str(body["warning"])[:300])
        return p


def description_html(text: str) -> str:
    """Plain listing text -> simple, escaped HTML (paragraphs and bullet lists)."""
    out, items = [], []
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("- "):
            items.append(f"<li>{html.escape(line[2:])}</li>")
            continue
        if items:
            out.append("<ul>" + "".join(items) + "</ul>")
            items = []
        if line:
            out.append(f"<p>{html.escape(line)}</p>")
    if items:
        out.append("<ul>" + "".join(items) + "</ul>")
    return "".join(out)


def plain_text(markup: str) -> str:
    """The reverse of ``description_html``, for a description written on Gumroad."""
    text = re.sub(r"\s+", " ", markup or "")
    text = re.sub(r"<li[^>]*>\s*", "\n- ", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(?:p|h[1-6]|ul|ol|div)>", "\n\n", text, flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = [line.strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def listing_fields(product: dict) -> dict:
    """What a product says on Gumroad now, in the catalogue's terms. Only what Gumroad sent."""
    out = {"title": product.get("name"), "description": plain_text(product.get("description") or ""), "summary": product.get("custom_summary"),
           "tags": product.get("tags"), "category": product.get("category")}
    if isinstance(out["category"], dict):
        out["category"] = out["category"].get("path")
    if product.get("price") is not None:
        out["price"] = int(product["price"]) / 100
    return {k: v for k, v in out.items() if v not in (None, "", [])}


def _norm(name: str) -> str:
    return " ".join(str(name).split()).casefold()


def find_products(products: list[dict], title: str) -> list[dict]:
    """Products on Gumroad whose name is exactly this title (spacing and case ignored)."""
    want = _norm(title)
    return [p for p in products if not p.get("deleted") and _norm(p.get("name", "")) == want]


def has_cover(product: dict) -> bool:
    """Whether Gumroad already shows a picture for it (``covers`` in newer answers, ``preview_url`` in older ones)."""
    return bool(product.get("covers") or product.get("preview_url"))


def is_live(product: dict) -> bool:
    return bool(product.get("published")) and not product.get("deleted")


def _count(value) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 1


def _affiliate_share(s: dict) -> int | None:
    """What goes to an affiliate who brought the buyer, in cents: 0 without one, None if Gumroad's amount can't be read."""
    a = s.get("affiliate")
    if not a:
        return 0
    m = re.fullmatch(r"\$?([\d,]+(?:\.\d{1,2})?)", str(a.get("amount") or "").strip()) if isinstance(a, dict) else None
    return round(float(m.group(1).replace(",", "")) * 100) if m else None


def sale_row(s: dict, product_map: dict[str, str]) -> dict:
    """Map one Gumroad sale to a marketplace_sales row. Drops buyer and affiliate details.

    ``affiliate``, ``discover_fee_charged`` and ``amount_refundable_in_currency``
    are in Gumroad's public source code (app/models/purchase.rb) but, like
    ``quantity``, not in any documentation we could read. So they are used only
    when Gumroad sends them, and the row says so when something is missing."""
    gross, note, refunded = int(s.get("price") or 0), None, 0
    fee, share = int(s["gumroad_fee"]) if s.get("gumroad_fee") is not None else None, _affiliate_share(s)
    if share is None:
        note = "An affiliate brought this buyer and Gumroad didn't say how much they get, so the net amount is too high."
    elif fee is not None:
        fee += share
    if (s.get("chargedback") or s.get("disputed")) and not s.get("dispute_won"):
        status = "disputed"
    elif s.get("refunded"):
        status, refunded = "refunded", gross
    elif s.get("partially_refunded"):
        status = "partially_refunded"
        try:
            refunded = min(gross, max(0, gross - round(float(s["amount_refundable_in_currency"]) * 100)))
        except (KeyError, TypeError, ValueError):
            note = "Gumroad says part of this was refunded but not how much, so the net amount is too high."
    else:
        status = "completed"
    symbol = s.get("currency_symbol") or "$"
    discover = s.get("discover_fee_charged")
    return {
        "channel": "gumroad",
        "external_id": str(s["id"]),
        "product_id": product_map.get(str(s.get("product_id"))),
        "external_product_id": str(s.get("product_id")),
        "gross_cents": gross,
        "currency": "USD" if symbol in ("$", "US$") else f"({symbol})",
        "fee_cents": fee,
        "refunded_cents": refunded,
        "status": status,
        "created_at": s.get("created_at") or now(),
        "units": _count(s.get("quantity")),
        "discover": None if discover is None else int(bool(discover)),
        "note": note,
    }


def sync_sales(conn, client: GumroadClient) -> int:
    """Copy Gumroad sales of YieldFlow's listings into marketplace_sales."""
    product_map = {r["external_key"]: r["product_id"] for r in conn.execute(
        "SELECT product_id, external_key FROM listings WHERE marketplace = 'gumroad' AND external_key IS NOT NULL")}
    if not product_map:
        return 0
    t, n = now(), 0
    with conn:
        for s in client.sales():
            if str(s.get("product_id")) not in product_map:
                continue  # the owner's other Gumroad products are none of YieldFlow's business
            r = sale_row(s, product_map)
            conn.execute(
                """INSERT INTO marketplace_sales (channel, external_id, product_id, external_product_id, gross_cents, currency,
                   fee_cents, refunded_cents, status, env, created_at, synced_at, units, source, discover, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'live', ?, ?, ?, 'api', ?, ?)
                   ON CONFLICT (channel, external_id) DO UPDATE SET status = excluded.status,
                   refunded_cents = MAX(excluded.refunded_cents, CASE WHEN excluded.note IS NULL THEN 0 ELSE refunded_cents END),
                   fee_cents = COALESCE(excluded.fee_cents, fee_cents), units = excluded.units, source = 'api',
                   discover = COALESCE(excluded.discover, discover), note = excluded.note, synced_at = excluded.synced_at""",
                (r["channel"], r["external_id"], r["product_id"], r["external_product_id"], r["gross_cents"], r["currency"],
                 r["fee_cents"], r["refunded_cents"], r["status"], r["created_at"], t, r["units"], r["discover"], r["note"]),
            )
            n += 1
    return n
