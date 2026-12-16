"""SQLite system of record.

Every pipeline stage commits its result in one transaction, so a power-off at
any point loses at most the stage that was in progress. That stage is simply
re-run on the next start.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS control (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    paused INTEGER NOT NULL DEFAULT 0,
    reason TEXT,
    changed_at TEXT NOT NULL
);

-- Evidence only: every row names a real source. Owner observations use
-- source = 'owner'. Nothing in YieldFlow may insert invented figures here.
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY,
    brief_id TEXT,
    source TEXT NOT NULL,
    detail TEXT NOT NULL,
    url TEXT,
    observed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,               -- brief id, stable across restarts
    brief_json TEXT NOT NULL,
    product_type TEXT NOT NULL,
    stage TEXT NOT NULL,               -- see pipeline.STAGES
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    content_json TEXT,                 -- structured content from the LLM
    qa_report_json TEXT,
    price REAL,
    price_source TEXT,
    payhip_url TEXT,
    payhip_key TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Real competitor prices only (owner-observed or from a permitted API).
CREATE TABLE IF NOT EXISTS competitor_prices (
    id INTEGER PRIMARY KEY,
    product_id TEXT NOT NULL,
    price REAL NOT NULL,
    currency TEXT NOT NULL,
    source TEXT NOT NULL,
    url TEXT,
    observed_at TEXT NOT NULL
);

-- Market research: one row per discovered opportunity (deduplicated by key).
CREATE TABLE IF NOT EXISTS opportunities (
    id TEXT PRIMARY KEY,
    dedupe_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    query TEXT NOT NULL,
    article TEXT NOT NULL,
    problem TEXT NOT NULL,
    audience TEXT NOT NULL,
    problem_basis TEXT NOT NULL,       -- curated | template (both are hypotheses, not evidence)
    product_type TEXT NOT NULL,
    sections_hint_json TEXT NOT NULL DEFAULT '[]',
    origin TEXT NOT NULL,              -- seed | related:<opportunity id>
    status TEXT NOT NULL,              -- new | evaluated | qualified | rejected | queued | error
    score REAL,
    confidence TEXT,
    evaluation_json TEXT,
    expanded INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL,
    last_evaluated TEXT,
    advanced_at TEXT
);

-- Every piece of evidence, with source URL, retrieval time and confidence.
CREATE TABLE IF NOT EXISTS opportunity_evidence (
    id INTEGER PRIMARY KEY,
    opportunity_id TEXT NOT NULL,
    run_at TEXT NOT NULL,
    source TEXT NOT NULL,
    kind TEXT NOT NULL,                -- observed | estimate
    metric TEXT NOT NULL,
    value REAL,
    detail TEXT NOT NULL,
    url TEXT,
    retrieved_at TEXT,
    confidence TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    product_id TEXT,
    kind TEXT NOT NULL,
    message TEXT,
    at TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")  # durability over speed: laptop may lose power
    conn.executescript(SCHEMA)
    conn.execute(
        "INSERT OR IGNORE INTO control (id, paused, reason, changed_at) VALUES (1, 0, NULL, ?)",
        (now(),),
    )
    conn.commit()
    return conn


def log_event(conn: sqlite3.Connection, product_id: str | None, kind: str, message: str = "") -> None:
    conn.execute(
        "INSERT INTO events (product_id, kind, message, at) VALUES (?, ?, ?, ?)",
        (product_id, kind, message, now()),
    )
