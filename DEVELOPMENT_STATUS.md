# Development Status

_Last updated: 2026-12-16 (Phase 4a: market research and opportunity discovery engine)_

## Summary

The first production pipeline exists. A market research engine (`research/`, see `docs/RESEARCH.md`) discovers problems, collects evidence from 4 permitted free sources, scores each opportunity 0–100 and sends the best into production. **It has been run against the live sources.** The pipeline then turns each brief into a QA-checked printable PDF product (US Letter + A4), a cover and promo images, and a Payhip listing package ready to publish by hand. It also builds a static storefront with Payhip buy buttons.

All of this is tested with a fake LLM. **It has not yet been run against a real Ollama model, Payhip or Cloudflare.** Nothing is live and no sales have happened.

## Status by capability

Legend: **Built (offline-tested)** = code exists and automated tests cover it, but it has not been exercised against the real service. Per CLAUDE.md, it is not "working" until it has been. **Working** = exercised end-to-end against the real service and covered by tests. Nothing has reached this state yet.

| # | Capability | Status | Where / notes |
|---|---|---|---|
| 1 | Discover genuine demand | **Working (live-tested), limited** | `research/engine.py` `run_research()` with `research/sources.py`: Wikimedia Pageviews, MediaWiki, Open Library and Hacker News (Algolia). Each evidence row keeps its URL, UTC time, observed/estimate label and confidence (`opportunity_evidence`). Live run on 2026-12-16 (see below). Limitation: these are interest and validation proxies, and none measures purchase intent. Google Trends, Reddit, Stack Exchange, Etsy, eBay, Amazon and YouTube are excluded on terms (`sources.REGISTRY`, `docs/RESEARCH.md`). |
| 2 | Identify viable products | **Working (live-tested)** | `research/evaluate.py` `evaluate()`: a transparent 0–100 score from 8 parts, each with points, basis and explanation, plus confidence and rejection rules (insufficient evidence, restricted topics, people/brands/creative works, disambiguation, missing article). Answers to all 13 evaluation questions are labelled observed, estimate or no data. Discovery comes from the curated library (28 problems) and from related-topic expansion. Duplicates are detected by article and word overlap. `advance()` writes briefs for qualified opportunities (evergreen first, weekly cap) when `auto_advance` is on. The dashboard is `research/dashboard.py`, giving `~/yieldflow-data/dashboard.html`. |
| 3 | Competition and pricing | **Built (offline-tested), partial** | `pricing.decide()` applies, in order: owner override, then **real competitor prices** (3 or more, priced at min(lower quartile, 85% of median), rounded down to .49/.99, clamped 2.99–9.99), then owner `default_price`, then a labelled `fallback_price` (3.99). The case used is stored in `price_source`. Competitor prices come only from the owner (`yieldflow comps`, with a 30-second optional step and search links in each listing package), because no free API permits automated collection (Etsy API terms bar extraction and analysis without written permission, and Payhip and Gumroad have no search API). Estimated payout per sale is shown (`pricing.net_after_fees`). |
| 4 | Create products (free local AI) | **Built (offline-tested)** | `generator.generate()` → `llm.OllamaClient` (local only; remote hosts refused). Rendering in `render/pdf.py` (`render_checklist`) and `render/images.py`. One product type for now: `printable_checklist`. **Not yet run on a real model.** |
| 5 | Quality assurance | **Built (offline-tested)** | `qa.run()`. Checks for placeholders, unsupported claims (guarantees, statistics, "proven", earnings), duplicates, enough items, unique title, evidence, price, PDF validity and page count, and image sizes. Products that fail stop at `qa_failed`. |
| 6 | Publish to storefront | **Partial by design** | `publishing/payhip.py` `PayhipManualPublisher.prepare()` builds `listing-queue/<id>/` with files, images, `listing.json` and step-by-step `PUBLISH-ON-PAYHIP.md`. The owner publishes on Payhip, then runs `yieldflow mark-published`. Payhip has no product-creation API. |
| 6b | YieldFlow website (optional) | **Built (offline-tested)** | Not needed to sell, because Payhip's own store page works. `storefront.build()` lists only published products, with official `payhip.js` buy buttons. `deploy.deploy()` pushes to Cloudflare Pages through wrangler, only when the site changed. **Not yet deployed.** |
| 7 | Free organic marketing | **Content only** | Promo text (short post, pin title/description) and images (1080² square, 1000×1500 pin) are generated per product. Nothing is posted (Phase 5). |
| 8 | Payments (PayPal) | **Delegated to Payhip** | Payhip checkout pays out to the owner's PayPal Business account. There is no PayPal code in YieldFlow. Needs owner setup. |
| 9 | Automatic delivery | **Delegated to Payhip** | Payhip delivers files after payment and works while the laptop is off. |
| 10 | Sales and profit monitoring | Not started | Phase 3: Payhip `paid`/`refunded` webhooks → Cloudflare Pages Function → laptop sync. |
| 11 | Improve/replace underperformers | Not started | Needs real sales data (Phase 6). |
| 12 | Learn from performance | Not started | Needs real sales data (Phase 6). |
| 13 | Pause/resume safely | **Built (offline-tested)** | `control.pause/resume`, checked before every stage in `pipeline.run_once()`. Each stage commits atomically (SQLite WAL, `synchronous=FULL`, atomic file renames). SIGTERM on shutdown stops between stages (`StopRequested`), and interrupted work resumes on the next run. There is a single-instance lock (`single_instance`) and a systemd timer in `deploy/systemd/`. |

## Simulated or placeholder functionality

- `tests/conftest.py` `FakeLLM` and `GOOD_CONTENT` are **test data only**. Runtime code never imports them.
- `examples/briefs/example-brief.toml` has deliberate `REPLACE` markers, which the parser refuses.
- No runtime code contains invented demand, sales or revenue figures.

## Security

- The repository is public. `.gitignore` excludes `.env`, `secrets.toml` and runtime data. Secrets are read only from `~/yieldflow-data/secrets.toml`, which `config.init_home()` creates with mode 600.
- `OllamaClient` refuses non-local hosts, so it can't be pointed at a paid or remote API.
- `mark_published` accepts only `https://payhip.com/b/<key>` links, and storefront output is HTML-escaped.
- Open item for Phase 3: Payhip's webhook `signature` is documented as the SHA-256 of the API key. It does not sign the payload, so the endpoint also needs a secret URL path and has to reconcile against Payhip records.

## Known gaps and risks

1. No real model run yet. Quality and speed on the laptop are unknown until the owner runs `ollama pull qwen2.5:7b-instruct` and `yieldflow run`.
2. Only one product type, `printable_checklist`.
3. The PDF accent colour is fixed, while cover colours vary by product. This is cosmetic.
4. The systemd *user* timer runs only while Roy is logged in.
5. Taxes outside EU/UK VAT remain the owner's responsibility (`SETUP_CHECKLIST.md` item 4).

## Tests

`pytest -q`: 40 tests pass, and 4 live-source tests are opt-in (`YIELDFLOW_LIVE_TESTS=1`; all 4 passed on 2026-12-16). They cover the research engine (pageview maths, seasonality, qualification with traceable evidence, each rejection rule, insufficient sources, evergreen ranking and weekly cap, duplicate detection, related-topic expansion, auto-advance off, schedule and pause, dashboard with no demo data, source registry, HTTP retry, Hacker News typo-tolerance fix), pricing (price points, undercutting, floor, precedence, override persistence, live price untouched, listing refresh), `set-price`, a full run to the listing package, mark-published plus the storefront button, pause blocking all work, resume after interruption without regenerating, stop signal handling, retry and then fail, QA blocking unsupported claims, generator retry, brief validation, the non-local LLM refusal, and the single-instance lock. CI runs the tests in `.github/workflows/tests.yml` (Python 3.10 and 3.12).

## Live research run (2026-12-16, real data)

Ran against all 28 curated problems plus related-topic expansion, in a scratch data folder. Summary is in `docs/RESEARCH.md`.

Result: **30 topics researched, 18 qualified, 11 rejected, 1 left as "evaluated", 3 sent to the production queue** (about 10 minutes; cap raised to 30 for this run only).

| Score | Status | Topic |
|---|---|---|
| 79.6 | qualified | Home maintenance checklist |
| 76.4 | queued | Minimalist living starter checklist |
| 75.7 | queued | Homeschool weekly planning checklist |
| 75.4 | queued | Do it yourself checklist (found by related-topic expansion from home maintenance) |
| 74.7 | qualified | Housekeeping routine checklist |
| 73.6 | qualified | Time management checklist |
| 73.3 | qualified | Composting checklist (162 views/day, momentum 0.96, seasonality 1.42, 3,031 Open Library books) |
| 73.2 | qualified | Emergency kit checklist |
| 71.8 | qualified | Camping checklist |
| 70.2 – 61.1 | qualified | Hiking day trip, public speaking, road trip, event planning, job interview, volunteering, goal setting, study skills, dog training |
| 52.0 | evaluated | Gardening (below the 60 threshold) |

Rejected, all because their mapped Wikipedia article gets fewer than 50 views a day: babysitter, new pet, home repair, meal prep, backpacking, wedding planning, moving house, house sitting, home viewing, spring cleaning, decluttering. Rejected items keep their raw score for transparency, but their status is what counts.

Two source errors were recorded on the opportunity and shown on the dashboard rather than hidden: an HTTP 429 from en.wikipedia.org (wedding planning) and a connection reset from openlibrary.org (decluttering, which is why it has medium confidence). Both survived three retries. They are retried on the next scheduled run.

Only Wikipedia, Open Library and Hacker News numbers were used. Nothing in this table is estimated except the feasibility and support factors, which are labelled as estimates in the dashboard.

## Change log

- 2026-12-16, Phase 4a: market research engine (`research/engine.py`, `sources.py`, `evaluate.py`, `dashboard.py`, `http.py`) replaces the Wikipedia-only `research/runner.py`. Two fixes came from the live run: the demand floor dropped from 200 to 50 views/day, and Hacker News typo tolerance is now off.
- 2026-12-16, Phase 2c: per the owner, prices are set automatically below real competitor prices when known, otherwise from a labelled default. Research now prefers evergreen topics, using 12 months of page views. Added the `comps` and `reprice` commands. `set-price` is now optional.
- 2026-12-16, Phase 2b: per the owner, Payhip and PayPal only, with no Stripe. Added automatic research (`research/`), the `set-price` and `research` commands, Ollama model auto-download in the installer, and a weekly product cap. Made the website optional. Rewrote `SETUP_CHECKLIST.md` in plain English.
- 2026-12-16, Phase 2: switched the plan to Payhip Free Forever per the owner's decisions. Built the pipeline (`src/yieldflow/`), tests, laptop installer, CI, `SETUP_CHECKLIST.md` and the licence register.
- 2026-12-16, Phase 1: audit found no application code. Created the four project documents.
