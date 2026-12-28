"""Plain-English opportunity dashboard (a single local HTML file).

Shows only what is in the database. If no research has run, it says so: there
is never sample or demonstration data.
"""
from __future__ import annotations

import json
import sqlite3
from html import escape
from pathlib import Path

from ..config import Config
from .evaluate import LEVELS
from .sources import REGISTRY

STATUS_TEXT = {
    "queued": "Sent to production",
    "qualified": "Qualifies: ready for production",
    "evaluated": "Researched: not strong enough yet",
    "rejected": "Rejected",
    "new": "Waiting to be researched",
}
BADGE = {"observed": "#2F5D62", "estimate": "#8A6D1F", "no data": "#8A8F91"}

CSS = """
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f6f8f8;color:#1f2a2d;line-height:1.5}
header{background:#2F5D62;color:#fff;padding:18px 24px}header h1{margin:0;font-size:1.4rem}header p{margin:4px 0 0;opacity:.85}
main{max-width:1100px;margin:0 auto;padding:20px}.cards{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:18px}
.card{background:#fff;border:1px solid #dfe6e7;border-radius:10px;padding:12px 16px;min-width:150px}.card b{font-size:1.5rem;display:block}
details{background:#fff;border:1px solid #dfe6e7;border-radius:10px;margin:8px 0;padding:10px 14px}summary{cursor:pointer;font-weight:600}
.score{display:inline-block;min-width:46px;text-align:center;border-radius:6px;padding:1px 6px;color:#fff;background:#2F5D62;margin-right:8px}
.rej .score{background:#9b4b3b}.muted{color:#5E6B70;font-weight:400}table{border-collapse:collapse;width:100%;margin:8px 0;font-size:.92rem}
td,th{border-bottom:1px solid #edf1f1;padding:6px 8px;text-align:left;vertical-align:top}.b{color:#fff;border-radius:4px;padding:0 6px;font-size:.78rem;white-space:nowrap}
h2{margin-top:28px}.note{background:#fff8e6;border:1px solid #efdca8;border-radius:8px;padding:10px 14px}
"""


def _badge(basis: str) -> str:
    return f'<span class="b" style="background:{BADGE.get(basis, "#8A8F91")}">{escape(basis)}</span>'


def build(conn: sqlite3.Connection, cfg: Config, path: Path | None = None) -> Path:
    path = path or (cfg.home / "dashboard.html")
    rows = conn.execute(
        "SELECT * FROM opportunities ORDER BY CASE status WHEN 'queued' THEN 0 WHEN 'qualified' THEN 1 "
        "WHEN 'evaluated' THEN 2 WHEN 'new' THEN 3 ELSE 4 END, score DESC"
    ).fetchall()
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    last = conn.execute("SELECT at FROM events WHERE kind = 'research_run' ORDER BY id DESC LIMIT 1").fetchone()

    parts = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>YieldFlow opportunities</title><style>{CSS}</style></head><body>",
             "<header><h1>YieldFlow: product opportunities</h1>",
             f"<p>Last research run: {escape(last['at']) if last else 'never'}. Every figure links to its source. "
             "<b>Observed</b> = read directly from a source. <b>Estimate</b> = YieldFlow's own judgement. <b>No data</b> = no permitted source. "
             "Reading or searching about a topic is counted as interest, never as proof that people buy.</p></header><main>"]
    if not rows:
        parts.append("<p class='note'>No research has been run yet, so there are no opportunities to show. "
                     "Research runs automatically about once a week, or you can start it with <code>yieldflow research</code>.</p>")
    parts.append("<div class='cards'>")
    for key in ("queued", "qualified", "evaluated", "rejected", "new"):
        parts.append(f"<div class='card'><b>{counts.get(key, 0)}</b>{escape(STATUS_TEXT[key])}</div>")
    parts.append("</div>")
    parts.append(f"<p class='muted'>An opportunity qualifies at {cfg.research_min_score:.0f}/100 or more with medium or high confidence. "
                 f"Automatic hand-off to production is {'ON' if cfg.auto_advance else 'OFF'} (up to {cfg.max_new_products_per_week} products a week, "
                 f"best-proven ideas first, and none while {cfg.max_waiting_approval} finished products wait for your approval).</p>")

    for r in rows:
        ev = json.loads(r["evaluation_json"] or "{}")
        rej = r["status"] == "rejected"
        score = f"{r['score']:.0f}" if r["score"] is not None else "–"
        parts.append(f"<details class='{'rej' if rej else ''}'><summary><span class='score'>{score}</span>{escape(r['title'])} "
                     f"<span class='muted'>· {escape(STATUS_TEXT.get(r['status'], r['status']))} · confidence {escape(r['confidence'] or 'n/a')}"
                     + (f" · {escape(LEVELS[ev['level']])}" if ev.get("level") in LEVELS and not rej else "") + "</span></summary>")
        if ev.get("rejection_reasons"):
            parts.append("<p><b>Why rejected:</b> " + "; ".join(escape(x) for x in ev["rejection_reasons"]) + "</p>")
        parts.append(f"<p><b>Problem:</b> {escape(r['problem'])} {_badge('estimate')} "
                     f"<span class='muted'>({'from the curated topic library' if r['problem_basis'] == 'curated' else 'generated from a related Wikipedia topic'}; a hypothesis that the evidence below tests)</span></p>")
        if ev.get("assessments"):
            parts.append("<table><tr><th>Question</th><th>Answer</th><th>Basis</th></tr>")
            for k, v in ev["assessments"].items():
                parts.append(f"<tr><td>{escape(k)}</td><td>{escape(str(v['value']))}</td><td>{_badge(v['basis'])}</td></tr>")
            parts.append("</table>")
        if ev.get("factors"):
            parts.append("<table><tr><th>Score part</th><th>Points</th><th>Why</th><th>Basis</th></tr>")
            for f in ev["factors"]:
                parts.append(f"<tr><td>{escape(f['name'])}</td><td>{f['points']:g} / {f['max_points']:g}</td>"
                             f"<td>{escape(f['explanation'])}</td><td>{_badge(f['basis'])}</td></tr>")
            parts.append("</table>")
        evs = conn.execute(
            "SELECT * FROM opportunity_evidence WHERE opportunity_id = ? AND run_at = "
            "(SELECT MAX(run_at) FROM opportunity_evidence WHERE opportunity_id = ?)", (r["id"], r["id"])).fetchall()
        if evs:
            parts.append("<table><tr><th>Evidence</th><th>Source</th><th>Seen on (UTC)</th><th>Confidence</th></tr>")
            for e in evs:
                link = f"<a href='{escape(e['url'])}'>{escape(e['source'])}</a>" if e["url"] else escape(e["source"])
                parts.append(f"<tr><td>{escape(e['detail'])} {_badge(e['kind'])}</td><td>{link}</td>"
                             f"<td>{escape(e['retrieved_at'] or '')}</td><td>{escape(e['confidence'] or '')}</td></tr>")
            parts.append("</table>")
        if ev.get("errors"):
            parts.append("<p class='muted'>Source problems this run: " + "; ".join(escape(x) for x in ev["errors"]) + "</p>")
        parts.append("</details>")

    parts.append("<h2>Data sources</h2><p class='muted'>Checked against each provider's current terms. Excluded sources are not used in any form.</p>"
                 "<table><tr><th>Source</th><th>Used?</th><th>Provides</th><th>Why</th></tr>")
    for s in REGISTRY:
        parts.append(f"<tr><td><a href='{escape(s.terms)}'>{escape(s.name)}</a></td><td>{'Yes' if s.used else 'No'}</td>"
                     f"<td>{escape(s.provides)}</td><td>{escape(s.notes)}</td></tr>")
    parts.append("</table></main></body></html>")
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(parts))
    tmp.replace(path)
    return path
