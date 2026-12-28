"""Live monitor: progress reporting, snapshot, terminal view and local web page.

Products, research responses, marketplaces and sales rows here are TEST
FIXTURES, not real data.
"""
from __future__ import annotations

import http.client
import json
import threading

from conftest import FakeLLM, write_brief
from test_marketplaces import FakeMarketplace
from test_research_engine import TODAY, FixtureHttp, setup

from yieldflow import autopilot, monitor, pipeline, progress
from yieldflow.db import now
from yieldflow.publishing import marketplaces as mk
from yieldflow.research import engine


def _prog(conn, task):
    return conn.execute("SELECT * FROM progress WHERE task = ?", (task,)).fetchone()


def test_empty_database_shows_no_data_not_numbers(cfg, conn):
    snap = monitor.snapshot(conn, cfg)
    assert snap["products"] == [] and snap["progress"] == [] and snap["research"]["top"] == []
    assert snap["sales"]["count"] == 0 and snap["sales"]["currencies"] == {}
    assert snap["worker"]["current"] is None and snap["worker"]["busy"] is False
    text = monitor.render_text(snap, 100)
    assert "no data: no real sales recorded yet" in text
    assert "no data: no idea has been scored yet" in text
    assert "no products yet" in text and "nothing in progress" in text


def test_production_reports_real_step_progress(cfg, conn):
    write_brief(cfg, "moving-one")
    write_brief(cfg, "moving-two")
    seen = []

    class WatchingLLM(FakeLLM):
        def generate_json(self, *a, **k):
            row = _prog(conn, "produce")
            seen.append((row["state"], row["done"], row["total"], row["detail"]))
            return super().generate_json(*a, **k)

    pipeline.run_once(conn, cfg, WatchingLLM(unique_titles=True))
    # 2 products x 4 steps (write, design, check, prepare listing)
    assert seen[0][:3] == ("running", 0, 8)
    assert "Writing the content" in seen[0][3]
    stages = dict(conn.execute("SELECT id, stage FROM products").fetchall())
    # The fixture content is near-identical, so the second product fails the
    # originality check: its last step drops out of the total.
    assert stages == {"moving-one": "awaiting_publish", "moving-two": "qa_failed"}
    row = _prog(conn, "produce")
    assert (row["state"], row["done"], row["total"]) == ("finished", 7, 7)
    snap = monitor.snapshot(conn, cfg)
    bar = next(p for p in snap["progress"] if p["task"] == "produce")
    assert bar["percent"] == 100
    by_id = {p["id"]: p for p in snap["products"]}
    assert by_id["moving-one"]["step"] == 4 and by_id["moving-one"]["now"] == "Waiting for your approval"
    assert by_id["moving-two"]["problem"] and by_id["moving-two"]["command"] == "yieldflow show moving-two"
    assert "original" in by_id["moving-two"]["now"], "the failed QA check is named"
    assert snap["errors_24h"] == 1
    assert any(n["command"] == "yieldflow show moving-two" for n in snap["needs_you"])


def test_nothing_to_make_leaves_no_progress_bar(cfg, conn):
    pipeline.run_once(conn, cfg, FakeLLM())
    assert _prog(conn, "produce") is None


def test_research_reports_progress_and_sources(home, monkeypatch):
    cfg, conn = setup(home, monkeypatch, {"job-interview-checklist"})
    http = FixtureHttp(views={"Job_interview": (2500, 2300, False)}, books={"job interview": 400}, hn={"job interview": 20})
    details = []
    real = engine.evaluate_one

    def watch(conn_, cfg_, http_, oid, today=None, feed=None):
        details.append(_prog(conn, "research")["detail"])
        return real(conn_, cfg_, http_, oid, today, feed)

    monkeypatch.setattr(engine, "evaluate_one", watch)
    engine.run_research(conn, cfg, http, TODAY)
    assert details and details[0].startswith("Measuring demand: ")
    row = _prog(conn, "research")
    assert row["state"] == "finished" and row["done"] == row["total"] == 1
    assert "1 idea(s) checked" in row["detail"]
    snap = monitor.snapshot(conn, cfg)
    top = snap["research"]["top"][0]
    assert top["wikipedia_views_per_day"] == 2500
    assert "Wikimedia Pageviews" in top["sources"] and top["checked_at"]
    assert snap["activity"][0]["text"].startswith("Market research finished")


def test_journey_follows_approval_upload_and_verification(cfg, conn):
    write_brief(cfg, "moving-house")
    pipeline.run_once(conn, cfg, FakeLLM())
    mk.ensure_listings(conn, cfg)
    snap = monitor.snapshot(conn, cfg)
    p = snap["products"][0]
    assert p["step"] == 4 and p["command"] == "yieldflow approve moving-house"
    assert any("waiting for your approval" in n["what"] for n in snap["needs_you"])

    mk.decide(conn, cfg, "moving-house", ["payhip"])
    assert monitor.snapshot(conn, cfg)["products"][0]["step"] == 5

    mk.publish_approved(conn, cfg, {"payhip": FakeMarketplace()})
    row = _prog(conn, "publish")
    assert (row["state"], row["done"], row["total"]) == ("finished", 1, 1)
    snap = monitor.snapshot(conn, cfg)
    assert snap["products"][0]["step"] == 6
    assert snap["uploads"][0]["url"] == "https://payhip.com/b/TeSt1"

    mk.verify_published(conn, cfg, fetch=lambda url: (200, "<h1>Moving House Checklist</h1>"))
    snap = monitor.snapshot(conn, cfg)
    assert snap["products"][0]["step"] == 7 and snap["products"][0]["now"] == "Live and for sale"
    assert "live (checked)" in snap["uploads"][0]["status"]
    assert not snap["needs_you"]


def test_upload_needing_owner_is_shown(cfg, conn):
    write_brief(cfg, "moving-house")
    pipeline.run_once(conn, cfg, FakeLLM())
    mk.ensure_listings(conn, cfg)
    mk.decide(conn, cfg, "moving-house", ["payhip"])
    try:
        mk.publish_approved(conn, cfg, {"payhip": FakeMarketplace(raise_owner=True)})
    except Exception:
        pass
    assert _prog(conn, "publish")["detail"] == "waiting for you"
    snap = monitor.snapshot(conn, cfg)
    assert snap["products"][0]["problem"]
    assert snap["uploads"][0]["problem"] == "sign in to Payhip"


def test_a_book_ready_to_upload_is_a_task_not_a_problem(cfg, conn):
    write_brief(cfg, "moving-house")
    pipeline.run_once(conn, cfg, FakeLLM())
    mk.ensure_listings(conn, cfg)
    mk.decide(conn, cfg, "moving-house", ["kdp"])
    mk.publish_approved(conn, cfg)
    snap = monitor.snapshot(conn, cfg)
    assert snap["products"][0]["where"] == {"Amazon KDP": "ready for you to upload", "Payhip": "not selected"}
    assert not snap["products"][0]["problem"] and snap["uploads"][0]["problem"] is None
    (need,) = snap["needs_you"]
    assert "ready for you to upload on Amazon KDP (about 10 minutes each)" in need["what"]


def test_running_job_and_worker_lock(cfg, conn):
    with conn:
        conn.execute("INSERT INTO jobs (kind, key, state, next_run_at, started_at, created_at, updated_at)"
                     " VALUES ('research', 'periodic:research', 'running', ?, ?, ?, ?)", (now(), now(), now(), now()))
    progress.begin(conn, "research", "Checking market demand", 10)
    progress.update(conn, "research", done=3, detail="Measuring demand: Job interview")
    with pipeline.single_instance(cfg.lock_path):
        assert monitor.worker_running(cfg) is True
        snap = monitor.snapshot(conn, cfg)
        assert snap["worker"]["current"]["label"] == "Checking market demand"
        assert not snap["worker"]["current"]["interrupted"]
        bar = snap["progress"][0]
        assert (bar["state"], bar["percent"]) == ("running", 30)
        assert "3/10" in monitor.render_text(snap, 100)
    # Worker gone (power cut): shown as interrupted, not as still working.
    assert monitor.worker_running(cfg) is False
    snap = monitor.snapshot(conn, cfg)
    assert snap["worker"]["current"]["interrupted"] and snap["progress"][0]["state"] == "interrupted"
    assert "interrupted" in monitor.render_text(snap, 100)


def test_next_pass_marks_leftover_progress_interrupted(cfg, conn):
    progress.begin(conn, "produce", "Making products", 4)
    autopilot.run(conn, autopilot.Ctx(cfg, FakeLLM(), extra={}), max_jobs=0)
    assert _prog(conn, "produce")["state"] == "interrupted"


def test_unknown_total_is_not_a_percentage(cfg, conn):
    progress.begin(conn, "research", "Checking market demand", None, "Looking for new product ideas")
    snap = monitor.snapshot(conn, cfg, lock_probe=False)
    assert snap["progress"][0]["percent"] is None
    text = monitor.render_text(snap, 100)
    assert "<=>" in text and "%" not in text.split("WORKING ON NOW")[1].split("PRODUCTS")[0]


def test_progress_never_breaks_the_work(cfg, conn):
    with conn:
        conn.execute("DROP TABLE progress")
    progress.begin(conn, "x", "label", 3)
    progress.update(conn, "x", done=1)
    progress.finish(conn, "x")
    with progress.Tracker(conn, "y", "label", 1) as t:
        t.step("item")
    assert monitor.snapshot(conn, cfg)["progress"] == []


def test_sales_only_real_money_counts(cfg, conn):
    def sale(i, env, status="completed"):
        conn.execute("INSERT INTO sales (store_sale_id, channel, external_id, product_id, gross_cents, currency, fee_cents,"
                     " status, env, created_at, updated_at, synced_at) VALUES (?, 'paypal', ?, 'p', 499, 'USD', 50, ?, ?, ?, ?, ?)",
                     (i, f"X{i}", status, env, now(), now(), now()))
    with conn:
        sale(1, "sandbox")
    snap = monitor.snapshot(conn, cfg)
    assert snap["sales"]["count"] == 0 and snap["sales"]["test_sales"] == 1
    assert "TEST 4.99 USD" in monitor.render_text(snap)
    with conn:
        sale(2, "live")
    s = monitor.snapshot(conn, cfg)["sales"]
    assert s["count"] == 1 and s["currencies"]["USD"]["gross"] == "4.99" and s["currencies"]["USD"]["net"] == "4.49"


def test_event_descriptions_are_plain_english():
    assert monitor.describe_event("stage:qa_failed", "", "Budget planner") == ("Budget planner: failed the quality check", "error")
    assert monitor.describe_event("listing:payhip:verified", "https://x", "T")[0] == "T: Payhip listing live (checked)"
    assert monitor.describe_event("research_run", "not json", None)[0] == "Market research finished"
    assert monitor.describe_event("owner_needed", "sign in", None)[1] == "attention"
    assert monitor.describe_event("something_new", "", None)[0] == "something new"


def _get(port, path, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request("GET", path, headers={"Host": host or f"127.0.0.1:{port}"})
    r = c.getresponse()
    return r.status, r.read()


def test_web_page_is_local_read_only_and_safe(cfg, conn):
    write_brief(cfg, "moving-house")
    pipeline.run_once(conn, cfg, FakeLLM())
    server = monitor.make_server(cfg, port=0)
    port = server.server_address[1]
    assert server.server_address[0] == "127.0.0.1"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status, body = _get(port, "/")
        assert status == 200 and b"YieldFlow live monitor" in body
        assert b"innerHTML" not in body, "values must be set with textContent"
        status, body = _get(port, "/snapshot.json")
        snap = json.loads(body)
        assert status == 200 and snap["products"][0]["title"] == "Moving House Checklist"
        assert _get(port, "/health")[1] == monitor.SIGNATURE.encode()
        assert _get(port, "/", host="evil.example")[0] == 403
        assert _get(port, "/nope")[0] == 404
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        c.request("POST", "/snapshot.json", body=b"{}")
        assert c.getresponse().status == 501, "the monitor cannot change anything"
    finally:
        server.shutdown()
        server.server_close()


def test_cli_monitor_once(cfg, capsys):
    from yieldflow import cli

    cli.main(["monitor", "--once"])
    out = capsys.readouterr().out
    assert "YieldFlow monitor" in out and "WORKING ON NOW" in out
