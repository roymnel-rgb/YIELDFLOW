"""Job queue, START/PAUSE/RESUME/STOP, crash recovery and the autonomous pass."""
from __future__ import annotations

import json

import pytest
from conftest import FakeLLM, write_brief

from yieldflow import autopilot, control, ops, pipeline


class Flag:
    flag = False


def _job(conn, key):
    return conn.execute("SELECT * FROM jobs WHERE key = ? ORDER BY id DESC LIMIT 1", (key,)).fetchone()


def test_enqueue_is_idempotent_per_key(conn):
    assert ops.enqueue(conn, "x", "k1") is not None
    assert ops.enqueue(conn, "x", "k1") is None, "one unfinished job per key"
    assert ops.enqueue(conn, "x", "k2") is not None


def test_success_failure_backoff_and_give_up(conn):
    calls = []

    def boom(conn, ctx, payload):
        calls.append(payload)
        raise ValueError("broken")

    ops.enqueue(conn, "boom", "b", {"n": 1}, max_attempts=2)
    ops.enqueue(conn, "ok", "o")
    out = ops.run_worker(conn, None, {"boom": boom, "ok": lambda c, x, p: "fine"})
    assert [r["job"] for r in out["ran"]] == ["o"]
    j = _job(conn, "b")
    assert j["state"] == "queued" and j["attempts"] == 1 and j["next_run_at"] > j["updated_at"][:19], "retried later, not now"
    assert "broken" in j["last_error"]
    # due again -> second failure -> gives up
    with conn:
        conn.execute("UPDATE jobs SET next_run_at = '2000-01-01T00:00:00+00:00' WHERE key = 'b'")
    ops.run_worker(conn, None, {"boom": boom})
    assert _job(conn, "b")["state"] == "failed"
    assert len(calls) == 2
    assert conn.execute("SELECT COUNT(*) n FROM events WHERE kind = 'job_error'").fetchone()["n"] == 2
    # owner can retry a failed job
    assert ops.retry(conn, _job(conn, "b")["id"])
    assert _job(conn, "b")["state"] == "queued"


def test_backoff_grows_and_is_capped():
    assert ops.backoff_s(1) < ops.backoff_s(2) < ops.backoff_s(3)
    assert ops.backoff_s(50) == ops.BACKOFF_MAX_S


def test_kill_switch_blocks_claims(conn):
    ops.enqueue(conn, "ok", "o")
    control.pause(conn)
    out = ops.run_worker(conn, None, {"ok": lambda *a: 1})
    assert out["paused"] and out["ran"] == []
    control.resume(conn)
    assert ops.run_worker(conn, None, {"ok": lambda *a: 1})["ran"]


def test_power_cut_recovery_costs_no_attempt_but_is_limited(conn):
    ops.enqueue(conn, "x", "k")
    job = ops.claim(conn)
    assert job["state"] == "queued"  # row as read before the claim
    assert _job(conn, "k")["state"] == "running"
    # the laptop loses power here; next start:
    assert ops.recover(conn) == 1
    j = _job(conn, "k")
    assert j["state"] == "queued" and j["attempts"] == 0 and j["interruptions"] == 1
    for _ in range(ops.MAX_INTERRUPTIONS):
        ops.claim(conn)
        ops.recover(conn)
    assert _job(conn, "k")["state"] == "failed", "a job that keeps crashing the machine stops"


def test_owner_needed_waits_without_using_attempts(conn):
    def needs_owner(conn, ctx, payload):
        raise ops.OwnerNeeded("please sign in")

    ops.enqueue(conn, "pub", "p")
    out = ops.run_worker(conn, None, {"pub": needs_owner})
    assert out["waiting_owner"][0]["reason"] == "please sign in"
    j = _job(conn, "p")
    assert j["state"] == "waiting_owner" and j["attempts"] == 0
    assert ops.enqueue(conn, "pub", "p") is None, "no duplicate while waiting"
    assert conn.execute("SELECT 1 FROM events WHERE kind = 'owner_needed'").fetchone()


def test_retry_exception_requeues_without_error(conn):
    def later(conn, ctx, payload):
        raise ops.Retry("quota", after_s=600)

    ops.enqueue(conn, "q", "q")
    out = ops.run_worker(conn, None, {"q": later})
    j = _job(conn, "q")
    assert j["state"] == "queued" and j["attempts"] == 0 and out["failed"] == []


def test_worker_does_not_loop_on_self_requeueing_jobs(conn):
    n = []

    def again(conn, ctx, payload):
        n.append(1)
        ops.enqueue(conn, "again", f"again{len(n)}")

    ops.enqueue(conn, "again", "again0")
    ops.run_worker(conn, None, {"again": again}, max_jobs=50)
    assert len(n) == 1, "new jobs wait for the next pass"


def test_start_pause_resume_stop(conn):
    assert control.state(conn) == "running"
    control.pause(conn)
    assert control.state(conn) == "paused" and control.is_paused(conn)
    control.resume(conn)
    assert control.state(conn) == "running" and not control.is_paused(conn)
    control.stop(conn)
    assert control.state(conn) == "stopped" and control.is_paused(conn)
    with pytest.raises(control.ControlError):
        control.resume(conn)
    control.pause(conn)
    assert control.state(conn) == "stopped", "pause must not downgrade a stop"
    control.start(conn)
    assert control.state(conn) == "running" and not control.is_paused(conn)


def test_stopped_schedules_nothing(conn):
    control.stop(conn)
    assert ops.schedule(conn, [ops.Periodic("x", 60)]) == []
    control.start(conn)
    assert ops.schedule(conn, [ops.Periodic("x", 60)]) == ["x"]
    assert ops.schedule(conn, [ops.Periodic("x", 60)]) == [], "already queued"


def test_periodic_job_waits_its_interval(conn):
    ops.schedule(conn, [ops.Periodic("x", 3600)])
    ops.run_worker(conn, None, {"x": lambda *a: 1})
    assert ops.schedule(conn, [ops.Periodic("x", 3600)]) == ["x"]
    j = _job(conn, "periodic:x")
    assert j["state"] == "queued" and j["next_run_at"] > j["created_at"], "next run is an hour later"
    assert ops.run_worker(conn, None, {"x": lambda *a: 1})["ran"] == []


def _ctx(cfg, llm=None, stop=None, **extra):
    cfg.research_enabled = False  # no network in tests
    return autopilot.Ctx(cfg, llm or FakeLLM(), stop or Flag(), log=lambda *a: None, extra=extra)


def test_autonomous_pass_produces_and_waits_for_approval(cfg, conn):
    write_brief(cfg)
    out = autopilot.run(conn, _ctx(cfg))
    kinds = [r["job"] for r in out["ran"]]
    assert "periodic:produce" in kinds and "periodic:dashboards" in kinds
    assert conn.execute("SELECT stage FROM products").fetchone()["stage"] == "awaiting_publish"
    # one listing per marketplace that is switched on; the own store isn't configured
    rows = conn.execute("SELECT marketplace, state FROM listings").fetchall()
    assert {(r["marketplace"], r["state"]) for r in rows} == {("kdp", "pending_approval"), ("payhip", "pending_approval")}
    assert (cfg.home / "operations.html").exists()
    # nothing was published without approval
    assert conn.execute("SELECT COUNT(*) n FROM events WHERE kind LIKE 'payhip_helper:%'").fetchone()["n"] == 0


def test_stopped_pass_does_no_work(cfg, conn):
    write_brief(cfg)
    control.stop(conn)
    out = autopilot.run(conn, _ctx(cfg))
    assert out["state"] == "stopped" and out["ran"] == []
    assert conn.execute("SELECT COUNT(*) n FROM products").fetchone()["n"] == 0


def test_shutdown_mid_pass_resumes_without_losing_work(cfg, conn):
    write_brief(cfg)
    llm = FakeLLM()
    # simulate: the produce job was claimed and the first stage committed, then power was lost
    ops.schedule(conn, autopilot.PERIODIC)
    job = ops.claim(conn)
    while job["kind"] != "produce":
        ops.complete(conn, job)
        job = ops.claim(conn)
    pipeline.run_once(conn, cfg, llm, max_steps=1)
    assert conn.execute("SELECT stage FROM products").fetchone()["stage"] == "generated"
    assert _job(conn, "periodic:produce")["state"] == "running"
    out = autopilot.run(conn, _ctx(cfg, llm))
    assert out["recovered"] == 1
    assert conn.execute("SELECT stage FROM products").fetchone()["stage"] == "awaiting_publish"
    assert llm.calls == 1, "content was not generated twice"


def test_local_ai_down_is_retried_not_failed(cfg, conn):
    from yieldflow.llm import LLMUnavailable

    write_brief(cfg)
    autopilot.run(conn, _ctx(cfg, FakeLLM([LLMUnavailable("ollama down")])))
    j = _job(conn, "periodic:produce")
    assert j["state"] == "queued" and j["attempts"] == 0 and "local AI" in j["last_error"]


def test_one_failing_job_does_not_block_others(cfg, conn, monkeypatch):
    def broken(conn, ctx, payload):
        raise RuntimeError("research source down")

    monkeypatch.setitem(autopilot.HANDLERS, "verify_listings", broken)
    write_brief(cfg)
    out = autopilot.run(conn, _ctx(cfg))
    assert out["failed"][0]["job"] == "periodic:verify_listings"
    assert conn.execute("SELECT stage FROM products").fetchone()["stage"] == "awaiting_publish"


def test_cli_controls(cfg, conn, capsys, monkeypatch):
    from yieldflow import cli

    monkeypatch.setattr(cli, "_systemctl", lambda *a: False)
    cli.main(["stop"])
    assert control.state(conn) == "stopped"
    with pytest.raises(SystemExit):
        cli.main(["resume"])
    cli.main(["start"])
    assert control.state(conn) == "running"
    cli.main(["pause"])
    cli.main(["resume"])
    assert control.state(conn) == "running"
    cli.main(["status"])
    assert "YieldFlow is RUNNING" in capsys.readouterr().out
    json.dumps(control.status(conn))
