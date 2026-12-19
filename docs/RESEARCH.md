# Market research and opportunity discovery

_Last updated: 2026-12-16. Code: `src/yieldflow/research/`._

## What it does

About once a week, and never while YieldFlow is paused, the engine:

1. **Discovers** candidate problems. They come from a curated library of practical problems people try to solve (`research/seeds.toml`, 28 topics, extendable in `~/yieldflow-data/seeds.toml`). They also come from related topics of the strongest opportunities, found with Wikipedia's "more like this" search. A candidate is only a hypothesis until the evidence says otherwise.
2. **Deduplicates.** Candidates are matched by resolved Wikipedia article, and by word overlap with existing opportunities (Jaccard ≥ 0.6).
3. **Collects evidence** from the permitted sources below. Each item stores its source URL, retrieval time (UTC), whether it is **observed** or an **estimate**, and a confidence level (`opportunity_evidence` table).
4. **Evaluates** each opportunity against the 13 questions the owner asked. Each answer is labelled observed, estimate or no data. The engine then gives a transparent score from 0 to 100.
5. **Rejects** opportunities on insufficient evidence, restricted topics or copyright/trademark risk.
6. **Advances** qualifying opportunities into production when `auto_advance` is on. That means a score of at least 60 with medium or high confidence. Evergreen topics go first, then the highest score, up to `max_new_products_per_week`.

Commands: `yieldflow research` (run now), `yieldflow research --check-sources`, `yieldflow opportunities`, and `yieldflow dashboard --open`. Scheduled runs happen inside `yieldflow run`, which the systemd timer triggers.

## Data sources: what was checked and what is used

Terms were checked on 2026-12-16. The same table appears in the dashboard (`sources.REGISTRY`).

| Source | Used | Why |
|---|---|---|
| Wikimedia Pageviews API | ✅ | Free, no key, CC0 data. Measures public interest, momentum and 12-month seasonality. |
| MediaWiki Action API | ✅ | Free. Used for related-topic discovery and for categories that reveal people, brands and creative works. |
| Open Library Search API | ✅ | Free and low volume, with an identifying User-Agent. Gives the count of existing books, used for market validation and competition. |
| Hacker News Search (Algolia) | ✅ | Free. Counts forum discussion of a topic in story titles. Tech-leaning, so it carries low weight. |
| Google Trends | ❌ | The official API is an invitation-only alpha, and unofficial scrapers (pytrends) aren't permitted. The owner can apply. |
| Reddit Data API | ❌ | The free tier is non-commercial only. |
| Stack Exchange API | ❌ | Stack Overflow routes commercial use of community data to paid licensing (2024). |
| Etsy Open API | ❌ | Bars automated extraction or analysis of listing data without written permission. |
| eBay Browse API | ❌ | Bars price modelling and aggregate statistics without permission. |
| Amazon reviews | ❌ | There is no free review API, and scraping is prohibited. |
| YouTube Data API | ❌ | Needs an owner key. Its policies restrict storing data and deriving metrics. |
| Payhip / Gumroad | ❌ | No search or listing API. |

## Scoring (0–100)

| Part | Max | Basis | How |
|---|---|---|---|
| Demand | 30 | observed | Typical (median) Wikipedia human views per day over the last 60 days, log scale (10/day = 0, 5,000/day = 30) |
| Momentum | 10 | observed | Typical day in the last 60 days vs the previous 60 |
| Evergreen | 15 | observed | Typical day in the busiest 30-day block divided by the median block over 360 days. A ratio of 1.6 or less is evergreen and scores full points |
| Market validation | 15 | estimate (from an observed count) | Existing books suggest people pay for this information |
| Room to compete | 10 | estimate (from an observed count) | Over 2,000 books counts as crowded |
| Forum discussion | 5 | observed | Hacker News titles in the last 12 months |
| Feasibility | 10 | estimate | Product-type profile (printable checklist = low complexity) |
| Low support burden | 5 | estimate | Product-type profile |

**Confidence:** high when 3 independent sources returned data, medium with 2, low with 1.

**Rejection rules:**
- Fewer than 50 views/day.
- Fewer than 2 sources returned data.
- A restricted topic: medical, legal, financial, gambling, weapons, adult, political or religious.
- The Wikipedia article is a person, brand, company or creative work.
- A disambiguation page, or no matching article.
- An unsupported product type.

## First live run (2026-12-16)

30 real topics researched: 18 qualified, 11 rejected (all under 50 Wikipedia views a day), 1 evaluated below the threshold, 3 sent to production (minimalist living, homeschool planning, do it yourself). Top score: home maintenance, 79.6. Two transient source errors (a Wikipedia 429 and an Open Library connection reset) were recorded, not hidden. Full table in `DEVELOPMENT_STATUS.md`.

## Traffic spikes (fixed 2026-12-18)

Views used to be averaged. Some articles get isolated days of thousands of views that don't reflect people's interest: "Home improvement" is read about 80 times on a normal day, but a handful of days between 3,000 and 21,000 pushed its average to 1,289. All view figures are now medians, which ignore such days. Scores recorded before this date are too high for spiky topics. Rejected topics are now also re-measured on each weekly run, and `yieldflow research` re-measures everything.

## Limitations (read these)

- **No source measures purchase intent or sales directly.** The score ranks *public interest and validation signals*. It is not a sales forecast. Real sales (roadmap Phase 6) must override it.
- **Wikipedia readership undercounts practical how-to demand.** People search the web for "moving house checklist" rather than reading the Wikipedia article. The first live run showed "Relocation (personal)" at about 15 views/day. That's why the floor is 50/day and not the 200/day first assumed. Some genuinely popular topics will be rejected because their Wikipedia article is unpopular or badly matched.
- **The article mapping matters.** Each topic is measured through one Wikipedia article. A poor match understates or overstates interest.
- **Competitor pricing and customer dissatisfaction have no permitted automatic source.** They show as "no data". Pricing uses owner-entered competitor prices (`yieldflow comps`) or a labelled fallback.
- **Open Library counts are a rough proxy.** They count books matching the words, not digital printables.
- **Hacker News is tech-centric.** It's weighted at 5 points. It needed typo tolerance switched off: in the first live run, "composting" also matched "composing", which inflated the count from 8 to 1,528.
- **Problem statements and audiences are hypotheses.** They come from the curated library, or from a template for related topics, and are labelled as such.
- **Speed.** A full run of about 30 topics takes roughly 10 minutes, because of polite pacing and slow Open Library responses. It runs in the background weekly.
- **Google Trends** would be the best search-demand source. If the owner gets alpha access, add an adapter in `research/sources.py`.
