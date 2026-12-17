"""Command-line interface: ``yieldflow <command>``."""
from __future__ import annotations

import argparse
import json
import sys

from . import config, control, deploy, pipeline, store, store_setup
from .research import dashboard as research_dashboard
from .research.engine import check_sources, run_research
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
    if store.ready(cfg):
        print(f"Own store: {cfg.store_url} ({'LIVE payments' if cfg.paypal_env == 'live' else 'PayPal sandbox, test money only'}); details: yieldflow store status")
    else:
        print("Own store: not set up yet (see SETUP_CHECKLIST.md; `yieldflow store status` lists what is missing)")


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
            if not summary["paused"] and cfg.marketing_enabled:
                from . import marketing

                try:
                    summary["marketing"] = marketing.run_marketing(conn, cfg)
                except Exception as exc:  # marketing problems never block production
                    summary["marketing"] = f"failed: {exc}"
                    with conn:
                        log_event(conn, None, "marketing_failed", str(exc)[:500])
            if store.ready(cfg) and not summary["paused"]:
                # Own store: push price changes, publish new products if the owner
                # turned on auto_publish, and copy the sales ledger.
                try:
                    client = store.StoreClient.from_config(cfg)
                    summary["store"] = store.sync_products(conn, cfg, client, include_pending=cfg.auto_publish)
                    summary["sales_synced"] = store.sync_sales(conn, client)
                    pipeline.rebuild_site(conn, cfg)
                except Exception as exc:  # the store keeps selling regardless
                    summary["store"] = f"failed: {exc}"
                    with conn:
                        log_event(conn, None, "store_sync_failed", str(exc)[:500])
            try:
                research_dashboard.build(conn, cfg)
            except Exception:
                pass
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
    if args.check_sources:
        for r in check_sources():
            print(("OK   " if r["ok"] else "FAIL ") + r["source"] + "  " + str(r.get("sample", r.get("error"))))
        return
    out = run_research(conn, cfg, force=True)
    path = research_dashboard.build(conn, cfg)
    print(f"Researched {out['evaluated']} topics: {len(out['qualified'])} qualified, {out['rejected']} rejected, "
          f"{len(out['advanced'])} sent to production.")
    if out["errors"]:
        print(f"{len(out['errors'])} source problems (see dashboard).")
    print(f"Dashboard: {path}")


def cmd_opportunities(args):
    cfg, conn = _ctx()
    rows = conn.execute("SELECT id, status, score, confidence FROM opportunities ORDER BY score DESC").fetchall()
    if not rows:
        print("No research yet. Run: yieldflow research")
    for r in rows:
        sc = f"{r['score']:5.1f}" if r["score"] is not None else "    -"
        print(f"{sc}  {r['status']:<10} {r['confidence'] or '':<7} {r['id']}")


def cmd_dashboard(args):
    cfg, conn = _ctx()
    path = research_dashboard.build(conn, cfg)
    print(f"Dashboard written to {path}")
    if args.open:
        import subprocess

        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cmd_store(args):
    cfg, conn = _ctx()
    action = args.action
    try:
        if action == "status":
            missing = store_setup.missing_requirements(cfg)
            print(f"Store address: {cfg.store_url or '(not chosen yet)'}")
            print(f"Payments: {'LIVE (real money)' if cfg.paypal_env == 'live' else 'PayPal sandbox (test money only)'}")
            print(f"Auto-publish new products: {'on' if cfg.auto_publish else 'off'}")
            if missing:
                print("Still needed from you:\n- " + "\n- ".join(missing))
            elif not store.ready(cfg):
                print("Everything is in place. Run `yieldflow store setup`.")
            else:
                print("Store reachable: " + json.dumps(store.StoreClient.from_config(cfg).health()))
            return
        if action == "setup":
            pipeline.rebuild_site(conn, cfg)
            print(store_setup.setup(cfg))
            return
        if action == "deploy":
            pipeline.rebuild_site(conn, cfg)
            print(store_setup.deploy(cfg))
            return
        client = store.StoreClient.from_config(cfg)
        if action == "publish":
            if not args.ids:
                sys.exit("Give one or more product ids (see `yieldflow list`).")
            for pid in args.ids:
                print(f"{pid}: {store.push_product(conn, cfg, pid, client)}")
        elif action == "sync":
            print(json.dumps(store.sync_products(conn, cfg, client, include_pending=False), indent=2))
        pipeline.rebuild_site(conn, cfg)
        print(deploy.deploy(cfg))
    except (store.StoreError, store_setup.SetupError, KeyError, ValueError) as exc:
        sys.exit(str(exc))


def cmd_sales(args):
    cfg, conn = _ctx()
    if args.sync:
        try:
            n = store.sync_sales(conn, store.StoreClient.from_config(cfg))
            print(f"Synced {n} transactions from your store.")
        except store.StoreError as exc:
            print(f"Could not sync: {exc}")
    print(store.format_report(store.report(conn, "live")))
    if args.test:
        print(store.format_report(store.report(conn, "sandbox")))


def cmd_payhip(args):
    from .publishing import payhip_browser as pb

    cfg, conn = _ctx()
    try:
        if args.action == "signin":
            pb.sign_in_only(cfg)
            return
        results = pb.upload_queue(conn, cfg, ids=args.ids or None, mode="auto" if args.auto else "review")
    except pb.PayhipHelperError as exc:
        sys.exit(str(exc))
    if not results:
        print("Nothing waiting for Payhip.")
    for r in results:
        line = f"{r.product_id}: {r.status}"
        if r.url:
            line += f" -> {r.url}"
        if r.detail:
            line += f"\n  {r.detail}"
        if r.screenshot:
            line += f"\n  screenshot: {r.screenshot}"
        print(line)
    if any(r.status == "failed" for r in results):
        print("Payhip's page may have changed. The manual steps in each product's PUBLISH-ON-PAYHIP.md still work.")


def cmd_marketing(args):
    from . import marketing

    cfg, conn = _ctx()
    try:
        out = marketing.run_marketing(conn, cfg, dry_run=args.action == "preview")
    except Exception as exc:
        sys.exit(f"Marketing failed: {exc}")
    print(json.dumps(out, indent=2, ensure_ascii=False))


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
    s = sub.add_parser("research", help="run market research now and update the dashboard")
    s.add_argument("--check-sources", action="store_true", help="just test that each data source is reachable")
    s.set_defaults(func=cmd_research)
    sub.add_parser("opportunities", help="list researched opportunities with scores").set_defaults(func=cmd_opportunities)
    s = sub.add_parser("dashboard", help="write the plain-English opportunity dashboard")
    s.add_argument("--open", action="store_true", help="open it in your browser")
    s.set_defaults(func=cmd_dashboard)
    s = sub.add_parser("store", help="your own PayPal store: status | setup | deploy | publish ID... | sync")
    s.add_argument("action", choices=["status", "setup", "deploy", "publish", "sync"])
    s.add_argument("ids", nargs="*")
    s.set_defaults(func=cmd_store)
    s = sub.add_parser("sales", help="sales, fees, refunds and disputes from real transactions")
    s.add_argument("--sync", action="store_true", help="fetch the latest transactions from your store first")
    s.add_argument("--test", action="store_true", help="also show PayPal sandbox (test money) transactions")
    s.set_defaults(func=cmd_sales)
    s = sub.add_parser("payhip", help="Payhip upload helper: signin | upload [ID...] [--auto]")
    s.add_argument("action", choices=["signin", "upload"])
    s.add_argument("ids", nargs="*")
    s.add_argument("--auto", action="store_true", help="also click Add Product (default: you check and click it)")
    s.set_defaults(func=cmd_payhip)
    s = sub.add_parser("marketing", help="free Bluesky promotion: preview | post")
    s.add_argument("action", choices=["preview", "post"])
    s.set_defaults(func=cmd_marketing)
    s = sub.add_parser("deploy-site", help="rebuild and deploy the storefront")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_deploy)
    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
