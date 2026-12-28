"""One ledger for every marketplace: what was sold, what was kept, what is left.

Every figure comes from a marketplace's own record. Each row says how it got
here, and the reports repeat it, so an imported file is never presented as
live data:

- ``automatic``: read from an official API or webhook (own store, Gumroad,
  Payhip's webhook);
- ``imported``: read from a report the owner downloaded (sales_import.py).

Words used, always in this order, because they are not the same thing:

    gross revenue      what buyers paid (before anything is taken off)
    - refunds
    - marketplace fees as the marketplace reported them
    = net revenue      what the marketplaces owe or paid you
    - fees nobody reported, estimated from published rates
    - costs you entered yourself
    = estimated profit before tax

For books, Amazon and Google report a royalty instead of a fee. That royalty
is the net revenue, and the difference from what buyers paid is shown as the
marketplace's share. Sandbox (test money) sales never appear here. Amounts in
different currencies are never added together: YieldFlow has no exchange rate
it could honestly use.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from . import sell
from .config import Config
from .plain import hint
from .publishing import fees

# Where each marketplace's figures come from.
AUTOMATIC, IMPORTED = "automatic", "imported"
LOST = ("refunded", "reversed", "denied")          # nothing was earned
ATTENTION = ("disputed", "mismatch", "pending")
NOT_COUNTED = ("pending", "denied", "mismatch")    # no money has really arrived
SLOW_AFTER_DAYS = 30                               # live this long without a sale = "no sales yet"


def _lost(r: dict) -> bool:
    return r["status"] in LOST or (r["refunded"] >= r["gross"] > 0)


def _split(r: dict) -> tuple[int, int, int]:
    """(fee, held, net) of one row, from reported figures only, so that
    gross - refunded - fee - held = net on every line and in every total."""
    left = r["gross"] - r["refunded"]
    if r["royalty"] is not None:                  # books: the marketplace's share is what's left over
        return left - r["royalty"], 0, r["royalty"]
    fee = r["fee"] or 0
    if _lost(r) and r["marketplace"] != "store":  # the marketplace gives its fee back; PayPal keeps its own
        fee = 0
    if r["status"] == "disputed":                 # may still be taken back, so it isn't counted as earned
        return fee, left - fee, 0
    return fee, 0, left - fee


def _unreported(cfg: Config, r: dict) -> int:
    """Fees that were charged but that nobody reported on this sale (estimate, cents)."""
    if r["royalty"] is not None or r["marketplace"] == "store" and r["fee"] is not None:
        return 0
    paypal = round(r["gross"] * cfg.paypal_fee_percent / 100 + cfg.paypal_fixed_fee * 100)
    if _lost(r):                                  # a refund doesn't bring the payment fee back
        if r["marketplace"] == "gumroad":
            return round(r["gross"] * fees.CARD_PERCENT / 100 + fees.CARD_FIXED * 100)
        return paypal
    if r["fee"] is None:
        guess = fees.net_per_sale(cfg, r["marketplace"], r["gross"] / 100)
        return max(0, r["gross"] - round(guess * 100)) if guess is not None else 0
    if r["marketplace"] == "payhip" and r["source"] == AUTOMATIC:
        return paypal                             # Payhip's webhook gives its own fee, not PayPal's
    return 0


def ledger(conn: sqlite3.Connection, env: str = "live") -> list[dict]:
    """Every recorded sale, newest first, one shape for all marketplaces."""
    out, by_ref = [], {}
    for r in conn.execute("SELECT * FROM sales WHERE env = ?", (env,)):
        row = {"marketplace": "store" if r["channel"] == "paypal" else r["channel"], "ref": f"sales:{r['store_sale_id']}",
               "external_id": r["external_id"], "product_id": r["product_id"], "title": None, "units": 1, "gross": r["gross_cents"],
               "fee": r["fee_cents"], "refunded": r["refunded_cents"], "royalty": None, "currency": r["currency"], "status": r["status"],
               "at": r["created_at"], "source": AUTOMATIC, "import_id": None, "discover": None, "note": None, "seen_at": r["synced_at"]}
        by_ref[row["ref"]] = row
        out.append(row)
    for r in conn.execute("SELECT * FROM marketplace_sales WHERE env = ?", (env,)):
        row = {"marketplace": r["channel"], "ref": f"{r['channel']}:{r['external_id']}", "external_id": r["external_id"],
               "product_id": r["product_id"], "title": r["title"], "units": r["units"], "gross": r["gross_cents"], "fee": r["fee_cents"],
               "refunded": r["refunded_cents"], "royalty": r["royalty_cents"], "currency": r["currency"], "status": r["status"],
               "at": r["created_at"], "source": IMPORTED if r["source"] == "import" else AUTOMATIC, "import_id": r["import_id"],
               "discover": r["discover"], "note": r["note"], "seen_at": r["synced_at"]}
        twin = by_ref.get(r["replaces"] or "")
        if twin is not None:
            # The same Payhip sale by webhook and in the export: one row, with the
            # export's complete fees and whichever refund is larger.
            twin.update(fee=row["fee"], refunded=max(twin["refunded"], row["refunded"]), import_id=row["import_id"], source=IMPORTED,
                        product_id=twin["product_id"] or row["product_id"], title=row["title"])
            if row["status"] in LOST or row["status"] == "partially_refunded":
                twin["status"] = row["status"]
            continue
        out.append(row)
    for row in out:
        row["kept_fee"], row["held"], row["net"] = (0, 0, 0) if row["status"] in NOT_COUNTED else _split(row)
    return sorted(out, key=lambda x: str(x["at"]), reverse=True)


def _blank() -> dict:
    return {"sales": 0, "units": 0, "gross": 0, "refunded": 0, "refunds": 0, "fees": 0, "fees_unknown": 0, "held": 0, "net": 0,
            "royalties": 0, "estimated_fees": 0}


def _add(t: dict, r: dict, cfg: Config | None) -> None:
    if r["status"] in NOT_COUNTED:
        return
    t["sales"] += 1
    t["units"] += r["units"]
    t["gross"] += r["gross"]
    t["refunded"] += r["refunded"]
    t["refunds"] += 1 if r["refunded"] or r["status"] in ("refunded", "partially_refunded", "reversed") else 0
    t["net"] += r["net"]
    t["held"] += r["held"]
    t["fees"] += r["kept_fee"]
    t["royalties"] += r["royalty"] or 0
    t["fees_unknown"] += 1 if r["royalty"] is None and r["fee"] is None else 0
    if cfg is not None:
        t["estimated_fees"] += _unreported(cfg, r)


def _months(rows: list[dict], n: int = 12, today: datetime | None = None) -> list[dict]:
    """The last ``n`` calendar months, including empty ones."""
    today = today or datetime.now(timezone.utc)
    keys, y, m = [], today.year, today.month
    for _ in range(n):
        keys.append(f"{y:04d}-{m:02d}")
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    out = {k: {"month": k, "units": 0, "net": defaultdict(int)} for k in reversed(keys)}
    for r in rows:
        k = str(r["at"])[:7]
        if k in out and r["status"] not in NOT_COUNTED:
            out[k]["units"] += r["units"]
            out[k]["net"][r["currency"]] += r["net"]
    return [{**v, "net": dict(v["net"])} for v in out.values()]


def fetch(conn: sqlite3.Connection, cfg: Config, gumroad_client=None) -> tuple[list[str], list[str]]:
    """Ask every marketplace that lets software read sales, now. Returns what
    came in and what went wrong, one line for each marketplace."""
    from . import store
    from .db import now
    from .publishing import gumroad

    came, wrong = [], []

    def ask(mp: str, name: str, call) -> None:
        try:
            n = call()
        except (store.StoreError, gumroad.GumroadError, OSError) as exc:
            wrong.append(f"{name}: {(hint(str(exc)) or str(exc)).rstrip('.')}")
            return
        with conn:
            sell.put(conn, f"fetched:{mp}", now())
        came.append(f"{name}: {n} transaction(s) read")

    if store.ready(cfg):
        ask("store", "Your own store", lambda: store.sync_sales(conn, store.StoreClient.from_config(cfg)))
    if gumroad.token(cfg):
        client = gumroad_client(gumroad.token(cfg)) if gumroad_client else gumroad.GumroadClient.from_config(cfg)
        ask("gumroad", "Gumroad", lambda: gumroad.sync_sales(conn, client))
    return came, wrong


def freshness(conn: sqlite3.Connection, cfg: Config) -> dict[str, dict]:
    """For each marketplace: where its figures come from and how old they are."""
    from . import store
    from .publishing import distribution, gumroad

    out = {}
    imports = {r["marketplace"]: r for r in conn.execute(
        "SELECT * FROM sales_imports WHERE id IN (SELECT MAX(id) FROM sales_imports GROUP BY marketplace)")}
    done = {r["kind"]: r["t"] for r in conn.execute(
        "SELECT kind, MAX(finished_at) t FROM jobs WHERE state = 'done' AND kind IN ('store_sync', 'gumroad_sales') GROUP BY kind")}
    last = {"store": max(done.get("store_sync") or "", sell.get(conn, "fetched:store") or "") or None,
            "gumroad": max(done.get("gumroad_sales") or "", sell.get(conn, "fetched:gumroad") or "") or None}
    store_ready = store.ready(cfg)
    for mp in distribution.NAMES:
        how, at = None, None
        if mp == "gumroad" and gumroad.token(cfg):
            how, at = "automatic", last["gumroad"]
        elif mp == "store" and store_ready:
            how, at = "automatic", last["store"]
        elif mp == "payhip" and store_ready and cfg.secrets.get("payhip", {}).get("api_key"):
            how, at = "automatic", last["store"]     # its webhooks arrive at the own store
        imp = imports.get(mp)
        out[mp] = {"how": how, "at": at, "import": dict(imp) if imp else None}
    return out


def report(conn: sqlite3.Connection, cfg: Config, today: datetime | None = None) -> dict:
    """The unified sales report. Amounts in cents."""
    from .publishing import distribution

    rows = ledger(conn, "live")
    total: dict[str, dict] = {}
    markets: dict[str, dict[str, dict]] = {}
    products: dict[str, dict] = {}
    for r in rows:
        cur = r["currency"]
        _add(total.setdefault(cur, _blank()), r, cfg)
        _add(markets.setdefault(r["marketplace"], {}).setdefault(cur, _blank()), r, cfg)
        key = r["product_id"] or f"?{r['title'] or 'unknown product'}"
        p = products.setdefault(key, {"id": r["product_id"], "title": r["title"], "units": 0, "refunds": 0, "money": {}, "last_sale": r["at"]})
        _add(p["money"].setdefault(cur, _blank()), r, cfg)
        if r["status"] not in NOT_COUNTED:
            p["units"] += r["units"]
            p["refunds"] += 1 if r["refunded"] else 0
    costs: dict[str, int] = defaultdict(int)
    for c in conn.execute("SELECT currency, SUM(amount_cents) n FROM costs GROUP BY currency"):
        costs[c["currency"]] += c["n"]
    for cur in set(total) | set(costs):
        t = total.setdefault(cur, _blank())
        t["costs"] = costs.get(cur, 0)
        t["profit"] = t["net"] - t["estimated_fees"] - t["costs"]

    titles = {r["id"]: r["t"] or r["id"] for r in conn.execute("SELECT id, json_extract(content_json, '$.title') t FROM products")}
    for p in products.values():
        p["title"] = titles.get(p["id"]) or p["title"] or "Unknown product"
        p["profit"] = {c: m["net"] - m["estimated_fees"] for c, m in p["money"].items()}
    best = sorted((p for p in products.values() if p["units"]), key=lambda p: (-p["units"], p["title"]))

    now = today or datetime.now(timezone.utc)
    quiet = []
    for r in conn.execute("SELECT product_id, MIN(published_at) t, GROUP_CONCAT(marketplace) m FROM listings"
                          " WHERE state IN ('published', 'verified') AND published_at IS NOT NULL GROUP BY product_id"):
        if products.get(r["product_id"], {}).get("units"):
            continue
        days = (now - datetime.fromisoformat(r["t"])).days
        quiet.append({"id": r["product_id"], "title": titles.get(r["product_id"], r["product_id"]), "days": days,
                      "where": [distribution.NAMES.get(m, m) for m in sorted(r["m"].split(","))], "slow": days >= SLOW_AFTER_DAYS})
    quiet.sort(key=lambda q: -q["days"])
    return {
        "currencies": total, "marketplaces": markets, "products": best, "no_sales": quiet, "months": _months(rows, today=now),
        "attention": [{"marketplace": r["marketplace"], "id": r["external_id"], "status": r["status"], "ref": r["ref"]}
                      for r in rows if r["status"] in ATTENTION],
        "count": sum(1 for r in rows if r["status"] not in NOT_COUNTED), "freshness": freshness(conn, cfg),
        "discover_units": sum(r["units"] for r in rows if r["discover"]),
        "recent": [{**{k: r[k] for k in ("marketplace", "units", "gross", "net", "currency", "status", "at", "source")},
                    "title": titles.get(r["product_id"]) or r["title"] or "Unknown product"} for r in rows[:20]],
    }


def units_by_listing(conn: sqlite3.Connection) -> dict[tuple[str, str], int]:
    """Real copies sold per (product, marketplace), refunds in full not counted."""
    out: dict[tuple[str, str], int] = defaultdict(int)
    for r in ledger(conn, "live"):
        if r["product_id"] and r["status"] not in NOT_COUNTED and r["status"] not in LOST:
            out[(r["product_id"], r["marketplace"])] += r["units"]
    return dict(out)


def add_cost(conn: sqlite3.Connection, amount: float, currency: str, note: str, product_id: str | None = None) -> None:
    """A cost the owner paid himself (for example a proof copy)."""
    from .db import now

    if not amount > 0:
        raise ValueError("A cost must be more than 0.")
    if not note.strip():
        raise ValueError("Say what the cost was for.")
    with conn:
        conn.execute("INSERT INTO costs (product_id, amount_cents, currency, note, at) VALUES (?, ?, ?, ?, ?)",
                     (product_id, round(amount * 100), currency.upper(), note.strip()[:200], now()))


def money(cents: int) -> str:
    return f"{cents / 100:,.2f}" if cents >= 0 else f"-{-cents / 100:,.2f}"


def source_text(f: dict) -> str:
    """One line saying where a marketplace's figures come from."""
    imp = f["import"]
    parts = []
    if f["how"] == "automatic":
        parts.append(f"fetched automatically, last at {f['at'][:16].replace('T', ' ')} UTC" if f["at"] else "fetched automatically (not run yet)")
    if imp:
        span = f", covers {imp['period_start'][:10]} to {imp['period_end'][:10]}" if imp["period_start"] and imp["period_end"] else ""
        parts.append(f"imported by you on {imp['imported_at'][:10]} from {imp['file_name']}{span}; not live")
    return "; ".join(parts) or "no sales data yet"


def format_text(rep: dict) -> str:
    """The report for the terminal."""
    from .publishing import distribution

    lines = ["SALES (real money only)"]
    if not rep["count"]:
        lines.append("  No sales recorded yet.")
    for cur, t in rep["currencies"].items():
        lines += [f"  {cur}: {t['units']} sold in {t['sales']} sale(s)",
                  f"    Gross revenue (what buyers paid)     {money(t['gross']):>12}",
                  f"    - refunds                            {money(t['refunded']):>12}",
                  f"    - marketplace fees and shares        {money(t['fees']):>12}" + (f"   ({t['fees_unknown']} sale(s) without a reported fee)" if t["fees_unknown"] else ""),
                  *([f"    - in dispute, not counted yet        {money(t['held']):>12}"] if t["held"] else []),
                  f"    = Net revenue                        {money(t['net']):>12}",
                  f"    - fees nobody reported (estimate)    {money(t['estimated_fees']):>12}",
                  f"    - costs you entered                  {money(t['costs']):>12}",
                  f"    = Estimated profit before tax        {money(t['profit']):>12}"]
        if t["royalties"]:
            lines.append(f"    (of which book royalties             {money(t['royalties']):>12})")
    lines.append("\nBY MARKETPLACE")
    for mp, name in distribution.NAMES.items():
        f = rep["freshness"][mp]
        per = rep["marketplaces"].get(mp, {})
        text = "; ".join(f"{t['units']} sold, net {money(t['net'])} {c}" for c, t in per.items())
        if text or f["how"] or f["import"]:
            lines.append(f"  {name:<18} {text or 'no sales'}  [{source_text(f)}]")
    if rep["products"]:
        lines.append("\nBEST SELLERS")
        lines += [f"  {p['units']:>4}  {p['title']}" for p in rep["products"][:10]]
    if rep["no_sales"]:
        lines.append("\nON SALE, NOTHING SOLD YET")
        lines += [f"  {q['days']:>4} days  {q['title']} ({', '.join(q['where'])})" for q in rep["no_sales"][:10]]
    if rep["attention"]:
        lines.append("\nNEEDS YOUR ATTENTION")
        lines += [f"  {distribution.NAMES.get(a['marketplace'], a['marketplace'])} {a['id']}: {a['status']}" for a in rep["attention"]]
    return "\n".join(lines)
