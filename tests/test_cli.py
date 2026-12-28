"""The terminal commands for marketplaces and sales. Products, reports and links here are TEST FIXTURES."""
from __future__ import annotations

import pytest
from conftest import finished, on_sale, sold
from test_finance import payhip

from yieldflow import cli, config, control, pipeline
from yieldflow.publishing import distribution
from yieldflow.sales_import import import_report


@pytest.fixture(autouse=True)
def quiet_machine(monkeypatch):
    monkeypatch.setattr(control, "systemctl", lambda *a: False)
    monkeypatch.setattr(pipeline, "rebuild_site", lambda *a: None)
    monkeypatch.setattr("yieldflow.deploy.deploy", lambda cfg: "skipped: test")


@pytest.fixture
def run(capsys):
    """Run a command; returns what it printed. A refusal is returned as "ERROR: ..."."""
    def go(*args):
        try:
            cli.main([str(a) for a in args])
        except SystemExit as e:
            if e.code not in (0, None):
                capsys.readouterr()
                return f"ERROR: {e.code}"
        return capsys.readouterr().out
    return go


def state(ready, mp):
    return ready.conn.execute("SELECT state FROM listings WHERE product_id = ? AND marketplace = ?", (ready.pid, mp)).fetchone()["state"]


def test_from_finished_to_on_sale_in_the_terminal(ready, run):
    out = run("listings")
    assert "Moving House Checklist" in out and "Waiting for approval" in out and "yieldflow approve" in out
    out = run("approve", ready.pid, "--marketplace", "Amazon, payhip")
    assert "Approved for" in out and state(ready, "kdp") == state(ready, "payhip") == "waiting_owner"
    assert "Your turn" in run("status") or "Needs you" in run("status")
    assert "paperback" in run("submitted", ready.pid, "kdp")
    assert "ERROR" in run("listed", ready.pid, "kdp", "https://evil.example/dp/B0ABCDEFGH") and state(ready, "kdp") != "published"
    assert "on sale on Amazon KDP" in run("listed", ready.pid, "kdp", "https://www.amazon.com/dp/B0ABCDEFGH")
    assert "Published successfully" in run("listings") and "https://www.amazon.com/dp/B0ABCDEFGH" in run("listings")


def test_saying_no(ready, run):
    assert "Rejected for Payhip" in run("reject", ready.pid, "--marketplace", "payhip")
    assert state(ready, "payhip") == "rejected" and state(ready, "kdp") == "pending_approval"
    assert run("approve", "ghost").startswith("ERROR: Not found") and "ERROR" in run("approve", ready.pid, "--marketplace", "ebay")


def test_switching_marketplaces(ready, run):
    out = run("marketplaces")
    assert all(name in out for name in distribution.NAMES.values()) and "you upload" in out and "No sales needed first" in out
    run("marketplaces", "on", "google_books")
    cfg = config.load(ready.cfg.home)
    assert distribution.is_enabled(ready.conn, cfg, "google_books")
    run("marketplaces", "off", "google_books")
    assert not distribution.is_enabled(ready.conn, cfg, "google_books")
    assert "Which one?" in run("marketplaces", "on") and "ERROR" in run("marketplaces", "on", "ebay")


def test_eligibility_and_confirming(ready, run):
    on_sale(ready.conn, ready.pid)
    out = run("eligibility")
    assert "$0.00 of $100.00" in out and "$0.00 of $50.00" in out and "--confirm gumroad risk_review" in out
    assert "Noted" in run("eligibility", "--confirm", "gumroad", "risk_review")
    assert "✓ Gumroad's risk review" in run("eligibility")
    assert "Taken back" in run("eligibility", "--confirm", "gumroad", "risk_review", "--undo")
    assert "ERROR" in run("eligibility", "--confirm", "gumroad", "balance")


def test_sales_from_a_report_to_profit(ready, run, tmp_path):
    f = tmp_path / "customers.csv"
    f.write_bytes(payhip({"Items in Cart": "Moving House Checklist"}))
    assert "1 new row(s)" in run("import-sales", f) and "already imported" in run("import-sales", f)
    assert "Saved: 1.00 USD" in run("cost", "1.00", "Proof copy")
    out = run("sales")
    assert "Gross revenue" in out and "3.16" in out and "Estimated profit before tax" in out and "2.16" in out and "not live" in out
    (tmp_path / "bad.csv").write_text("Day,Weather\n1,Rain\n")
    assert "Not imported" in run("import-sales", tmp_path / "bad.csv") and "no file" in run("import-sales", tmp_path / "nothing.csv")
    assert "nothing sold on Amazon in November 2026" in run("import-sales", "--nothing", "2026-11")
    assert "ERROR" in run("import-sales", "--nothing", "November") and "Which file?" in run("import-sales")
    assert "Nothing to fetch" in run("sales", "--sync")


def test_suggestions_and_observations(conn, cfg, run):
    pid = finished(conn, price=5.0)
    assert "Nothing to suggest yet" in run("improve")
    on_sale(conn, pid, "payhip", days=70)
    import_report(conn, cfg, "customers.csv", payhip())                          # no sale in it
    out = run("improve")
    assert "#1" in out and "Why:" in out and "days on sale" in out
    assert "Dismissed" in run("improve", "dismiss", 1) and "no longer open" in run("improve", "accept", 1)
    assert "Which suggestion?" in run("improve", "accept")
    assert "Saved." in run("observe", "Moving house checklist", "Amazon", "Moving Planner", "8.99", "--ratings", "120")
    assert "ERROR" in run("observe", "Moving house checklist", "Amazon", "Moving Planner", "-1")


def test_status_names_the_marketplaces_and_shows_no_secret(conn, cfg, run):
    (cfg.home / "secrets.toml").write_text('[gumroad]\naccess_token = "TEST-TOKEN-0123456789"\n')
    pid = finished(conn)
    sold(conn, pid)
    for command in (["status"], ["listings"], ["marketplaces"], ["eligibility"], ["sales"], ["improve"]):
        assert "TEST-TOKEN" not in run(*command), command
    assert "Marketplaces switched on: " in run("status") and "Gumroad" in run("status")


def test_publish_says_why_nothing_happens(ready, run):
    assert "Nothing approved" in run("publish")
    run("pause")
    assert "nothing is published" in run("publish")
