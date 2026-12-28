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
    origin TEXT NOT NULL,              -- seed | related:<opportunity id> | trends:<geo>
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

-- Copy of the store's transaction ledger, synced from the always-on store
-- (yieldflow sales --sync). Only real PayPal/Payhip transactions; sandbox
-- (test-money) rows are kept but never counted as earnings.
CREATE TABLE IF NOT EXISTS sales (
    store_sale_id INTEGER PRIMARY KEY,   -- id in the store database
    channel TEXT NOT NULL,               -- paypal | payhip
    external_id TEXT NOT NULL,           -- PayPal capture id / Payhip transaction id
    order_id TEXT,
    product_id TEXT,
    gross_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    fee_cents INTEGER,                   -- as reported by the platform
    net_cents INTEGER,
    refunded_cents INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    buyer_country TEXT,
    env TEXT NOT NULL,                   -- sandbox | live
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    synced_at TEXT NOT NULL
);

-- Sales from other marketplaces: read from an official API (Gumroad's
-- /v2/sales, publishing/gumroad.py) or from a report the owner downloaded and
-- imported (sales_import.py). ``source`` says which, so an imported figure is
-- never shown as live. Same money columns as ``sales`` so the reports add them
-- up together. No buyer names or emails are stored.
CREATE TABLE IF NOT EXISTS marketplace_sales (
    channel TEXT NOT NULL,               -- gumroad | payhip | kdp | google_books
    external_id TEXT NOT NULL,           -- the marketplace's sale id, or a stable key made from the report row
    product_id TEXT,                     -- YieldFlow product (via listings.external_key)
    external_product_id TEXT,
    gross_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    fee_cents INTEGER,                   -- as reported by the marketplace
    refunded_cents INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,                -- completed | refunded | partially_refunded | disputed
    env TEXT NOT NULL DEFAULT 'live',
    created_at TEXT NOT NULL,
    synced_at TEXT NOT NULL,
    PRIMARY KEY (channel, external_id)
);

CREATE TABLE IF NOT EXISTS sale_events (
    store_event_id INTEGER PRIMARY KEY,
    store_sale_id INTEGER,
    kind TEXT NOT NULL,
    detail TEXT,
    at TEXT NOT NULL
);

-- Every public post YieldFlow makes (owner switch: [marketing] enabled).
CREATE TABLE IF NOT EXISTS marketing_posts (
    id INTEGER PRIMARY KEY,
    platform TEXT NOT NULL,
    product_id TEXT NOT NULL,
    uri TEXT,
    text TEXT NOT NULL,
    link TEXT NOT NULL,
    posted_at TEXT NOT NULL
);

-- Persistent job queue (ops.py). A job is claimed inside a transaction, so a
-- power cut leaves it either queued or "running" with no live worker; the next
-- worker start puts orphaned "running" jobs back in the queue.
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    key TEXT NOT NULL,                 -- one unfinished job per key
    payload_json TEXT NOT NULL DEFAULT '{}',
    priority INTEGER NOT NULL DEFAULT 50,   -- lower runs first
    state TEXT NOT NULL,               -- queued | running | done | failed | waiting_owner | cancelled
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    interruptions INTEGER NOT NULL DEFAULT 0,
    next_run_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    last_error TEXT,
    result_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_one_open_per_key ON jobs(key)
    WHERE state IN ('queued', 'running', 'waiting_owner');

-- One row per product per marketplace (publishing/marketplaces.py). The
-- unique key is the first line of defence against duplicate listings.
CREATE TABLE IF NOT EXISTS listings (
    product_id TEXT NOT NULL,
    marketplace TEXT NOT NULL,
    state TEXT NOT NULL,               -- pending_approval | approved | publishing | submitted | published | verified | rejected | failed | waiting_owner
    url TEXT,
    external_key TEXT,
    approved_at TEXT,
    approved_by TEXT,
    published_at TEXT,
    verified_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (product_id, marketplace)
);

-- Posts handed to a scheduler (Metricool CSV import). Not proof of posting:
-- the owner imports the file; status stays "exported" until then.
CREATE TABLE IF NOT EXISTS scheduled_posts (
    id INTEGER PRIMARY KEY,
    channel TEXT NOT NULL,             -- metricool
    product_id TEXT NOT NULL,
    text TEXT NOT NULL,
    link TEXT NOT NULL,
    scheduled_for TEXT NOT NULL,
    export_file TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Live progress of whatever YieldFlow is doing right now (progress.py), read
-- by the monitor (monitor.py). Counts are real work items (opportunities
-- checked, product stages done, uploads), never estimates.
CREATE TABLE IF NOT EXISTS progress (
    task TEXT PRIMARY KEY,             -- research | produce | publish ...
    label TEXT NOT NULL,               -- plain English, e.g. "Checking market demand"
    done INTEGER NOT NULL DEFAULT 0,
    total INTEGER,                     -- NULL while the amount of work is unknown
    detail TEXT,                       -- the item being worked on now
    state TEXT NOT NULL,               -- running | finished | interrupted
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT
);

-- Switches the owner flips in the Control Center (sell.py). A missing row
-- means off.
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    changed_at TEXT NOT NULL
);

-- The owner's on/off switch for each marketplace (publishing/distribution.py).
-- No row = the default for that marketplace.
CREATE TABLE IF NOT EXISTS marketplace_settings (
    marketplace TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL,
    changed_at TEXT NOT NULL
);

-- Central catalogue, one row per product per marketplace: the exact title,
-- description, keywords, category and price that marketplace gets
-- (publishing/catalogue.py). ``pushed_json`` is what the marketplace last
-- confirmed, so a difference means the live listing is out of date.
CREATE TABLE IF NOT EXISTS listing_details (
    product_id TEXT NOT NULL,
    marketplace TEXT NOT NULL,
    details_json TEXT NOT NULL,
    overrides_json TEXT NOT NULL DEFAULT '{}',  -- fields fixed by the owner or adopted from the marketplace
    version INTEGER NOT NULL DEFAULT 1,
    pushed_json TEXT,
    pushed_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (product_id, marketplace)
);

-- Append-only log of every publication and every change to a listing.
CREATE TABLE IF NOT EXISTS listing_log (
    id INTEGER PRIMARY KEY,
    product_id TEXT NOT NULL,
    marketplace TEXT NOT NULL,
    action TEXT NOT NULL,              -- approved | published | updated | verified | failed | taken_down ...
    detail TEXT,
    actor TEXT NOT NULL,               -- owner | yieldflow
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS listing_log_when ON listing_log (marketplace, action, at);

-- Eligibility facts no API reports, confirmed by the owner (for example
-- "Payhip has reviewed my store"). '' as product_id means the whole account.
CREATE TABLE IF NOT EXISTS eligibility_facts (
    marketplace TEXT NOT NULL,
    product_id TEXT NOT NULL DEFAULT '',
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    source TEXT NOT NULL,              -- owner | gumroad api
    at TEXT NOT NULL,
    PRIMARY KEY (marketplace, product_id, key)
);

-- One row per imported sales report. The hash stops the same file being
-- counted twice.
CREATE TABLE IF NOT EXISTS sales_imports (
    id INTEGER PRIMARY KEY,
    marketplace TEXT NOT NULL,
    report TEXT NOT NULL,
    file_name TEXT NOT NULL,
    sha256 TEXT NOT NULL UNIQUE,
    rows INTEGER NOT NULL,
    added INTEGER NOT NULL,
    updated INTEGER NOT NULL,
    skipped INTEGER NOT NULL,
    period_start TEXT,
    period_end TEXT,
    imported_at TEXT NOT NULL
);

-- Money the owner says they spent (a proof copy, for example). YieldFlow never
-- spends anything, so nothing else ever writes here.
CREATE TABLE IF NOT EXISTS costs (
    id INTEGER PRIMARY KEY,
    product_id TEXT,
    amount_cents INTEGER NOT NULL,
    currency TEXT NOT NULL,
    note TEXT NOT NULL,
    at TEXT NOT NULL
);

-- Real, dated listings of competing products somebody saw on a marketplace.
-- An asking price shows what sellers charge, not that anyone paid it.
CREATE TABLE IF NOT EXISTS market_observations (
    id INTEGER PRIMARY KEY,
    topic TEXT NOT NULL,               -- normalised search phrase
    marketplace TEXT NOT NULL,
    title TEXT NOT NULL,
    price_cents INTEGER,               -- NULL = price not shown
    currency TEXT NOT NULL,
    ratings INTEGER,                   -- number of buyer ratings, when shown
    url TEXT,
    source TEXT NOT NULL,              -- how it was seen, in words
    shown INTEGER,                     -- results the search returned in all; NULL = seen by the owner
    observed_at TEXT NOT NULL,
    UNIQUE (topic, marketplace, title, observed_at)
);

-- What the improvement loop proposes from real results (improve.py). Nothing
-- in a suggestion happens until the owner accepts it.
CREATE TABLE IF NOT EXISTS suggestions (
    id INTEGER PRIMARY KEY,
    product_id TEXT NOT NULL,
    marketplace TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL,                -- see improve.KINDS
    text TEXT NOT NULL,
    reason TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    state TEXT NOT NULL,               -- open | accepted | dismissed | expired
    created_at TEXT NOT NULL,
    decided_at TEXT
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
    _add_columns(conn, "products", {"store_published_at": "TEXT", "store_files_hash": "TEXT", "store_synced": "TEXT"})
    # Steps already done for a listing built through an API (Gumroad: created, files, cover), so a
    # power cut mid-upload resumes instead of creating a second product.
    # next_attempt_at: not before this time (back-off after a temporary problem).
    # needs: what a listing waiting for the owner needs (sign_in | upload | decision).
    # checked_at: when a live listing was last looked at, so takedowns are noticed.
    # waits: temporary problems in a row (busy, offline); attempts counts the other kind.
    _add_columns(conn, "listings", {"steps": "TEXT", "next_attempt_at": "TEXT", "needs": "TEXT", "checked_at": "TEXT",
                                    "waits": "INTEGER NOT NULL DEFAULT 0"})
    _add_columns(conn, "marketplace_sales", {
        "units": "INTEGER NOT NULL DEFAULT 1",       # copies sold in this row
        "source": "TEXT NOT NULL DEFAULT 'api'",     # api | import
        "import_id": "INTEGER",                      # sales_imports.id
        "royalty_cents": "INTEGER",                  # what the marketplace says it owes the owner (KDP, Google Play)
        "discover": "INTEGER",                       # 1 = the marketplace's own shoppers found it
        "title": "TEXT",                             # product name as the marketplace reported it
        "replaces": "TEXT",                          # "sales:<id>": the same Payhip sale already recorded by webhook
        "note": "TEXT",                              # what is missing or worked out, in plain English
    })
    # START/STOP (ops.py): state is running | paused | stopped. "paused" stays
    # the single kill-switch flag every job checks; stop also sets it.
    _add_columns(conn, "control", {"state": "TEXT NOT NULL DEFAULT 'running'"})
    conn.execute(
        "INSERT OR IGNORE INTO control (id, paused, reason, changed_at) VALUES (1, 0, NULL, ?)",
        (now(),),
    )
    conn.commit()
    return conn


def _add_columns(conn: sqlite3.Connection, table: str, cols: dict[str, str]) -> None:
    """Additive migration for databases created by an older version."""
    have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    for name, decl in cols.items():
        if name not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")


def log_event(conn: sqlite3.Connection, product_id: str | None, kind: str, message: str = "") -> None:
    conn.execute(
        "INSERT INTO events (product_id, kind, message, at) VALUES (?, ?, ?, ?)",
        (product_id, kind, message, now()),
    )
