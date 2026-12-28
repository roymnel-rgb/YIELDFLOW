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

No recorded sale is not the same as no sale. Amazon and Google don't let
software read sales, so between reports YieldFlow doesn't know whether a book
sells. ``Known`` keeps track of that, and nothing may conclude "it doesn't
sell" for a time it has no figures for.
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
NOTHING_SOLD = "nothing_sold"                      # sales_imports.report: the owner said so, there was no file
LOST = ("refunded", "reversed", "denied")          # nothing was earned
ATTENTION = ("disputed", "mismatch", "pending")
NOT_COUNTED = ("pending", "denied", "mismatch")    # no money has really arrived
TOO_HIGH = "so the net amount is too high"          # in the note of a sale whose marketplace left out an amount
KDP_REPORT_DAY = 17        # Amazon makes last month's report "near the 15th of each month" (KDP help G200641190)
ASK_AGAIN_DAYS = 31        # how often the other reports are asked for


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
            "royalties": 0, "estimated_fees": 0, "too_high": 0}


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
    t["too_high"] += 1 if TOO_HIGH in (r["note"] or "") else 0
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
    # Payhip's webhooks arrive at the own store. Only a sale that came in shows that the owner pointed them there.
    webhook = store_ready and bool(cfg.secrets.get("payhip", {}).get("api_key"))
    proven = conn.execute("SELECT 1 FROM sales WHERE channel = 'payhip'").fetchone() is not None
    live = {r["marketplace"]: r["n"] for r in conn.execute(
        "SELECT marketplace, COUNT(*) n FROM listings WHERE state IN ('published', 'verified') GROUP BY marketplace")}
    for mp in distribution.NAMES:
        how, at = None, None
        if mp == "gumroad" and gumroad.token(cfg):
            how, at = AUTOMATIC, last["gumroad"]
        elif mp == "store" and store_ready:
            how, at = AUTOMATIC, last["store"]
        elif mp == "payhip" and webhook and proven:
            how, at = AUTOMATIC, last["store"]
        imp = imports.get(mp)
        out[mp] = {"how": how, "at": at, "import": dict(imp) if imp else None, "live": live.get(mp, 0),
                   "unproven": mp == "payhip" and webhook and not proven, "months": _amazon_months(conn) if mp == "kdp" else []}
    return out


def _amazon_months(conn: sqlite3.Connection) -> list[str]:
    """The months Amazon's figures were imported for, in full."""
    out = set()
    for r in conn.execute("SELECT period_start, period_end, imported_at FROM sales_imports WHERE marketplace = 'kdp' AND period_end IS NOT NULL"):
        month = r["period_start"][:7]
        while month <= r["period_end"][:7]:
            if month < r["imported_at"][:7]:             # read before the month was over = not all of it
                out.add(month)
            month = _month_after(month)
    return sorted(out)


def _month_after(month: str) -> str:
    y, m = map(int, month.split("-"))
    return f"{y + m // 12:04d}-{m % 12 + 1:02d}"


def _first_day(month: str) -> datetime:
    return datetime(int(month[:4]), int(month[5:7]), 1, tzinfo=timezone.utc)


def month_text(month: str) -> str:
    return _first_day(month).strftime("%B %Y")


def _months_text(months: list[str]) -> str:
    """Sorted months as runs: "August 2026 to October 2026, December 2026"."""
    runs: list[list[str]] = []
    for m in months:
        if runs and _month_after(runs[-1][-1]) == m:
            runs[-1].append(m)
        else:
            runs.append([m])
    return ", ".join(month_text(r[0]) + (f" to {month_text(r[-1])}" if len(r) > 1 else "") for r in runs)


class Known:
    """Up to when YieldFlow knows what was sold on each marketplace."""

    def __init__(self, conn: sqlite3.Connection, cfg: Config):
        self.fresh = freshness(conn, cfg)

    def automatic(self, mp: str) -> bool:
        return self.fresh[mp]["how"] == AUTOMATIC

    def until(self, mp: str, since: str) -> datetime | None:
        """For something on sale there since ``since``. None: not known at all."""
        if mp == "kdp":                          # month by month: a report nobody imported leaves a gap
            month, end = since[:7], None
            while month in self.fresh["kdp"]["months"]:
                month = _month_after(month)
                end = _first_day(month)
            return end
        f = self.fresh[mp]
        # The owner downloads an export and imports it right away, so it is taken to run up to that day.
        times = [t for t in (f["at"], f["import"]["imported_at"] if f["import"] else None) if t]
        return datetime.fromisoformat(max(times)) if times else None


def _on_sale_since(conn: sqlite3.Connection, cfg: Config) -> dict[str, str]:
    """When the first product went on sale at each marketplace that is switched on."""
    from .publishing import distribution

    return {r["marketplace"]: r["t"] for r in conn.execute(
        "SELECT marketplace, MIN(published_at) t FROM listings WHERE state IN ('published', 'verified') AND published_at IS NOT NULL GROUP BY marketplace")
        if distribution.is_enabled(conn, cfg, r["marketplace"])}


def amazon_months_missing(conn: sqlite3.Connection, cfg: Config, today: datetime | None = None) -> list[str]:
    """Months whose Amazon report is ready by now and hasn't been imported."""
    since, have, out = _on_sale_since(conn, cfg).get("kdp"), _amazon_months(conn), []
    if since:
        month = since[:7]
        while _first_day(_month_after(month)) + timedelta(days=KDP_REPORT_DAY - 1) <= (today or datetime.now(timezone.utc)):
            if month not in have:
                out.append(month)
            month = _month_after(month)
    return out


def reports_due(conn: sqlite3.Connection, cfg: Config, today: datetime | None = None) -> list[dict]:
    """Sales reports that only the owner can download and that are ready by now."""
    from .publishing import distribution

    today, known, since, out = today or datetime.now(timezone.utc), Known(conn, cfg), _on_sale_since(conn, cfg), []
    if missing := amazon_months_missing(conn, cfg, today):
        out.append({"what": f"Amazon's sales report for {_months_text(missing)} can be imported",
                    "detail": "Amazon doesn't let software read sales, so YieldFlow can't see what sold there until you do this (Sales tab, "
                              "about 2 minutes). If nothing sold, one press says so."})
    for mp, why in (("google_books", "Google doesn't let software read sales, so YieldFlow can't see what sold there until you do this (Sales tab)."),
                    ("payhip", "YieldFlow can't see what sold there until you do this (Sales tab). With your own store set up, Payhip can report sales by itself.")):
        if mp not in since or known.automatic(mp):
            continue
        last = known.until(mp, since[mp]) or datetime.fromisoformat(since[mp])
        if today - last >= timedelta(days=ASK_AGAIN_DAYS):
            out.append({"what": f"{distribution.NAMES[mp]}'{'' if mp == 'google_books' else 's'} sales report can be imported", "detail": why})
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

    now, known = today or datetime.now(timezone.utc), Known(conn, cfg)
    quiet: dict[str, dict] = {}
    for r in conn.execute("SELECT product_id, marketplace, published_at FROM listings WHERE state IN ('published', 'verified')"
                          " AND published_at IS NOT NULL ORDER BY published_at, marketplace"):
        if products.get(r["product_id"], {}).get("units") or (r["marketplace"] == "store" and cfg.paypal_env != "live"):
            continue                              # sold somewhere, or only in the test store, where nobody can buy
        q = quiet.setdefault(r["product_id"], {"id": r["product_id"], "title": titles.get(r["product_id"], r["product_id"]),
                                               "days": (now - datetime.fromisoformat(r["published_at"])).days, "none_on": [], "not_known": []})
        name, until = distribution.NAMES.get(r["marketplace"], r["marketplace"]), known.until(r["marketplace"], r["published_at"])
        if until is None:
            q["not_known"].append(name)
        else:                                     # older figures say up to when they go
            q["none_on"].append(name + (f" (up to {until - timedelta(seconds=1):%Y-%m-%d})" if now - until > timedelta(days=2) else ""))
    return {
        "currencies": total, "marketplaces": markets, "products": best, "months": _months(rows, today=now),
        "no_sales": sorted(quiet.values(), key=lambda q: -q["days"]),
        "attention": [{"marketplace": r["marketplace"], "id": r["external_id"], "status": r["status"], "ref": r["ref"]}
                      for r in rows if r["status"] in ATTENTION],
        "count": sum(1 for r in rows if r["status"] not in NOT_COUNTED), "freshness": known.fresh,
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
    """A cost the owner paid personally (for example a proof copy)."""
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
    if imp and f["months"]:
        parts.append(f"imported by you month by month: {_months_text(f['months'])}; last on {imp['imported_at'][:10]}; not live")
    elif imp:
        until = min(imp["period_end"] or "", imp["imported_at"])[:10]
        span = f", covers {imp['period_start'][:10]} to {until}" if imp["period_start"] and until else ""
        parts.append(f"imported by you on {imp['imported_at'][:10]} from {imp['file_name']}{span}; not live")
    elif f["unproven"]:
        parts.append("arrives by itself once Payhip's webhook points to your own store; nothing has arrived yet")
    return "; ".join(parts) or ("not known: no report imported yet" if f["live"] else "no sales data yet")


def _none_or_unknown(q: dict) -> str:
    said = (("nothing sold on ", q["none_on"]), ("not known for ", q["not_known"]))
    return "; ".join(words + ", ".join(names) for words, names in said if names)


def too_high_text(n: int) -> str:
    return f"really a bit less: for {n} sale(s) the marketplace didn't say how much went to a refund or an affiliate"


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
                  f"    = Net revenue                        {money(t['net']):>12}" + (f"   ({too_high_text(t['too_high'])})" if t["too_high"] else ""),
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
        if text or f["how"] or f["import"] or f["live"]:
            lines.append(f"  {name:<18} {text or ('no sales' if f['how'] or f['import'] else 'not known')}  [{source_text(f)}]")
    if rep["products"]:
        lines.append("\nBEST SELLERS")
        lines += [f"  {p['units']:>4}  {p['title']}" for p in rep["products"][:10]]
    if rep["no_sales"]:
        lines.append("\nON SALE, NO SALE RECORDED")
        lines += [f"  {q['days']:>4} days  {q['title']} ({_none_or_unknown(q)})" for q in rep["no_sales"][:10]]
    if rep["attention"]:
        lines.append("\nNEEDS YOUR ATTENTION")
        lines += [f"  {distribution.NAMES.get(a['marketplace'], a['marketplace'])} {a['id']}: {a['status']}" for a in rep["attention"]]
    return "\n".join(lines)
