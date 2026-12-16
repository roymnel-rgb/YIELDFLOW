"""Global pause switch (requirement 13).

Pausing stops creation and preparation work. It never affects buyers: the
storefront and Payhip checkout/delivery run off the laptop.
"""
from __future__ import annotations

import sqlite3

from .db import log_event, now


def is_paused(conn: sqlite3.Connection) -> bool:
    return bool(conn.execute("SELECT paused FROM control WHERE id = 1").fetchone()["paused"])


def pause(conn: sqlite3.Connection, reason: str = "owner request") -> None:
    with conn:
        conn.execute("UPDATE control SET paused = 1, reason = ?, changed_at = ? WHERE id = 1", (reason, now()))
        log_event(conn, None, "paused", reason)


def resume(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("UPDATE control SET paused = 0, reason = NULL, changed_at = ? WHERE id = 1", (now(),))
        log_event(conn, None, "resumed")


def status(conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT paused, reason, changed_at FROM control WHERE id = 1").fetchone()
    return dict(row)
