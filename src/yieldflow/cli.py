"""Command-line interface: ``yieldflow <command>``."""
from __future__ import annotations

import argparse
import json
import sys

from . import config, control, deploy, pipeline
from .research.runner import run_research
from .db import connect, log_event
from .llm import OllamaClient


def _ctx():
    cfg = config.load()
    return cfg, connect(cfg.db_path)


def cmd_init(args):
    home = config.init_home()
    print(f"Data folder ready: {home}")
    print(f"  briefs:        {home / 'briefs'}   (drop product briefs here)")
    print(f"  listing queue: {home / 'listing-queue'}   (products ready to publish on Payhip)")
    print(f"  storefront:    {home / 'site'}")


def cmd_status(args):
    cfg, conn = _ctx()
    st = control.status(conn)
    print(f"Paused: {'YES' if st['paused'] else 'no'}" + (f" ({st['reason']})" if st["reason"] else ""))
    rows = conn.execute("SELECT stage, COUNT(*) n FROM products GROUP BY stage ORDER BY stage").fetchall()
    for r in rows:
        print(f"  {r['stage']:<17} {r['n']}")
    if not rows:
        print("  no products yet")
    llm = OllamaClient(cfg.llm_base_url, cfg.llm_model)
    version = llm.version()
    if not version:
        ai = f"NOT available - Ollama is not answering at {cfg.llm_base_url} (see docs/LOCAL_AI.md)"
    elif llm.available():
        ai = f"ready (Ollama {version}, local only)"
    else:
        ai = f"Ollama {version} is running but the model is missing; it downloads automatically on the next run"
    print(f"Local AI ({cfg.llm_model}): {ai}")
    print(
        f"Pricing: automatic (below competitor prices when known; otherwise "
        + (f"your default {cfg.default_price:.2f}" if cfg.default_price > 0 else f"fallback {cfg.fallback_price:.2f}")
        + f"; range {cfg.min_price:.2f}-{cfg.max_price:.2f} {cfg.currency})"
    )
    ready = conn.execute("SELECT id FROM products WHERE stage = 'awaiting_publish'").fetchall()
    if ready:
        print(f"Ready to publish on Payhip ({len(ready)}): see {cfg.queue_dir}")
    print(f"Own website: {'configured' if deploy.configured(cfg) else 'not set up (optional; your Payhip store page works without it)'}")


def cmd_list(args):
    _, conn = _ctx()
    for r in conn.execute("SELECT id, stage, attempts, last_error, payhip_url FROM products ORDER BY created_at"):
        extra = r["payhip_url"] or (f"error: {r['last_error'][:80]}" if r["last_error"] else "")
        print(f"{r['id']:<40} {r['stage']:<17} {extra}")


def cmd_show(args):
    _, conn = _ctx()
    r = conn.execute("SELECT * FROM products WHERE id = ?", (args.id,)).fetchone()
    if not r:
        sys.exit(f"no product {args.id}")
    print(f"{r['id']}  stage={r['stage']}  price={r['price']} ({r['price_source']})")
    if r["last_error"]:
        print(f"last error: {r['last_error']}")
    if r["qa_report_json"]:
        for c in json.loads(r["qa_report_json"])["checks"]:
            print(f"  [{'ok' if c['ok'] else 'FAIL'}] {c['name']}  {c['detail']}")


def cmd_pause(args):
    _, conn = _ctx()
    control.pause(conn, args.reason)
    print("Paused. Existing products stay on sale; no new work will start.")


def cmd_resume(args):
    _, conn = _ctx()
    control.resume(conn)
    print("Resumed.")


def cmd_run(args):
    cfg, conn = _ctx()
    llm = OllamaClient(cfg.llm_base_url, cfg.llm_model, cfg.llm_timeout)
    stop = pipeline.StopRequested().install()
    try:
        with pipeline.single_instance(cfg.lock_path):
            try:
                research = run_research(conn, cfg)
            except Exception as exc:  # research problems never block production
                research = {"error": str(exc)}
            summary = pipeline.run_once(conn, cfg, llm, stop, max_steps=args.max_steps)
            summary["research"] = research
            if not summary["paused"]:
                try:
                    summary["deploy"] = deploy.deploy(cfg)
                except Exception as exc:
                    summary["deploy"] = f"failed: {exc}"
                    with conn:
                        log_event(conn, None, "deploy_failed", str(exc)[:500])
    except pipeline.AlreadyRunning as exc:
        print(exc)
        return
    print(json.dumps(summary, indent=2))


def cmd_retry(args):
    _, conn = _ctx()
    with conn:
        n = conn.execute(
            "UPDATE products SET stage = CASE WHEN stage = 'qa_failed' AND NOT ? THEN 'rendered' ELSE 'new' END,"
            " attempts = 0, last_error = NULL WHERE id = ? AND stage IN ('failed', 'qa_failed')",
            (1 if args.regenerate else 0, args.id),
        ).rowcount
    print("Queued for retry." if n else "Nothing to retry (product must be failed or qa_failed).")


def cmd_mark_published(args):
    cfg, conn = _ctx()
    key = pipeline.mark_published(conn, cfg, args.id, args.url)
    print(f"Marked {args.id} as live on Payhip (key {key}). Storefront rebuilt.")
    print(deploy.deploy(cfg))


def cmd_set_price(args):
    import re

    if args.price <= 0:
        sys.exit("price must be positive")
    path = config.home_dir() / "config.toml"
    if not path.exists():
        config.init_home()
    text = path.read_text()
    new, n = re.subn(r"(?m)^default_price\s*=.*$", f"default_price = {args.price:.2f}", text)
    if not n:
        sys.exit("could not find default_price in config.toml")
    path.write_text(new)
    print(f"Default price set to {args.price:.2f}. Used when there is no competitor data.")


def cmd_comps(args):
    cfg, conn = _ctx()
    d = pipeline.add_competitor_prices(conn, cfg, args.id, args.prices, "owner-observed", args.url)
    print(f"Recorded {len(args.prices)} competitor prices. Price for {args.id}: {d.price:.2f} ({d.source})")
    row = conn.execute("SELECT stage FROM products WHERE id = ?", (args.id,)).fetchone()
    if row["stage"] == "published":
        print("This product is already live: change the price on Payhip yourself if you want to, then run")
        print(f"  yieldflow reprice {args.id} <new price>")
    else:
        print("The listing folder is refreshed with the new price on the next run (or run: yieldflow run).")


def cmd_reprice(args):
    cfg, conn = _ctx()
    d = pipeline.reprice(conn, cfg, args.id, args.price, "owner override")
    print(f"{args.id}: {d.price:.2f} ({d.source})")


def cmd_llm_check(args):
    cfg, _ = _ctx()
    llm = OllamaClient(cfg.llm_base_url, cfg.llm_model, cfg.llm_timeout)
    version = llm.wait_until_ready(max_wait=args.wait)
    print(f"Ollama {version} at {cfg.llm_base_url} (local only; cloud models refused)")
    llm.ensure_model()
    print(f"Model {cfg.llm_model}: installed")
    out = llm.generate_json(
        'Return {"ok": true, "word": "<one word meaning ready>"}', "Reply with JSON only.", task="structured"
    )
    s = llm.last_stats
    rate = s["eval_count"] / (s["eval_duration"] / 1e9) if s.get("eval_count") and s.get("eval_duration") else 0
    print(f"Test answer: {json.dumps(out)}  ({s.get('eval_count')} tokens at {rate:.1f} tokens/s)")


def cmd_llm_bench(args):
    from . import bench

    cfg, conn = _ctx()
    models = [m.strip() for m in (args.models or cfg.llm_model).split(",") if m.strip()]
    report, path = bench.run_bench(cfg, conn, models, timeout=cfg.llm_timeout)
    print(bench.to_markdown(report))
    print(f"\nSaved: {path} and {path.with_suffix('.md')}")


def cmd_research(args):
    cfg, conn = _ctx()
    print(json.dumps(run_research(conn, cfg, force=True), indent=2))


def cmd_deploy(args):
    cfg, conn = _ctx()
    pipeline.rebuild_site(conn, cfg)
    print(deploy.deploy(cfg, force=args.force))


def main(argv=None):
    p = argparse.ArgumentParser(prog="yieldflow", description="YieldFlow production pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create the data folder and default config").set_defaults(func=cmd_init)
    sub.add_parser("status", help="show pause state, pipeline counts, AI and deploy readiness").set_defaults(func=cmd_status)
    sub.add_parser("list", help="list products and their stage").set_defaults(func=cmd_list)
    s = sub.add_parser("show", help="show one product incl. QA report")
    s.add_argument("id")
    s.set_defaults(func=cmd_show)
    s = sub.add_parser("pause", help="stop starting new work (sales continue)")
    s.add_argument("--reason", default="owner request")
    s.set_defaults(func=cmd_pause)
    sub.add_parser("resume", help="resume work").set_defaults(func=cmd_resume)
    s = sub.add_parser("run", help="process briefs until the queue is empty (resumable)")
    s.add_argument("--max-steps", type=int, default=1000)
    s.set_defaults(func=cmd_run)
    s = sub.add_parser("retry", help="retry a failed product")
    s.add_argument("id")
    s.add_argument("--regenerate", action="store_true", help="regenerate content instead of re-running QA")
    s.set_defaults(func=cmd_retry)
    s = sub.add_parser("mark-published", help="record the Payhip link after publishing")
    s.add_argument("id")
    s.add_argument("url")
    s.set_defaults(func=cmd_mark_published)
    s = sub.add_parser("set-price", help="optional: your default price when there is no competitor data")
    s.add_argument("price", type=float)
    s.set_defaults(func=cmd_set_price)
    s = sub.add_parser("comps", help="record real competitor prices you saw; reprices below them")
    s.add_argument("id")
    s.add_argument("prices", type=float, nargs="+")
    s.add_argument("--url", default="", help="where you saw them (optional)")
    s.set_defaults(func=cmd_comps)
    s = sub.add_parser("reprice", help="fix a product's price yourself (overrides automatic pricing)")
    s.add_argument("id")
    s.add_argument("price", type=float)
    s.set_defaults(func=cmd_reprice)
    s = sub.add_parser("llm-check", help="check the local AI: server, model, a short test answer")
    s.add_argument("--wait", type=float, default=60, help="seconds to wait for Ollama to start")
    s.set_defaults(func=cmd_llm_check)
    s = sub.add_parser("llm-bench", help="benchmark local models on YieldFlow's real tasks")
    s.add_argument("--models", help="comma-separated Ollama models (default: the configured model)")
    s.set_defaults(func=cmd_llm_bench)
    sub.add_parser("research", help="run demand research now (writes evidence-backed briefs)").set_defaults(func=cmd_research)
    s = sub.add_parser("deploy-site", help="rebuild and deploy the storefront")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_deploy)
    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
