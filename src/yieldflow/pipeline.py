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

from . import control, generator, pricing, progress, qa, storefront
from .briefs import Brief, load_dir
from .config import Config
from .db import log_event, now
from .llm import LLM, LLMUnavailable
from .publishing.payhip import PayhipManualPublisher
from .render import images, office, pdf

MAX_ATTEMPTS = 3
ACTIVE_STAGES = ("new", "generated", "rendered", "qa_passed")
# What the next step does, and how many steps remain, for each active stage.
STEP_TEXT = {
    "new": "Writing the content with local AI",
    "generated": "Designing the PDF, cover images and editable files",
    "rendered": "Quality-checking",
    "qa_passed": "Preparing the listing (title, description, price, images)",
}
STEPS_LEFT = {"new": 4, "generated": 3, "rendered": 2, "qa_passed": 1}


def _steps_left(conn: sqlite3.Connection) -> int:
    return sum(STEPS_LEFT[r["stage"]] for r in conn.execute(
        f"SELECT stage FROM products WHERE stage IN ({','.join('?' * len(ACTIVE_STAGES))})", ACTIVE_STAGES))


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
            decision = decide_price(conn, cfg, b.id, b.price, b.price_source)
            price, price_source = decision.price, decision.source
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


def decide_price(conn, cfg: Config, pid: str, override: float | None, override_source: str) -> pricing.PriceDecision:
    comps = [
        r["price"]
        for r in conn.execute(
            "SELECT price FROM competitor_prices WHERE product_id = ? AND currency = ?", (pid, cfg.currency)
        )
    ]
    return pricing.decide(
        override, override_source, comps, cfg.default_price, cfg.fallback_price, cfg.min_price, cfg.max_price
    )


def reprice(conn, cfg: Config, pid: str, override: float | None = None, override_source: str = "") -> pricing.PriceDecision:
    """Recompute a product's price; rebuild its listing package if it is waiting to be published."""
    row = conn.execute("SELECT stage, brief_json FROM products WHERE id = ?", (pid,)).fetchone()
    if row is None:
        raise KeyError(f"no product {pid!r}")
    brief = json.loads(row["brief_json"])
    explicit = override is not None
    if explicit:  # owner override sticks for future repricing too
        brief["price"], brief["price_source"] = override, override_source or "owner override"
    override, override_source = brief.get("price"), brief.get("price_source", "")
    decision = decide_price(conn, cfg, pid, override, override_source)
    if row["stage"] == "published" and not explicit:
        # The live Payhip price only changes when the owner changes it there.
        return decision
    # awaiting_publish -> qa_passed makes the next run rebuild the listing package with the new price.
    next_stage = "qa_passed" if row["stage"] == "awaiting_publish" else row["stage"]
    with conn:
        conn.execute(
            "UPDATE products SET price = ?, price_source = ?, stage = ?, brief_json = ?, updated_at = ? WHERE id = ?",
            (decision.price, decision.source, next_stage, json.dumps(brief), now(), pid),
        )
        log_event(conn, pid, "repriced", decision.source)
    return decision


def add_competitor_prices(conn, cfg: Config, pid: str, prices: list[float], source: str, url: str = "") -> pricing.PriceDecision:
    if not conn.execute("SELECT 1 FROM products WHERE id = ?", (pid,)).fetchone():
        raise KeyError(f"no product {pid!r}")
    with conn:
        for p in prices:
            if p <= 0:
                raise ValueError("prices must be positive")
            conn.execute(
                "INSERT INTO competitor_prices (product_id, price, currency, source, url, observed_at) VALUES (?, ?, ?, ?, ?, ?)",
                (pid, p, cfg.currency, source, url, now()),
            )
    return reprice(conn, cfg, pid)


def _files(cfg: Config, pid: str) -> dict:
    d = cfg.work_dir / pid
    return {
        "pdf_letter": d / f"{pid}-us-letter.pdf",
        "pdf_a4": d / f"{pid}-a4.pdf",
        "cover": d / "cover.png",
        "square": d / "square.png",
        "pin": d / "pin.png",
        # Editable formats (render/office.py), bundled in the ZIP buyers download.
        "docx": d / f"{pid}-editable.docx",
        "xlsx": d / f"{pid}-tracker.xlsx",
        "csv": d / f"{pid}-list.csv",
        "zip": d / f"{pid}-editable-bundle.zip",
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
        office.render_all(content, files, cfg.store_name)
        _advance(conn, pid, "rendered")
    elif stage == "rendered":
        content = json.loads(row["content_json"])
        if not files["zip"].exists():  # rendered by a version without editable formats
            office.render_all(content, files, cfg.store_name)
        others = [
            json.loads(r["content_json"])
            for r in conn.execute("SELECT content_json FROM products WHERE id != ? AND content_json IS NOT NULL", (pid,))
        ]
        titles = {
            r["t"].lower()
            for r in conn.execute(
                "SELECT json_extract(content_json, '$.title') AS t FROM products WHERE id != ? AND content_json IS NOT NULL",
                (pid,),
            )
            if r["t"]
        }
        report = qa.run(content, {k: str(v) for k, v in files.items()}, row["price"], len(brief.evidence), titles, others)
        _advance(conn, pid, "qa_passed" if report["passed"] else "qa_failed", qa_report_json=json.dumps(report))
    elif stage == "qa_passed":
        publisher = PayhipManualPublisher(cfg.store_name, cfg.currency)
        product = {
            "id": pid,
            "content": json.loads(row["content_json"]),
            "price": row["price"],
            "price_source": row["price_source"],
            "brief": brief.to_dict(),
            "net_estimate": pricing.net_after_fees(
                row["price"], cfg.payhip_fee_percent, cfg.paypal_fee_percent, cfg.paypal_fixed_fee
            ),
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
    left = _steps_left(conn)
    if left:
        progress.begin(conn, "produce", "Making products", left)
    try:
        _produce(conn, cfg, llm, stop, max_steps, summary, placeholders)
    finally:
        if left:
            progress.finish(conn, "produce", f"{summary['steps']} step(s) done"
                            + ("; local AI not available" if summary.get("llm_unavailable") else ""))
    rebuild_site(conn, cfg)
    return summary


def _title(row: sqlite3.Row) -> str:
    try:
        content = json.loads(row["content_json"]) if row["content_json"] else None
        if content and content.get("title"):
            return content["title"]
        return json.loads(row["brief_json"]).get("topic") or row["id"]
    except (ValueError, TypeError, AttributeError):
        return row["id"]


def _produce(conn, cfg, llm, stop, max_steps, summary, placeholders) -> None:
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
        progress.update(conn, "produce", detail=f"{_title(row)}: {STEP_TEXT[row['stage']]}")
        try:
            step(conn, cfg, llm, row)
        except LLMUnavailable as exc:
            # Ollama is down or the model is missing: not the product's fault,
            # so no attempt is used up. The next timer run tries again.
            with conn:
                log_event(conn, row["id"], "llm_unavailable", str(exc)[:500])
            summary["llm_unavailable"] = str(exc)
            break
        except Exception as exc:  # recorded, retried next pass, failed after MAX_ATTEMPTS
            _fail(conn, row["id"], exc)
        summary["steps"] += 1
        # Work left can change (a product fails QA, a stage is retried), so
        # the total is recounted from the real stages after every step.
        progress.update(conn, "produce", done=summary["steps"], total=summary["steps"] + _steps_left(conn))


def mark_published(conn: sqlite3.Connection, cfg: Config, pid: str, url: str) -> str:
    publisher = PayhipManualPublisher(cfg.store_name, cfg.currency)
    key = publisher.parse_product_url(url)
    row = conn.execute("SELECT stage FROM products WHERE id = ?", (pid,)).fetchone()
    if row is None:
        raise KeyError(f"no product {pid!r}")
    if row["stage"] not in ("awaiting_publish", "published"):
        raise ValueError(f"{pid} is at stage {row['stage']!r}, not ready to publish")
    _advance(conn, pid, "published", payhip_url=url.strip(), payhip_key=key)
    with conn:  # the owner put it on sale himself, which settles the approval
        conn.execute(
            "UPDATE listings SET state = 'published', url = ?, external_key = ?, published_at = ?, updated_at = ?,"
            " attempts = 0, last_error = NULL WHERE product_id = ? AND marketplace = 'payhip'",
            (url.strip(), key, now(), now(), pid))
    with conn:  # the owner uploaded it himself: that is his approval for Payhip
        n = conn.execute(
            "UPDATE listings SET state = 'published', url = ?, external_key = ?, published_at = ?, last_error = NULL,"
            " approved_at = COALESCE(approved_at, ?), approved_by = COALESCE(approved_by, 'owner (uploaded it himself)'),"
            " updated_at = ? WHERE product_id = ? AND marketplace = 'payhip' AND state != 'verified'",
            (url.strip(), key, now(), now(), now(), pid),
        ).rowcount
        if n:
            log_event(conn, pid, "listing:payhip:published", f"{url.strip()} (recorded by owner)")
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
                "store": r["store_published_at"] is not None,
                "cover_path": _files(cfg, r["id"])["cover"],
            }
        )
    payments = None
    pp = cfg.secrets.get("paypal", {})
    if pp.get(f"{cfg.paypal_env}_client_id"):
        payments = {"client_id": pp[f"{cfg.paypal_env}_client_id"], "env": cfg.paypal_env}
    from .marketing import pins

    return storefront.build(products, cfg.site_dir, cfg.store_name, cfg.currency, payments, cfg.store_url,
                            pins=pins.site_images(conn, cfg))
