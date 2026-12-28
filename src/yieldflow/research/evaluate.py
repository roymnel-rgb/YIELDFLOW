"""Opportunity evaluation: transparent 0-100 score, rejection rules, evidence level.

Every factor reports its points, the value it was based on, and whether that
value was *observed* (read from a source) or an *estimate* (YieldFlow's own
inference). Factors with no permitted data source say "no data" and score 0;
nothing is guessed to fill the gap.

The score, 100 points at most:

    40  Is there interest?   public interest 20, momentum 5, evergreen 15
    30  Do people pay?       similar paid products 20, your own sales 10
    30  Is it worth making?  room to compete 10, marketplace search 10,
                             effort 5, money left per sale 5

Reading about a topic, borrowing a book on it or searching for it is
interest. It never earns points for "people pay". Only two things do: buyers
(or at least sellers) seen on marketplaces, and the owner's own sales, which
can also take points away when a shelf doesn't sell. ``LEVELS`` says in words
how good that proof is, and engine.advance() makes the best-proven ideas first.
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field

from .. import pricing
from ..config import Config
from ..publishing import discovery, fees
from . import market as market_mod
from .sources import TRENDS_SOURCE, Evidence

# Topics needing professional advice or carrying legal/safety risk.
RESTRICTED_RE = re.compile(
    r"\b(medic\w*|disease|diagnos\w*|symptom\w*|cancer|diabet\w*|pregnan\w*|drug\w*|medication|therapy|"
    r"mental illness|suicide|self-harm|weight loss|diet pill|supplement\w*|"
    r"legal advice|lawsuit|immigration|visa|divorce law|"
    r"invest\w*|stock\w*|crypto\w*|bitcoin|forex|trading|loan\w*|mortgage|tax\w*|insurance|"
    r"gambl\w*|casino|betting|weapon\w*|firearm\w*|gun\w*|explosive\w*|"
    r"adult|sex\w*|porn\w*|dating|election\w*|political|religio\w*)\b",
    re.IGNORECASE,
)
# Wikipedia categories that mean the topic is a person, brand or creative work
# (trademark / copyright / personality-rights risk).
RISKY_CATEGORY_RE = re.compile(
    r"\b(births|deaths|living people|companies|brands|trademarks|products introduced|video games|films|"
    r"television series|albums|songs|novels|comics|fictional|software|websites|musical groups|"
    r"(?:hockey|football|soccer|baseball|basketball|rugby|cricket|league|sports?) (?:teams|clubs|franchises))\b",
    re.IGNORECASE,
)

PRODUCT_PROFILES = {
    # complexity: how hard YieldFlow finds it to make; support: expected buyer support load
    "printable_checklist": {"complexity": "low", "support": "low"},
}

# How good the proof is that people pay, best first.
LEVELS = {
    "own_sales": "Your own products like this have sold",
    "buyers": "Similar paid products have buyer ratings",
    "asking": "Others charge for it, but nothing shows how many people buy",
    "interest": "Interest only: nothing shows that people pay",
}
RANK = {"own_sales": 3, "buyers": 2, "asking": 1, "interest": 0}
QUIET_DAYS = 90            # this many days on sale, all products on the shelf together, without a sale count against it
BOOK_PAGES = 40            # length of a typical planner, for the paperback estimate


@dataclass
class Factor:
    name: str
    points: float
    max_points: float
    basis: str          # observed | estimate | no data
    explanation: str


@dataclass
class Evaluation:
    score: float = 0.0
    confidence: str = "low"
    status: str = "evaluated"      # evaluated | rejected | qualified
    level: str = "interest"        # see LEVELS
    rejection_reasons: list[str] = field(default_factory=list)
    factors: list[Factor] = field(default_factory=list)
    assessments: dict = field(default_factory=dict)  # plain-English fields per requirement

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def _metric(evidence: list[Evidence], metric: str) -> Evidence | None:
    for e in evidence:
        if e.metric == metric:
            return e
    return None


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _pay_factor(m: market_mod.Market) -> tuple[Factor, str]:
    """Points for buyers (or at least sellers) seen on marketplaces, and the evidence level."""
    name, half = "People pay for similar products", 0.5 if m.scope == "shelf" else 1
    if m.paid and m.ratings:
        pts = _clamp(20 * math.log10(m.ratings + 1) / math.log10(501), 0, 20) * half
        return Factor(name, round(pts, 1), 20, "observed", f"{m.ratings:,} buyer rating(s) on {m.paid} paid product(s). "
                      "Most buyers leave none, so real sales are higher."), "buyers"
    if m.paid:
        pts = min(8, 2 * m.paid) * half
        return Factor(name, round(pts, 1), 20, "observed", f"{m.paid} seller(s) charge for something similar, but nothing shows how many "
                      "people buy, so this earns 8 points at most."), "asking"
    return Factor(name, 0, 20, "no data", "No paid product like this has been seen. Interest in the topic doesn't count here."), "interest"


def _own_factor(own: dict | None, shelf: str) -> Factor:
    """Points from the owner's own results on this shelf: -10 to +10."""
    name = "Your own sales on this shelf"
    if not own or not own["products"]:
        return Factor(name, 0, 10, "no data", f"You have nothing on sale on this shelf ({shelf}) yet.")
    n, days, units = own["products"], own["days"], own["units"]
    if units > 0:
        pts = _clamp(4 + 6 * math.log10(units) / math.log10(20), 4, 10)
        return Factor(name, round(pts, 1), 10, "observed", f"{units} sold from {n} product(s) on this shelf ({shelf}).")
    if days >= QUIET_DAYS:
        return Factor(name, round(-_clamp(3 * days / QUIET_DAYS, 3, 10), 1), 10, "observed",
                      f"{n} product(s) on this shelf ({shelf}) have been on sale for {days} days in all without a sale.")
    return Factor(name, 0, 10, "no data", f"{n} product(s) on this shelf ({shelf}) and no sale recorded, but sales figures cover only {days} days so "
                  "far. Too early to tell.")


def _room_factor(m: market_mod.Market, books: Evidence | None) -> Factor:
    name = "Room to compete"
    if m.scope == "topic":
        pts = _clamp(10 - min(4, max(0, m.similar - 3) * 0.5) - 6 * m.free / m.similar, 0, 10)
        return Factor(name, round(pts, 1), 10, "observed", f"{m.similar} similar product(s) seen, {m.free} of them free. "
                      "Every extra rival costs points, and free ones cost most.")
    if books is not None and books.value is not None:
        pts = 5 if books.value <= 2000 else _clamp(5 - 3 * math.log10(books.value / 2000), 0, 5)
        return Factor(name, round(pts, 1), 10, "estimate", f"No similar products have been looked up, so this goes by the {books.value:,.0f} "
                      "books on the topic (over 2,000 counts as crowded) and earns 5 points at most.")
    return Factor(name, 0, 10, "no data", "No competition data.")


def _search_factor(opp: dict, shelf: discovery.Family) -> Factor:
    """Whether a marketplace's own search could lead shoppers to it."""
    phrase, pts, why = discovery.core_topic(opp["title"]), 3.0, []
    if shelf is not discovery.DEFAULT_FAMILY:
        pts += 4
        why.append(f"it belongs on a real shelf ({shelf.shelves[0]})")
    if len(phrase.split()) <= 4:
        pts += 3
        why.append(f"shoppers can type it in a few words (\"{phrase}\")")
    why.append("it can be sold as a download and as a paperback")
    return Factor("Marketplace search", pts, 10, "estimate", "YieldFlow's judgement: " + ", ".join(why)
                  + ". No marketplace tells sellers how often a phrase is searched.")


def money_per_sale(cfg: Config, m: market_mod.Market) -> tuple[float, dict[str, float]]:
    """(download price, what one sale leaves on each route), at published fees."""
    price = pricing.decide(None, "", m.prices if m.scope == "topic" else [], cfg.default_price, cfg.fallback_price, cfg.min_price, cfg.max_price).price
    return price, {"gumroad": fees.net_per_sale(cfg, "gumroad", price) or 0, "kdp": fees.net_per_sale(cfg, "kdp", cfg.kdp_price, BOOK_PAGES) or 0}


def evaluate(opp: dict, evidence: list[Evidence], categories: list[str], cfg: Config, market: market_mod.Market | None = None,
             own: dict | None = None) -> Evaluation:
    """Score one idea. ``market``: similar products seen (market.look). ``own``:
    the owner's results on the same shelf (improve.family_results)."""
    ev = Evaluation()
    f = ev.factors
    shelf = market_mod.shelf_of(opp)
    m = market or market_mod.Market(shelf=shelf.key)
    text = " ".join([opp["title"], opp.get("problem", ""), opp.get("query", "")])

    # ---------------- hard rejections
    if RESTRICTED_RE.search(text):
        ev.rejection_reasons.append(f"Restricted topic (needs professional advice or carries legal/safety risk): '{RESTRICTED_RE.search(text).group(0)}'")
    risky = [c for c in categories if RISKY_CATEGORY_RE.search(c)]
    if risky:
        ev.rejection_reasons.append(f"Topic is a person, brand or creative work (copyright/trademark risk): category '{risky[0]}'")
    if opp.get("product_type") not in PRODUCT_PROFILES:
        ev.rejection_reasons.append(f"Product type {opp.get('product_type')!r} is not supported yet")

    views = _metric(evidence, "daily_views_60d")
    momentum = _metric(evidence, "momentum")
    season = _metric(evidence, "seasonality")
    books = _metric(evidence, "books_found")
    forum = _metric(evidence, "forum_threads_12m")

    if views is None or views.value is None:
        ev.rejection_reasons.append("Insufficient evidence: no page-view data")
    elif views.value < cfg.research_min_daily_views:
        ev.rejection_reasons.append(
            f"Insufficient evidence of interest: {views.value:,.0f} views/day is below the {cfg.research_min_daily_views:,.0f} minimum")
    # Confidence counts the sources measured in this run. Two are left out: trending
    # searches (a snapshot of news spikes) and marketplace searches (made earlier).
    observed_sources = {e.source for e in evidence
                        if e.kind == "observed" and e.value is not None and e.source not in (TRENDS_SOURCE, market_mod.SOURCE)}
    trend = _metric(evidence, "trending_now")
    if len(observed_sources) < 2:
        ev.rejection_reasons.append("Insufficient evidence: fewer than 2 independent sources returned data")

    # ---------------- is there interest?
    if views and views.value:
        # log scale: 10/day -> 0, 50 -> 6, 150 -> 10, 900 -> 16, 3,000+/day -> 20
        pts = _clamp(20 * math.log10(max(views.value, 1) / 10) / math.log10(300), 0, 20)
        f.append(Factor("Demand (public interest)", round(pts, 1), 20, "observed", f"{views.detail} That is interest, not proof that anyone buys."))
    else:
        f.append(Factor("Demand (public interest)", 0, 20, "no data", "No page-view data."))

    if momentum and momentum.value:
        pts = _clamp(3 + (momentum.value - 1) * 10, 0, 5)
        f.append(Factor("Momentum", round(pts, 1), 5, "observed", momentum.detail))
    else:
        f.append(Factor("Momentum", 0, 5, "no data", "No momentum data."))

    evergreen = None
    if season and season.value:
        evergreen = season.value <= cfg.max_seasonality
        pts = 15 if evergreen else _clamp(15 - (season.value - cfg.max_seasonality) * 10, 0, 15)
        f.append(Factor("Evergreen (sells all year)", round(pts, 1), 15, "observed",
                        season.detail + (" Evergreen." if evergreen else " Seasonal.")))
    else:
        f.append(Factor("Evergreen (sells all year)", 0, 15, "no data", "Seasonality unknown."))

    # ---------------- do people pay?
    pay, ev.level = _pay_factor(m)
    f.append(pay)
    f.append(_own_factor(own, shelf.key))
    if own and own["units"] > 0:
        ev.level = "own_sales"

    # ---------------- is it worth making?
    f.append(_room_factor(m, books))
    f.append(_search_factor(opp, shelf))
    profile = PRODUCT_PROFILES.get(opp.get("product_type"), {"complexity": "high", "support": "high"})
    f.append(Factor("Feasibility (creation complexity)", 5 if profile["complexity"] == "low" else 1, 5, "estimate",
                    f"{opp.get('product_type')}: {profile['complexity']} effort. A local AI drafts the text; layout, planner and book are automatic."))
    price, nets = money_per_sale(cfg, m)
    f.append(Factor("Money left per sale", round(_clamp(max(nets.values()), 0, 5), 1), 5, "estimate",
                    f"About {nets['gumroad']:.2f} from a {price:.2f} download on Gumroad or {nets['kdp']:.2f} from a {cfg.kdp_price:.2f} "
                    "Amazon paperback, after fees and printing."))

    ev.score = round(sum(x.points for x in f), 1)

    # Ideas that came from a trending search must prove they are not a news spike.
    if str(opp.get("origin") or "").startswith("trends:") and evergreen is not True:
        ev.rejection_reasons.append(
            "Came from a trending search but is not evergreen: " + (
                f"busiest month is {season.value:.2f}x the median (limit {cfg.max_seasonality})" if season and season.value
                else "seasonality unknown"))

    # ---------------- confidence
    n_obs = len(observed_sources)
    ev.confidence = "high" if n_obs >= 3 else "medium" if n_obs == 2 else "low"

    # ---------------- plain-English assessments for every requested dimension
    few = m.scope == "topic" and (m.shown or 0) >= 20 and m.similar <= 5
    seen = market_mod.describe(m, cfg.currency)
    ev.assessments = {
        "Does anyone pay for this?": {"value": LEVELS[ev.level] + ".", "basis": "no data" if ev.level == "interest" else "observed"},
        "Customer problem": {"value": opp.get("problem", ""), "basis": opp.get("problem_basis", "estimate")},
        "Target audience": {"value": opp.get("audience", ""), "basis": opp.get("problem_basis", "estimate")},
        "Public interest": {"value": views.detail if views else "no data", "basis": "observed" if views else "no data"},
        "Search trends": {"value": (momentum.detail if momentum else "no data")
                          + " (Wikipedia readership: Google's search-interest history is not openly available)"
                          + (f" Google Trends now: {trend.detail}" if trend else ""),
                          "basis": "observed" if momentum or trend else "no data"},
        "Competition": {"value": seen + (f" {books.detail}" if books else ""), "basis": "observed" if books or m.similar else "no data"},
        "Underserved?": ({"value": f"Possibly: only {m.similar} of {m.shown} search results were about this.", "basis": "observed"} if few else
                         {"value": "Not by what was seen: enough similar products are on sale.", "basis": "observed"} if m.scope == "topic" and m.similar > 5 else
                         {"value": "Not known: too few search results were looked at.", "basis": "no data"}),
        "Existing product pricing": ({"value": f"Asking {min(m.prices):.2f} to {max(m.prices):.2f} {cfg.currency}, middle {m.median:.2f} ({m.seen}).",
                                      "basis": "observed"} if m.prices else
                                     {"value": "Nothing seen yet. You can add real prices with 'yieldflow observe'.", "basis": "no data"}),
        "Forum discussion": {"value": forum.detail + " Shown for interest; it earns no points." if forum else "no data",
                             "basis": "observed" if forum else "no data"},
        "Customer dissatisfaction": {"value": "No permitted source for public reviews (Amazon and Etsy forbid collection).", "basis": "no data"},
        "Product creation complexity": {"value": profile["complexity"], "basis": "estimate"},
        "Estimated profitability": {"value": f"After fees, about {nets['gumroad']:.2f} {cfg.currency} per download at {price:.2f}, or {nets['kdp']:.2f} "
                                             f"per Amazon paperback at {cfg.kdp_price:.2f}. How many will sell is unknown until real sales exist.",
                                    "basis": "estimate"},
        "Seasonal relevance": {"value": ("Evergreen" if evergreen else "Seasonal" if evergreen is False else "Unknown") + (f" ({season.detail})" if season else ""), "basis": "observed" if season and season.value else "no data"},
        "Customer support requirements": {"value": profile["support"], "basis": "estimate"},
        "Copyright and licensing risk": {"value": "Rejected: " + "; ".join(r for r in ev.rejection_reasons if "copyright" in r.lower()) if risky else "Low: generic how-to topic, original text, no third-party images or brand names (QA blocks brand claims).", "basis": "estimate"},
    }

    # ---------------- status
    if ev.rejection_reasons:
        ev.status = "rejected"
    elif ev.score >= cfg.research_min_score and ev.confidence in ("medium", "high"):
        ev.status = "qualified"
    else:
        ev.status = "evaluated"
    return ev
