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
- ``PUT /v2/products/:id/enable``: publish. Gumroad refuses this until the
  account has a payout method, which only the owner can add.
- ``GET /v2/products`` and ``GET /v2/sales``: list products and sales.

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
    ("GET", re.compile(r"/products")),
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
    """Something only the owner can fix in Gumroad (token, payout method)."""


def token(cfg) -> str:
    return str(cfg.secrets.get("gumroad", {}).get("access_token", "")).strip()


def allowed(method: str, path: str) -> bool:
    return any(m == method and rx.fullmatch(path) for m, rx in ALLOWED)


class GumroadClient:
    def __init__(self, access_token: str, base: str = API, opener=None, timeout: float = 60):
        if not access_token:
            raise GumroadError("no Gumroad access token (secrets.toml [gumroad] access_token)")
        self.access_token = access_token
        self.base = base.rstrip("/")
        self.opener = opener or urllib.request.urlopen
        self.timeout = timeout

    @classmethod
    def from_config(cls, cfg) -> "GumroadClient":
        return cls(token(cfg))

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
        try:
            with self.opener(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise GumroadNeedsOwner(
                    "Gumroad refused the access token. Make a new one in Gumroad: Settings -> Advanced -> "
                    "Applications, and put it in secrets.toml under [gumroad].") from exc
            raise GumroadError(f"Gumroad answered {exc.code} for {method} {path}") from exc
        if not body.get("success", False):
            msg = str(body.get("message", "request failed"))[:300]
            if "payment method" in msg.lower() or "payout" in msg.lower():
                raise GumroadNeedsOwner(
                    "Gumroad won't publish until your account has a payout method. In Gumroad, open Settings -> "
                    f"Payments and add one (YieldFlow never touches payout settings). Gumroad said: {msg}")
            raise GumroadError(f"Gumroad said: {msg}")
        return body

    # -- reading
    def user(self) -> dict:
        return self._call("GET", "/user").get("user", {})

    def products(self) -> list[dict]:
        return self._call("GET", "/products").get("products", [])

    def sales(self, after: str | None = None):
        """Yield every sale (Gumroad pages them with page_key)."""
        params = {"after": after} if after else {}
        while True:
            data = self._call("GET", "/sales", params)
            yield from data.get("sales", [])
            key = data.get("next_page_key")
            if not key:
                return
            params = {**({"after": after} if after else {}), "page_key": key}

    # -- writing (only after the owner approved the product)
    def create_draft(self, name: str, price_cents: int, description: str, tags: list[str]) -> dict:
        params = [("name", name), ("price", str(price_cents)), ("description", description), ("draft", "true")]
        params += [("tags[]", t) for t in tags]
        return self._call("POST", "/products", params).get("product", {})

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
        return self._call("PUT", f"/products/{product_id}/enable").get("product", {})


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


def _norm(name: str) -> str:
    return " ".join(str(name).split()).casefold()


def find_products(products: list[dict], title: str) -> list[dict]:
    """Products on Gumroad whose name is exactly this title (spacing and case ignored)."""
    want = _norm(title)
    return [p for p in products if not p.get("deleted") and _norm(p.get("name", "")) == want]


def is_live(product: dict) -> bool:
    return bool(product.get("published")) and not product.get("deleted")


def sale_row(s: dict, product_map: dict[str, str]) -> dict:
    """Map one Gumroad sale to a marketplace_sales row. Drops buyer details."""
    gross = int(s.get("price") or 0)
    if s.get("chargedback"):
        status = "disputed"
    elif s.get("refunded"):
        status = "refunded"
    elif s.get("partially_refunded"):
        status = "partially_refunded"  # Gumroad's sale object has no refunded amount
    else:
        status = "completed"
    symbol = s.get("currency_symbol") or "$"
    return {
        "channel": "gumroad",
        "external_id": str(s["id"]),
        "product_id": product_map.get(str(s.get("product_id"))),
        "external_product_id": str(s.get("product_id")),
        "gross_cents": gross,
        "currency": "USD" if symbol in ("$", "US$") else f"({symbol})",
        "fee_cents": int(s["gumroad_fee"]) if s.get("gumroad_fee") is not None else None,
        "refunded_cents": gross if status == "refunded" else 0,
        "status": status,
        "created_at": s.get("created_at") or now(),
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
                   fee_cents, refunded_cents, status, env, created_at, synced_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'live', ?, ?)
                   ON CONFLICT (channel, external_id) DO UPDATE SET status = excluded.status,
                   refunded_cents = excluded.refunded_cents, fee_cents = excluded.fee_cents, synced_at = excluded.synced_at""",
                (r["channel"], r["external_id"], r["product_id"], r["external_product_id"], r["gross_cents"], r["currency"],
                 r["fee_cents"], r["refunded_cents"], r["status"], r["created_at"], t),
            )
            n += 1
    return n
