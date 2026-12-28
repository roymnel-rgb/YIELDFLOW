"""The sales ledger and the report importer: revenue is never confused with profit, imported is never called live, nothing counts twice.

Every sale and every report in this file is TEST DATA. The reports are built from the column names in each
marketplace's help pages; none is a real export.
"""
from __future__ import annotations

import csv
import io
import json

import pytest
from conftest import _ago, finished, on_sale, sold
from test_more_marketplaces import FakeGumroad

from yieldflow import finance, sales_import
from yieldflow.publishing import distribution

ASIN = "B0TESTBOOK"


def adds_up(rep):
    """gross - refunds - fees - held = net, in every total of a report."""
    totals = list(rep["currencies"].values()) + [t for per in rep["marketplaces"].values() for t in per.values()]
    totals += [m for p in rep["products"] for m in p["money"].values()]
    for t in totals:
        assert t["gross"] - t["refunded"] - t["fees"] - t["held"] == t["net"], t
    return rep


def webhook_sale(conn, pid, gross=399, fee=20, status="completed", refunded=0, at=0.0, env="live", channel="payhip", n=1, currency="USD"):
    """A sale that reached the own store's database: PayPal's, or Payhip's webhook."""
    with conn:
        conn.execute("INSERT INTO sales VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, 'US', ?, ?, ?, ?)",
                     (n, channel, f"T{n}", pid, gross, currency, fee, None if fee is None else gross - fee, refunded, status, env, _ago(at), _ago(at), _ago(0)))


# --------------------------------------------------------------- the money

def test_revenue_net_and_profit_are_three_different_numbers(conn, cfg):
    pid = finished(conn)
    sold(conn, pid, cents=1000, fee=209)
    sold(conn, pid, cents=1000, fee=209, status="refunded", refunded=1000)
    sold(conn, pid, "kdp", cents=1998, fee=None, units=2, royalty=630, source="import")
    finance.add_cost(conn, 5.00, "usd", "Proof copy")
    t = adds_up(finance.report(conn, cfg))["currencies"]["USD"]
    assert (t["gross"], t["refunded"], t["net"]) == (3998, 1000, 791 + 630)
    assert t["fees"] == 209 + (1998 - 630), "Gumroad's fee, and what Amazon kept"
    assert t["royalties"] == 630 and t["units"] == 4 and t["refunds"] == 1
    assert t["estimated_fees"] == 59, "the card fee a refund doesn't bring back (2.9% + $0.30)"
    assert t["costs"] == 500 and t["profit"] == t["net"] - 59 - 500
    text = finance.format_text(finance.report(conn, cfg))
    assert "Gross revenue (what buyers paid)" in text and "Estimated profit before tax" in text and "book royalties" in text


def test_currencies_are_never_added_together(conn, cfg):
    pid = finished(conn)
    sold(conn, pid, cents=1000, fee=100)
    sold(conn, pid, "google_books", cents=900, fee=None, royalty=630, currency="EUR", source="import")
    rep = adds_up(finance.report(conn, cfg))
    assert {c: t["net"] for c, t in rep["currencies"].items()} == {"USD": 900, "EUR": 630}
    assert set(rep["products"][0]["money"]) == {"USD", "EUR"}


def test_test_money_never_reaches_the_report(conn, cfg):
    pid = finished(conn)
    sold(conn, pid, env="sandbox")
    webhook_sale(conn, pid, env="sandbox", channel="paypal")
    rep = finance.report(conn, cfg)
    assert rep["count"] == 0 and rep["currencies"] == {} and rep["products"] == []
    assert "No sales recorded yet" in finance.format_text(rep)


def test_money_in_dispute_is_not_counted_as_earned(conn, cfg):
    pid = finished(conn)
    sold(conn, pid, cents=1000, fee=209, status="disputed")
    rep = adds_up(finance.report(conn, cfg))
    t = rep["currencies"]["USD"]
    assert (t["net"], t["held"]) == (0, 791) and rep["attention"][0]["status"] == "disputed"
    assert "in dispute, not counted yet" in finance.format_text(rep)


def test_a_fee_nobody_reported_is_estimated_and_labelled(conn, cfg):
    pid = finished(conn)
    sold(conn, pid, cents=999, fee=None)
    t = adds_up(finance.report(conn, cfg))["currencies"]["USD"]
    assert t["fees_unknown"] == 1 and t["net"] == 999 and t["profit"] == 790, "9.99 - 12.9% - 0.80"
    assert "without a reported fee" in finance.format_text(finance.report(conn, cfg))


def test_payhips_webhook_leaves_out_paypals_fee_so_it_is_estimated(conn, cfg):
    pid = finished(conn)
    webhook_sale(conn, pid, gross=1000, fee=50)
    t = finance.report(conn, cfg)["currencies"]["USD"]
    paypal = round(1000 * cfg.paypal_fee_percent / 100 + cfg.paypal_fixed_fee * 100)
    assert t["fees"] == 50 and t["estimated_fees"] == paypal > 0


def test_best_sellers_and_products_that_sell_nothing(conn, cfg):
    a, b = finished(conn, "a", title="A"), finished(conn, "b", title="B")
    c = finished(conn, "c", title="C")
    for pid, days in ((a, 60), (b, 60), (c, 5)):
        on_sale(conn, pid, days=days)
    sold(conn, a, units=3)
    rep = finance.report(conn, cfg)
    assert [p["title"] for p in rep["products"]] == ["A"]
    assert [(q["title"], q["slow"]) for q in rep["no_sales"]] == [("B", True), ("C", False)], "5 days is too early to call it slow"


def test_months_include_the_empty_ones(conn, cfg):
    pid = finished(conn)
    sold(conn, pid, days=0)
    months = finance.report(conn, cfg)["months"]
    assert len(months) == 12 and months[-1]["units"] == 1 and sum(m["units"] for m in months[:-1]) == 0


def test_costs_need_an_amount_and_a_reason(conn):
    for amount, note in ((0, "x"), (-5, "x"), (5, "  ")):
        with pytest.raises(ValueError):
            finance.add_cost(conn, amount, "USD", note)


# ------------------------------------------------------- where it came from

def test_imported_figures_are_never_called_live(conn, cfg):
    finished(conn, title="Moving House Planner")
    sales_import.import_report(conn, cfg, "kdp.xlsx", kdp([kdp_row("Moving House Planner")]))
    rep = finance.report(conn, cfg)
    assert rep["recent"][0]["source"] == "imported" and rep["freshness"]["kdp"]["how"] is None
    said = finance.source_text(rep["freshness"]["kdp"])
    assert "imported by you" in said and said.endswith("not live") and "automatic" not in said
    assert finance.source_text(rep["freshness"]["payhip"]) == "no sales data yet"


def test_fetching_reports_each_marketplace_on_its_own(conn, cfg):
    pid = finished(conn)
    on_sale(conn, pid, key="g1")
    cfg.secrets["gumroad"] = {"access_token": "TEST-TOKEN-0123456789"}
    fake = FakeGumroad(sales=[{"id": "s1", "product_id": "g1", "price": 999, "gumroad_fee": 209, "currency_symbol": "$", "created_at": "2026-12-20T10:00:00Z"}])
    came, wrong = finance.fetch(conn, cfg, gumroad_client=lambda token: fake)
    assert came == ["Gumroad: 1 transaction(s) read"] and wrong == []
    assert finance.report(conn, cfg)["currencies"]["USD"]["net"] == 790
    assert "fetched automatically, last at" in finance.source_text(finance.freshness(conn, cfg)["gumroad"])


def test_a_marketplace_that_does_not_answer_is_explained_and_nothing_is_lost(conn, cfg):
    pid = finished(conn)
    sold(conn, pid)
    cfg.secrets["gumroad"] = {"access_token": "TEST-TOKEN-0123456789"}
    on_sale(conn, pid, key="g1")

    class Down:
        def sales(self):
            raise OSError("connection refused")

    came, wrong = finance.fetch(conn, cfg, gumroad_client=lambda token: Down())
    assert came == [] and wrong and wrong[0].startswith("Gumroad: ") and "TEST-TOKEN" not in wrong[0]
    assert finance.report(conn, cfg)["count"] == 1


# ---------------------------------------------------------- report builders

def table(cols, rows):
    out = io.StringIO()
    w = csv.DictWriter(out, cols, restval="")
    w.writeheader()
    w.writerows(rows)
    return out.getvalue().encode()


PAYHIP = ["First Name", "Last Name", "Email", "Items in Cart", "Num of Items in Cart", "Currency", "Amount Gross", "Amount Net", "PayPal/Stripe Fee",
          "Payhip Fee", "Status", "Date", "IP Address"]
GUMROAD = ["Purchase ID", "Item Name", "Buyer Name", "Buyer Email", "Purchase Date", "Sale Price ($)", "Fees ($)", "Net Total ($)", "Partial Refund ($)",
           "Fully Refunded?", "Disputed?", "Dispute Won?", "Discover?", "Quantity"]
GOOGLE = ["Transaction Date", "Id", "Product", "Type", "Preorder", "Qty", "Primary ISBN", "Title", "Author", "List Price Currency", "List Price",
          "Publisher Revenue", "Payment Currency", "Payment Amount"]
KDP = ["Title", "Author", "ASIN/ISBN", "Marketplace", "Units Sold", "Units Refunded", "Net Units Sold", "Royalty Type", "Transaction Type", "Currency",
       "Average List Price without tax", "Average Manufacturing Cost", "Royalty"]


def payhip(*rows):
    base = {"First Name": "Test", "Last Name": "Buyer", "Email": "buyer@example.test", "Num of Items in Cart": "1", "Currency": "USD", "Amount Gross": "3.99",
            "Amount Net": "3.16", "PayPal/Stripe Fee": "0.63", "Payhip Fee": "0.20", "Status": "Paid", "Date": "2026-12-20 10:00:00", "IP Address": "192.0.2.1"}
    return table(PAYHIP, [{**base, **r} for r in rows])


def gumroad_csv(*rows):
    base = {"Purchase ID": "p1", "Buyer Name": "Test Buyer", "Buyer Email": "buyer@example.test", "Purchase Date": "2026-12-20", "Sale Price ($)": "9.99",
            "Fees ($)": "2.09", "Partial Refund ($)": "0", "Fully Refunded?": "0", "Disputed?": "0", "Dispute Won?": "0", "Discover?": "0", "Quantity": "1"}
    return table(GUMROAD, [{**base, **r} for r in rows] + [{"Purchase ID": "", "Item Name": "Totals", "Sale Price ($)": "9.99"}])


def google(*rows):
    base = {"Transaction Date": "2026-12-20", "Id": "GGK.1", "Type": "Sale", "Qty": "1", "Primary ISBN": "GGKEY:1", "List Price Currency": "USD",
            "List Price": "9.99", "Publisher Revenue": "6.99", "Payment Currency": "USD", "Payment Amount": "6.99"}
    data = table(GOOGLE, [{**base, **r} for r in rows]).decode()
    return data.replace(",", "\t").encode("utf-16")        # Google's report is tab-separated UTF-16


def kdp_row(title, sold_=2, back=0, royalty=6.30, **kw):
    return {"Title": title, "ASIN/ISBN": ASIN, "Marketplace": "Amazon.com", "Units Sold": sold_, "Units Refunded": back, "Net Units Sold": sold_ - back,
            "Royalty Type": "60%", "Transaction Type": "Standard - Paperback", "Currency": "USD", "Average List Price without tax": 9.99, "Royalty": royalty, **kw}


def kdp(rows, title="Royalty report for December 2026", sheets=("Combined Sales", "Paperback Royalty")):
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name in sheets:                                    # the same sales on both sheets, as Amazon does it
        ws = wb.create_sheet(name)
        ws.append([title])
        ws.append(KDP)
        for r in rows:
            ws.append([r.get(c) for c in KDP])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def load(conn, cfg, data, name="report.csv", month=None):
    return sales_import.import_report(conn, cfg, name, data, month)


# ------------------------------------------------------------ each report

def test_payhip_export(conn, cfg):
    pid = finished(conn, title="Moving House Checklist")
    r = load(conn, cfg, payhip({"Items in Cart": "Moving House Checklist"},
                               {"Items in Cart": "Moving House Checklist", "Status": "Refunded", "Date": "2026-12-21 10:00:00"},
                               {"Items in Cart": "Somebody's knitting pattern", "Date": "2026-12-22 10:00:00"}))
    assert (r["marketplace"], r["added"], r["skipped"]) == ("payhip", 2, 1) and "aren't YieldFlow products" in r["message"]
    t = adds_up(finance.report(conn, cfg))["currencies"]["USD"]
    assert (t["gross"], t["refunded"], t["net"]) == (798, 399, 316) and finance.report(conn, cfg)["products"][0]["id"] == pid


def test_gumroad_export(conn, cfg):
    finished(conn, title="Moving House Checklist")
    r = load(conn, cfg, gumroad_csv({"Item Name": "Moving House Checklist", "Discover?": "1"},
                                    {"Purchase ID": "p2", "Item Name": "Moving House Checklist", "Partial Refund ($)": "4.00"},
                                    {"Purchase ID": "p3", "Item Name": "Moving House Checklist", "Disputed?": "1"}))
    assert r["added"] == 3
    rep = adds_up(finance.report(conn, cfg))
    assert rep["discover_units"] == 1 and rep["marketplaces"]["gumroad"]["USD"]["refunded"] == 400
    assert [a["status"] for a in rep["attention"]] == ["disputed"]


def test_google_play_books_report(conn, cfg):
    finished(conn, title="Moving House Planner")
    r = load(conn, cfg, google({"Title": "Moving House Planner"},
                               {"Title": "Moving House Planner", "Id": "GGK.2"},
                               {"Title": "Moving House Planner", "Id": "GGK.2", "Type": "Refund", "Publisher Revenue": "-6.99", "Payment Amount": "-6.99"}))
    assert (r["marketplace"], r["added"]) == ("google_books", 3)
    t = adds_up(finance.report(conn, cfg))["marketplaces"]["google_books"]["USD"]
    assert (t["net"], t["royalties"], t["refunds"]) == (699, 699, 1)


def test_kdp_workbook(conn, cfg):
    on_sale(conn, finished(conn, title="Moving House Planner"), "kdp", state="awaiting_owner")
    r = load(conn, cfg, kdp([kdp_row("Moving House Planner", 3, 1), kdp_row("Another author's novel", 5, **{"ASIN/ISBN": "B0OTHERBOOK"[:10]})]), "KDP_Royalties.xlsx")
    assert (r["report"], r["added"], r["skipped"]) == ("kdp_royalties", 1, 1), "the same sales on two sheets count once"
    row = conn.execute("SELECT * FROM marketplace_sales").fetchone()
    assert (row["units"], row["royalty_cents"], row["created_at"][:7], row["source"]) == (2, 630, "2026-12", "import")
    listing = conn.execute("SELECT * FROM listings WHERE marketplace = 'kdp'").fetchone()
    assert listing["state"] == "published" and listing["external_key"] == ASIN and "now marked as on sale" in r["message"]
    t = adds_up(finance.report(conn, cfg))["currencies"]["USD"]
    assert (t["net"], t["gross"], t["refunded"]) == (630, 2997, 999)


def test_kdp_report_without_a_month_asks_for_it(conn, cfg):
    finished(conn, title="Moving House Planner")
    data = kdp([kdp_row("Moving House Planner")], title="Royalty report")
    with pytest.raises(sales_import.ImportProblem, match="Which month"):
        load(conn, cfg, data, "report.xlsx")
    assert load(conn, cfg, data, "report.xlsx", month="2026-11")["added"] == 1
    assert conn.execute("SELECT created_at FROM marketplace_sales").fetchone()[0].startswith("2026-11")
    with pytest.raises(sales_import.ImportProblem, match="2026-12"):
        load(conn, cfg, data, "report.xlsx", month="Nov")


# ----------------------------------------------------- nothing counts twice

def test_the_same_file_twice_counts_once(conn, cfg):
    finished(conn, title="Moving House Checklist")
    data = payhip({"Items in Cart": "Moving House Checklist"})
    assert load(conn, cfg, data)["added"] == 1
    again = load(conn, cfg, data, "renamed.csv")
    assert again["already"] and "already imported" in again["message"]
    assert finance.report(conn, cfg)["count"] == 1


def test_a_newer_export_updates_what_it_repeats(conn, cfg):
    finished(conn, title="Moving House Checklist")
    one = {"Items in Cart": "Moving House Checklist"}
    load(conn, cfg, payhip(one))
    r = load(conn, cfg, payhip({**one, "Status": "Refunded"}, {**one, "Date": "2026-12-23 09:00:00"}))
    assert (r["added"], r["updated"]) == (1, 1)
    rep = adds_up(finance.report(conn, cfg))
    assert rep["currencies"]["USD"]["refunded"] == 399 and rep["currencies"]["USD"]["net"] == 316


def test_two_identical_sales_in_one_export_are_two_sales(conn, cfg):
    finished(conn, title="Moving House Checklist")
    one = {"Items in Cart": "Moving House Checklist"}
    assert load(conn, cfg, payhip(one, one))["added"] == 2


def test_a_payhip_sale_seen_by_webhook_and_in_the_export_is_one_sale(conn, cfg):
    pid = finished(conn, title="Moving House Checklist")
    with conn:
        conn.execute("INSERT INTO sales VALUES (1, 'payhip', 'T1', NULL, ?, 399, 'USD', 20, 379, 0, 'completed', 'US', 'live', ?, ?, ?)",
                     (pid, "2026-12-20T18:30:00+00:00", _ago(0), _ago(0)))
    load(conn, cfg, payhip({"Items in Cart": "Moving House Checklist"}))
    rep = adds_up(finance.report(conn, cfg))
    assert rep["count"] == 1 and rep["currencies"]["USD"]["net"] == 316 and rep["currencies"]["USD"]["estimated_fees"] == 0
    load(conn, cfg, payhip({"Items in Cart": "Moving House Checklist"}, {"Items in Cart": "Moving House Checklist", "Date": "2026-12-26 10:00:00"}))
    assert finance.report(conn, cfg)["count"] == 2, "a sale six days later is another sale"


def test_a_gumroad_sale_from_the_api_is_not_doubled_by_the_csv(conn, cfg):
    sold(conn, finished(conn, title="Moving House Checklist"), cents=999, fee=None, ext="p1")
    r = load(conn, cfg, gumroad_csv({"Item Name": "Moving House Checklist"}))
    assert (r["added"], r["updated"]) == (0, 1)
    row = finance.ledger(conn)[0]
    assert row["fee"] == 209 and row["source"] == "automatic", "the file filled in the fee; the sale still came from the API"


# --------------------------------------------------------------- bad files

@pytest.mark.parametrize("name,data,says", [
    ("empty.csv", b"", "empty"),
    ("huge.csv", b"x" * (sales_import.MAX_BYTES + 1), "over 10 MB"),
    ("holiday.csv", b"Day,Weather\nMonday,Rain\n", "doesn't recognise"),
    ("photo.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "isn't a CSV or Excel report"),
    ("broken.xlsx", b"PK\x03\x04 not really a zip", "could not be opened"),
    ("words.csv", payhip({"Items in Cart": "Moving House Checklist", "Amount Gross": "lots"}), "isn't an amount"),
    ("date.csv", payhip({"Items in Cart": "Moving House Checklist", "Date": "yesterday"}), "isn't a date"),
    ("half.csv", payhip({"Items in Cart": "Moving House Checklist"}, {"Items in Cart": "Moving House Checklist", "Amount Gross": "???"}), "isn't an amount"),
    ("nocurrency.csv", b"Items in Cart,Amount Gross\nMoving House Checklist,3.99\n", "is missing"),
    ("noroyalty.xlsx", kdp([{**kdp_row("Moving House Checklist"), "Royalty": None}]), "Prior Months' Royalties"),
])
def test_a_bad_file_is_explained_and_changes_nothing(conn, cfg, name, data, says):
    finished(conn, title="Moving House Checklist")
    with pytest.raises(sales_import.ImportProblem, match=says):
        load(conn, cfg, data, name)
    assert conn.execute("SELECT COUNT(*) FROM marketplace_sales").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM sales_imports").fetchone()[0] == 0


def test_a_failure_while_writing_undoes_the_whole_import(conn, cfg, monkeypatch):
    finished(conn, title="Moving House Checklist")
    monkeypatch.setattr(sales_import, "log_event", lambda *a: (_ for _ in ()).throw(RuntimeError("disk full")))
    with pytest.raises(RuntimeError):
        load(conn, cfg, payhip({"Items in Cart": "Moving House Checklist"}))
    assert conn.execute("SELECT COUNT(*) FROM marketplace_sales").fetchone()[0] == 0
    monkeypatch.undo()
    assert load(conn, cfg, payhip({"Items in Cart": "Moving House Checklist"}))["added"] == 1, "and it can be tried again"


def test_buyers_private_details_are_never_stored(conn, cfg):
    finished(conn, title="Moving House Checklist")
    load(conn, cfg, payhip({"Items in Cart": "Moving House Checklist", "Email": "private.person@example.test", "First Name": "Zebediah"}))
    load(conn, cfg, gumroad_csv({"Item Name": "Moving House Checklist", "Buyer Email": "private.person@example.test", "Buyer Name": "Zebediah"}))
    everything = json.dumps([[tuple(r) for r in conn.execute(f"SELECT * FROM {t[0]}")] for t in
                             conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()], default=str)
    assert "private.person" not in everything and "Zebediah" not in everything and "192.0.2.1" not in everything


def test_a_title_two_products_share_is_never_guessed(conn, cfg):
    finished(conn, "a", title="Moving House Checklist")
    finished(conn, "b", title="Moving house checklist!")
    r = load(conn, cfg, payhip({"Items in Cart": "Moving House Checklist"}))
    assert r["added"] == 0 and r["skipped"] == 1


def test_every_report_belongs_to_a_known_marketplace():
    assert set(sales_import.REPORTS) == set(sales_import.READERS)
    assert {v[0] for v in sales_import.REPORTS.values()} <= set(distribution.NAMES)


@pytest.mark.parametrize("text,want", [("$1,234.50", 123450), ("(3.99)", -399), ("-3.99", -399), ("3,99", 399), ("1.234,50", 123450), ("1,234", 123400),
                                       ("", None), ("N/A", None), (None, None), (3.99, 399), ("€9.99", 999)])
def test_amounts(text, want):
    assert sales_import.cents(text, "x") == want


@pytest.mark.parametrize("text,want", [("Royalties December 2026", "2026-12"), ("KDP_2026-11.xlsx", "2026-11"), ("Prior_Months_Royalties_Dec_2026", "2026-12"),
                                       ("202611.xlsx", "2026-11"), ("Sept. 2026", "2026-09"), ("Marketplace 2026", None), ("report", None),
                                       ("id 20261234", None), ("downloaded 2026-12-05", None)])
def test_finding_the_month(text, want):
    assert sales_import.report_month(text) == want
