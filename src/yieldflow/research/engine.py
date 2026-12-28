"""Market research and opportunity discovery engine.

Each scheduled run (at most every ``interval_days``, and never while paused):

1. **Discover.** New candidates come from the curated problem library
   (``seeds.toml`` plus the owner's ``~/yieldflow-data/seeds.toml``) and from
   related-topic expansion of the strongest opportunities, using Wikipedia's
   "more like this" search. Candidates are hypotheses, never evidence.
2. **Deduplicate.** By resolved Wikipedia article, and by word overlap with
   existing opportunities.
3. **Collect evidence.** Interest: Wikimedia Pageviews, MediaWiki categories,
   Open Library and Hacker News. Buying: similar products seen for sale
   (``market.py``) and the owner's own sales (``improve.py``). Every item keeps
   its URL, timestamp, observed/estimate label and confidence.
4. **Evaluate.** Transparent 0-100 score, confidence, rejection rules and how
   good the proof is that people pay (``evaluate.py``).
5. **Advance.** When ``auto_advance`` is on, qualified opportunities become
   production briefs, up to the weekly cap: proven ones first, then evergreen,
   then score. Nothing new is started while many finished products still wait
   for the owner's approval.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from importlib import resources

from .. import control, improve, progress
from ..config import Config
from ..db import log_event, now
from . import market, sources
from .evaluate import RANK, RESTRICTED_RE, RISKY_CATEGORY_RE, evaluate
from .http import Http, PoliteHttp, SourceError

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

STOP = {"a", "an", "and", "the", "for", "of", "to", "in", "on", "your", "my", "with", "checklist",
        "planner", "printable", "guide", "how", "from", "first", "new", "personal"}


def tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 1}


def dedupe_key(article: str) -> str:
    return "wiki:" + article.strip().replace(" ", "_").lower()


def slug(text: str) -> str:
    import unicodedata

    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return (s[:52].rstrip("-") or "topic") + "-checklist" if not s.endswith("checklist") else s[:64]


def is_duplicate(conn: sqlite3.Connection, article: str, query: str) -> str | None:
    row = conn.execute("SELECT id FROM opportunities WHERE dedupe_key = ?", (dedupe_key(article),)).fetchone()
    if row:
        return row["id"]
    t = tokens(query)
    if not t:
        return None
    for r in conn.execute("SELECT id, query FROM opportunities"):
        other = tokens(r["query"])
        if other and len(t & other) / len(t | other) >= 0.6:
            return r["id"]
    return None


def load_seeds(cfg: Config) -> list[dict]:
    seeds = tomllib.loads(resources.files("yieldflow.research").joinpath("seeds.toml").read_text())["seed"]
    extra = cfg.home / "seeds.toml"
    if extra.exists():
        seeds += tomllib.loads(extra.read_text()).get("seed", [])
    return seeds


def _insert(conn, oid, article, title, query, problem, audience, basis, hints, origin) -> None:
    conn.execute(
        "INSERT INTO opportunities (id, dedupe_key, title, query, article, problem, audience, problem_basis, product_type,"
        " sections_hint_json, origin, status, first_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'printable_checklist', ?, ?, 'new', ?)",
        (oid, dedupe_key(article), title, query, article, problem, audience, basis, json.dumps(hints), origin, now()),
    )


def discover(conn: sqlite3.Connection, cfg: Config, http: Http, limit: int,
             feed: sources.TrendingFeed | None = None) -> list[str]:
    """Add new candidate opportunities; returns their ids."""
    added: list[str] = []
    with conn:
        for s in load_seeds(cfg):
            if len(added) >= limit:
                break
            if conn.execute("SELECT 1 FROM opportunities WHERE id = ?", (s["id"],)).fetchone():
                continue
            if is_duplicate(conn, s["article"], s.get("query", s["topic"])):
                continue
            _insert(conn, s["id"], s["article"], s["topic"], s.get("query", s["topic"]), s.get("problem", s["topic"]),
                    s["audience"], "curated", s.get("sections_hint", []), "seed")
            added.append(s["id"])

    if feed is not None:
        added += discover_trending(conn, cfg, http, feed, min(cfg.max_trend_candidates, limit - len(added)))

    # Related-topic expansion from the strongest opportunities not yet expanded.
    parents = conn.execute(
        "SELECT id, article FROM opportunities WHERE status IN ('qualified', 'queued') AND expanded = 0"
        " ORDER BY score DESC LIMIT 3"
    ).fetchall()
    for p in parents:
        if len(added) >= limit:
            break
        try:
            related = sources.related_articles(http, p["article"], limit=5)
        except SourceError as exc:
            log_event(conn, None, "research_error", f"related {p['article']}: {exc}")
            continue
        with conn:
            conn.execute("UPDATE opportunities SET expanded = 1 WHERE id = ?", (p["id"],))
            for title in related:
                if len(added) >= limit:
                    break
                if is_duplicate(conn, title, title):
                    continue
                oid = slug(title)
                if conn.execute("SELECT 1 FROM opportunities WHERE id = ?", (oid,)).fetchone():
                    continue
                _insert(conn, oid, title, f"{title} checklist", title,
                        f"People looking into {title.lower()} want a clear, step-by-step plan so nothing gets missed.",
                        f"People dealing with {title.lower()}", "template", [], f"related:{p['id']}")
                added.append(oid)
    return added


def discover_trending(conn: sqlite3.Connection, cfg: Config, http: Http, feed: sources.TrendingFeed,
                      limit: int) -> list[str]:
    """Turn searches trending right now into candidate ideas (hypotheses only).

    Most trending searches are people, teams, films or news, so each term is
    mapped to a Wikipedia article and dropped early when it is restricted, a
    person/brand/creative work or ambiguous. Survivors are evaluated like any
    other candidate and must also be evergreen to qualify (``evaluate.py``).
    """
    added: list[str] = []
    checked = 0
    for item in sorted(feed.items, key=lambda i: i.traffic or 0, reverse=True):
        if len(added) >= limit or checked >= 10:
            break
        if RESTRICTED_RE.search(item.term):
            continue
        checked += 1
        try:
            article = sources.search_article(http, item.term)
            if not article:
                continue
            cats, disamb, resolved = sources.article_categories(http, article)
        except SourceError as exc:
            log_event(conn, None, "research_error", f"trending '{item.term}': {exc}")
            continue
        if not resolved or disamb or any(RISKY_CATEGORY_RE.search(c) for c in cats) or RESTRICTED_RE.search(resolved):
            continue
        oid = slug(resolved)
        if is_duplicate(conn, resolved, resolved) or conn.execute("SELECT 1 FROM opportunities WHERE id = ?", (oid,)).fetchone():
            continue
        with conn:
            _insert(conn, oid, resolved, f"{resolved} checklist", resolved,
                    f"People looking into {resolved.lower()} want a clear, step-by-step plan so nothing gets missed.",
                    f"People dealing with {resolved.lower()}", "template", [], f"trends:{feed.geo}")
            log_event(conn, oid, "trending_candidate",
                      f"'{item.term}' trending in {feed.geo} ({item.traffic_label or 'unknown'} searches). {sources.TRENDS_CITATION}")
        added.append(oid)
    return added


def trending(conn: sqlite3.Connection, cfg: Config, http: Http, errors: list[str]) -> sources.TrendingFeed | None:
    """Read the Google Trends feed once per run; a failure is recorded, never fatal."""
    if not cfg.research_google_trends or not hasattr(http, "get_text"):
        return None
    try:
        return sources.trending_feed(http, cfg.research_trends_geo)
    except SourceError as exc:
        errors.append(f"google trends: {exc}")
        return None


def collect(http: Http, opp: dict, today: date | None,
            feed: sources.TrendingFeed | None = None) -> tuple[list[sources.Evidence], list[str], list[str], str]:
    """Return (evidence, categories, errors, resolved_article)."""
    evidence: list[sources.Evidence] = []
    errors: list[str] = []
    cats: list[str] = []
    article = opp["article"]
    try:
        cats, disamb, resolved = sources.article_categories(http, article)
        if not resolved:
            errors.append(f"Wikipedia article '{article}' not found")
        else:
            article = resolved
            if disamb:
                cats.append("disambiguation page")
    except SourceError as exc:
        errors.append(str(exc))
    try:
        evidence += sources.pageview_evidence(sources.pageviews(http, article, today))
    except SourceError as exc:
        errors.append(str(exc))
    try:
        evidence.append(sources.openlibrary_evidence(http, opp["query"]))
    except SourceError as exc:
        errors.append(str(exc))
    try:
        evidence.append(sources.hackernews_evidence(http, opp["query"], today))
    except SourceError as exc:
        errors.append(str(exc))
    if feed is not None:
        evidence.append(sources.trending_evidence(feed, opp["query"], article))
    return evidence, cats, errors, article


def evaluate_one(conn: sqlite3.Connection, cfg: Config, http: Http, oid: str, today: date | None = None,
                 feed: sources.TrendingFeed | None = None) -> dict:
    opp = dict(conn.execute("SELECT * FROM opportunities WHERE id = ?", (oid,)).fetchone())
    evidence, cats, errors, _ = collect(http, opp, today, feed)
    seen = market.look(conn, cfg, opp, today)
    evidence += market.evidence(seen, cfg)
    ev = evaluate(opp, evidence, cats, cfg, seen, improve.family_results(conn, cfg).get(seen.shelf))
    if any("not found" in e for e in errors):
        ev.status, ev.rejection_reasons = "rejected", ev.rejection_reasons + [e for e in errors if "not found" in e]
    if "disambiguation page" in cats:
        ev.status = "rejected"
        ev.rejection_reasons.append("Wikipedia title is ambiguous (disambiguation page)")
    data = ev.to_dict()
    data["errors"] = errors
    run_at = now()
    with conn:
        for e in evidence:
            conn.execute(
                "INSERT INTO opportunity_evidence (opportunity_id, run_at, source, kind, metric, value, detail, url, retrieved_at, confidence)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (oid, run_at, e.source, e.kind, e.metric, e.value, e.detail, e.url, e.retrieved_at, e.confidence),
            )
        status = ev.status if opp["status"] != "queued" else "queued"
        conn.execute(
            "UPDATE opportunities SET status = ?, score = ?, confidence = ?, evaluation_json = ?, last_evaluated = ? WHERE id = ?",
            (status, ev.score, ev.confidence, json.dumps(data), run_at, oid),
        )
    return data


def _toml(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def waiting_for_approval(conn: sqlite3.Connection) -> int:
    """Finished products the owner has said nothing about yet."""
    return conn.execute(
        "SELECT COUNT(*) n FROM products p WHERE p.stage = 'awaiting_publish' AND NOT EXISTS"
        " (SELECT 1 FROM listings l WHERE l.product_id = p.id AND l.state != 'pending_approval')").fetchone()["n"]


def start(conn: sqlite3.Connection, cfg: Config, oid: str) -> bool:
    """Write the production brief for one opportunity. False if it was already made."""
    r = conn.execute("SELECT * FROM opportunities WHERE id = ?", (oid,)).fetchone()
    if r is None:
        raise KeyError(f"no opportunity {oid!r}")
    path = cfg.briefs_dir / f"{oid}.toml"
    if conn.execute("SELECT 1 FROM products WHERE id = ?", (oid,)).fetchone() or path.exists():
        return False
    ev_rows = conn.execute(
        "SELECT * FROM opportunity_evidence WHERE opportunity_id = ? AND kind = 'observed' AND run_at = "
        "(SELECT MAX(run_at) FROM opportunity_evidence WHERE opportunity_id = ?)", (oid, oid)).fetchall()
    blocks = [f"[[evidence]]\nsource = {_toml(e['source'])}\ndetail = {_toml(e['detail'])}\n"
              f"url = {_toml(e['url'] or '')}\nobserved_at = {_toml((e['retrieved_at'] or '')[:10])}\n" for e in ev_rows]
    hints = ", ".join(_toml(h) for h in json.loads(r["sections_hint_json"]))
    text = (
        f"# Written by YieldFlow research from opportunity '{oid}' (score {r['score'] or 0:.0f}/100, "
        f"{r['confidence']} confidence) on {now()}\n"
        f"id = {_toml(oid)}\nproduct_type = {_toml(r['product_type'])}\ntopic = {_toml(r['title'])}\n"
        f"audience = {_toml(r['audience'])}\nsections_hint = [{hints}]\n\n" + "\n".join(blocks)
    )
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)
    with conn:
        conn.execute("UPDATE opportunities SET status = 'queued', advanced_at = ? WHERE id = ?", (now(), oid))
        log_event(conn, oid, "opportunity_advanced", f"score {r['score']}")
    return True


def ranked(conn: sqlite3.Connection, where: str = "status = 'qualified'", args: tuple = ()) -> list[sqlite3.Row]:
    """Ideas in the order to make them: proof that people pay, then evergreen, then score."""
    def order(r):
        ev = json.loads(r["evaluation_json"] or "{}")
        evergreen = any(f["name"].startswith("Evergreen") and f["points"] >= 15 for f in ev.get("factors", []))
        return RANK.get(ev.get("level"), 0), evergreen, r["score"] or 0

    return sorted(conn.execute(f"SELECT * FROM opportunities WHERE {where}", args).fetchall(), key=order, reverse=True)


def advance(conn: sqlite3.Connection, cfg: Config) -> list[str]:
    """Send the best qualified opportunities to production, up to the weekly cap."""
    if not cfg.auto_advance:
        return []
    if (n := waiting_for_approval(conn)) >= cfg.max_waiting_approval:
        with conn:
            log_event(conn, None, "research_waiting", f"{n} finished products wait for your approval, so no new ones are started")
        return []
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    made = conn.execute("SELECT COUNT(*) FROM products WHERE created_at >= ?", (since,)).fetchone()[0]
    briefs_waiting = len(list(cfg.briefs_dir.glob("*.toml"))) - conn.execute(
        "SELECT COUNT(*) FROM products").fetchone()[0]
    room = max(0, cfg.max_new_products_per_week - made - max(briefs_waiting, 0))
    advanced: list[str] = []
    for r in ranked(conn):
        if len(advanced) >= room:
            break
        if start(conn, cfg, r["id"]):
            advanced.append(r["id"])
    return advanced


def _last_run(conn) -> datetime | None:
    row = conn.execute("SELECT at FROM events WHERE kind = 'research_run' ORDER BY id DESC LIMIT 1").fetchone()
    return datetime.fromisoformat(row["at"]) if row else None


def run_research(conn: sqlite3.Connection, cfg: Config, http: Http | None = None, today: date | None = None,
                 force: bool = False) -> dict:
    out = {"ran": False, "discovered": [], "evaluated": 0, "qualified": [], "rejected": 0, "advanced": [], "errors": [], "note": ""}
    if not cfg.research_enabled or control.is_paused(conn):
        out["note"] = "disabled or paused"
        return out
    last = _last_run(conn)
    if not force and last and datetime.now(timezone.utc) - last < timedelta(days=cfg.research_interval_days):
        out["note"] = f"last research {last.isoformat()}; next due after {cfg.research_interval_days} days"
        return out
    http = http or PoliteHttp(contact=cfg.research_contact)
    try:
        return _run(conn, cfg, http, today, out, force)
    except BaseException as exc:
        progress.finish(conn, "research", f"stopped by a problem: {exc}")
        raise


def _title(conn, oid: str) -> str:
    row = conn.execute("SELECT title FROM opportunities WHERE id = ?", (oid,)).fetchone()
    return row["title"] if row else oid


def _run(conn: sqlite3.Connection, cfg: Config, http: Http, today: date | None, out: dict,
         force: bool = False) -> dict:
    progress.begin(conn, "research", "Checking market demand", None,
                   "Looking for new product ideas (Wikipedia, Open Library, Hacker News, Google Trends)")
    market.sync(conn)
    feed = trending(conn, cfg, http, out["errors"])
    out["trending_searches"] = len(feed.items) if feed else 0
    out["discovered"] = discover(conn, cfg, http, cfg.max_new_candidates_per_run, feed)
    max_age = timedelta(0) if force else timedelta(days=cfg.research_interval_days)
    stale = (datetime.now(timezone.utc) - max_age).isoformat(timespec="seconds")
    todo = [r["id"] for r in conn.execute(
        # Rejected topics are re-measured too: demand and the owner's thresholds change.
        "SELECT id FROM opportunities WHERE last_evaluated IS NULL OR last_evaluated < ? "
        "ORDER BY last_evaluated IS NOT NULL, last_evaluated, first_seen LIMIT ?",
        (stale, cfg.max_new_candidates_per_run * 2))]
    done = 0
    progress.update(conn, "research", done=0, total=len(todo), detail=f"{len(out['discovered'])} new idea(s) found; measuring demand")
    for oid in todo:
        if control.is_paused(conn):
            out["note"] = "paused during research"
            break
        progress.update(conn, "research", detail=f"Measuring demand: {_title(conn, oid)}")
        data = evaluate_one(conn, cfg, http, oid, today, feed)
        done += 1
        progress.update(conn, "research", done=done)
        out["evaluated"] += 1
        out["errors"] += [f"{oid}: {e}" for e in data["errors"]]
        if data["status"] == "qualified":
            out["qualified"].append(oid)
        elif data["status"] == "rejected":
            out["rejected"] += 1
    # Expansion can discover more once parents qualified this run.
    if out["qualified"]:
        more = discover(conn, cfg, http, max(0, cfg.max_new_candidates_per_run - len(out["discovered"])))
        progress.update(conn, "research", total=len(todo) + len(more))
        for oid in more:
            progress.update(conn, "research", detail=f"Measuring demand: {_title(conn, oid)}")
            data = evaluate_one(conn, cfg, http, oid, today, feed)
            done += 1
            progress.update(conn, "research", done=done)
            out["evaluated"] += 1
            if data["status"] == "qualified":
                out["qualified"].append(oid)
            elif data["status"] == "rejected":
                out["rejected"] += 1
        out["discovered"] += more
    out["advanced"] = advance(conn, cfg)
    with conn:
        log_event(conn, None, "research_run", json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in out.items() if k != "note"}))
        for e in out["errors"][:50]:
            log_event(conn, None, "research_error", e[:500])
    out["ran"] = True
    progress.finish(conn, "research", f"{out['evaluated']} idea(s) checked, {len(out['qualified'])} worth making, {out['rejected']} rejected")
    return out


def check_sources(http: Http | None = None) -> list[dict]:
    """One live request per source, to confirm each is reachable from this machine."""
    http = http or PoliteHttp()
    checks = [
        ("Wikimedia Pageviews", lambda: sources.pageviews(http, "Checklist").recent_daily),
        ("MediaWiki API", lambda: len(sources.related_articles(http, "Checklist", 3))),
        ("Open Library", lambda: sources.openlibrary_evidence(http, "checklist").value),
        ("Hacker News (Algolia)", lambda: sources.hackernews_evidence(http, "checklist").value),
        ("Google Trends (Trending now RSS)", lambda: len(sources.trending_feed(http, "US").items)),
    ]
    results = []
    for name, fn in checks:
        try:
            results.append({"source": name, "ok": True, "sample": fn()})
        except Exception as exc:
            results.append({"source": name, "ok": False, "error": str(exc)})
    return results
