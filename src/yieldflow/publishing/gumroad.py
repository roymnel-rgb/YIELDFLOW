"""Gumroad through its official API only (api.gumroad.com/v2).

What Gumroad's API can and cannot do (checked 2026-12-19):

- It **cannot create products**: ``POST /v2/products`` is documented as "not
  currently implemented" and returns 404 ("Please create products through the
  Gumroad dashboard").
- It **can** list your products (name, published flag, short_url), list your
  sales (price and Gumroad's fee in cents, refunded/chargeback flags) and
  enable/disable products.

Why YieldFlow does not fill in Gumroad's dashboard with a browser robot:
Gumroad's Terms of Service (gumroad.com/terms, last updated 15 Dec 2026),
section 14, forbid using "manual or automated software or other means to
access, 'scrape,' 'crawl' or 'spider' any pages contained in the Services",
and (e) forbids automated downloading of data from its pages. Driving the
dashboard with Playwright is automated access to those pages, so it would
risk the owner's account. CLAUDE.md: never automate what a platform's terms
forbid.

So the split is:

1. YieldFlow writes ``PUBLISH-ON-GUMROAD.md`` in the product's listing-queue
   folder (title, price, description, files, cover) and the listing waits
   for the owner (about 3 minutes in Gumroad's "New product" screen).
2. On every publish run YieldFlow asks the API for the owner's products. As
   soon as a published product with exactly that name exists, the listing is
   recorded with its Gumroad link: no link to paste. Two products with the
   same name are never guessed between: the owner is asked.
3. Verification uses the API (the product is published and not deleted),
   not a page download.
4. Sales are copied from ``GET /v2/sales`` into ``marketplace_sales``. Buyer
   names and emails are dropped before anything is stored.

The token is the owner's own "access token" from Gumroad's Settings ->
Advanced -> Applications, kept in ``secrets.toml`` ([gumroad]
access_token). YieldFlow never calls payout, refund or settings endpoints.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from ..db import now

API = "https://api.gumroad.com/v2"
NEW_PRODUCT_URL = "https://gumroad.com/products/new"

# The only API paths YieldFlow may call, and only with GET. Everything else
# (refunds, offer codes, payouts, deleting or disabling products) is refused
# here, whatever calls it.
ALLOWED_PATHS = ("/products", "/sales", "/user")


class GumroadError(RuntimeError):
    pass


def token(cfg) -> str:
    return str(cfg.secrets.get("gumroad", {}).get("access_token", "")).strip()


class GumroadClient:
    def __init__(self, access_token: str, base: str = API, opener=None, timeout: float = 30):
        if not access_token:
            raise GumroadError("no Gumroad access token (secrets.toml [gumroad] access_token)")
        self.access_token = access_token
        self.base = base.rstrip("/")
        self.opener = opener or urllib.request.urlopen
        self.timeout = timeout

    @classmethod
    def from_config(cls, cfg) -> "GumroadClient":
        return cls(token(cfg))

    def _get(self, path: str, params: dict | None = None) -> dict:
        if path not in ALLOWED_PATHS:
            raise GumroadError(f"YieldFlow does not call Gumroad's {path}")
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={
            "Authorization": f"Bearer {self.access_token}", "User-Agent": "YieldFlow", "Accept": "application/json"})
        try:
            with self.opener(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise GumroadError("Gumroad refused the access token. Make a new one in Gumroad: Settings -> Advanced -> "
                                   "Applications, and put it in secrets.toml under [gumroad].") from exc
            raise GumroadError(f"Gumroad answered {exc.code} for {path}") from exc
        if not data.get("success", False):
            raise GumroadError(f"Gumroad said: {str(data.get('message', 'request failed'))[:200]}")
        return data

    def user(self) -> dict:
        return self._get("/user").get("user", {})

    def products(self) -> list[dict]:
        return self._get("/products").get("products", [])

    def sales(self, after: str | None = None):
        """Yield every sale (newest first, as Gumroad pages them)."""
        params = {"after": after} if after else {}
        while True:
            data = self._get("/sales", params)
            yield from data.get("sales", [])
            key = data.get("next_page_key")
            if not key:
                return
            params = {**({"after": after} if after else {}), "page_key": key}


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
        status = "partially_refunded"  # Gumroad's sale object has no refunded amount: counted, flagged in docs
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
