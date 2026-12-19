"""Live progress reporting for the monitor (``yieldflow monitor``).

Long-running work (market research, making products, uploads) records what
it is doing in the ``progress`` table: a plain-English label, how many real
items are done out of how many, and the item being worked on now. The
monitor reads that table from another process; SQLite's WAL mode lets it
read while the worker writes.

Counts are real work items, never estimates. When the amount of work is
not known yet, ``total`` is None and the monitor shows "working" instead of
a percentage.

Progress reporting must never break the work it describes, so every write
here swallows database errors.
"""
from __future__ import annotations

import sqlite3

from .db import now


def _write(conn: sqlite3.Connection, sql: str, args: tuple) -> None:
    try:
        with conn:
            conn.execute(sql, args)
    except sqlite3.Error:
        pass


def begin(conn: sqlite3.Connection, task: str, label: str, total: int | None = None, detail: str = "") -> None:
    t = now()
    _write(conn,
           "INSERT INTO progress (task, label, done, total, detail, state, started_at, updated_at, finished_at)"
           " VALUES (?, ?, 0, ?, ?, 'running', ?, ?, NULL)"
           " ON CONFLICT(task) DO UPDATE SET label = excluded.label, done = 0, total = excluded.total,"
           " detail = excluded.detail, state = 'running', started_at = excluded.started_at,"
           " updated_at = excluded.updated_at, finished_at = NULL",
           (task, label, total, detail[:300], t, t))


def update(conn: sqlite3.Connection, task: str, done: int | None = None, total: int | None = None,
           detail: str | None = None, label: str | None = None) -> None:
    sets, args = ["updated_at = ?"], [now()]
    for col, val in (("done", done), ("total", total), ("detail", detail[:300] if detail is not None else None), ("label", label)):
        if val is not None:
            sets.append(f"{col} = ?")
            args.append(val)
    _write(conn, f"UPDATE progress SET {', '.join(sets)} WHERE task = ?", (*args, task))


def finish(conn: sqlite3.Connection, task: str, detail: str = "") -> None:
    t = now()
    _write(conn, "UPDATE progress SET state = 'finished', detail = ?, updated_at = ?, finished_at = ?"
                 " WHERE task = ? AND state = 'running'", (detail[:300], t, t, task))


def interrupt_all(conn: sqlite3.Connection) -> None:
    """Mark work left "running" by a worker that died (power cut) as interrupted.

    Call only while holding the single-instance lock (no worker is running)."""
    _write(conn, "UPDATE progress SET state = 'interrupted', updated_at = ? WHERE state = 'running'", (now(),))


class Tracker:
    """Convenience wrapper: ``with Tracker(conn, "research", "Checking demand", 10) as p: p.step("item")``."""

    def __init__(self, conn: sqlite3.Connection, task: str, label: str, total: int | None = None):
        self.conn, self.task, self.label, self.total, self.done = conn, task, label, total, 0

    def __enter__(self) -> "Tracker":
        begin(self.conn, self.task, self.label, self.total)
        return self

    def working_on(self, detail: str) -> None:
        update(self.conn, self.task, detail=detail)

    def step(self, detail: str | None = None) -> None:
        self.done += 1
        if self.total is not None and self.done > self.total:
            self.total = self.done
        update(self.conn, self.task, done=self.done, total=self.total, detail=detail)

    def grow(self, extra: int) -> None:
        self.total = (self.total or 0) + extra
        update(self.conn, self.task, total=self.total)

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is None:
            finish(self.conn, self.task, f"{self.done} done")
        else:
            finish(self.conn, self.task, f"stopped by a problem after {self.done}: {exc}"[:300])
