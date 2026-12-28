# Market research and opportunity discovery

_Last updated: 2026-12-28 (new scoring). Code: `src/yieldflow/research/`._

## What it does

About once a week, and never while YieldFlow is paused, the engine:

1. **Discovers** candidate problems. They come from a curated library of practical problems people try to solve (`research/seeds.toml`, 28 topics, extendable in `~/yieldflow-data/seeds.toml`). They also come from related topics of the strongest opportunities, found with Wikipedia's "more like this" search, and from the searches trending in the US right now (Google Trends RSS, at most 3 new ideas per run, see below). A candidate is only a hypothesis until the evidence says otherwise.
2. **Deduplicates.** Candidates are matched by resolved Wikipedia article, and by word overlap with existing opportunities (Jaccard ≥ 0.6).
3. **Collects evidence** from the permitted sources below. Each item stores its source URL, retrieval time (UTC), whether it is **observed** or an **estimate**, and a confidence level (`opportunity_evidence` table).
4. **Compares** it with similar products seen for sale, and with your own sales on the same shelf (both explained below).
5. **Evaluates** each opportunity against the questions the owner asked. Each answer is labelled observed, estimate or no data. The engine then gives a transparent score from 0 to 100.
6. **Rejects** opportunities on insufficient evidence, restricted topics or copyright/trademark risk.
7. **Advances** qualifying opportunities into production when `auto_advance` is on. That means a score of at least 60 with medium or high confidence. Ideas with the best proof that people pay go first, then evergreen topics, then the highest score, up to `max_new_products_per_week`. While 10 finished products wait for your approval, no new ones are started (`max_waiting_approval`).

Commands: `yieldflow research` (run now), `yieldflow research --check-sources`, `yieldflow opportunities`, and `yieldflow dashboard --open`. Scheduled runs happen inside `yieldflow run`, which the systemd timer triggers.

## Data sources: what was checked and what is used

Terms were checked on 2026-12-16 (Google Trends RSS on 2026-12-19). The same table appears in the dashboard (`sources.REGISTRY`).

| Source | Used | Why |
|---|---|---|
| Wikimedia Pageviews API | ✅ | Free, no key, CC0 data. Measures public interest, momentum and 12-month seasonality. |
| MediaWiki Action API | ✅ | Free. Used for related-topic discovery and for categories that reveal people, brands and creative works. |
| Open Library Search API | ✅ | Free and low volume, with an identifying User-Agent. Gives the count of existing books, used for market validation and competition. |
| Hacker News Search (Algolia) | ✅ | Free. Counts forum discussion of a topic in story titles. Tech-leaning, so it carries low weight. |
| Google Trends "Trending now" RSS | ✅ | Google's own export option on the Trending now page. Google allows use of Trends information under its Terms of Service with the citation "Data source: Google Trends". robots.txt does not block the feed. Read once per run. Used for discovery and a "trending now" note, never for score points. |
| Google Trends API / Explore page | ❌ | The official API is an invitation-only alpha. The Explore page is disallowed in robots.txt, and unofficial scrapers (pytrends) aren't permitted. The owner can apply for the API. |
| Reddit Data API | ❌ | The free tier is non-commercial only. |
| Stack Exchange API | ❌ | Stack Overflow routes commercial use of community data to paid licensing (2024). |
| Etsy Open API | ❌ | Bars automated extraction or analysis of listing data without written permission. |
| eBay Browse API | ❌ | Bars price modelling and aggregate statistics without permission. |
| Amazon reviews | ❌ | There is no free review API, and scraping is prohibited. |
| YouTube Data API | ❌ | Needs an owner key. Its policies restrict storing data and deriving metrics. |
| Payhip / Gumroad | ❌ in the running app | No search API for sellers. Gumroad's catalogue was searched during development through its official connector; see "Similar products" below. |

## Scoring (0–100, new on 2026-12-28)

The score answers three questions. Reading about a topic, borrowing a book on it or searching for it is *interest*. It earns no points for "do people pay".

| Question | Part | Points | Basis | How |
|---|---|---|---|---|
| Is there interest? | Demand (public interest) | 0 to 20 | observed | Typical (median) Wikipedia human views per day over the last 60 days, log scale: 50 a day gives about 6 points, 900 about 16, 3,000 or more 20 |
| | Momentum | 0 to 5 | observed | Typical day in the last 60 days against the 60 before |
| | Evergreen | 0 to 15 | observed | Typical day in the busiest 30-day block divided by the median block over 360 days. 1.6 or less is evergreen and earns all 15 |
| Do people pay? | People pay for similar products | 0 to 20 | observed | Buyer ratings on similar paid products. If only asking prices are known: 8 points at most. Half the points if the products are only on the same shelf, not the same topic |
| | Your own sales on this shelf | −10 to +10 | observed | Real copies sold from your products on that shelf earn 4 to 10. From 90 known days on sale without a sale, it costs 3 to 10 |
| Is it worth making? | Room to compete | 0 to 10 | observed, or an estimate | Fewer similar products is better, and free ones cost most. If nobody has looked, the number of books on the topic gives 5 points at most |
| | Marketplace search | 0 to 10 | estimate | Whether it belongs on a real shelf and shoppers can type it in a few words. No marketplace tells sellers how often a phrase is searched |
| | Feasibility | 0 to 5 | estimate | How much work the product is |
| | Money left per sale | 0 to 5 | estimate | What one download or one paperback leaves after published fees and printing |

**How good the proof is** is shown in words next to the score, best first: your own products like this have sold; similar paid products have buyer ratings; others charge for it, but nothing shows how many people buy; interest only.

**Confidence:** high when 3 independent sources returned data, medium with 2, low with 1. Google Trends and earlier marketplace searches are not counted.

**Not scored:** forum discussion and Open Library's book count as proof of buyers. Earlier versions gave points for both. They are still shown.

## Similar products (added 2026-12-28)

No marketplace gives sellers a free search API, so the running app searches none of them. What it knows about rivals comes from two places, each with a date and a link:

- `research/observations.toml`: 16 searches of Gumroad's catalogue made on 2026-12-28 during development, through Gumroad's official connector.
- What you type in when you see something: `yieldflow observe "home maintenance" kdp "Title you saw" 8.99 --ratings 120`.

An asking price shows what a seller hopes to get. It is never counted as a sale. The Gumroad searches showed no ratings, so they can earn an idea 8 points at most. Searches older than a year are ignored. The same prices set a new product's price (`pricing.py`).

**Underserved?** YieldFlow says "possibly" only when a search returned at least 20 results and 5 or fewer were about the topic. Otherwise it says "not known" or "not by what was seen".

## Learning from your own sales (added 2026-12-28)

Real sales are the best evidence there is, and they change what gets made next. Every product belongs to a shelf (home, outdoors, weddings and so on, `publishing/discovery.py`). A shelf that sells scores higher at the next research run, and one that doesn't scores lower. Days only count against a shelf when the sales figures for them are really known (`finance.Known`), so a missing Amazon report is never read as "nothing sold". What happens to a product that doesn't sell is in [DISCOVERY.md](DISCOVERY.md#when-something-doesnt-sell).

## Google Trends "Trending now" RSS (added 2026-12-19, owner suggestion)

Feed: `https://trends.google.com/trending/rss?geo=US` (`[research] google_trends`, `trends_geo`, `max_trend_candidates`).

- **Terms.** The feed is one of the export options Google offers on its Trending now page ([help](https://support.google.com/trends/answer/3076011)). Google's [citation page](https://support.google.com/trends/answer/4365538) says "You can use any information from Google Trends, subject to the Google Terms of Service" and asks for attribution. The Terms of Service forbid automated access only against machine-readable instructions such as robots.txt, and `trends.google.com/robots.txt` disallows only `/explore`. YieldFlow reads the feed once per research run, with its identifying User-Agent, and every stored item says "Data source: Google Trends".
- **What it contains.** Around 10 to 20 searches trending in the last day, each with Google's traffic bucket (e.g. "200+", "2000+"; a lower bound, not a count) and related news headlines. Headlines are not stored.
- **Discovery.** Trending terms, busiest first, are mapped to a Wikipedia article. Terms that are restricted, people, brands, teams, films and other creative works, or ambiguous titles are dropped before they become candidates (at most 10 terms checked, at most 3 kept). Survivors are measured like any other idea.
- **Must be evergreen.** A trending search is usually a news spike. An idea that came from the feed is rejected unless its 12-month Wikipedia seasonality is at or below `max_seasonality` (1.6).
- **No score points, no confidence.** For every evaluated idea, YieldFlow notes whether it is trending right now (`trending_now` evidence, low confidence). It appears under "Search trends" in the evaluation but adds nothing to the score or confidence, because a one-day snapshot says little about steady demand.
- **First live read (2026-12-19).** 10 trending searches, all sport, TV, weather or people. Three became ideas (Philadelphia Flyers, Mock draft, Winter storm warning) and all three were rejected as not evergreen (busiest month 2.8x to 3.9x the median). "Philadelphia Flyers" also showed that team categories such as "National Hockey League teams" must count as brands, which is now the case.
- **What the feed is not.** It gives no history and no interest for a chosen keyword, so it cannot replace Google Trends Explore or measure seasonality.

**Rejection rules:**
- Fewer than 50 views/day.
- Fewer than 2 sources returned data.
- A restricted topic: medical, legal, financial, gambling, weapons, adult, political or religious.
- The Wikipedia article is a person, brand, company or creative work.
- A disambiguation page, or no matching article.
- An unsupported product type.

## First live run (2026-12-16)

30 real topics researched: 18 qualified, 11 rejected (all under 50 Wikipedia views a day), 1 evaluated below the threshold, 3 sent to production (minimalist living, homeschool planning, do it yourself). Top score: home maintenance, 79.6 (with the scoring of that time; the numbers can't be compared with today's). Two transient source errors (a Wikipedia 429 and an Open Library connection reset) were recorded, not hidden. Full table in `DEVELOPMENT_STATUS.md`.

## Traffic spikes (fixed 2026-12-18)

Views used to be averaged. Some articles get isolated days of thousands of views that don't reflect people's interest: "Home improvement" is read about 80 times on a normal day, but a handful of days between 3,000 and 21,000 pushed its average to 1,289. All view figures are now medians, which ignore such days. Scores recorded before this date are too high for spiky topics. Rejected topics are now also re-measured on each weekly run, and `yieldflow research` re-measures everything.

## Limitations (read these)

- **No source measures purchase intent or sales directly.** The score is not a sales forecast. Only buyer ratings and your own sales say anything about buyers, and until you have some, most ideas are marked "interest only" or "others charge for it".
- **Wikipedia readership undercounts practical how-to demand.** People search the web for "moving house checklist" rather than reading the Wikipedia article. The first live run showed "Relocation (personal)" at about 15 views/day. That's why the floor is 50/day and not the 200/day first assumed. Some genuinely popular topics will be rejected because their Wikipedia article is unpopular or badly matched.
- **The article mapping matters.** Each topic is measured through one Wikipedia article. A poor match understates or overstates interest.
- **Competitor prices and customer dissatisfaction have no permitted automatic source.** Prices come from the dated searches above and from what you type in (`yieldflow observe`, or `yieldflow comps` for one product), otherwise from a labelled fallback. Complaints show as "no data".
- **The Gumroad searches are one day's picture of one marketplace.** They say nothing about Amazon, where the paperbacks go on sale. YieldFlow has no free, permitted way to look there (see the table above), so prices and ratings you happen to see on Amazon are the most useful thing you could type in. It's optional.
- **Open Library counts are a rough proxy.** They count books matching the words, not digital printables. They only give up to 5 points for "room to compete", when no similar products were looked up.
- **Hacker News is tech-centric.** It's shown but earns no points. It needed typo tolerance switched off: in the first live run, "composting" also matched "composing", which inflated the count from 8 to 1,528.
- **Problem statements and audiences are hypotheses.** They come from the curated library, or from a template for related topics, and are labelled as such.
- **Speed.** A full run of about 30 topics takes roughly 10 minutes, because of polite pacing and slow Open Library responses. It runs in the background weekly.
- **Google Trends.** Only the "Trending now" RSS feed is used. In practice most trending searches are people, sport and news, so expect few evergreen ideas from it. Keyword history (the best search-demand source) needs the invitation-only API; if the owner gets alpha access, add an adapter in `research/sources.py`.
