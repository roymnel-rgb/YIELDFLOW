"""Turns research seeds into evidence-backed briefs.

Flow per run (at most once every ``interval_days``):
  1. Fetch real page-view stats for every seed not yet made into a product.
  2. Record every measurement in ``signals`` (useful later, even if unused now).
  3. Seeds whose recent average clears ``min_daily_views`` qualify.
     Evergreen topics (steady readership all year, see ``max_seasonality``)
     are always chosen before seasonal ones; within each group, highest
     traffic first. Up to the weekly product cap become briefs.
Prices are decided later by ``pricing`` (competitor data, owner default or
labelled fallback), never by research.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from importlib import resources
from pathlib import Path

from .. import control
from ..config import Config
from ..db import log_event, now
from . import wikipedia

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib


def load_seeds(cfg: Config) -> list[dict]:
    seeds = tomllib.loads(resources.files("yieldflow.research").joinpath("seeds.toml").read_text())["seed"]
    extra = cfg.home / "seeds.toml"  # owner can add topics without touching code
    if extra.exists():
        seeds += tomllib.loads(extra.read_text()).get("seed", [])
    return seeds


def _last_research(conn) -> datetime | None:
    row = conn.execute("SELECT at FROM events WHERE kind = 'research_run' ORDER BY id DESC LIMIT 1").fetchone()
    return datetime.fromisoformat(row["at"]) if row else None


def _products_this_week(conn) -> int:
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    return conn.execute("SELECT COUNT(*) FROM products WHERE created_at >= ?", (since,)).fetchone()[0]


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)  # JSON string escapes are valid TOML basic strings


def write_brief(path: Path, seed: dict, stats: wikipedia.PageviewStats, evergreen: bool) -> None:
    hints = ", ".join(_toml_str(h) for h in seed.get("sections_hint", []))
    text = f"""# Written automatically by YieldFlow research on {now()}
id = {_toml_str(seed['id'])}
product_type = "printable_checklist"
topic = {_toml_str(seed['topic'])}
audience = {_toml_str(seed['audience'])}
sections_hint = [{hints}]
# evergreen = {str(evergreen).lower()}

[[evidence]]
source = "wikimedia-pageviews"
detail = {_toml_str(stats.evidence_detail())}
url = {_toml_str(stats.url)}
observed_at = {_toml_str(date.today().isoformat())}
"""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def run_research(conn: sqlite3.Connection, cfg: Config, http_get=None, today: date | None = None, force: bool = False) -> dict:
    out = {"ran": False, "measured": 0, "briefs_written": [], "errors": [], "note": ""}
    if not cfg.research_enabled or control.is_paused(conn):
        out["note"] = "disabled or paused"
        return out
    last = _last_research(conn)
    if not force and last and datetime.now(timezone.utc) - last < timedelta(days=cfg.research_interval_days):
        out["note"] = f"last research {last.isoformat()}; next due after {cfg.research_interval_days} days"
        return out

    existing = {r["id"] for r in conn.execute("SELECT id FROM products")}
    existing |= {p.stem for p in cfg.briefs_dir.glob("*.toml")}
    candidates = []
    kwargs = {"contact": cfg.research_contact, "today": today}
    if http_get:
        kwargs["http_get"] = http_get
    for seed in load_seeds(cfg):
        if seed["id"] in existing:
            continue
        try:
            stats = wikipedia.fetch_stats(seed["article"], **kwargs)
        except Exception as exc:
            out["errors"].append(f"{seed['id']}: {exc}")
            continue
        out["measured"] += 1
        with conn:
            conn.execute(
                "INSERT INTO signals (brief_id, source, detail, url, observed_at) VALUES (?, ?, ?, ?, ?)",
                (seed["id"], "wikimedia-pageviews", stats.evidence_detail(), stats.url, now()),
            )
        if stats.recent_avg >= cfg.research_min_daily_views:
            candidates.append((stats.is_evergreen(cfg.max_seasonality), stats.recent_avg, seed, stats))

    with conn:
        log_event(conn, None, "research_run", json.dumps({"measured": out["measured"], "qualified": len(candidates)}))
        for e in out["errors"]:
            log_event(conn, None, "research_error", e[:500])
    out["ran"] = True

    room = max(0, cfg.max_new_products_per_week - _products_this_week(conn))
    ranked = sorted(candidates, key=lambda c: (c[0], c[1]), reverse=True)
    for evergreen, _, seed, stats in ranked[:room]:
        write_brief(cfg.briefs_dir / f"{seed['id']}.toml", seed, stats, evergreen)
        out["briefs_written"].append(seed["id"])
        if evergreen:
            out.setdefault("evergreen", []).append(seed["id"])
    if not room:
        out["note"] = f"weekly cap of {cfg.max_new_products_per_week} new products reached"
    return out
