"""The autonomous loop: what runs, how often, and in which order.

``yieldflow run`` (started by the systemd timer every 30 minutes and at boot)
calls ``run()``. It recovers jobs a shutdown interrupted, queues the periodic
jobs that are due, and works through the queue. Each job wraps an existing,
separately tested part of YieldFlow; problems in one never block the others.

Everything here works without Claude or any paid service: it is plain Python,
local Ollama, free official APIs and the owner's own accounts.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from . import control, deploy, ops, pipeline, progress, sell, store
from .config import Config
from .db import log_event


@dataclass
class Ctx:
    cfg: Config
    llm: object
    stop: object = None
    log: object = print
    extra: dict = field(default_factory=dict)   # injected fakes in tests


# Order matters: lower priority numbers run first within a pass.
PERIODIC = [
    ops.Periodic("research", every_s=6 * 3600, priority=10),        # research itself only re-runs every interval_days
    ops.Periodic("produce", every_s=60, priority=20, max_attempts=5),
    ops.Periodic("publish", every_s=60, priority=30),
    ops.Periodic("store_sync", every_s=60, priority=40, max_attempts=5),
    ops.Periodic("gumroad_sales", every_s=3600, priority=45, max_attempts=5),
    ops.Periodic("marketing", every_s=3600, priority=50),
    ops.Periodic("metricool_export", every_s=24 * 3600, priority=55),
    ops.Periodic("promotions", every_s=3600, priority=56),
    ops.Periodic("deploy_site", every_s=60, priority=60, max_attempts=5),
    # After deploy_site: a new product's page only exists once the store is deployed.
    ops.Periodic("verify_listings", every_s=3600, priority=70),
    ops.Periodic("improve", every_s=24 * 3600, priority=80),        # after the day's sales are in
    ops.Periodic("dashboards", every_s=60, priority=90),
]


def wanted(cfg: Config) -> list[ops.Periodic]:
    """The jobs these settings have work for. Social media is optional and
    off by default, so its jobs aren't even queued then."""
    off = set()
    if not cfg.research_enabled:
        off.add("research")
    if not cfg.marketing_enabled:
        off.add("marketing")
    if not cfg.metricool_enabled:
        off.add("metricool_export")
    if not (cfg.marketing_manual_promotions or cfg.marketing_daily_pin):
        off.add("promotions")
    return [p for p in PERIODIC if p.kind not in off]


def h_research(conn, ctx: Ctx, payload):
    from .research.engine import run_research

    return run_research(conn, ctx.cfg)


def h_produce(conn, ctx: Ctx, payload):
    summary = pipeline.run_once(conn, ctx.cfg, ctx.llm, ctx.stop)
    if summary.get("llm_unavailable"):
        # Local AI is down: not a failure of the job. Try again next pass.
        raise ops.Retry("local AI not available: " + summary["llm_unavailable"], after_s=900)
    from .publishing import marketplaces

    summary["listings_created"] = marketplaces.ensure_listings(conn, ctx.cfg)
    return summary


def h_publish(conn, ctx: Ctx, payload):
    """Publish what is approved, then bring live listings up to date.

    A marketplace that needs the owner (a sign-in, say) marks its own listings
    as waiting for the owner. It doesn't hold up this job, so the others carry
    on, and it is tried again by itself once that is dealt with."""
    from .publishing import marketplaces

    sell.auto_approve(conn, ctx.cfg)  # does nothing unless the owner switched it on
    adapters = ctx.extra.get("marketplaces")
    try:
        out = {"published": marketplaces.publish_approved(conn, ctx.cfg, adapters, log=ctx.log)}
    except ops.OwnerNeeded as exc:
        out = {"waiting_for_you": str(exc)}
    out["updates"] = marketplaces.push_updates(conn, ctx.cfg, adapters, log=ctx.log)
    return out


def h_verify(conn, ctx: Ctx, payload):
    from .publishing import marketplaces

    return marketplaces.verify_published(conn, ctx.cfg, ctx.extra.get("marketplaces"))


def h_store_sync(conn, ctx: Ctx, payload):
    if not store.ready(ctx.cfg):
        return "skipped: own store not set up"
    from .publishing import distribution

    client = ctx.extra.get("store_client") or store.StoreClient.from_config(ctx.cfg)
    # Only approved products are published automatically (or all finished
    # ones if the owner turned on auto_publish). Switched off = left alone,
    # but its sales are still counted.
    out = store.sync_products(conn, ctx.cfg, client, include_pending=False) if distribution.is_enabled(conn, ctx.cfg, "store") else {}
    out["sales_synced"] = store.sync_sales(conn, client)
    pipeline.rebuild_site(conn, ctx.cfg)
    return out


def h_gumroad_sales(conn, ctx: Ctx, payload):
    """Copy Gumroad sales of YieldFlow's products (official API, read-only)."""
    from .publishing import gumroad

    client = ctx.extra.get("gumroad")
    if client is None:
        if not gumroad.token(ctx.cfg):
            return "skipped: no Gumroad token"
        client = gumroad.GumroadClient.from_config(ctx.cfg)
    try:
        return {"sales_synced": gumroad.sync_sales(conn, client)}
    except gumroad.GumroadError as exc:
        raise ops.OwnerNeeded(str(exc)) if isinstance(exc, gumroad.GumroadNeedsOwner) else ops.Retry(str(exc), after_s=3600)
    except OSError as exc:  # offline (URLError is an OSError)
        raise ops.Retry(f"Gumroad not reachable: {exc}", after_s=3600)


def h_marketing(conn, ctx: Ctx, payload):
    """One Bluesky post a day, only if the owner set [marketing] enabled = true.
    The business doesn't depend on it, so no other switch turns it on."""
    if not ctx.cfg.marketing_enabled:
        return "skipped: social posts are off"
    from . import marketing

    return marketing.run_marketing(conn, ctx.cfg, client=ctx.extra.get("bluesky"))


def h_metricool(conn, ctx: Ctx, payload):
    from .marketing import metricool

    return metricool.export_if_due(conn, ctx.cfg)


def h_promotions(conn, ctx: Ctx, payload):
    """Prepare posts for the owner to put up by hand, and check the ones they
    recorded. Off unless they asked for it ([marketing] manual_promotions,
    daily_pin). Writes files only; never posts anything."""
    if not (ctx.cfg.marketing_manual_promotions or ctx.cfg.marketing_daily_pin):
        return "skipped: hand-posted promotions are off"
    from .marketing import pins, promotions

    out = promotions.prepare(conn, ctx.cfg, log=ctx.log) if ctx.cfg.marketing_manual_promotions else {}
    if ctx.cfg.marketing_daily_pin:
        pin = pins.ensure_next(conn, ctx.cfg)  # ready (and on the website) before the owner opens the Control Center
        out["next_pin"] = pin["id"] if pin else None
    out["verify"] = promotions.verify(conn, fetch=ctx.extra.get("fetch"))
    return out


def h_deploy(conn, ctx: Ctx, payload):
    pipeline.rebuild_site(conn, ctx.cfg)
    return deploy.deploy(ctx.cfg)


def h_improve(conn, ctx: Ctx, payload):
    """Work out suggestions from real sales. Changes nothing by itself."""
    from . import improve

    return improve.run(conn, ctx.cfg)


def h_dashboards(conn, ctx: Ctx, payload):
    from . import ops_dashboard
    from .research import dashboard as research_dashboard

    research_dashboard.build(conn, ctx.cfg)
    return str(ops_dashboard.build(conn, ctx.cfg))


HANDLERS = {
    "research": h_research,
    "produce": h_produce,
    "publish": h_publish,
    "verify_listings": h_verify,
    "store_sync": h_store_sync,
    "gumroad_sales": h_gumroad_sales,
    "marketing": h_marketing,
    "metricool_export": h_metricool,
    "promotions": h_promotions,
    "deploy_site": h_deploy,
    "improve": h_improve,
    "dashboards": h_dashboards,
}


def run(conn: sqlite3.Connection, ctx: Ctx, max_jobs: int = 100) -> dict:
    """One pass. Caller must hold ``pipeline.single_instance``."""
    recovered = ops.recover(conn)
    progress.interrupt_all(conn)  # we hold the lock, so nothing is really running
    st = control.state(conn)
    if st != "running":
        # Dashboards still refresh so the owner sees why nothing happens.
        try:
            h_dashboards(conn, ctx, {})
        except Exception:
            pass
        return {"state": st, "recovered": recovered, "ran": []}
    from .research import market

    market.sync(conn)             # what similar products cost, for prices and research
    for r in conn.execute("SELECT id FROM jobs WHERE kind = 'publish' AND state = 'waiting_owner'").fetchall():
        ops.retry(conn, r["id"])  # left by an older version; now a marketplace that needs the owner doesn't hold this job up
    queued = ops.schedule(conn, wanted(ctx.cfg))
    summary = ops.run_worker(conn, ctx, HANDLERS, ctx.stop, max_jobs=max_jobs, log=ctx.log)
    summary.update({"state": control.state(conn), "recovered": recovered, "queued": queued})
    if summary["failed"]:
        with conn:
            log_event(conn, None, "pass_with_errors", f"{len(summary['failed'])} job(s) failed")
    return summary
