"""YieldFlow's own store: publishing, price updates and sales reporting.

The store itself runs on Cloudflare (``storeworker/``), not on the laptop. This
module talks to its owner-only admin API over HTTPS with a token kept in
``secrets.toml``. Publishing here is fully automatic, unlike Payhip, whose
public API cannot create products (checked 2026-12-16).

Sales figures come only from the store's ledger, which records what PayPal
and Payhip reported. Sandbox (test money) sales are never counted as earnings.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import __version__
from .config import Config
from .db import log_event, now

STATE_FILE = "store-state.json"


class StoreError(RuntimeError):
    pass


def load_state(cfg: Config) -> dict:
    p = cfg.home / STATE_FILE
    return json.loads(p.read_text()) if p.exists() else {}


def save_state(cfg: Config, state: dict) -> None:
    p = cfg.home / STATE_FILE
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True))
    tmp.replace(p)


def admin_token(cfg: Config) -> str:
    return str(cfg.secrets.get("store", {}).get("admin_token", ""))


def ready(cfg: Config) -> bool:
    """True once `yieldflow store setup` has created the store."""
    return bool(cfg.store_url and admin_token(cfg) and load_state(cfg).get("deployed"))


@dataclass
class StoreClient:
    base_url: str
    token: str
    timeout: float = 60
    opener: object = None

    @classmethod
    def from_config(cls, cfg: Config) -> "StoreClient":
        if not cfg.store_url or not admin_token(cfg):
            raise StoreError("Your store is not set up yet. Run `yieldflow store setup` (see SETUP_CHECKLIST.md).")
        return cls(cfg.store_url, admin_token(cfg))

    def _request(self, method: str, path: str, body: bytes | None = None, content_type: str = "application/json") -> dict:
        req = urllib.request.Request(
            self.base_url.rstrip("/") + path,
            data=body,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": content_type,
                "User-Agent": f"YieldFlow/{__version__} store-admin",
            },
        )
        opener = self.opener or urllib.request.urlopen
        try:
            with opener(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:500]
            raise StoreError(f"store {method} {path}: HTTP {exc.code} {detail}") from exc
        except urllib.error.URLError as exc:
            raise StoreError(f"store unreachable: {exc.reason}") from exc

    def health(self) -> dict:
        return self._request("GET", "/api/admin/health")

    def put_file(self, product_id: str, name: str, data: bytes) -> dict:
        ctype = "application/zip" if name.endswith(".zip") else "application/pdf"
        return self._request("PUT", f"/api/admin/files/{product_id}/{name}", data, ctype)

    def put_product(self, product_id: str, payload: dict) -> dict:
        return self._request("PUT", f"/api/admin/products/{product_id}", json.dumps(payload).encode())

    def sales(self, after_id: int = 0) -> list[dict]:
        return self._request("GET", f"/api/admin/sales?after_id={after_id}&limit=500").get("sales", [])

    def sale_events(self, after_id: int = 0) -> list[dict]:
        return self._request("GET", f"/api/admin/sale-events?after_id={after_id}").get("events", [])


# ------------------------------------------------------------------ publishing

def _product_files(cfg: Config, pid: str) -> list[tuple[str, str, Path]]:
    d = cfg.work_dir / pid
    files = [
        (f"{pid}-us-letter.pdf", "US Letter PDF", d / f"{pid}-us-letter.pdf"),
        (f"{pid}-a4.pdf", "A4 PDF", d / f"{pid}-a4.pdf"),
    ]
    planner = d / f"{pid}-planner-us-letter.pdf"
    if planner.exists():  # products made before planners existed have none
        files += [(planner.name, "Write-in planner, US Letter PDF", planner),
                  (f"{pid}-planner-a4.pdf", "Write-in planner, A4 PDF", d / f"{pid}-planner-a4.pdf")]
    bundle = d / f"{pid}-editable-bundle.zip"
    if bundle.exists():  # products made before editable formats existed have none
        files.append((bundle.name, "Editable Word, Excel and CSV (ZIP)", bundle))
    return files


def _files_hash(files: list[tuple[str, str, Path]]) -> str:
    h = hashlib.sha256()
    for name, _, path in files:
        h.update(name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()


def _payload(cfg: Config, row: sqlite3.Row, files) -> dict:
    content = json.loads(row["content_json"])
    return {
        "title": content["title"],
        "price": f"{row['price']:.2f}",
        "currency": cfg.currency,
        "active": True,
        "files": [{"name": n, "label": label} for n, label, _ in files],
        "payhip_key": row["payhip_key"],
        "payhip_url": row["payhip_url"],
    }


def push_product(conn: sqlite3.Connection, cfg: Config, pid: str, client: StoreClient) -> str:
    """Upload files (only if changed) and the current title/price. Idempotent."""
    row = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
    if row is None:
        raise KeyError(f"no product {pid!r}")
    if row["stage"] not in ("awaiting_publish", "published"):
        raise ValueError(f"{pid} is at stage {row['stage']!r}; only QA-passed products can be published")
    files = _product_files(cfg, pid)
    for _, _, path in files:
        if not path.exists():
            raise StoreError(f"missing file {path}; run `yieldflow retry {pid} --regenerate`")
    fhash = _files_hash(files)
    if fhash != row["store_files_hash"]:
        for name, _, path in files:
            client.put_file(pid, name, path.read_bytes())
    payload = _payload(cfg, row, files)
    signature = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    if signature != row["store_synced"] or fhash != row["store_files_hash"]:
        client.put_product(pid, payload)
    first = row["store_published_at"] is None
    with conn:
        conn.execute(
            "UPDATE products SET stage = 'published', store_published_at = COALESCE(store_published_at, ?), store_files_hash = ?, store_synced = ?, updated_at = ? WHERE id = ?",
            (now(), fhash, signature, now(), pid),
        )
        log_event(conn, pid, "store:published" if first else "store:synced", f"{payload['price']} {payload['currency']}")
    return "published" if first else "synced"


def sync_products(conn: sqlite3.Connection, cfg: Config, client: StoreClient, include_pending: bool) -> dict:
    """Push price/title changes for products already in the store; optionally
    publish products waiting in the queue (the owner's auto_publish switch)."""
    out = {"published": [], "synced": [], "errors": {}}
    sql = "SELECT id FROM products WHERE store_published_at IS NOT NULL"
    if include_pending:
        sql += " OR stage = 'awaiting_publish'"
    for r in conn.execute(sql + " ORDER BY id").fetchall():
        try:
            result = push_product(conn, cfg, r["id"], client)
            out[result].append(r["id"])
        except Exception as exc:  # one bad product never blocks the rest
            out["errors"][r["id"]] = str(exc)[:300]
            with conn:
                log_event(conn, r["id"], "store:error", str(exc)[:500])
    return out


# ------------------------------------------------------------------ sales

def sync_sales(conn: sqlite3.Connection, client: StoreClient) -> int:
    """Copy the store's ledger to the local database. Returns rows synced."""
    n, after = 0, 0
    t = now()
    while True:
        rows = client.sales(after)
        if not rows:
            break
        with conn:
            for s in rows:
                conn.execute(
                    """INSERT INTO sales (store_sale_id, channel, external_id, order_id, product_id, gross_cents, currency, fee_cents, net_cents,
                       refunded_cents, status, buyer_country, env, created_at, updated_at, synced_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT (store_sale_id) DO UPDATE SET status = excluded.status, refunded_cents = excluded.refunded_cents,
                       fee_cents = excluded.fee_cents, net_cents = excluded.net_cents, updated_at = excluded.updated_at, synced_at = excluded.synced_at""",
                    (s["id"], s["channel"], s["external_id"], s.get("order_id"), s.get("product_id"), s["gross_cents"], s["currency"],
                     s.get("fee_cents"), s.get("net_cents"), s.get("refunded_cents", 0), s["status"], s.get("buyer_country"), s["env"],
                     s["created_at"], s["updated_at"], t),
                )
        n += len(rows)
        after = rows[-1]["id"]
        if len(rows) < 500:
            break
    last = conn.execute("SELECT COALESCE(MAX(store_event_id), 0) m FROM sale_events").fetchone()["m"]
    events = client.sale_events(last)
    with conn:
        for e in events:
            conn.execute(
                "INSERT OR IGNORE INTO sale_events (store_event_id, store_sale_id, kind, detail, at) VALUES (?, ?, ?, ?, ?)",
                (e["id"], e.get("sale_id"), e["kind"], e.get("detail"), e["at"]),
            )
    return n


def report(conn: sqlite3.Connection, env: str = "live") -> dict:
    """Totals in cents, for the monitor and the operations page. They come from
    the one sales ledger (finance.py), so every screen shows the same figures."""
    from . import finance

    rows = finance.ledger(conn, env)
    by_ccy: dict[str, dict] = {}
    products: dict[str, dict] = {}
    count = 0
    for r in rows:
        if r["status"] in finance.NOT_COUNTED:
            continue
        count += 1
        t = by_ccy.setdefault(r["currency"], {"sales": 0, "units": 0, "gross": 0, "fees": 0, "fees_unknown": 0, "refunded": 0, "held": 0, "net": 0})
        t["sales"] += 1
        t["units"] += r["units"]
        t["gross"] += r["gross"]
        t["refunded"] += r["refunded"]
        t["fees"] += r["kept_fee"]
        t["fees_unknown"] += 1 if r["fee"] is None and r["royalty"] is None else 0
        t["held"] += r["held"]
        t["net"] += r["net"]
        p = products.setdefault(r["product_id"] or "(unknown)", {"sales": 0, "refunds": 0})
        p["sales"] += r["units"]
        p["refunds"] += 1 if r["status"] in ("refunded", "reversed") else 0
    attention = [{"store_sale_id": int(r["ref"].split(":")[1]) if r["ref"].startswith("sales:") else None, "channel": r["marketplace"],
                  "external_id": r["external_id"], "product_id": r["product_id"], "status": r["status"]}
                 for r in rows if r["status"] in finance.ATTENTION]
    return {"env": env, "currencies": by_ccy, "products": products, "attention": attention, "count": count}


def test_sales(conn: sqlite3.Connection, limit: int = 5) -> list[dict]:
    """The latest PayPal sandbox purchases. Test money: never part of earnings."""
    rows = conn.execute(
        "SELECT s.*, json_extract(p.content_json, '$.title') AS title FROM sales s LEFT JOIN products p ON p.id = s.product_id"
        " WHERE s.env = 'sandbox' ORDER BY s.created_at DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        when = datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")).astimezone()
        out.append({"title": r["title"] or r["product_id"] or "(unknown)", "amount": f"{r['gross_cents'] / 100:,.2f} {r['currency']}",
                    "at": when.strftime("%d %b %Y, %H:%M"), "status": r["status"]})
    return out


def test_sale_text(t: dict) -> str:
    return f"{t['amount']}  {t['title']}  {t['at']}  ({t['status']})"


def format_report(rep: dict) -> str:
    money = lambda c: f"{c / 100:,.2f}"  # noqa: E731
    lines = []
    label = "REAL sales" if rep["env"] == "live" else "TEST sales (PayPal sandbox, not real money)"
    lines.append(f"{label}: {rep['count']}")
    if not rep["count"]:
        lines.append("  no data yet")
    for ccy, t in rep["currencies"].items():
        lines.append(
            f"  {ccy}: gross {money(t['gross'])}, fees {money(t['fees'])}"
            + (f" (+ unknown fees on {t['fees_unknown']} sales)" if t["fees_unknown"] else "")
            + f", refunded {money(t['refunded'])}" + (f", in dispute {money(t['held'])}" if t["held"] else "") + f", net {money(t['net'])}"
        )
    for pid, p in sorted(rep["products"].items(), key=lambda kv: -kv[1]["sales"]):
        lines.append(f"  {pid}: {p['sales']} sold, {p['refunds']} refunded")
    if rep["attention"]:
        lines.append("Needs your attention:")
        for a in rep["attention"]:
            ref = f"sale {a['store_sale_id']} " if a["store_sale_id"] is not None else ""
            lines.append(f"  {ref}({a['channel']} {a['external_id']}): {a['status']}")
    return "\n".join(lines)
