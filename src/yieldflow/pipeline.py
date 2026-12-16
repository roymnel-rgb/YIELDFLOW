"""Resumable production pipeline.

Stages (stored per product in SQLite):

    new -> generated -> rendered -> qa_passed -> awaiting_publish -> published
                                 \\-> qa_failed            (needs owner attention)
    any stage -> failed after MAX_ATTEMPTS errors        (needs owner attention)

Each stage reads the previous stage's committed output and commits its own
result atomically, so switching the laptop off at any moment is safe: the
interrupted stage re-runs from the start on the next run. The pause flag is
checked before every stage.
"""
from __future__ import annotations

import fcntl
import json
import signal
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from . import control, generator, qa, storefront
from .briefs import Brief, load_dir
from .config import Config
from .db import log_event, now
from .llm import LLM
from .publishing.payhip import PayhipManualPublisher
from .render import images, pdf

MAX_ATTEMPTS = 3
ACTIVE_STAGES = ("new", "generated", "rendered", "qa_passed")


class AlreadyRunning(RuntimeError):
    pass


@contextmanager
def single_instance(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        raise AlreadyRunning("another YieldFlow run is in progress")
    try:
        yield
    finally:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()


class StopRequested:
    """Set by SIGTERM/SIGINT (e.g. laptop shutdown); checked between stages."""

    def __init__(self):
        self.flag = False

    def install(self):
        def handler(signum, frame):
            self.flag = True

        signal.signal(signal.SIGTERM, handler)
        signal.signal(signal.SIGINT, handler)
        return self


def ingest_briefs(conn: sqlite3.Connection, cfg: Config) -> list[str]:
    briefs, errors = load_dir(cfg.briefs_dir)
    with conn:
        for b in briefs:
            exists = conn.execute("SELECT 1 FROM products WHERE id = ?", (b.id,)).fetchone()
            if exists:
                continue
            price, price_source = b.price, b.price_source
            if price is None and cfg.default_price > 0:
                price, price_source = cfg.default_price, "owner default (config.toml)"
            conn.execute(
                "INSERT INTO products (id, brief_json, product_type, stage, price, price_source, created_at, updated_at)"
                " VALUES (?, ?, ?, 'new', ?, ?, ?, ?)",
                (b.id, json.dumps(b.to_dict()), b.product_type, price, price_source, now(), now()),
            )
            for e in b.evidence:
                conn.execute(
                    "INSERT INTO signals (brief_id, source, detail, url, observed_at) VALUES (?, ?, ?, ?, ?)",
                    (b.id, e.source, e.detail, e.url, e.observed_at or now()),
                )
            log_event(conn, b.id, "ingested")
        for err in errors:
            log_event(conn, None, "brief_rejected", err)
    return errors


def _files(cfg: Config, pid: str) -> dict:
    d = cfg.work_dir / pid
    return {
        "pdf_letter": d / f"{pid}-us-letter.pdf",
        "pdf_a4": d / f"{pid}-a4.pdf",
        "cover": d / "cover.png",
        "square": d / "square.png",
        "pin": d / "pin.png",
    }


def _advance(conn, pid: str, stage: str, **fields) -> None:
    cols = ", ".join(f"{k} = ?" for k in fields)
    sql = f"UPDATE products SET stage = ?, attempts = 0, last_error = NULL, updated_at = ?{', ' + cols if cols else ''} WHERE id = ?"
    with conn:
        conn.execute(sql, (stage, now(), *fields.values(), pid))
        log_event(conn, pid, f"stage:{stage}")


def _fail(conn, pid: str, err: Exception) -> None:
    with conn:
        row = conn.execute("SELECT attempts FROM products WHERE id = ?", (pid,)).fetchone()
        attempts = row["attempts"] + 1
        stage_sql = ", stage = 'failed'" if attempts >= MAX_ATTEMPTS else ""
        conn.execute(
            f"UPDATE products SET attempts = ?, last_error = ?, updated_at = ?{stage_sql} WHERE id = ?",
            (attempts, str(err)[:2000], now(), pid),
        )
        log_event(conn, pid, "error", str(err)[:500])


def step(conn: sqlite3.Connection, cfg: Config, llm: LLM, row: sqlite3.Row) -> None:
    pid, stage = row["id"], row["stage"]
    brief = Brief.from_dict(json.loads(row["brief_json"]))
    files = _files(cfg, pid)
    if stage == "new":
        content = generator.generate(brief, llm)
        _advance(conn, pid, "generated", content_json=json.dumps(content))
    elif stage == "generated":
        content = json.loads(row["content_json"])
        pdf.render_checklist(content, files["pdf_letter"], cfg.store_name, pdf.LETTER)
        pdf.render_checklist(content, files["pdf_a4"], cfg.store_name, pdf.A4)
        images.render_cover(content["title"], content["subtitle"], cfg.store_name, pid, files["cover"])
        images.render_square(content["title"], pid, files["square"])
        images.render_pin(content["title"], content["subtitle"], pid, files["pin"])
        _advance(conn, pid, "rendered")
    elif stage == "rendered":
        content = json.loads(row["content_json"])
        titles = {
            r["t"].lower()
            for r in conn.execute(
                "SELECT json_extract(content_json, '$.title') AS t FROM products WHERE id != ? AND content_json IS NOT NULL",
                (pid,),
            )
            if r["t"]
        }
        report = qa.run(content, {k: str(v) for k, v in files.items()}, row["price"], len(brief.evidence), titles)
        _advance(conn, pid, "qa_passed" if report["passed"] else "qa_failed", qa_report_json=json.dumps(report))
    elif stage == "qa_passed":
        publisher = PayhipManualPublisher(cfg.store_name, cfg.currency)
        product = {
            "id": pid,
            "content": json.loads(row["content_json"]),
            "price": row["price"],
            "price_source": row["price_source"],
            "brief": brief.to_dict(),
        }
        publisher.prepare(product, {k: str(v) for k, v in files.items()}, cfg.queue_dir)
        _advance(conn, pid, "awaiting_publish")


def run_once(conn: sqlite3.Connection, cfg: Config, llm: LLM, stop: StopRequested | None = None, max_steps: int = 1000) -> dict:
    stop = stop or StopRequested()
    summary = {"steps": 0, "paused": False, "stopped": False, "brief_errors": []}
    if control.is_paused(conn):
        summary["paused"] = True
        return summary
    summary["brief_errors"] = ingest_briefs(conn, cfg)
    placeholders = ",".join("?" * len(ACTIVE_STAGES))
    while summary["steps"] < max_steps:
        if stop.flag:
            summary["stopped"] = True
            break
        if control.is_paused(conn):
            summary["paused"] = True
            break
        row = conn.execute(
            f"SELECT * FROM products WHERE stage IN ({placeholders}) ORDER BY created_at, id LIMIT 1",
            ACTIVE_STAGES,
        ).fetchone()
        if row is None:
            break
        try:
            step(conn, cfg, llm, row)
        except Exception as exc:  # recorded, retried next pass, failed after MAX_ATTEMPTS
            _fail(conn, row["id"], exc)
        summary["steps"] += 1
    rebuild_site(conn, cfg)
    return summary


def mark_published(conn: sqlite3.Connection, cfg: Config, pid: str, url: str) -> str:
    publisher = PayhipManualPublisher(cfg.store_name, cfg.currency)
    key = publisher.parse_product_url(url)
    row = conn.execute("SELECT stage FROM products WHERE id = ?", (pid,)).fetchone()
    if row is None:
        raise KeyError(f"no product {pid!r}")
    if row["stage"] not in ("awaiting_publish", "published"):
        raise ValueError(f"{pid} is at stage {row['stage']!r}, not ready to publish")
    _advance(conn, pid, "published", payhip_url=url.strip(), payhip_key=key)
    rebuild_site(conn, cfg)
    return key


def rebuild_site(conn: sqlite3.Connection, cfg: Config) -> Path:
    products = []
    for r in conn.execute("SELECT * FROM products WHERE stage = 'published' ORDER BY updated_at DESC"):
        products.append(
            {
                "id": r["id"],
                "content": json.loads(r["content_json"]),
                "price": r["price"],
                "payhip_key": r["payhip_key"],
                "cover_path": _files(cfg, r["id"])["cover"],
            }
        )
    return storefront.build(products, cfg.site_dir, cfg.store_name, cfg.currency)
