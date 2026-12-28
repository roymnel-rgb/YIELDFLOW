"""Import a sales report the owner downloaded from a marketplace.

For marketplaces that don't let software read sales (Amazon KDP, Google Play
Books, and Payhip without its webhook). The owner picks the file; YieldFlow
recognises which report it is from its column names, matches each row to a
product and records it as *imported*, never as live.

Safe to repeat: the same file is refused, and a newer file covering the same
sales updates them instead of counting them twice (every row has a stable
key). A Payhip sale already recorded by webhook is matched and counted once.

Private data stays out: buyer names, emails, phone numbers and addresses are
dropped while reading and never stored, and the file itself is not kept.

Column names come from each marketplace's help pages (sources in
publishing/capabilities.py). None of these readers has met a real file yet,
because nothing has been sold; if a report looks different, the import stops
and says which column it missed rather than guess.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import sqlite3
from calendar import month_name, monthrange
from collections import Counter
from datetime import datetime, timedelta, timezone

from . import finance
from .config import Config
from .db import log_event, now

MAX_BYTES = 10 * 1024 * 1024
SAME_SALE_WINDOW = timedelta(hours=36)       # webhook and export may use different time zones
WHICH_MONTH = "Which month is this KDP report for? The file doesn't say. Choose the month and import it again."


class ImportProblem(ValueError):
    """The file could not be used; the message is for the owner."""


REPORTS = {
    # report -> marketplace, name, columns that identify it, columns it can't do without
    "payhip_customers": ("payhip", "Payhip customer export", {"amount gross", "items in cart"},
                         {"amount gross", "currency", "status", "date", "items in cart"}),
    "gumroad_sales": ("gumroad", "Gumroad sales export", {"purchase id"}, {"purchase id", "purchase date"}),
    "google_books": ("google_books", "Google Play Books sales report", {"transaction date", "publisher revenue"},
                     {"transaction date", "id", "type", "qty", "title", "publisher revenue"}),
    "kdp_royalties": ("kdp", "KDP royalties report", {"units sold", "asin"}, {"title", "asin", "units sold", "currency"}),
}


# -------------------------------------------------------------- reading files

def _key(name: object) -> str:
    """'Sale Price ($)' -> 'sale price', 'ASIN/ISBN' -> 'asin'."""
    return " ".join(re.sub(r"\([^)]*\)", " ", str(name or "")).lower().replace("/isbn", "").replace("*", "").split())


def _header_row(rows: list[list]) -> tuple[str, int] | None:
    """Which report this is, and which row holds the column names."""
    for i, row in enumerate(rows[:25]):
        keys = {_key(c) for c in row if c not in (None, "")}
        for name, (_, _, marks, _) in REPORTS.items():
            if marks <= keys:
                return name, i
    return None


def _tables(name: str, data: bytes) -> list[tuple[str, list[list]]]:
    """(sheet name, rows) for a spreadsheet or a text file."""
    if data[:2] == b"PK":
        import openpyxl

        try:
            book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:
            raise ImportProblem(f"{name} could not be opened as a spreadsheet. Download it again and retry.") from exc
        return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in book.worksheets]
    for enc in ("utf-8-sig", "utf-16"):
        try:
            text = data.decode(enc)
            break
        except UnicodeError:
            continue
    else:
        text = data.decode("latin-1")
    if "\x00" in text:
        raise ImportProblem(f"{name} isn't a CSV or Excel report.")
    head = text[:4000]
    delimiter = max(",\t;", key=head.count)
    return [("", list(csv.reader(io.StringIO(text), delimiter=delimiter)))]


def _records(name: str, data: bytes) -> tuple[str, list[dict], str]:
    """(report, rows as dicts keyed by simplified column name, text above the table)."""
    found, preamble = {}, ""
    for sheet, rows in _tables(name, data):
        hit = _header_row(rows)
        if not hit:
            continue
        report, at = hit
        cols = [_key(c) for c in rows[at]]
        missing = REPORTS[report][3] - set(cols)
        if missing:
            raise ImportProblem(f"This looks like a {REPORTS[report][1]}, but the column \"{sorted(missing)[0]}\" is missing. "
                                "Nothing was imported.")
        preamble += " ".join(str(c) for r in rows[:at] for c in r if c not in (None, "")) + " " + sheet + " "
        recs = [dict(zip(cols, r)) for r in rows[at + 1:] if any(c not in (None, "") for c in r)]
        found.setdefault(report, []).append((sheet.lower(), recs))
    if not found:
        raise ImportProblem("YieldFlow doesn't recognise this report. It reads: " + ", ".join(v[1] for v in REPORTS.values()) + ".")
    report = next(iter(found))
    tables = found[report]
    # KDP's workbook repeats the same sales on a combined sheet and on one per format.
    combined = [r for s, r in tables if "combined" in s]
    return report, combined[0] if combined else [x for _, r in tables for x in r], preamble


def cents(value: object, what: str) -> int | None:
    """'$1,234.50' or '(3.99)' -> cents. None when empty."""
    if value is None or (isinstance(value, str) and value.strip() in ("", "-", "N/A", "n/a")):
        return None
    if isinstance(value, (int, float)):
        return round(value * 100)
    text = value.strip()
    negative = text.startswith("(") or "-" in text[:2]
    digits = re.sub(r"[^\d.,]", "", text)
    if re.search(r",\d{2}$", digits):               # 3,99 or 1.234,50
        digits = digits.replace(".", "").replace(",", ".")
    digits = digits.replace(",", "")
    try:
        n = round(float(digits) * 100)
    except ValueError:
        raise ImportProblem(f"The {what} \"{text[:30]}\" isn't an amount. Nothing was imported.") from None
    return -n if negative else n


def _int(value: object, default: int = 0) -> int:
    try:
        return int(float(str(value).replace(",", "").strip()))
    except (TypeError, ValueError):
        return default


def _yes(value: object) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "y")


DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%m/%d/%y", "%d %b %Y %H:%M",
                "%d %b %Y", "%b %d, %Y", "%B %d, %Y", "%d %B %Y", "%Y-%m", "%B %Y", "%b %Y")


def when(value: object, what: str = "date") -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=value.tzinfo or timezone.utc)
    text = " ".join(str(value or "").replace("T", " ").replace("Z", "").split())
    text = re.sub(r"(\d)(?:st|nd|rd|th)\b", r"\1", re.sub(r"\.\d+$", "", text))
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(text, f).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        d = datetime.fromisoformat(text)
        return d.replace(tzinfo=d.tzinfo or timezone.utc)
    except ValueError:
        raise ImportProblem(f"The {what} \"{text[:30]}\" isn't a date YieldFlow can read. Nothing was imported.") from None


MONTHS = {**{n.lower(): i for i, n in enumerate(month_name) if n}, **{n[:3].lower(): i for i, n in enumerate(month_name) if n}, "sept": 9}


def report_month(text: str) -> str | None:
    """'December 2026' or '2026-12' anywhere in the text -> '2026-12'. A full
    date is ignored: it is more likely the day the file was downloaded."""
    names = "|".join(sorted(MONTHS, key=len, reverse=True))
    if m := re.search(rf"(?<![a-z])({names})\.?[ _-]+(20\d\d)(?!\d)", text, re.IGNORECASE):
        return f"{m.group(2)}-{MONTHS[m.group(1).lower()]:02d}"
    if m := re.search(r"(?<!\d)(20\d\d)[-_ ]?(0[1-9]|1[0-2])(?![-_ ]?\d)", text):
        return f"{m.group(1)}-{m.group(2)}"
    return None


# ----------------------------------------------------- matching to products

def _norm(s: object) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).split())


class _Matcher:
    """Marketplace id first, then exact title (as YieldFlow gave it there)."""

    def __init__(self, conn: sqlite3.Connection, mp: str):
        self.by_key = {str(r["external_key"]): r["product_id"] for r in conn.execute(
            "SELECT product_id, external_key FROM listings WHERE marketplace = ? AND external_key IS NOT NULL", (mp,))}
        self.by_title: dict[str, str | None] = {}
        for r in conn.execute("SELECT id, json_extract(content_json, '$.title') t FROM products WHERE content_json IS NOT NULL"):
            self._put(r["t"], r["id"])
        for r in conn.execute("SELECT product_id, json_extract(details_json, '$.title') t, json_extract(details_json, '$.subtitle') s"
                              " FROM listing_details WHERE marketplace = ?", (mp,)):
            self._put(r["t"], r["product_id"])
            if r["s"]:
                self._put(f"{r['t']} {r['s']}", r["product_id"])

    def _put(self, title, pid) -> None:
        k = _norm(title)
        if k:
            self.by_title[k] = pid if self.by_title.get(k, pid) == pid else None    # two products share it: don't guess

    def find(self, key: object, title: object) -> str | None:
        return self.by_key.get(str(key or "")) or self.by_title.get(_norm(title)) or self.by_title.get(_norm(str(title or "").split(":")[0]))


# --------------------------------------------------------- one reader each

def _payhip(recs, match, ctx) -> tuple[list[dict], Counter]:
    out, other, seen = [], Counter(), Counter()
    for r in recs:
        items = str(r.get("items in cart") or "").strip()
        n = max(1, _int(r.get("num of items in cart"), 1))
        pid = match.find(None, items)
        if pid is None and n == 1:
            other[items] += 1
            continue
        if pid is None and not any(match.find(None, i) for i in re.split(r"\s*[,;|]\s*", items)):
            other[items] += 1
            continue
        at, gross = when(r["date"]), cents(r["amount gross"], "Amount Gross") or 0
        cur = str(r["currency"]).strip().upper()
        same = (at.isoformat(), gross, cur, items)
        seen[same] += 1
        net = cents(r.get("amount net"), "Amount Net")
        charges = [cents(r.get(k), k) for k in ("paypal/stripe fee", "payhip fee")]
        fee = gross - net if net is not None else (sum(c or 0 for c in charges) if any(c is not None for c in charges) else None)
        status = str(r["status"]).strip().lower()
        note = "Fees worked out from Payhip's own net amount, including any VAT it collected." if net is not None else None
        if status.startswith("partial"):
            status, note = "partially_refunded", "Payhip's export doesn't say how much was refunded, so the net amount is too high."
        elif status.startswith("refund"):
            status = "refunded"
        else:
            status = "completed"
        out.append({"external_id": "csv:" + hashlib.sha256(repr((*same, seen[same])).encode()).hexdigest()[:24], "product_id": pid,
                    "title": items if pid is None else None, "units": n, "gross": gross, "currency": cur, "fee": fee,
                    "refunded": gross if status == "refunded" else 0, "status": status, "at": at, "royalty": None, "note": note})
    return out, other


def _gumroad(recs, match, ctx) -> tuple[list[dict], Counter]:
    out, other = [], Counter()
    for r in recs:
        if not str(r.get("purchase id") or "").strip():
            continue                                   # Gumroad ends the file with a totals line
        title = r.get("item name") or r.get("product name")
        pid = match.find(r.get("product id"), title)
        if pid is None:
            other[str(title)] += 1
            continue
        gross = cents(r.get("sale price") if r.get("sale price") not in (None, "") else r.get("subtotal"), "Sale Price") or 0
        refund = cents(r.get("partial refund"), "Partial Refund") or 0
        full = _yes(r.get("fully refunded?")) or (_yes(r.get("refunded?")) and not refund)
        status = "disputed" if _yes(r.get("disputed?")) and not _yes(r.get("dispute won?")) else (
            "refunded" if full else "partially_refunded" if refund else "completed")
        fee = cents(r.get("fees"), "Fees")
        if fee is not None:                            # what an affiliate gets is a cost too, in a column of its own
            fee += cents(r.get("affiliate commission"), "Affiliate commission") or 0
        out.append({"external_id": str(r["purchase id"]).strip(), "product_id": pid, "title": None, "units": max(1, _int(r.get("quantity"), 1)),
                    "gross": gross, "currency": "USD", "fee": fee, "refunded": gross if full else refund,
                    "status": status, "at": when(r["purchase date"], "Purchase Date"), "royalty": None, "note": None,
                    "discover": 1 if _yes(r.get("discover?")) else 0 if "discover?" in r else None})
    return out, other


def _google(recs, match, ctx) -> tuple[list[dict], Counter]:
    out, other, seen = [], Counter(), Counter()
    for r in recs:
        kind = str(r["type"]).strip().lower()
        if not kind or not str(r["title"] or "").strip():
            continue
        key = r.get("primary isbn")
        pid = match.find(key, r["title"])
        if pid is None:
            other[str(r["title"])] += 1
            continue
        qty = abs(_int(r["qty"], 1)) or 1
        price = cents(r.get("list price"), "List Price") or 0
        paid, cur = cents(r.get("payment amount"), "Payment Amount"), str(r.get("payment currency") or "").strip().upper()
        revenue, list_cur = cents(r["publisher revenue"], "Publisher Revenue") or 0, str(r.get("list price currency") or "").strip().upper()
        refund = "refund" in kind
        # Use one currency for the whole row: the one the price is in, unless only the payment is known.
        royalty, currency, gross = (revenue, list_cur, abs(price) * qty) if list_cur else (paid if paid is not None else revenue, cur or "USD", abs(price) * qty)
        royalty = -abs(royalty) if refund else royalty
        base = f"{str(r['id']).strip()}:{'refund' if refund else 'sale'}"
        seen[base] += 1
        out.append({"external_id": base if seen[base] == 1 else f"{base}:{seen[base]}", "product_id": pid, "title": None,
                    "units": 0 if refund else qty, "gross": 0 if refund else gross, "currency": currency, "fee": None,
                    "refunded": gross if refund else 0, "status": "refunded" if refund else "completed",
                    "at": when(r["transaction date"], "Transaction Date"), "royalty": royalty, "note": None})
    return out, other


def _kdp(recs, match, ctx) -> tuple[list[dict], Counter]:
    """One row per book, shop, royalty type and month: KDP reports totals, not single sales.

    ``ctx["months"]`` gets every month the report covers, also when none of the
    owner's YieldFlow books is in it: that is how YieldFlow learns that nothing sold."""
    out, other, groups = [], Counter(), {}
    for r in recs:
        asin, title = str(r.get("asin") or "").strip(), str(r.get("title") or "").strip()
        if not asin or not title or title.lower() == "total":
            continue
        raw = r.get("royalty date") or r.get("date")
        month = when(raw, "Royalty Date").strftime("%Y-%m") if raw not in (None, "") else ctx["month"]
        if not month:
            raise ImportProblem(WHICH_MONTH)
        ctx["months"].add(month)
        sold, back = _int(r["units sold"]), abs(_int(r.get("units refunded")))
        pid = match.find(asin, title)
        if pid is None:
            other[title] += 1
            continue
        earned = next((cents(r[k], k) for k in ("total earnings", "royalty", "earnings") if r.get(k) not in (None, "")), None)
        if earned is None:
            raise ImportProblem("This KDP report has no \"Total Earnings\" or \"Royalty\" column. Download \"Prior Months' Royalties\" instead.")
        price = next((cents(r[k], k) for k in ("average offer price without tax", "avg. offer price without tax", "average list price without tax",
                                               "avg. list price without tax") if r.get(k) not in (None, "")), None)
        cur, shop = str(r["currency"]).strip().upper(), str(r.get("marketplace") or "").strip()
        key = (month, asin, shop, cur, str(r.get("royalty type") or "").strip(), str(r.get("transaction type") or "").strip())
        g = groups.setdefault(key, {"pid": pid, "sold": 0, "back": 0, "earned": 0, "gross": 0, "refunded": 0, "priced": True})
        g["sold"] += sold
        g["back"] += back
        g["earned"] += earned
        if price is None:
            g["priced"] = False
        else:
            g["gross"] += price * sold
            g["refunded"] += price * back
    for (month, asin, shop, cur, *_rest), g in groups.items():
        note = "Amazon reports monthly totals. What buyers paid is worked out from Amazon's average price." if g["priced"] else \
            "Amazon reports monthly totals and gave no price, so what buyers paid is unknown; only your royalty is counted."
        gross = g["gross"] if g["priced"] else max(0, g["earned"])
        out.append({"external_id": ":".join([month, asin, shop, cur, *_rest]), "product_id": g["pid"], "title": None,
                    "units": max(0, g["sold"] - g["back"]), "gross": gross, "currency": cur, "fee": None, "refunded": g["refunded"],
                    "status": "partially_refunded" if g["back"] and g["sold"] > g["back"] else "refunded" if g["back"] and g["back"] >= g["sold"] else "completed",
                    "at": _month_span(month)[1], "royalty": g["earned"], "note": note, "key": asin})
    if not ctx["months"]:
        if not ctx["month"]:
            raise ImportProblem(WHICH_MONTH)
        ctx["months"].add(ctx["month"])
    return out, other


READERS = {"payhip_customers": _payhip, "gumroad_sales": _gumroad, "google_books": _google, "kdp_royalties": _kdp}


# ------------------------------------------------------------------- import

def _month_span(month: str) -> tuple[datetime, datetime]:
    """The first and the last day of a month."""
    y, m = map(int, month.split("-"))
    return datetime(y, m, 1, tzinfo=timezone.utc), datetime(y, m, monthrange(y, m)[1], tzinfo=timezone.utc)


def _months_text(months: set[str]) -> str:
    first, last = min(months), max(months)       # a report covers everything from its first to its last month
    return finance.month_text(first) + ("" if first == last else f" to {finance.month_text(last)}")


def _note_import(conn, mp: str, report: str, name: str, digest: str, rows: int, skipped: int, span: tuple, at: str) -> int:
    """Remember what was read and which days it covers. Caller holds the transaction."""
    start, end = (d.isoformat() if d else None for d in span)
    return conn.execute(
        "INSERT INTO sales_imports (marketplace, report, file_name, sha256, rows, added, updated, skipped, period_start, period_end, imported_at)"
        " VALUES (?, ?, ?, ?, ?, 0, 0, ?, ?, ?, ?)", (mp, report, name, digest, rows, skipped, start, end, at)).lastrowid


def nothing_sold(conn: sqlite3.Connection, month: str) -> str:
    """The owner says no book sold on Amazon in this month, so there is no report to import."""
    month = report_month(month) or month
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month or ""):
        raise ImportProblem("Choose the month first." if not month else "Write the month as 2026-12.")
    if _month_span(month)[1] + timedelta(days=1) > datetime.now(timezone.utc):
        raise ImportProblem("That month isn't over yet.")
    if conn.execute("SELECT 1 FROM marketplace_sales WHERE channel = 'kdp' AND env = 'live' AND units > 0 AND substr(created_at, 1, 7) = ?",
                    (month,)).fetchone():
        raise ImportProblem(f"An earlier report shows sales on Amazon in {_months_text({month})}, so nothing was changed.")
    digest = hashlib.sha256(f"{finance.NOTHING_SOLD}:{month}".encode()).hexdigest()
    if not conn.execute("SELECT 1 FROM sales_imports WHERE sha256 = ?", (digest,)).fetchone():
        with conn:
            _note_import(conn, "kdp", finance.NOTHING_SOLD, "no file", digest, 0, 0, _month_span(month), now())
            log_event(conn, None, "sales_imported", f"Amazon, {_months_text({month})}: you said nothing sold")
    return f"Noted: nothing sold on Amazon in {_months_text({month})}."


def _webhook_twin(conn, row: dict, used: set[str]) -> str | None:
    """The same Payhip sale, already recorded by webhook."""
    best = None
    for s in conn.execute("SELECT store_sale_id, product_id, created_at FROM sales WHERE channel = 'payhip' AND env = 'live'"
                          " AND currency = ? AND gross_cents = ?", (row["currency"], row["gross"])):
        ref = f"sales:{s['store_sale_id']}"
        if ref in used or (s["product_id"] and row["product_id"] and s["product_id"] != row["product_id"]):
            continue
        gap = abs(when(s["created_at"]) - row["at"])
        if gap <= SAME_SALE_WINDOW and (best is None or gap < best[0]):
            best = (gap, ref)
    return best[1] if best else None


def import_report(conn: sqlite3.Connection, cfg: Config, name: str, data: bytes, month: str | None = None) -> dict:
    """Read one report. All or nothing: a problem anywhere leaves the ledger as it was."""
    name = re.sub(r"[^\w .()'-]", "_", name.replace("\\", "/").rsplit("/", 1)[-1])[:120] or "report"
    if not data:
        raise ImportProblem("The file is empty.")
    if len(data) > MAX_BYTES:
        raise ImportProblem("The file is over 10 MB, which is far bigger than any sales report. Is it the right one?")
    month = month and (report_month(month) or month)
    if month and not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month):
        raise ImportProblem("Write the month as 2026-12.")
    # Two months in which nothing sold can be the same file, so the month counts too.
    digest = hashlib.sha256(data + (month or report_month(name) or "").encode()).hexdigest()
    before = conn.execute("SELECT * FROM sales_imports WHERE sha256 = ?", (digest,)).fetchone()
    if before:
        latest = conn.execute("SELECT MAX(id) FROM sales_imports WHERE marketplace = ?", (before["marketplace"],)).fetchone()[0]
        if before["id"] == latest:               # the same export again means nothing sold since; an older one says nothing
            with conn:
                conn.execute("UPDATE sales_imports SET imported_at = ? WHERE id = ?", (now(), latest))
        return {"already": True, "marketplace": before["marketplace"], "added": 0, "updated": 0, "skipped": 0, "other": [],
                "message": f"You already imported this file on {before['imported_at'][:10]}, so nothing was counted again."
                           + (" YieldFlow takes it that nothing else was sold there since." if before["id"] == latest else "")}
    report, recs, preamble = _records(name, data)
    mp, label = REPORTS[report][:2]
    ctx = {"month": month or report_month(preamble) or report_month(name), "months": set()}
    rows, other = READERS[report](recs, _Matcher(conn, mp), ctx)

    from .publishing import marketplaces

    t = now()
    added, updated, found = 0, 0, []           # found: products this report shows are on sale there
    used = {r["replaces"] for r in conn.execute("SELECT replaces FROM marketplace_sales WHERE replaces IS NOT NULL")}
    span = (_month_span(min(ctx["months"]))[0], _month_span(max(ctx["months"]))[1]) if ctx["months"] else (
        min((r["at"] for r in rows), default=None), max((r["at"] for r in rows), default=None))
    with conn:
        import_id = _note_import(conn, mp, report, name, digest, len(rows), sum(other.values()), span, t)
        for r in rows:
            old = conn.execute("SELECT source, replaces FROM marketplace_sales WHERE channel = ? AND external_id = ?", (mp, r["external_id"])).fetchone()
            replaces = old["replaces"] if old else (_webhook_twin(conn, r, used) if mp == "payhip" else None)
            if replaces:
                used.add(replaces)
            # A sale the API already reported stays "automatic"; the file only fills in what the API left out.
            source = "api" if old and old["source"] == "api" else "import"
            conn.execute(
                """INSERT INTO marketplace_sales (channel, external_id, product_id, gross_cents, currency, fee_cents, refunded_cents, status, env,
                   created_at, synced_at, units, source, import_id, royalty_cents, discover, title, replaces, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'live', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (channel, external_id) DO UPDATE SET gross_cents = excluded.gross_cents, fee_cents = COALESCE(excluded.fee_cents, fee_cents),
                   refunded_cents = MAX(refunded_cents, excluded.refunded_cents), status = excluded.status, units = excluded.units,
                   source = excluded.source, import_id = excluded.import_id, royalty_cents = excluded.royalty_cents,
                   discover = COALESCE(excluded.discover, discover), synced_at = excluded.synced_at, note = excluded.note,
                   product_id = COALESCE(excluded.product_id, product_id)""",
                (mp, r["external_id"], r["product_id"], r["gross"], r["currency"], r["fee"], r["refunded"], r["status"], r["at"].isoformat(timespec="seconds"),
                 t, r["units"], source, import_id, r["royalty"], r.get("discover"), r["title"], replaces, r["note"]))
            if old:
                updated += 1
            else:
                added += 1
            if r.get("key") and marketplaces.sold_there(conn, mp, r["product_id"], r["key"]):
                found.append(r["product_id"])
        conn.execute("UPDATE sales_imports SET added = ?, updated = ? WHERE id = ?", (added, updated, import_id))
        log_event(conn, None, "sales_imported", f"{label}: {added} new, {updated} updated")
    covers = f" for {_months_text(ctx['months'])}" if ctx["months"] else ""
    parts = [f"{label}{covers}: {added} new row(s)" + (f", {updated} updated" if updated else "")]
    if other:
        names = ", ".join(f"\"{n[:60]}\"" for n in list(other)[:3])
        parts.append(f"{sum(other.values())} row(s) skipped because they aren't YieldFlow products ({names}{', ...' if len(other) > 3 else ''})")
    if not rows and not other:
        parts.append("the report has no sales in it")
    if found:
        parts.append(f"{len(found)} product(s) are now marked as on sale there, because this report shows them selling")
    return {"already": False, "marketplace": mp, "report": report, "added": added, "updated": updated, "skipped": sum(other.values()),
            "other": list(other), "message": ". ".join(parts) + "."}
