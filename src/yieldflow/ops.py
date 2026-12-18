"""Persistent job queue with checkpointing, retries and crash recovery.

Why this is safe across laptop shutdowns:

- Every state change is one SQLite transaction (WAL, ``synchronous=FULL``).
- A job is claimed (queued -> running) inside a transaction. If the laptop
  loses power, the job is left "running" with no live worker. Workers hold
  the single-instance lock (``pipeline.single_instance``), so when a worker
  starts, any "running" job is an orphan: ``recover()`` puts it back in the
  queue. That costs an *interruption*, not an attempt, because a shutdown is
  not the job's fault. A job interrupted ``MAX_INTERRUPTIONS`` times fails, so
  a job that crashes the machine cannot loop forever.
- Handlers checkpoint their own progress (the product pipeline commits each
  stage), so a re-run continues where it stopped.

Failures are retried with exponential back-off up to ``max_attempts``, then
the job is "failed" and shown on the operations dashboard. A handler that
needs the owner (sign-in, CAPTCHA, 2-step code, approval) raises
``OwnerNeeded``: the job waits in "waiting_owner" without using attempts
until the owner runs ``yieldflow jobs retry``.

The kill switch (``control.paused``) is checked before every claim.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from . import control
from .db import log_event, now

MAX_INTERRUPTIONS = 5
BACKOFF_BASE_S = 120
BACKOFF_MAX_S = 6 * 3600
OPEN_STATES = ("queued", "running", "waiting_owner")


class OwnerNeeded(RuntimeError):
    """The job cannot continue without the owner (sign-in, CAPTCHA, 2FA...)."""


class Retry(RuntimeError):
    """Try again later without it counting as an error (e.g. a quota)."""

    def __init__(self, message: str, after_s: int = 3600):
        super().__init__(message)
        self.after_s = after_s


def _ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _later(seconds: float, base: datetime | None = None) -> str:
    return _ts((base or datetime.now(timezone.utc)) + timedelta(seconds=seconds))


def backoff_s(attempts: int) -> int:
    return int(min(BACKOFF_MAX_S, BACKOFF_BASE_S * (2 ** max(0, attempts - 1))))


def enqueue(conn: sqlite3.Connection, kind: str, key: str | None = None, payload: dict | None = None,
            priority: int = 50, max_attempts: int = 3, run_at: str | None = None) -> int | None:
    """Add a job. Returns its id, or None if an unfinished job with this key exists."""
    key = key or kind
    with conn:
        if conn.execute(
            f"SELECT 1 FROM jobs WHERE key = ? AND state IN ({','.join('?' * len(OPEN_STATES))})", (key, *OPEN_STATES)
        ).fetchone():
            return None
        cur = conn.execute(
            "INSERT INTO jobs (kind, key, payload_json, priority, state, max_attempts, next_run_at, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, 'queued', ?, ?, ?, ?)",
            (kind, key, json.dumps(payload or {}), priority, max_attempts, run_at or now(), now(), now()),
        )
        return cur.lastrowid


def recover(conn: sqlite3.Connection) -> int:
    """Requeue jobs left "running" by a worker that died (power cut, kill).

    Call only while holding the single-instance lock."""
    n = 0
    with conn:
        for r in conn.execute("SELECT id, interruptions FROM jobs WHERE state = 'running'").fetchall():
            interruptions = r["interruptions"] + 1
            if interruptions >= MAX_INTERRUPTIONS:
                conn.execute(
                    "UPDATE jobs SET state = 'failed', interruptions = ?, last_error = ?, finished_at = ?, updated_at = ? WHERE id = ?",
                    (interruptions, "interrupted too many times", now(), now(), r["id"]),
                )
            else:
                conn.execute(
                    "UPDATE jobs SET state = 'queued', interruptions = ?, updated_at = ? WHERE id = ?",
                    (interruptions, now(), r["id"]),
                )
            log_event(conn, None, "job_recovered", f"job {r['id']}")
            n += 1
    return n


def claim(conn: sqlite3.Connection, max_id: int | None = None) -> sqlite3.Row | None:
    """Atomically take the next due job (respecting the kill switch).

    ``max_id`` limits the claim to jobs that existed when a pass started."""
    due = now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if control.is_paused(conn):
            conn.execute("COMMIT")
            return None
        row = conn.execute(
            "SELECT * FROM jobs WHERE state = 'queued' AND next_run_at <= ? AND id <= ? ORDER BY priority, next_run_at, id LIMIT 1",
            (due, max_id if max_id is not None else 2**62),
        ).fetchone()
        if row is not None:
            conn.execute(
                "UPDATE jobs SET state = 'running', started_at = ?, updated_at = ? WHERE id = ?", (now(), now(), row["id"])
            )
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return row


def _finish(conn, job_id: int, state: str, **fields) -> None:
    cols = "".join(f", {k} = ?" for k in fields)
    with conn:
        conn.execute(f"UPDATE jobs SET state = ?, updated_at = ?{cols} WHERE id = ?", (state, now(), *fields.values(), job_id))


def complete(conn, job: sqlite3.Row, result: object = None) -> None:
    _finish(conn, job["id"], "done", finished_at=now(), last_error=None,
            result_json=json.dumps(result, default=str)[:20000])


def fail(conn, job: sqlite3.Row, err: Exception) -> str:
    attempts = job["attempts"] + 1
    msg = f"{type(err).__name__}: {err}"[:2000]
    if attempts >= job["max_attempts"]:
        _finish(conn, job["id"], "failed", attempts=attempts, last_error=msg, finished_at=now())
        state = "failed"
    else:
        _finish(conn, job["id"], "queued", attempts=attempts, last_error=msg, next_run_at=_later(backoff_s(attempts)))
        state = "queued"
    with conn:
        log_event(conn, None, "job_error", f"{job['kind']} ({job['key']}): {msg[:400]}")
    return state


def wait_for_owner(conn, job: sqlite3.Row, reason: str) -> None:
    _finish(conn, job["id"], "waiting_owner", last_error=str(reason)[:2000])
    with conn:
        log_event(conn, None, "owner_needed", f"{job['kind']} ({job['key']}): {reason}"[:500])


def retry(conn, job_id: int) -> bool:
    """Owner: put a failed or waiting job back in the queue now."""
    with conn:
        return bool(conn.execute(
            "UPDATE jobs SET state = 'queued', attempts = 0, interruptions = 0, next_run_at = ?, updated_at = ?"
            " WHERE id = ? AND state IN ('failed', 'waiting_owner')",
            (now(), now(), job_id),
        ).rowcount)


def cancel(conn, job_id: int) -> bool:
    with conn:
        return bool(conn.execute(
            "UPDATE jobs SET state = 'cancelled', finished_at = ?, updated_at = ? WHERE id = ? AND state IN ('queued', 'failed', 'waiting_owner')",
            (now(), now(), job_id),
        ).rowcount)


def counts(conn) -> dict:
    return {r["state"]: r["n"] for r in conn.execute("SELECT state, COUNT(*) n FROM jobs GROUP BY state")}


Handler = Callable[[sqlite3.Connection, object, dict], object]


@dataclass
class Periodic:
    """A job the scheduler keeps queued: it runs, then is queued again."""
    kind: str
    every_s: int
    priority: int = 50
    max_attempts: int = 3


def schedule(conn: sqlite3.Connection, periodic: list[Periodic]) -> list[str]:
    """Queue each periodic job that has no open job and is due again.

    STOP means no new periodic work at all."""
    if control.state(conn) == "stopped":
        return []
    added = []
    for p in periodic:
        last = conn.execute(
            "SELECT MAX(COALESCE(finished_at, updated_at)) t FROM jobs WHERE key = ? AND state IN ('done', 'failed', 'cancelled')",
            (f"periodic:{p.kind}",),
        ).fetchone()["t"]
        run_at = now()
        if last:
            run_at = max(run_at, _later(p.every_s, datetime.fromisoformat(last)))
        if enqueue(conn, p.kind, f"periodic:{p.kind}", {}, p.priority, p.max_attempts, run_at):
            added.append(p.kind)
    return added


def run_worker(conn: sqlite3.Connection, ctx: object, handlers: dict[str, Handler], stop=None,
               max_jobs: int = 100, log=lambda *_: None) -> dict:
    """Run due jobs until none is due, the kill switch is set or a stop signal arrives.

    Only jobs that existed when the pass started are run, so a job that
    queues more work cannot keep one pass going forever."""
    started = conn.execute("SELECT COALESCE(MAX(id), 0) m FROM jobs").fetchone()["m"]
    summary = {"ran": [], "failed": [], "waiting_owner": [], "paused": False, "stopped": False}
    for _ in range(max_jobs):
        if stop is not None and stop.flag:
            summary["stopped"] = True
            break
        job = claim(conn, started)
        if job is None:
            summary["paused"] = control.is_paused(conn)
            break
        handler = handlers.get(job["kind"])
        try:
            if handler is None:
                raise RuntimeError(f"no handler for job kind {job['kind']!r}")
            result = handler(conn, ctx, json.loads(job["payload_json"] or "{}"))
        except OwnerNeeded as exc:
            wait_for_owner(conn, job, str(exc))
            summary["waiting_owner"].append({"job": job["key"], "reason": str(exc)})
            log(f"{job['key']}: waiting for you: {exc}")
            continue
        except Retry as exc:
            _finish(conn, job["id"], "queued", last_error=str(exc)[:2000], next_run_at=_later(exc.after_s))
            continue
        except Exception as exc:
            state = fail(conn, job, exc)
            summary["failed"].append({"job": job["key"], "error": str(exc)[:300], "now": state})
            continue
        # A stop/pause that arrived while the handler ran leaves its own
        # checkpoints committed; the job itself counts as done.
        complete(conn, job, result)
        summary["ran"].append({"job": job["key"], "result": result})
    return summary
