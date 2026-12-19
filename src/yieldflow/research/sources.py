"""Data-source registry and collectors.

Every source YieldFlow considered is listed in ``REGISTRY`` with the date its
terms were checked and why it is used or excluded. The dashboard shows this
table, so it is always clear where research comes from.

Each collector returns ``Evidence`` items. ``kind`` is either ``observed``
(a number or fact read directly from the source) or ``estimate`` (YieldFlow's
own inference, always labelled as such).
"""
from __future__ import annotations

import statistics
import urllib.parse
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone

from .http import Http

CHECKED = "2026-12-16"


@dataclass
class SourceInfo:
    name: str
    used: bool
    provides: str
    terms: str
    notes: str


REGISTRY = [
    SourceInfo("Wikimedia Pageviews API", True, "Public interest volume, momentum, 12-month seasonality",
               "https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/access-policy.html",
               "Free, no key, data CC0. Identifying User-Agent, sequential requests."),
    SourceInfo("MediaWiki Action API (English Wikipedia)", True, "Related-topic discovery; filters out people, brands and creative works",
               "https://www.mediawiki.org/wiki/API:Etiquette",
               "Free, no key. Sequential requests with an identifying User-Agent. Only titles and categories are used, not article text."),
    SourceInfo("Open Library Search API", True, "Existing books on the topic (market validation and competition)",
               "https://openlibrary.org/developers/api",
               "Free, no key. Low volume (one search per topic per run), identifying User-Agent, results cached in the database. "
               "Open Library asks heavy commercial users not to use it as a backend; YieldFlow's use is a handful of lookups a week."),
    SourceInfo("Hacker News Search API (Algolia)", True, "Public forum discussion of the topic in the last 12 months",
               "https://hn.algolia.com/api",
               "Free, no key. Tech-leaning audience, so it is given low weight."),
    SourceInfo("Google Trends", False, "Search trends",
               "https://developers.google.com/search/apis/trends",
               "The official API is an invitation-only alpha. Unofficial scrapers (e.g. pytrends) are not permitted. "
               "The owner can apply for alpha access; an adapter will be added if granted."),
    SourceInfo("Reddit Data API", False, "Forums and problems",
               "https://redditinc.com/policies/data-api-terms",
               "The free tier is non-commercial only. Commercial use needs a paid or contracted agreement."),
    SourceInfo("Stack Exchange API", False, "Questions people ask",
               "https://stackexchange.com/legal/api-terms-of-use",
               "Since 2024 Stack Overflow says commercial use of community data should go through paid licensing. "
               "Excluded until terms clearly permit this use."),
    SourceInfo("Etsy Open API v3", False, "Marketplace listings and prices",
               "https://www.etsy.com/legal/api",
               "The terms bar automated extraction or analysis of listing data without Etsy's written permission."),
    SourceInfo("eBay Browse API", False, "Marketplace listings and prices",
               "https://developer.ebay.com/develop/api-license-agreement",
               "The licence bars price modelling, aggregated statistics and competing uses without permission."),
    SourceInfo("Amazon product reviews", False, "Customer dissatisfaction",
               "https://affiliate-program.amazon.com/help/operating/policies",
               "No free review API; scraping prohibited. Customer dissatisfaction is therefore reported as 'no data'."),
    SourceInfo("YouTube Data API", False, "Search interest in video",
               "https://developers.google.com/youtube/terms/developer-policies",
               "Needs an owner API key, and its developer policies restrict storing data and deriving new metrics. Not used for now."),
    SourceInfo("Payhip / Gumroad marketplaces", False, "Competing digital products and prices",
               "https://payhip.com/api-reference",
               "No search or listing API. Competitor prices come only from owner observations (yieldflow comps)."),
]


@dataclass
class Evidence:
    source: str
    kind: str          # "observed" | "estimate"
    metric: str
    value: float | None
    detail: str
    url: str = ""
    retrieved_at: str = ""
    confidence: str = "medium"   # high | medium | low

    def to_dict(self) -> dict:
        return asdict(self)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- Wikimedia
PAGEVIEWS = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia.org/all-access/user"


@dataclass
class Pageviews:
    article: str
    # Typical (median) views per day. Not the mean: single days of 3,000-30,000
    # views on a 70-a-day article were seen live, and would fake demand.
    recent_daily: float
    previous_daily: float
    monthly: list[float] = field(default_factory=list)
    url: str = ""
    retrieved_at: str = ""
    period: str = ""

    @property
    def momentum(self) -> float:
        return self.recent_daily / self.previous_daily if self.previous_daily else 0.0

    @property
    def seasonality(self) -> float | None:
        blocks = [m for m in self.monthly if m > 0]
        if len(blocks) < 12:
            return None
        return max(blocks) / statistics.median(blocks)


def pageviews(http: Http, article: str, today: date | None = None) -> Pageviews:
    today = today or date.today()
    end = today - timedelta(days=1)
    start = end - timedelta(days=359)
    title = urllib.parse.quote(article.replace(" ", "_"), safe="")
    f = http.get_json(f"{PAGEVIEWS}/{title}/daily/{start:%Y%m%d}00/{end:%Y%m%d}00")
    views: dict[date, int] = {}
    for item in f.data.get("items", []):
        ts = item["timestamp"]
        views[date(int(ts[:4]), int(ts[4:6]), int(ts[6:8]))] = int(item["views"])

    def typical(a, b):
        """Median views per day from a to b; days without data count as 0."""
        return statistics.median(views.get(a + timedelta(days=i), 0) for i in range((b - a).days + 1))

    split = end - timedelta(days=59)
    monthly = [typical(end - timedelta(days=30 * i + 29), end - timedelta(days=30 * i)) for i in range(11, -1, -1)]
    return Pageviews(
        article=article,
        recent_daily=typical(split, end),
        previous_daily=typical(split - timedelta(days=60), split - timedelta(days=1)),
        monthly=monthly,
        url=f"https://pageviews.wmcloud.org/?project=en.wikipedia.org&pages={title}&range=last-year",
        retrieved_at=f.retrieved_at,
        period=f"{start.isoformat()} to {end.isoformat()}",
    )


def pageview_evidence(pv: Pageviews) -> list[Evidence]:
    name = pv.article.replace("_", " ")
    out = [
        Evidence("Wikimedia Pageviews", "observed", "daily_views_60d", round(pv.recent_daily, 1),
                 f"Wikipedia article '{name}' had a typical (median) {pv.recent_daily:,.0f} human views/day over the last 60 days.",
                 pv.url, pv.retrieved_at, "high"),
        Evidence("Wikimedia Pageviews", "observed", "momentum", round(pv.momentum, 3),
                 f"Typical day in the last 60 days vs the 60 before: {pv.recent_daily:,.0f}/day vs {pv.previous_daily:,.0f}/day.",
                 pv.url, pv.retrieved_at, "high"),
    ]
    s = pv.seasonality
    out.append(Evidence("Wikimedia Pageviews", "observed", "seasonality", round(s, 3) if s else None,
                        (f"A typical day in the busiest 30-day block had {s:.2f}x the views of the median block over {pv.period}." if s
                         else "Under a year of data: seasonality unknown."),
                        pv.url, pv.retrieved_at, "high" if s else "low"))
    return out


# ---------------------------------------------------------------- MediaWiki
MW = "https://en.wikipedia.org/w/api.php"


def related_articles(http: Http, article: str, limit: int = 5) -> list[str]:
    q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": f"morelike:{article}",
                                "srlimit": limit, "srnamespace": 0, "format": "json", "formatversion": 2})
    f = http.get_json(f"{MW}?{q}")
    return [r["title"] for r in f.data.get("query", {}).get("search", [])]


def article_categories(http: Http, article: str) -> tuple[list[str], bool, str]:
    """Return (categories, is_disambiguation, resolved_title)."""
    q = urllib.parse.urlencode({"action": "query", "titles": article, "prop": "categories|pageprops",
                                "cllimit": 100, "clshow": "!hidden", "redirects": 1, "format": "json", "formatversion": 2})
    f = http.get_json(f"{MW}?{q}")
    pages = f.data.get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing"):
        return [], False, ""
    p = pages[0]
    cats = [c["title"].removeprefix("Category:") for c in p.get("categories", [])]
    return cats, "disambiguation" in p.get("pageprops", {}), p.get("title", article)


# ---------------------------------------------------------------- Open Library
OL = "https://openlibrary.org/search.json"


def openlibrary_evidence(http: Http, query: str) -> Evidence:
    q = urllib.parse.urlencode({"q": query, "fields": "key", "limit": 1})
    f = http.get_json(f"{OL}?{q}")
    n = int(f.data.get("numFound", 0))
    return Evidence("Open Library", "observed", "books_found", n,
                    f"Open Library lists {n:,} books matching '{query}'.",
                    f"https://openlibrary.org/search?{urllib.parse.urlencode({'q': query})}", f.retrieved_at, "medium")


# ---------------------------------------------------------------- Hacker News
HN = "https://hn.algolia.com/api/v1/search"


def hackernews_evidence(http: Http, query: str, today: date | None = None) -> Evidence:
    today = today or date.today()
    since = int(datetime(today.year - 1, today.month, min(today.day, 28), tzinfo=timezone.utc).timestamp())
    q = urllib.parse.urlencode({"query": query, "tags": "story", "numericFilters": f"created_at_i>{since}",
                                "restrictSearchableAttributes": "title", "typoTolerance": "false", "hitsPerPage": 0})
    f = http.get_json(f"{HN}?{q}")
    n = int(f.data.get("nbHits", 0))
    return Evidence("Hacker News (Algolia)", "observed", "forum_threads_12m", n,
                    f"{n:,} Hacker News story titles in the last 12 months match '{query}'.",
                    f"https://hn.algolia.com/?{urllib.parse.urlencode({'query': query, 'dateRange': 'pastYear', 'type': 'story'})}",
                    f.retrieved_at, "low")
