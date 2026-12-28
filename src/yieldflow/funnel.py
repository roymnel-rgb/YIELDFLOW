"""The marketing funnel and revenue windows, from recorded facts only.

Every figure is either a count/amount read from YieldFlow's database, or
``None`` with a reason when YieldFlow has no way to know it. ``None`` is
shown as "unavailable", never as 0. Zero means "measured, and it was zero".

Real money only: PayPal sandbox rows (``env = 'sandbox'``) are never counted.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from . import finance
from .config import Config
from .marketing import links, promotions
from .publishing import eligibility

UNAVAILABLE = {
    "impressions": "no connected channel reports impressions to YieldFlow (Bluesky and manual posts don't)",
    "listing_visits": "Gumroad shows product views only in its own dashboard (Analytics), not in its public API; "
                      "the own store has no analytics",
    "traffic_sources": "see Gumroad → Analytics → Referrers and Links (UTM); not available through its public API",
    "payout_status": "check gumroad.com/payouts, Payhip → Payouts and PayPal; YieldFlow has no payout API access by design",
}


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def revenue(conn: sqlite3.Connection, today: datetime | None = None) -> dict:
    """Net revenue per window and currency, from the one sales ledger
    (finance.py). Real sales only. It is revenue after marketplace fees and
    refunds, not profit."""
    now = (today or datetime.now().astimezone())
    start_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    windows = {
        "today": start_day,
        "this_week": start_day - timedelta(days=start_day.weekday()),
        "this_month": start_day.replace(day=1),
        "lifetime": None,
    }
    out = {k: {} for k in windows}
    per_product: dict[str, dict] = {}
    totals = {"sales": 0, "refunds": 0, "gross": {}, "fees": {}, "fees_unknown": 0, "refunded": {}, "net": {}}
    for s in finance.ledger(conn, "live"):
        if s["status"] in finance.NOT_COUNTED:
            continue
        ccy, net, when = s["currency"], s["net"], _parse(s["at"])
        for k, since in windows.items():
            if k in ("today", "this_week") and s["marketplace"] == "kdp":
                continue   # Amazon's report gives a month, not a day
            if since is None or when >= since:
                out[k][ccy] = out[k].get(ccy, 0) + net
        totals["sales"] += 1
        if s["status"] in ("refunded", "reversed"):
            totals["refunds"] += 1
        for key, val in (("gross", s["gross"]), ("refunded", s["refunded"]), ("net", net), ("fees", s["kept_fee"])):
            totals[key][ccy] = totals[key].get(ccy, 0) + val
        if s["fee"] is None and s["royalty"] is None:
            totals["fees_unknown"] += 1
        p = per_product.setdefault(s["product_id"] or "(unknown)", {"sales": 0, "net": {}, "channels": set()})
        p["sales"] += s["units"]
        p["net"][ccy] = p["net"].get(ccy, 0) + net
        p["channels"].add(s["marketplace"])
    best = sorted(per_product.items(), key=lambda kv: (-sum(kv[1]["net"].values()), -kv[1]["sales"]))
    return {"windows": out, "totals": totals,
            "best_products": [{"product": k, "sales": v["sales"], "net": v["net"], "channels": sorted(v["channels"])} for k, v in best[:5]]}


def snapshot(conn: sqlite3.Connection, cfg: Config) -> dict:
    promotions.ensure_schema(conn)
    count = lambda sql, *a: conn.execute(sql, a).fetchone()[0]
    products = [r["id"] for r in conn.execute("SELECT id FROM products")]
    live = {pid: links.live_links(conn, cfg, pid) for pid in products}
    pending = conn.execute(
        "SELECT product_id, marketplace, state, needs, last_error FROM listings WHERE state IN"
        " ('pending_approval', 'approved', 'waiting_owner', 'failed') ORDER BY product_id, marketplace").fetchall()
    rev = revenue(conn)
    found = eligibility.Discovery(conn, cfg)
    bluesky_posts = count("SELECT COUNT(*) FROM marketing_posts WHERE uri IS NOT NULL")
    f = {
        "products_created": len(products),
        "products_qa_passed": count("SELECT COUNT(*) FROM products WHERE stage IN ('awaiting_publish', 'published')"),
        "products_approved": count("SELECT COUNT(DISTINCT product_id) FROM listings WHERE state IN ('approved', 'published', 'verified')"),
        "products_live": sum(1 for v in live.values() if v),
        "live_listings": sum(len(v) for v in live.values()),
        "products_findable": len({pid for mp, pid in found.live if found.open_for(mp, pid)}),
        "sandbox_only_listings": count("SELECT COUNT(*) FROM listings WHERE marketplace = 'store' AND state IN ('published', 'verified')")
        if cfg.paypal_env != "live" else 0,
        "pending_listings": len(pending),
        "promotions_prepared": count("SELECT COUNT(*) FROM promotions WHERE state = 'prepared'"),
        "promotions_published": count("SELECT COUNT(*) FROM promotions WHERE state IN ('published', 'verified')") + bluesky_posts,
        "promotions_verified": count("SELECT COUNT(*) FROM promotions WHERE state = 'verified'") + bluesky_posts,
        "impressions": None,
        "listing_visits": None,
        "traffic_sources": None,
        "genuine_sales": rev["totals"]["sales"],
        "refunds": rev["totals"]["refunds"],
        "platform_fees": rev["totals"]["fees"],
        "fees_unknown_on": rev["totals"]["fees_unknown"],
        "net_revenue": rev["totals"]["net"],
        "payout_status": None,
    }
    return {"funnel": f, "unavailable": UNAVAILABLE, "revenue": rev, "live": live,
            "pending": [dict(r) for r in pending], "payments_mode": cfg.paypal_env,
            "not_prepared_channels": promotions.NOT_PREPARED}


def money(cents_by_ccy: dict) -> str:
    if not cents_by_ccy:
        return "0.00 (no real sales yet)"
    return ", ".join(f"{v / 100:,.2f} {k}" for k, v in sorted(cents_by_ccy.items()))


LABELS = [
    ("products_created", "Products created"),
    ("products_qa_passed", "Passed QA"),
    ("products_approved", "Approved by you"),
    ("products_live", "Buyable for real money"),
    ("live_listings", "Live listings"),
    ("products_findable", "Shown in a marketplace's own search"),
    ("sandbox_only_listings", "On the test (sandbox) store only"),
    ("pending_listings", "Listings waiting"),
    ("promotions_prepared", "Posts prepared, not yet posted"),
    ("promotions_published", "Posts published"),
    ("promotions_verified", "Posts with a confirmed public URL"),
    ("impressions", "Impressions"),
    ("listing_visits", "Listing visits"),
    ("traffic_sources", "Traffic sources"),
    ("genuine_sales", "Genuine sales"),
    ("refunds", "Refunds"),
    ("platform_fees", "Platform fees"),
    ("net_revenue", "Net revenue"),
    ("payout_status", "Payout status"),
]


def format_text(snap: dict) -> str:
    f = snap["funnel"]
    lines = ["YieldFlow funnel (real data only; 'unavailable' means YieldFlow can't measure it, not zero)", ""]
    for key, label in LABELS:
        v = f[key]
        if v is None:
            shown = f"unavailable: {snap['unavailable'][key]}"
        elif isinstance(v, dict):
            shown = money(v) if v else ("0.00" if f["genuine_sales"] else "0.00 (no real sales yet)")
        else:
            shown = str(v)
        lines.append(f"  {label:<36} {shown}")
    if f["fees_unknown_on"]:
        lines.append(f"  (fees not reported on {f['fees_unknown_on']} sales)")
    r = snap["revenue"]["windows"]
    lines += ["", "Net revenue: " + "  |  ".join(f"{k.replace('_', ' ')} {money(v) if v else '0.00'}" for k, v in r.items())]
    if snap["payments_mode"] != "live":
        lines.append("Own store: TEST mode (PayPal sandbox). It can't take real money.")
    return "\n".join(lines)


def actions(conn: sqlite3.Connection, cfg: Config, snap: dict) -> dict:
    """Operational blockers (what stops revenue) and the owner's manual actions, in plain English."""
    from .publishing import gumroad

    f = snap["funnel"]
    blockers, todo = [], []
    if not f["products_live"]:
        blockers.append("Nothing can be bought for real money yet: no live listing on Gumroad or Payhip, "
                        + ("and your own store is in test mode." if cfg.paypal_env != "live" else "and nothing is on your live store."))
    if not gumroad.token(cfg):
        todo.append("Gumroad: paste your access token once (Control Center, Marketplaces tab), so YieldFlow can publish there by itself.")
    waiting = [p for p in snap["pending"] if p["state"] == "pending_approval"]
    if waiting:
        todo.append(f"{len(waiting)} listing(s) wait for your approval (Control Center → Review & approve).")
    uploads = [p for p in snap["pending"] if p["state"] == "waiting_owner" and p["needs"] == "upload"]
    if uploads:
        todo.append(f"{len(uploads)} listing(s) are ready for you to upload (Control Center, Marketplaces tab).")
    stuck = [p for p in snap["pending"] if p["state"] == "failed" or (p["state"] == "waiting_owner" and p["needs"] != "upload")]
    for p in stuck[:5]:
        blockers.append(f"{p['product_id']} on {p['marketplace']}: {p['state'].replace('_', ' ')}"
                        + (f" ({p['last_error'][:140]})" if p.get("last_error") else ""))
    if f["promotions_prepared"] and cfg.marketing_manual_promotions:
        todo.append(f"{f['promotions_prepared']} post(s) are ready for you to publish by hand (yieldflow promotions).")
    if f["products_live"] and not f["products_findable"]:
        blockers.append("Shoppers can't find your products by searching a marketplace yet; only people with the link can. "
                        "The quickest way in is an Amazon paperback, which is in Amazon's search within about 3 days of going on sale.")
    if not cfg.marketing_enabled and cfg.secrets.get("bluesky", {}).get("app_password") and f["products_live"]:
        todo.append("Bluesky is connected but switched off: set enabled = true under [marketing] in config.toml.")
    since = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec="seconds")
    failed = conn.execute("SELECT COUNT(*) FROM jobs WHERE state = 'failed' AND updated_at > ?", (since,)).fetchone()[0]
    if failed:
        blockers.append(f"{failed} background job(s) failed in the last 2 days (Control Center → Problems).")
    return {"blockers": blockers, "manual_actions": todo}
