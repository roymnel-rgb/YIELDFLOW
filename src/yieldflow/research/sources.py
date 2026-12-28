"""Data-source registry and collectors.

Every source YieldFlow considered is listed in ``REGISTRY`` with the date its
terms were checked and why it is used or excluded. The dashboard shows this
table, so it is always clear where research comes from.

Each collector returns ``Evidence`` items. ``kind`` is either ``observed``
(a number or fact read directly from the source) or ``estimate`` (YieldFlow's
own inference, always labelled as such).
"""
from __future__ import annotations

import re
import statistics
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone

from .http import Http, SourceError

CHECKED = "2026-12-28"


@dataclass
class SourceInfo:
    name: str
    used: bool
    provides: str
    terms: str
    notes: str


REGISTRY = [
    SourceInfo("Your own sales", True, "What really sold, and which shelves don't sell",
               "https://github.com/roymnel-rgb/yieldflow/blob/main/docs/RESEARCH.md",
               "The strongest evidence. Read from YieldFlow's own ledger (marketplace APIs and the sales reports you import)."),
    SourceInfo("Gumroad catalogue search", True, "Similar products and what sellers ask for them (a dated snapshot)",
               "https://gumroad.com/mcp",
               "Gumroad's API has no search, so the app can't look for itself. These searches were made through Gumroad's official "
               "connector during development and are stored with their date and links (research/observations.toml). They show asking "
               "prices, not sales or ratings, and are ignored after a year."),
    SourceInfo("What you see yourself", True, "Similar products, prices and the number of buyer ratings",
               "https://github.com/roymnel-rgb/yieldflow/blob/main/docs/RESEARCH.md",
               "Optional: yieldflow observe. Amazon and Etsy show ratings to people but forbid programs to collect them, so only you can add them."),
    SourceInfo("Wikimedia Pageviews API", True, "Public interest, momentum, 12-month seasonality. Interest is not demand from buyers",
               "https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/access-policy.html",
               "Free, no key, data CC0. Identifying User-Agent, sequential requests."),
    SourceInfo("MediaWiki Action API (English Wikipedia)", True, "Related-topic discovery; filters out people, brands and creative works",
               "https://www.mediawiki.org/wiki/API:Etiquette",
               "Free, no key. Sequential requests with an identifying User-Agent. Only titles and categories are used, not article text."),
    SourceInfo("Open Library Search API", True, "How many books exist on the topic: supply, not proof that anyone buys",
               "https://openlibrary.org/developers/api",
               "Free, no key. Low volume (one search per topic per run), identifying User-Agent, results cached in the database. "
               "Open Library asks heavy commercial users not to use it as a backend; YieldFlow's use is a handful of lookups a week."),
    SourceInfo("Hacker News Search API (Algolia)", True, "Public forum discussion of the topic in the last 12 months",
               "https://hn.algolia.com/api",
               "Free, no key. Tech-leaning audience, so it is shown but earns no points."),
    SourceInfo("Google Trends \"Trending now\" RSS feed", True,
               "Searches trending in the US right now (discovery of candidate topics; a 'trending now' signal on existing ones)",
               "https://support.google.com/trends/answer/4365538",
               "Checked 2026-12-19. The feed is one of Google's own export options on the Trending now page "
               "(support.google.com/trends/answer/3076011). Google says any Trends information may be used, subject to the "
               "Google Terms of Service, with attribution ('Data source: Google Trends'). trends.google.com/robots.txt "
               "disallows only /explore, not the feed. One request per research run. Traffic figures are Google's own "
               "buckets (e.g. '200+'), not exact counts. Trending searches are mostly news, sport and celebrities, so a "
               "candidate from this feed must still pass every normal check and must be evergreen to qualify; the feed adds "
               "no score points."),
    SourceInfo("Google Trends API / Explore page", False, "Search interest over time for any keyword",
               "https://developers.google.com/search/apis/trends",
               "The official API is an invitation-only alpha. The Explore page is disallowed in robots.txt and unofficial "
               "scrapers (e.g. pytrends) are not permitted. The owner can apply for alpha access; an adapter will be added if granted."),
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
    SourceInfo("Payhip marketplace", False, "Competing digital products and prices",
               "https://payhip.com/api-reference",
               "Its API has no search."),
    SourceInfo("Google Books API", False, "Book prices and ratings",
               "https://developers.google.com/books/docs/v1/using",
               "Needs an API key from the owner's Google account. Not used for now."),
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


def search_article(http: Http, term: str) -> str:
    """Best-matching English Wikipedia article title for a search term ('' if none)."""
    q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": term, "srlimit": 1,
                                "srnamespace": 0, "format": "json", "formatversion": 2})
    f = http.get_json(f"{MW}?{q}")
    hits = f.data.get("query", {}).get("search", [])
    return hits[0]["title"] if hits else ""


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


# ---------------------------------------------------------------- Google Trends RSS
TRENDS_RSS = "https://trends.google.com/trending/rss"
TRENDS_PAGE = "https://trends.google.com/trending"
HT = "{https://trends.google.com/trending/rss}"
TRENDS_SOURCE = "Google Trends (Trending now RSS)"
TRENDS_CITATION = "Data source: Google Trends (https://trends.google.com/trending)."


@dataclass
class TrendingSearch:
    term: str
    traffic: int | None       # lower bound of Google's bucket, e.g. 200 for "200+"
    traffic_label: str        # exactly as Google wrote it
    published: str
    news_sources: list[str] = field(default_factory=list)


@dataclass
class TrendingFeed:
    geo: str
    url: str
    retrieved_at: str
    items: list[TrendingSearch]


def parse_traffic(label: str) -> int | None:
    """'2000+' -> 2000, '2,000+' -> 2000, '20K+' -> 20000, '1M+' -> 1000000; anything else -> None."""
    m = re.fullmatch(r"\s*([\d,.]+)\s*([KkMm]?)\+?\s*", label or "")
    if not m:
        return None
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return int(n * {"": 1, "k": 1_000, "m": 1_000_000}[m.group(2).lower()])


def parse_trending_rss(text: str) -> list[TrendingSearch]:
    if "<!DOCTYPE" in text or "<!ENTITY" in text:  # RSS needs neither; refuse entity tricks
        raise SourceError("trends.google.com: unexpected DOCTYPE in RSS")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise SourceError(f"trends.google.com: invalid RSS ({exc})") from exc
    out = []
    for item in root.iter("item"):
        term = (item.findtext("title") or "").strip()
        if not term:
            continue
        label = (item.findtext(f"{HT}approx_traffic") or "").strip()
        out.append(TrendingSearch(
            term=term, traffic=parse_traffic(label), traffic_label=label,
            published=(item.findtext("pubDate") or "").strip(),
            news_sources=[s.strip() for s in (n.findtext(f"{HT}news_item_source") or "" for n in item.findall(f"{HT}news_item")) if s.strip()],
        ))
    return out


def trending_feed(http, geo: str = "US") -> TrendingFeed:
    """Read Google's official "Trending now" RSS export once."""
    if not hasattr(http, "get_text"):
        raise SourceError("this HTTP client cannot read RSS")
    url = f"{TRENDS_RSS}?{urllib.parse.urlencode({'geo': geo})}"
    f = http.get_text(url)
    return TrendingFeed(geo=geo, url=url, retrieved_at=f.retrieved_at, items=parse_trending_rss(f.text))


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def trending_evidence(feed: TrendingFeed, query: str, article: str = "") -> Evidence:
    """Observed: is this topic among the searches trending right now? Informational only (no score points)."""
    targets = [t for t in (_words(query), _words(article)) if t]
    hits = [i for i in feed.items if (w := _words(i.term)) and any(w <= t or t <= w for t in targets)]
    page = f"{TRENDS_PAGE}?{urllib.parse.urlencode({'geo': feed.geo})}"
    if not hits:
        return Evidence(TRENDS_SOURCE, "observed", "trending_now", 0,
                        f"Not among the {len(feed.items)} searches trending in {feed.geo} when checked. {TRENDS_CITATION}",
                        page, feed.retrieved_at, "low")
    best = max(hits, key=lambda i: i.traffic or 0)
    return Evidence(TRENDS_SOURCE, "observed", "trending_now", best.traffic,
                    f"'{best.term}' was trending in {feed.geo} with {best.traffic_label or 'unknown'} searches "
                    f"(Google's bucket, not an exact count; published {best.published}). Trending searches are often short "
                    f"news spikes. {TRENDS_CITATION}",
                    page, feed.retrieved_at, "low")
