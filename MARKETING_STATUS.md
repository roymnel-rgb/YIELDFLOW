# Marketing status

> **Older report.** It describes 2026-12-21. Since 2026-12-28 nothing depends on social media, and you don't have to post anything. How products get found now: [docs/DISCOVERY.md](docs/DISCOVERY.md).

_Checked 2026-12-21. "Prepared" material is not counted as published; an uploaded product is not counted as marketed. Every publication, promotion and sale needs a public URL or a platform record._

## Summary

| Measure | Value | Source |
|---|---|---|
| Promotions published | **0** | `marketing_posts` (0 rows), `scheduled_posts` (0 rows), `promotions` (new, 0 rows) |
| Verified promotional URLs | **0** | same |
| Traffic generated | **unavailable** (nothing live to visit) | Gumroad analytics needs a published product; own store has no analytics |
| Conversion rate | **unavailable** | no visits measured |
| Genuine sales | **0** | `sales` (only a sandbox row), `marketplace_sales` (0 rows), Gumroad balance $0 |
| Net revenue | **$0.00** | same |

## Per-product audit

| | Family Camping Trip Prep Checklist | Home Maintenance Planner: Monthly, Seasonal & Yearly Tasks | Daily and Weekly Time Management Planner Checklist |
|---|---|---|---|
| Target customer (brief) | Families and beginners going tent camping | Homeowners and long-term renters | Busy professionals and students |
| Problem solved | Forgetting gear and safety steps before a trip | Small home problems growing into costly repairs | Overloaded weeks, no planning routine |
| Evidence of demand | Wikipedia "Camping" median 796 human views/day (60 days) | "Home improvement" median 86/day | "Time management" median 274/day |
| Demand caveat | Interest proxy, not purchase intent | Lowest of the three; was overstated (mean 1,289) before medians | Proxy only |
| Competitor products (Gumroad search, 2026-12-21) | "Camping Planner for Glamping" $7 PWYW; "First Successful Camping Trip Bundle" $27; several free packing lists | "Well-Led Home Binder" $37; "Money Pit Prevention Kit" $37; "Preparedness Workbook" free | Mostly $17–39 systems/courses; no close $3–5 planner match |
| Competitive price | $3.99 (fallback) is below every paid comparable found; free lists remain the main competition | $3.99 far below binders | $3.99 far below comparables |
| Quality | QA passed; 13 hand fixes across camping/home on 2026-12-19; needs owner read-through | same | QA passed |
| Title | Good, specific | Good, specific | Long; "Planner Checklist" is repetitive |
| Description | Generic AI tone, no page count or "what's inside" detail | Mentions renters and seasons | Clear 5-section list |
| Search keywords (tags) | 8 tags, Gumroad allows 10 (2–20 chars each; "beginner camping tips" fits) | 8 tags | 8 tags |
| Product images | Cover 1600×1200, Pinterest 1000×1500, square 1080 | same | same |
| Public listing URL | Own store **test mode** only | none | none |
| Marketing channels used | none | none | none |
| Published promotional content | none | none | none |
| Verified promotional URLs | none | none | none |
| Traffic | unavailable | unavailable | unavailable |
| Conversion rate | unavailable | unavailable | unavailable |
| Actual sales | 0 (1 sandbox test, not counted) | 0 | 0 |
| Net revenue | $0.00 | $0.00 | $0.00 |

Recommended listing improvements before publishing (applied to Gumroad listings when created): add "What's inside" (section names, item count, page count, file formats: PDF Letter/A4, Word, Excel, CSV), a short "who it's for", and use all 10 tags.

## Channel assessment (Phase 4, checked 2026-12-21)

| Channel | Fit for these products | Can YieldFlow post itself? | Decision |
|---|---|---|---|
| **Pinterest** | Best: printables, checklists, home and camping planning are core Pinterest searches | No: API pins are private until Standard access, which needs an approved app and a demo video ([access tiers](https://developers.pinterest.com/docs/key-concepts/access-tiers/)) | **Manual queue now** (pin image + title + description + UTM link). Owner may apply for Standard access later (free). |
| **Google organic** | Medium, slow | Gumroad pages are public and indexable; own store is `noindex` in test mode | Automatic once listed on Gumroad |
| **Gumroad Discover** | Good later | Automatic, but only after $100 genuine sales + ~3-week review | Not a first-sale channel |
| **Bluesky** | Low audience, but free and allowed | Yes, official API, account labelled `bot`, posts only | Owner switch; now promotes Gumroad links |
| **Facebook** (own profile/Page) | Good for home and family camping | Page posting needs Meta app review; Groups API removed in 2024 | Manual queue |
| **LinkedIn** | Time-management planner only | Possible via free Share API, not built | Manual queue (professional audiences only) |
| **Reddit** | Only where community rules allow self-promotion | No: Data API excludes commercial use without agreement | Manual, value-first, disclosure required |
| **Instagram** | Medium | Needs Meta app review; Metricool CSV covers it if the owner uses Metricool | Via Metricool CSV (owner switch) |
| **YouTube Shorts / TikTok** | Medium (flip-through videos work for printables) | Would need product videos, which YieldFlow can't make yet | Not prepared; possible next step with ffmpeg (free) |
| **Email** | High once there are buyers | Gumroad lets buyers follow the creator; emails are drafted, sent by owner | After first buyers |
| **Paid ads** | — | — | **Never** (owner rule) |

## How to use the new promotion queue

1. Once a product is live on Gumroad or Payhip, YieldFlow prepares one post per suitable channel every hour (`yieldflow promotions`). Each has a sheet in `~/yieldflow-data/promotions/<product>/POST-ON-<CHANNEL>.md` with the text, the picture and a tracked link.
2. Post it yourself, then record the post's public address: `yieldflow promoted <#> <address>` (or `--skip`).
3. YieldFlow checks the address answers; sites that refuse automated checks stay "published (owner-reported)", never "verified".
4. See results in Gumroad → Analytics → Referrers and Links, and in `yieldflow funnel` / `yieldflow phone`.

Rules built in: copy comes only from the product's QA-checked text, no invented claims, prices, reviews, scarcity or urgency; one post per product per channel; Reddit/Facebook-group posting only where community rules allow, with disclosure.
