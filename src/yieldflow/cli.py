"""Command-line interface: ``yieldflow <command>``."""
from __future__ import annotations

import argparse
import json
import sys

from . import autopilot, config, control, deploy, ops, pipeline, store, store_setup
from .research import dashboard as research_dashboard
from .research.engine import check_sources, run_research
from .db import connect, log_event
from .llm import OllamaClient


def _ctx():
    cfg = config.load()
    return cfg, connect(cfg.db_path)


def _do(action: str, **body) -> None:
    """One of the owner's actions, done and answered exactly as in the Control Center."""
    from . import control_center

    cfg, conn = _ctx()
    try:
        print(control_center.act(conn, cfg, {"action": action, **body}))
    except (control_center.ActionError, KeyError, ValueError, OSError, ops.OwnerNeeded, store.StoreError, control.ControlError) as exc:
        sys.exit(control_center.explain(exc))


ALIASES = {"amazon": "kdp", "google": "google_books", "google-books": "google_books", "ko-fi": "kofi"}


def _market(text: str) -> str:
    """The marketplace the owner means: "Amazon" is kdp."""
    name = text.strip().lower()
    return ALIASES.get(name, name)


def _markets(text: str | None) -> list[str] | None:
    """"amazon,gumroad" as a list of marketplaces; None for all that are switched on."""
    return [_market(m) for m in text.split(",") if m.strip()] if text and text != "all" else None


def cmd_init(args):
    home = config.init_home()
    print(f"Data folder ready: {home}")
    print(f"  briefs:        {home / 'briefs'}   (drop product briefs here)")
    print(f"  listing queue: {home / 'listing-queue'}   (finished products, with everything each marketplace needs)")
    print(f"  storefront:    {home / 'site'}")


def cmd_status(args):
    cfg, conn = _ctx()
    st = control.status(conn)
    print(f"YieldFlow is {st['state'].upper()}" + (f" ({st['reason']})" if st["reason"] else ""))
    jc = ops.counts(conn)
    if jc.get("waiting_owner") or jc.get("failed"):
        print(f"Jobs needing you: {jc.get('waiting_owner', 0)} waiting, {jc.get('failed', 0)} failed (yieldflow jobs)")
    from . import monitor

    if needs := monitor.snapshot(conn, cfg, lock_probe=False)["needs_you"]:
        print("Needs you:")
        for n in needs:
            print(f"  - {n['what']}" + (f": {n['detail']}" if n["detail"] else "") + f"\n      {n['command']}")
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
    from .publishing import distribution

    print(f"Marketplaces switched on: {', '.join(distribution.NAMES[m] for m in distribution.enabled(conn, cfg)) or 'none'} (yieldflow marketplaces)")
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
    try:
        control.resume(conn)
    except control.ControlError as exc:
        sys.exit(str(exc))
    print("Resumed. Work continues on the next run (within 30 minutes), or run: yieldflow run")


def _systemctl(*args) -> bool:
    return control.systemctl(*args)


def cmd_start(args):
    _, conn = _ctx()
    control.start(conn)
    timer = _systemctl("enable", "--now", "yieldflow.timer")
    kicked = _systemctl("start", "--no-block", "yieldflow.service")
    print("Started. YieldFlow runs every 30 minutes and after every boot." if timer else
          "Started. (The automatic timer isn't installed; run deploy/install-laptop.sh, or `yieldflow run` by hand.)")
    if kicked:
        print("A run has begun in the background.")


def cmd_stop(args):
    _, conn = _ctx()
    control.stop(conn, args.reason)
    stopped = _systemctl("stop", "yieldflow.service")
    print("Stopped. Work in progress was checkpointed" + (" and the running pass was ended" if stopped else "") +
          ". Your shops keep selling and delivering. Start again with: yieldflow start")


def cmd_run(args):
    cfg, conn = _ctx()
    llm = OllamaClient(cfg.llm_base_url, cfg.llm_model, cfg.llm_timeout)
    stop = pipeline.StopRequested().install()
    try:
        with pipeline.single_instance(cfg.lock_path):
            summary = autopilot.run(conn, autopilot.Ctx(cfg, llm, stop), max_jobs=args.max_steps)
    except pipeline.AlreadyRunning as exc:
        print(exc)
        return
    print(json.dumps(summary, indent=2, default=str))


def cmd_jobs(args):
    _, conn = _ctx()
    if args.action == "retry":
        print("Queued again." if ops.retry(conn, args.id) else "Only failed or waiting jobs can be retried.")
        return
    if args.action == "cancel":
        print("Cancelled." if ops.cancel(conn, args.id) else "That job can't be cancelled (running or finished).")
        return
    rows = conn.execute(
        "SELECT * FROM jobs WHERE state NOT IN ('done', 'cancelled') OR id IN (SELECT id FROM jobs ORDER BY id DESC LIMIT 10)"
        " ORDER BY id DESC LIMIT 50").fetchall()
    if not rows:
        print("No jobs yet. They appear after the first `yieldflow run`.")
    for r in rows:
        extra = f"  {r['last_error'][:120]}" if r["last_error"] and r["state"] != "done" else ""
        print(f"{r['id']:>5} {r['state']:<14} {r['key']:<28} next {r['next_run_at']}{extra}")


def cmd_listings(args):
    from .publishing import distribution, marketplaces

    cfg, conn = _ctx()
    marketplaces.ensure_listings(conn, cfg)
    now_, waiting, products = distribution.situation(conn, cfg), False, {}
    for r in conn.execute("SELECT l.*, json_extract(p.content_json, '$.title') AS title FROM listings l JOIN products p ON p.id = l.product_id"
                          " ORDER BY p.created_at DESC, p.id"):
        products.setdefault(r["product_id"], {})[r["marketplace"]] = r
    if not products:
        print("No finished products yet.")
    for pid, rows in products.items():
        print(f"\n{next(iter(rows.values()))['title'] or pid}  ({pid})")
        for mp in [m for m in distribution.NAMES if m in rows]:
            st = distribution.status(conn, cfg, rows[mp], now_)
            if st["key"] == "off":
                continue
            waiting |= st["key"] == "waiting"
            also = f" {st['also']['label']}: {st['also']['text']}" if st["also"] else ""
            print(f"  {distribution.NAMES[mp]:<18} {st['label']:<34} {rows[mp]['url'] or ''}".rstrip() + f"\n{'':21}{st['text']}{also}")
    if waiting:
        print("\nRead a product's files in listing-queue/ first, then: yieldflow approve <product> [--marketplace kdp,gumroad]"
              "\nor use the Control Center: yieldflow center")


def cmd_approve(args):
    chosen = _markets(args.marketplace)
    if args.cmd == "approve" and chosen and len(chosen) > 1:
        _do("decide", id=args.id, marketplaces=chosen)
    elif chosen:
        for mp in chosen:
            _do(args.cmd, id=args.id, marketplace=mp)
    else:
        _do(args.cmd, id=args.id)


def cmd_publish(args):
    """Publish approved listings now."""
    _do("publish_now")


def cmd_marketplaces(args):
    """Each marketplace: on or off, who does the upload, and whether shoppers there can find you."""
    from .publishing import capabilities, distribution, eligibility

    if args.matrix:
        print(capabilities.matrix_markdown(), end="")
        return
    if args.action:
        if not args.name:
            sys.exit(f"Which one? yieldflow marketplaces {args.action} {'|'.join(distribution.NAMES)}")
        _do("add_there" if args.action == "add" else "switch", marketplace=args.name, on=args.action == "on")
        return
    cfg, conn = _ctx()
    on, found = distribution.enabled(conn, cfg), eligibility.report(conn, cfg)
    for mp, name in distribution.NAMES.items():
        by_hand = distribution.BY_HAND.get(mp)
        print(f"{name:<18} {'ON ' if mp in on else 'off'}  {mp:<13} " + (f"you upload, {by_hand[0]} each" if by_hand else "YieldFlow publishes by itself"))
        if mp in on and not distribution.connected(cfg, mp):
            print(f"{'':19}{distribution.CONNECT[mp]}")
        print(f"{'':19}{found[mp]['headline']}")
    print("\nSwitch one: yieldflow marketplaces on|off <name>. What each one allows: yieldflow marketplaces --matrix"
          "\nWhat is still missing to be shown to shoppers there: yieldflow eligibility")


def cmd_eligibility(args):
    """How close each marketplace is to showing the products to its own shoppers."""
    from .publishing import distribution, eligibility

    if args.confirm:
        mp, key = args.confirm
        _do("confirm_rule", marketplace=_market(mp), key=key, id=args.product, yes=not args.undo, skip=args.skip)
        return
    cfg, conn = _ctx()
    mark = {"done": "✓", "open": "○", "unknown": "?"}
    for mp, r in eligibility.report(conn, cfg).items():
        if not r["rules"]:
            continue
        print(f"\n{distribution.NAMES[mp]}: {r['headline']}")
        for rule in r["rules"]:
            print(f"  {mark[rule['state']]} {rule['text']}" + (f"  {rule['progress']}" if rule["progress"] else "")
                  + (f"  [confirm: --confirm {mp} {rule['key']}]" if rule["confirm"] and rule["state"] != "done" else ""))
        for p in r["products"]:
            if p["rules"]:
                print(f"    {p['title']} ({p['id']}): " + ", ".join(f"{mark[x['state']]} {x['text']}" for x in p["rules"]))


def cmd_import_sales(args):
    """Read a sales report the owner downloaded from a marketplace."""
    from pathlib import Path

    from . import sales_import

    if args.nothing:
        _do("nothing_sold", month=args.nothing)
        return
    if not args.file:
        sys.exit("Which file? yieldflow import-sales <file>, or if nothing sold on Amazon: yieldflow import-sales --nothing 2026-12")
    cfg, conn = _ctx()
    path = Path(args.file).expanduser()
    if not path.is_file():
        sys.exit(f"There is no file at {path}")
    try:
        print(sales_import.import_report(conn, cfg, path.name, path.read_bytes(), args.month)["message"])
    except sales_import.ImportProblem as exc:
        sys.exit(f"Not imported. {exc}")


def cmd_improve(args):
    """What the real sales figures suggest. Nothing changes until the owner accepts it."""
    from . import improve

    if args.action:
        if args.id is None:
            sys.exit(f"Which suggestion? yieldflow improve {args.action} <number>")
        _do("suggestion", suggestion_id=args.id, accept=args.action == "accept")
        return
    cfg, conn = _ctx()
    improve.run(conn, cfg)
    rows = improve.open_suggestions(conn)
    if not rows:
        print("Nothing to suggest yet. Suggestions come from real sales and from how long products have been on sale.")
    for r in rows:
        print(f"#{r['id']}  {r['text']}\n     Why: {r['reason']}")
    if rows:
        print("\nyieldflow improve accept <number>, or: yieldflow improve dismiss <number>")


def cmd_observe(args):
    """A similar product the owner saw for sale: real evidence for research and prices."""
    from .research import market

    cfg, conn = _ctx()
    try:
        market.observe(conn, cfg, args.topic, args.marketplace, args.title, args.price, args.ratings, args.url)
    except ValueError as exc:
        sys.exit(str(exc))
    seen = market.look(conn, cfg, {"title": args.topic})
    print(f"Saved. {market.describe(seen, cfg.currency)}")


def cmd_ops(args):
    from . import ops_dashboard

    cfg, conn = _ctx()
    path = ops_dashboard.build(conn, cfg)
    print(f"Operations dashboard: {path}")
    if args.open:
        import subprocess

        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cmd_monitor(args):
    from . import monitor

    cfg = config.load()
    connect(cfg.db_path).close()  # create or upgrade the database once; the monitor then only reads
    if args.web:
        monitor.run_web(cfg, port=args.port, open_browser=not args.no_open)
    else:
        monitor.run_terminal(cfg, interval=args.interval, once=args.once)


def cmd_center(args):
    from . import control_center

    cfg = config.load()
    connect(cfg.db_path).close()  # create or upgrade the database once
    control_center.run(cfg, port=args.port, open_browser=not args.no_open)


def cmd_metricool(args):
    from .marketing import metricool

    cfg, conn = _ctx()
    out = metricool.export(conn, cfg)
    print(json.dumps(out, indent=2))
    if out.get("file"):
        print("Upload it in Metricool: Planner -> the import (CSV) option. Posts arrive as drafts unless you set draft = false.")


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


def cmd_paste(args):
    from .publishing import paste_helper

    cfg, conn = _ctx()
    folder = cfg.queue_dir / args.id
    if not (folder / "listing.json").exists():
        sys.exit(f"No finished listing for {args.id!r}. See: yieldflow listings")

    def on_link(url: str) -> str:
        pipeline.mark_published(conn, cfg, args.id, url)
        return "Saved. YieldFlow updates your store on its next run."

    try:
        paste_helper.show(folder, on_link)
    except ImportError:
        sys.exit("The helper window needs Tk. Install it once with: sudo apt install python3-tk")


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
        print("It is already on sale. Gumroad and your own store get the new price by themselves on the next run;"
              " `yieldflow status` names the marketplaces where you change it yourself.")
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
    if out.get("trending_searches"):
        print(f"Google Trends: {out['trending_searches']} trending searches read (Data source: Google Trends).")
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
    from . import finance

    cfg, conn = _ctx()
    if args.sync:
        came, wrong = finance.fetch(conn, cfg)
        for line in came + [f"Couldn't fetch {w}" for w in wrong] or ["Nothing to fetch: neither Gumroad nor your own store is connected yet."]:
            print(line)
    print(finance.format_text(finance.report(conn, cfg)))
    if args.test:
        print(store.format_report(store.report(conn, "sandbox")))
    recent = store.test_sales(conn)
    if recent:
        print("\nTEST purchases (pretend money, not counted above), newest first:")
        for t in recent:
            print("  " + store.test_sale_text(t))


def cmd_payhip(args):
    print("Payhip blocks automated browsers, so YieldFlow no longer opens one.\n"
          "Sign in to Payhip in your normal browser and copy each product in with: yieldflow paste <product>")


def cmd_listed(args):
    """The owner uploaded a product by hand and records its link."""
    _do("record_link", id=args.id, marketplace=args.marketplace, url=args.url)


def cmd_submitted(args):
    """The owner uploaded a book; the bookshop checks it before it goes on sale."""
    _do("refused" if args.refused else "submitted", id=args.id, marketplace=args.marketplace)


def cmd_changed(args):
    """The owner copied a changed price or text to a live listing by hand."""
    _do("changed", id=args.id, marketplace=args.marketplace)


def cmd_cost(args):
    _do("add_cost", amount=args.amount, note=args.note, currency=args.currency)


def cmd_gumroad(args):
    """Check the Gumroad connection (official API, read-only)."""
    from .publishing import gumroad

    cfg, conn = _ctx()
    if not gumroad.token(cfg):
        sys.exit("No Gumroad token yet. See SETUP_CHECKLIST.md (Gumroad) for the 2-minute steps.")
    client = gumroad.GumroadClient.from_config(cfg)
    try:
        user = client.user()
        products = client.products()
        n = gumroad.sync_sales(conn, client)
    except (gumroad.GumroadError, OSError) as exc:
        sys.exit(f"Gumroad: {exc}")
    print(f"Connected to Gumroad as {user.get('name') or user.get('url') or 'your account'}: "
          f"{len(products)} product(s), {n} sale(s) of YieldFlow products copied.")


def cmd_marketing(args):
    from . import marketing

    cfg, conn = _ctx()
    try:
        out = marketing.run_marketing(conn, cfg, dry_run=args.action == "preview")
    except Exception as exc:
        sys.exit(f"Marketing failed: {exc}")
    print(json.dumps(out, indent=2, ensure_ascii=False))


def cmd_promotions(args):
    from .marketing import promotions

    cfg, conn = _ctx()
    if args.action == "prepare":
        out = promotions.prepare(conn, cfg)
        if out.get("no_live_listing"):
            print("Not live anywhere yet, so nothing to promote: " + ", ".join(out["no_live_listing"]))
    rows = promotions.summary(conn)
    if not rows:
        print("No posts prepared yet. Posts are prepared only for products that can be bought for real.")
        return
    for r in rows:
        extra = r["post_url"] or r["file"]
        print(f"#{r['id']:<4} {r['state']:<10} {r['channel']:<10} {r['product_id']:<32} {extra}")
    print("\nPost a prepared one by following its sheet, then: yieldflow promoted <#> <post address>")


def cmd_promoted(args):
    from .marketing import promotions

    cfg, conn = _ctx()
    try:
        state = promotions.record(conn, args.id, args.url, skip=args.skip)
    except ValueError as exc:
        sys.exit(str(exc))
    print(f"Promotion #{args.id}: {state}.")


def cmd_funnel(args):
    from . import funnel

    cfg, conn = _ctx()
    snap = funnel.snapshot(conn, cfg)
    if args.json:
        print(json.dumps(snap, indent=2, default=list))
    else:
        print(funnel.format_text(snap))


def cmd_phone(args):
    from . import phone

    cfg, conn = _ctx()
    conn.close()
    phone.run(cfg, port=args.port, new_key=args.new_key)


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
    sub.add_parser("resume", help="resume work after pause").set_defaults(func=cmd_resume)
    sub.add_parser("start", help="START YieldFlow (and its 30-minute timer) from any state").set_defaults(func=cmd_start)
    s = sub.add_parser("stop", help="STOP all work safely until `yieldflow start` (sales continue)")
    s.add_argument("--reason", default="owner request")
    s.set_defaults(func=cmd_stop)
    s = sub.add_parser("jobs", help="job queue: list | retry ID | cancel ID")
    s.add_argument("action", nargs="?", default="list", choices=["list", "retry", "cancel"])
    s.add_argument("id", nargs="?", type=int)
    s.set_defaults(func=cmd_jobs)
    sub.add_parser("listings", help="where each product stands on each marketplace, and what waits for you").set_defaults(func=cmd_listings)
    for name, text in (("approve", "approve a product once, for the marketplaces you choose"), ("reject", "don't publish a product")):
        s = sub.add_parser(name, help=text)
        s.add_argument("id")
        s.add_argument("--marketplace", default="all", help="one or more of kdp,gumroad,payhip,google_books,store,kofi (default: all that are on)")
        s.set_defaults(func=cmd_approve)
    sub.add_parser("publish", help="publish approved listings now, where a marketplace lets software do it").set_defaults(func=cmd_publish)
    s = sub.add_parser("marketplaces", help="switch marketplaces on or off, and see what each one allows")
    s.add_argument("action", nargs="?", choices=["on", "off", "add"], help="add: also list there everything you approved elsewhere")
    s.add_argument("name", nargs="?", metavar="marketplace", type=_market)
    s.add_argument("--matrix", action="store_true", help="print the capability matrix, with a source for every rule")
    s.set_defaults(func=cmd_marketplaces)
    s = sub.add_parser("eligibility", help="how close Payhip, Gumroad and the bookshops are to showing your products to their shoppers")
    s.add_argument("--confirm", nargs=2, metavar=("MARKETPLACE", "RULE"), help="say that a step only you can see is done")
    s.add_argument("--product", default="", help="with --confirm: the product, for a step that is per product")
    s.add_argument("--undo", action="store_true", help="with --confirm: take it back")
    s.add_argument("--skip", action="store_true", help="with --confirm: you don't want to do this optional step, so stop asking")
    s.set_defaults(func=cmd_eligibility)
    s = sub.add_parser("import-sales", help="read a sales report you downloaded from Amazon KDP, Google Play Books, Payhip or Gumroad")
    s.add_argument("file", nargs="?")
    s.add_argument("--month", help="the month it covers, like 2026-12, if YieldFlow asks for it")
    s.add_argument("--nothing", metavar="MONTH", help="no file: say that nothing sold on Amazon in this month, like 2026-12")
    s.set_defaults(func=cmd_import_sales)
    s = sub.add_parser("improve", help="what your real sales suggest: list | accept # | dismiss #")
    s.add_argument("action", nargs="?", choices=["accept", "dismiss"])
    s.add_argument("id", nargs="?", type=int)
    s.set_defaults(func=cmd_improve)
    s = sub.add_parser("observe", help="note a similar product you saw for sale: observe TOPIC MARKETPLACE TITLE PRICE")
    s.add_argument("topic")
    s.add_argument("marketplace", type=_market)
    s.add_argument("title")
    s.add_argument("price", type=float)
    s.add_argument("--ratings", type=int, help="how many buyers rated it (proof that people pay)")
    s.add_argument("--url", default="")
    s.set_defaults(func=cmd_observe)
    s = sub.add_parser("cost", help="note something you paid for yourself, so the estimated profit is right: cost AMOUNT NOTE")
    s.add_argument("amount", type=float)
    s.add_argument("note")
    s.add_argument("--currency", default="")
    s.set_defaults(func=cmd_cost)
    s = sub.add_parser("ops", help="write the operations dashboard (products, listings, marketing, sales, errors)")
    s.add_argument("--open", action="store_true")
    s.set_defaults(func=cmd_ops)
    s = sub.add_parser("monitor", help="live view of what YieldFlow is doing: progress, products, demand, uploads, sales, problems")
    s.add_argument("--web", action="store_true", help="show it as a live page in your browser (this laptop only)")
    s.add_argument("--port", type=int, default=8765, help="port for --web (default 8765)")
    s.add_argument("--no-open", action="store_true", help="with --web: don't open the browser")
    s.add_argument("--once", action="store_true", help="print one snapshot and exit")
    s.add_argument("--interval", type=float, default=2.0, help="seconds between terminal refreshes")
    s.set_defaults(func=cmd_monitor)
    s = sub.add_parser("center", help="open the YieldFlow Control Center: start/stop, approve products, publish, prices, sales, problems")
    s.add_argument("--port", type=int, default=8770, help="port on this laptop (default 8770)")
    s.add_argument("--no-open", action="store_true", help="don't open a window")
    s.set_defaults(func=cmd_center)
    sub.add_parser("metricool", help="write a Metricool CSV posting plan now").set_defaults(func=cmd_metricool)
    s = sub.add_parser("run", help="one autonomous pass: research, produce, publish, market, sync (resumable)")
    s.add_argument("--max-steps", type=int, default=1000)
    s.set_defaults(func=cmd_run)
    s = sub.add_parser("retry", help="retry a failed product")
    s.add_argument("id")
    s.add_argument("--regenerate", action="store_true", help="regenerate content instead of re-running QA")
    s.set_defaults(func=cmd_retry)
    s = sub.add_parser("listed", help="record a product you uploaded by hand once it's on sale: listed ID MARKETPLACE LINK")
    s.add_argument("id")
    s.add_argument("marketplace", type=_market, choices=["kdp", "google_books", "payhip", "kofi", "gumroad"])
    s.add_argument("url")
    s.set_defaults(func=cmd_listed)
    s = sub.add_parser("submitted", help="you sent a book to Amazon or Google and it is being checked: submitted ID kdp|google_books")
    s.add_argument("id")
    s.add_argument("marketplace", type=_market, choices=["kdp", "google_books"])
    s.add_argument("--refused", action="store_true", help="they checked it and said no")
    s.set_defaults(func=cmd_submitted)
    s = sub.add_parser("changed", help="you copied a new price or text to a listing yourself: changed ID MARKETPLACE")
    s.add_argument("id")
    s.add_argument("marketplace", type=_market)
    s.set_defaults(func=cmd_changed)
    sub.add_parser("gumroad", help="check the Gumroad connection and fetch Gumroad sales").set_defaults(func=cmd_gumroad)
    s = sub.add_parser("mark-published", help="record the Payhip link after publishing")
    s.add_argument("id")
    s.add_argument("url")
    s.set_defaults(func=cmd_mark_published)
    s = sub.add_parser("paste", help="window that copies a product's title, price, description... for you to paste")
    s.add_argument("id")
    s.set_defaults(func=cmd_paste)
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
    s = sub.add_parser("sales", help="every marketplace's sales, fees, refunds, net revenue and estimated profit")
    s.add_argument("--sync", action="store_true", help="fetch the latest sales from Gumroad and your own store first")
    s.add_argument("--test", action="store_true", help="also show PayPal sandbox (test money) transactions")
    s.set_defaults(func=cmd_sales)
    s = sub.add_parser("payhip", help="switched off: Payhip blocks automated browsers (use `paste`)")
    s.add_argument("action", choices=["signin", "upload"])
    s.add_argument("ids", nargs="*")
    s.add_argument("--auto", action="store_true", help="also click Add Product (default: you check and click it)")
    s.set_defaults(func=cmd_payhip)
    s = sub.add_parser("marketing", help="free Bluesky promotion: preview | post")
    s.add_argument("action", choices=["preview", "post"])
    s.set_defaults(func=cmd_marketing)
    s = sub.add_parser("promotions", help="posts prepared for you to publish by hand (Pinterest, Facebook, LinkedIn, Reddit)")
    s.add_argument("action", nargs="?", choices=["list", "prepare"], default="list")
    s.set_defaults(func=cmd_promotions)
    s = sub.add_parser("promoted", help="record that you published a prepared post: promoted # URL (or --skip)")
    s.add_argument("id", type=int)
    s.add_argument("url", nargs="?")
    s.add_argument("--skip", action="store_true", help="you decided not to post this one")
    s.set_defaults(func=cmd_promoted)
    s = sub.add_parser("funnel", help="products → listings → posts → sales → net revenue, real data only")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_funnel)
    s = sub.add_parser("phone", help="read-only business view for your phone or tablet on the home Wi-Fi")
    s.add_argument("--port", type=int, default=8771)
    s.add_argument("--new-key", action="store_true", help="make a new access address (logs out old devices)")
    s.set_defaults(func=cmd_phone)
    s = sub.add_parser("deploy-site", help="rebuild and deploy the storefront")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_deploy)
    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
