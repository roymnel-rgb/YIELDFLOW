"""Global START / PAUSE / RESUME / STOP switch (requirement 13).

There is one kill-switch flag, ``control.paused``, which every job checks
before doing any work. The four controls set it like this:

- PAUSE:  paused=1, state=paused.  Work stops at the next safe point; queued
          jobs stay queued. RESUME carries on from there.
- RESUME: paused=0, state=running. Only from PAUSE.
- STOP:   paused=1, state=stopped. Like PAUSE, and the scheduler also stops
          starting new periodic work. Only START undoes it.
- START:  paused=0, state=running, from any state.

None of these affects buyers: the store, Payhip checkout and delivery run off
the laptop.
"""
from __future__ import annotations

import sqlite3

from .db import log_event, now


class ControlError(RuntimeError):
    pass


def is_paused(conn: sqlite3.Connection) -> bool:
    return bool(conn.execute("SELECT paused FROM control WHERE id = 1").fetchone()["paused"])


def state(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT paused, state FROM control WHERE id = 1").fetchone()
    st = row["state"] or "running"
    if row["paused"] and st == "running":  # set by an older version's pause
        return "paused"
    return st


def _set(conn, paused: int, st: str, reason: str | None, event: str) -> None:
    with conn:
        conn.execute(
            "UPDATE control SET paused = ?, state = ?, reason = ?, changed_at = ? WHERE id = 1",
            (paused, st, reason, now()),
        )
        log_event(conn, None, event, reason or "")


def pause(conn: sqlite3.Connection, reason: str = "owner request") -> None:
    if state(conn) == "stopped":
        return  # already stopped; pausing must not make RESUME able to restart it
    _set(conn, 1, "paused", reason, "paused")


def resume(conn: sqlite3.Connection) -> None:
    if state(conn) == "stopped":
        raise ControlError("YieldFlow is stopped. Use `yieldflow start` to start it again.")
    _set(conn, 0, "running", None, "resumed")


def stop(conn: sqlite3.Connection, reason: str = "owner request") -> None:
    _set(conn, 1, "stopped", reason, "stopped")


def start(conn: sqlite3.Connection) -> None:
    _set(conn, 0, "running", None, "started")


def systemctl(*args: str) -> bool:
    """Best effort: talk to the laptop's systemd user timer/service if installed."""
    import shutil
    import subprocess

    if not shutil.which("systemctl"):
        return False
    try:
        return subprocess.run(["systemctl", "--user", *args], capture_output=True, timeout=20).returncode == 0
    except Exception:
        return False


def status(conn: sqlite3.Connection) -> dict:
    row = dict(conn.execute("SELECT paused, reason, changed_at FROM control WHERE id = 1").fetchone())
    row["state"] = state(conn)
    return row
