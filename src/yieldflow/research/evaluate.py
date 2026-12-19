"""Opportunity evaluation: transparent 0-100 score, rejection rules, confidence.

Every factor reports its points, the value it was based on, and whether that
value was *observed* (read from a source) or an *estimate* (YieldFlow's own
inference). Factors with no permitted data source say "no data" and score 0;
nothing is guessed to fill the gap.

Score breakdown (max points):
  demand 30 · momentum 10 · evergreen 15 · market validation 15 ·
  competition room 10 · forum discussion 5 · feasibility 10 · low support 5
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field

from .. import pricing
from ..config import Config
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


def evaluate(opp: dict, evidence: list[Evidence], categories: list[str], cfg: Config) -> Evaluation:
    ev = Evaluation()
    f = ev.factors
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
            f"Insufficient evidence of demand: {views.value:,.0f} views/day is below the {cfg.research_min_daily_views:,.0f} minimum")
    # The trending-now signal is a snapshot of news-driven spikes: it is shown, but it
    # never counts towards confidence or the score.
    observed_sources = {e.source for e in evidence
                        if e.kind == "observed" and e.value is not None and e.source != TRENDS_SOURCE}
    trend = _metric(evidence, "trending_now")
    if len(observed_sources) < 2:
        ev.rejection_reasons.append("Insufficient evidence: fewer than 2 independent sources returned data")

    # ---------------- factors
    if views and views.value:
        # log scale: 10/day -> 0, 50/day -> ~8, 200/day -> ~14, 1,000/day -> ~22, 5,000+/day -> 30
        pts = _clamp(30 * math.log10(max(views.value, 1) / 10) / math.log10(500), 0, 30)
        f.append(Factor("Demand (public interest)", round(pts, 1), 30, "observed", views.detail))
    else:
        f.append(Factor("Demand (public interest)", 0, 30, "no data", "No page-view data."))

    if momentum and momentum.value:
        pts = _clamp(5 + (momentum.value - 1) * 20, 0, 10)
        f.append(Factor("Momentum", round(pts, 1), 10, "observed", momentum.detail))
    else:
        f.append(Factor("Momentum", 0, 10, "no data", "No momentum data."))

    evergreen = None
    if season and season.value:
        evergreen = season.value <= cfg.max_seasonality
        pts = 15 if evergreen else _clamp(15 - (season.value - cfg.max_seasonality) * 10, 0, 15)
        f.append(Factor("Evergreen (sells all year)", round(pts, 1), 15, "observed",
                        season.detail + (" Evergreen." if evergreen else " Seasonal.")))
    else:
        f.append(Factor("Evergreen (sells all year)", 0, 15, "no data", "Seasonality unknown."))

    if books is not None and books.value is not None:
        n = books.value
        # Books exist on the topic = people already pay for information about it.
        validation = _clamp(15 * math.log10(n + 1) / math.log10(201), 0, 15)
        f.append(Factor("Market validation (people pay for this information)", round(validation, 1), 15, "estimate",
                        f"Based on observed count: {books.detail} Existing paid books suggest buyers exist; this is an inference, not sales data."))
        # Very crowded topics get fewer points for room to compete.
        room = 10 if n <= 2000 else _clamp(10 - 3 * math.log10(n / 2000) * 2, 0, 10)
        f.append(Factor("Room to compete", round(room, 1), 10, "estimate",
                        f"{n:,} existing books. Under 2,000 counts as room to compete; more is treated as crowded. "
                        "Printable checklists compete with other printables, for which no permitted data source exists."))
    else:
        f.append(Factor("Market validation (people pay for this information)", 0, 15, "no data", "No book data."))
        f.append(Factor("Room to compete", 0, 10, "no data", "No competition data."))

    if forum is not None and forum.value is not None:
        pts = _clamp(5 * math.log10(forum.value + 1) / math.log10(51), 0, 5)
        f.append(Factor("Forum discussion", round(pts, 1), 5, "observed", forum.detail))
    else:
        f.append(Factor("Forum discussion", 0, 5, "no data", "No forum data."))

    profile = PRODUCT_PROFILES.get(opp.get("product_type"), {"complexity": "high", "support": "high"})
    f.append(Factor("Feasibility (creation complexity)", 10 if profile["complexity"] == "low" else 3, 10, "estimate",
                    f"{opp.get('product_type')}: {profile['complexity']} complexity. A local AI drafts the text and the layout is automatic."))
    f.append(Factor("Low support burden", 5 if profile["support"] == "low" else 1, 5, "estimate",
                    f"{profile['support']} expected support: an instant PDF download with nothing to install or configure."))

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
    price = pricing.decide(None, "", [], cfg.default_price, cfg.fallback_price, cfg.min_price, cfg.max_price)
    net = pricing.net_after_fees(price.price, cfg.payhip_fee_percent, cfg.paypal_fee_percent, cfg.paypal_fixed_fee)
    ev.assessments = {
        "Customer problem": {"value": opp.get("problem", ""), "basis": opp.get("problem_basis", "estimate")},
        "Target audience": {"value": opp.get("audience", ""), "basis": opp.get("problem_basis", "estimate")},
        "Evidence of demand": {"value": views.detail if views else "no data", "basis": "observed" if views else "no data"},
        "Search trends": {"value": (momentum.detail if momentum else "no data")
                          + " (Wikipedia readership: Google's search-interest history is not openly available)"
                          + (f" Google Trends now: {trend.detail}" if trend else ""),
                          "basis": "observed" if momentum or trend else "no data"},
        "Competition": {"value": books.detail if books else "no data", "basis": "observed" if books else "no data"},
        "Existing product pricing": {"value": "No permitted automatic source. Owner can add real prices with 'yieldflow comps'.", "basis": "no data"},
        "Customer dissatisfaction": {"value": "No permitted source for public reviews (Amazon and Etsy forbid collection).", "basis": "no data"},
        "Commercial purchasing intent": {"value": (f"Indirect: {books.value:,.0f} books on the topic suggest people pay for this kind of help." if books else "no data"), "basis": "estimate" if books else "no data"},
        "Product creation complexity": {"value": profile["complexity"], "basis": "estimate"},
        "Estimated profitability": {"value": f"About {net:.2f} {cfg.currency} payout per sale at {price.price:.2f} ({price.case} price). Sales volume is unknown until real sales exist. Running costs are zero.", "basis": "estimate"},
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
