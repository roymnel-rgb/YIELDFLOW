"""Metricool posting plan (CSV for Metricool's bulk import).

Why a CSV and not an integration (checked 2026-12-18):
- Metricool's API is available only on its paid Advanced and Custom plans
  (help.metricool.com "Plans, add-ons, and API access explained").
- Its terms (metricool.com/legal-terms, section 2.8) say integration must be
  done only through the API or iFrame, and 6.4 bans scraping. So driving
  Metricool's website with a browser is not allowed either.
- The Free plan does let you schedule up to 20 posts a month, and the planner
  can import posts from a CSV file. YieldFlow writes that file; the owner
  uploads it (one step a month). Nothing is posted until he does, and by
  default the posts arrive as drafts.

Frequency limits: at most one post a day, at most ``posts_per_month``
(capped at 20, the Free plan's limit), and each product at most once every
``[marketing] repost_days`` across Bluesky and Metricool together. Only
products that can really be bought are promoted, never a sandbox store.
"""
from __future__ import annotations

import csv
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .. import control, store
from ..config import Config
from ..db import log_event, now
from . import MAX_POST, _buy_url, compose

FREE_PLAN_MONTHLY_LIMIT = 20
EXPORT_EVERY_DAYS = 25
HORIZON_DAYS = 30

# Field names from Metricool's CSV template annex (help article "How to
# schedule posts in batch with a CSV file", checked 2026-12-18). Metricool
# asks that columns are not added or removed: if the owner saves the template
# he downloads from Metricool as ~/yieldflow-data/metricool-template.csv,
# YieldFlow uses exactly its header row instead of this list.
DEFAULT_HEADER = [
    "Text", "Date", "Time", "Draft", "Facebook", "Twitter/X", "LinkedIn", "GBP", "Instagram", "Pinterest",
    "TikTok", "YouTube", "Threads", "Bluesky", "Picture Url 1", "Alt text picture 1", "Shortener", "Brand name",
]
NETWORK_COLUMNS = {"Facebook", "Twitter/X", "LinkedIn", "GBP", "Instagram", "Pinterest", "TikTok", "YouTube", "Threads", "Bluesky"}


def header(cfg: Config) -> list[str]:
    tpl = cfg.home / "metricool-template.csv"
    if tpl.exists():
        with open(tpl, newline="", encoding="utf-8-sig") as fh:
            first = next(csv.reader(fh), None)
        if first:
            return [h.strip() for h in first]
    return list(DEFAULT_HEADER)


def _last_promoted(conn, pid: str) -> str | None:
    return conn.execute(
        """SELECT MAX(t) t FROM (
             SELECT MAX(posted_at) t FROM marketing_posts WHERE product_id = ?
             UNION ALL SELECT MAX(scheduled_for) FROM scheduled_posts WHERE product_id = ?)""",
        (pid, pid),
    ).fetchone()["t"]


def plan(conn: sqlite3.Connection, cfg: Config, start: date) -> list[dict]:
    """Choose dates and products for the next HORIZON_DAYS. Pure planning, no writes."""
    limit = min(cfg.metricool_posts_per_month, FREE_PLAN_MONTHLY_LIMIT)
    if limit <= 0:
        return []
    rows = [r for r in conn.execute("SELECT * FROM products WHERE stage IN ('awaiting_publish', 'published') ORDER BY updated_at DESC")
            if _buy_url(conn, cfg, r, "metricool")]
    if not rows:
        return []
    month_counts: dict[str, int] = {}
    for r in conn.execute("SELECT substr(scheduled_for, 1, 7) m, COUNT(*) n FROM scheduled_posts GROUP BY m"):
        month_counts[r["m"]] = r["n"]
    taken_days = {r["d"] for r in conn.execute("SELECT substr(scheduled_for, 1, 10) d FROM scheduled_posts")}
    gap = max(1, 30 // limit)
    last = {r["id"]: _last_promoted(conn, r["id"]) for r in rows}
    out = []
    day = start
    while day < start + timedelta(days=HORIZON_DAYS):
        month = day.isoformat()[:7]
        if day.isoformat() in taken_days or month_counts.get(month, 0) >= limit:
            day += timedelta(days=1)
            continue
        cutoff = (day - timedelta(days=cfg.marketing_repost_days)).isoformat()
        # never-promoted first, then the longest ago
        candidates = sorted(rows, key=lambda r: (last[r["id"]] is not None, last[r["id"]] or ""))
        pick = next((r for r in candidates if last[r["id"]] is None or last[r["id"]][:10] <= cutoff), None)
        if pick is None:
            day += timedelta(days=1)
            continue
        out.append({"row": pick, "date": day})
        last[pick["id"]] = day.isoformat()
        month_counts[month] = month_counts.get(month, 0) + 1
        day += timedelta(days=gap)
    return out


def export(conn: sqlite3.Connection, cfg: Config, today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    items = plan(conn, cfg, today + timedelta(days=1))
    if not items:
        return {"skipped": "nothing to promote yet (no published product with a real buy link)"}
    cols = header(cfg)
    networks = [n for n in cfg.metricool_networks if n in cols]
    picture_base = f"{cfg.store_url}/img/" if store.ready(cfg) else None
    out_dir = cfg.home / "metricool"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"metricool-posts-{today.isoformat()}.csv"
    tmp = path.with_name("." + path.name + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:  # Metricool asks for UTF-8
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for it in items:
            r = it["row"]
            url = _buy_url(conn, cfg, r, "metricool")
            content = json.loads(r["content_json"])
            text = compose(cfg, r, url)
            if url not in text:
                text = (text[: MAX_POST - len(url) - 2].rstrip() + "\n" + url) if len(text) + len(url) + 1 > MAX_POST else f"{text}\n{url}"
            row = {c: "" for c in cols}
            row.update({"Text": text, "Date": it["date"].isoformat(), "Time": cfg.metricool_post_time,
                        "Draft": "TRUE" if cfg.metricool_draft else "FALSE"})
            for n in NETWORK_COLUMNS & set(cols):
                row[n] = "TRUE" if n in networks else "FALSE"
            if picture_base and "Picture Url 1" in cols:
                row["Picture Url 1"] = f"{picture_base}{r['id']}.png"
                if "Alt text picture 1" in cols:
                    row["Alt text picture 1"] = f"Cover of {content['title']}"
            it["text"], it["url"] = text, url
            w.writerow(row)
    tmp.replace(path)
    with conn:
        for it in items:
            conn.execute(
                "INSERT INTO scheduled_posts (channel, product_id, text, link, scheduled_for, export_file, status, created_at)"
                " VALUES ('metricool', ?, ?, ?, ?, ?, 'exported', ?)",
                (it["row"]["id"], it["text"], it["url"], f"{it['date'].isoformat()}T{cfg.metricool_post_time}", str(path), now()),
            )
        log_event(conn, None, "metricool:exported", f"{len(items)} posts -> {path}")
    warn = "" if networks else "No networks are ticked: set [metricool] networks in config.toml."
    return {"file": str(path), "posts": len(items), "warning": warn}


def export_if_due(conn: sqlite3.Connection, cfg: Config, today: date | None = None) -> dict | str:
    if not cfg.metricool_enabled:
        return "skipped: Metricool export is off ([metricool] enabled)"
    if control.is_paused(conn):
        return "skipped: paused"
    today = today or datetime.now(timezone.utc).date()
    last = conn.execute("SELECT MAX(created_at) t FROM scheduled_posts WHERE channel = 'metricool'").fetchone()["t"]
    if last and datetime.fromisoformat(last).date() > today - timedelta(days=EXPORT_EVERY_DAYS):
        return "skipped: this month's file is already made"
    return export(conn, cfg, today)


def latest_file(cfg: Config) -> Path | None:
    files = sorted((cfg.home / "metricool").glob("metricool-posts-*.csv"))
    return files[-1] if files else None
