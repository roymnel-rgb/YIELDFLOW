# Development Status

_Last updated: 2026-12-17 (Phase 5 free marketing and the Payhip helper on open PRs; merged: Phase 2d local AI on the laptop, Phase 3 own store with PayPal, Phase 4a market research engine)_

## Summary

YieldFlow now has its own always-on store (`storeworker/`, see `docs/PAYMENTS.md`) on Cloudflare's free plan. It takes PayPal Checkout payments (Orders v2, verified server-side), delivers files through expiring, download-limited links, and records every transaction in a ledger, including refunds and disputes. The laptop publishes products and prices to it automatically and pulls sales reports from it. **It has been tested on Cloudflare's real Workers runtime locally against a mock PayPal, but it has not yet been deployed or run against PayPal's sandbox, because both need the owner's accounts.** Payhip remains a second channel for EU and UK buyers, because it collects their VAT.

The first production pipeline exists. A market research engine (`research/`, see `docs/RESEARCH.md`) discovers problems, collects evidence from 4 permitted free sources, scores each opportunity 0–100 and sends the best into production. **It has been run against the live sources.** The pipeline then turns each brief into a QA-checked printable PDF product (US Letter + A4), a cover and promo images, and a Payhip listing package ready to publish by hand. It also builds a static storefront with Payhip buy buttons.

The local AI runs for real on the owner's laptop: Ollama with **Qwen 3.5 4B** (Apache 2.0), chosen by benchmark (`docs/LOCAL_AI.md`). Real end-to-end runs (brief → real model → PDFs/images → QA → Payhip listing package) passed 7 of 8 times, and the one failure was stopped by QA as designed. **Payhip, PayPal and Cloudflare have still not been exercised.** Nothing is live and no sales have happened.

## Status by capability

Legend: **Built (offline-tested)** = code exists and automated tests cover it, but it has not been exercised against the real service. Per CLAUDE.md, it is not "working" until it has been. **Working** = exercised end-to-end against the real service and covered by tests. Nothing has reached this state yet.

| # | Capability | Status | Where / notes |
|---|---|---|---|
| 1 | Discover genuine demand | **Working (live-tested), limited** | `research/engine.py` `run_research()` with `research/sources.py`: Wikimedia Pageviews, MediaWiki, Open Library and Hacker News (Algolia). Each evidence row keeps its URL, UTC time, observed/estimate label and confidence (`opportunity_evidence`). Live run on 2026-12-16 (see below). Limitation: these are interest and validation proxies, and none measures purchase intent. Google Trends, Reddit, Stack Exchange, Etsy, eBay, Amazon and YouTube are excluded on terms (`sources.REGISTRY`, `docs/RESEARCH.md`). |
| 2 | Identify viable products | **Working (live-tested)** | `research/evaluate.py` `evaluate()`: a transparent 0–100 score from 8 parts, each with points, basis and explanation, plus confidence and rejection rules (insufficient evidence, restricted topics, people/brands/creative works, disambiguation, missing article). Answers to all 13 evaluation questions are labelled observed, estimate or no data. Discovery comes from the curated library (28 problems) and from related-topic expansion. Duplicates are detected by article and word overlap. `advance()` writes briefs for qualified opportunities (evergreen first, weekly cap) when `auto_advance` is on. The dashboard is `research/dashboard.py`, giving `~/yieldflow-data/dashboard.html`. |
| 3 | Competition and pricing | **Built (offline-tested), partial** | `pricing.decide()` applies, in order: owner override, then **real competitor prices** (3 or more, priced at min(lower quartile, 85% of median), rounded down to .49/.99, clamped 2.99–9.99), then owner `default_price`, then a labelled `fallback_price` (3.99). The case used is stored in `price_source`. Competitor prices come only from the owner (`yieldflow comps`, with a 30-second optional step and search links in each listing package), because no free API permits automated collection (Etsy API terms bar extraction and analysis without written permission, and Payhip and Gumroad have no search API). Estimated payout per sale is shown (`pricing.net_after_fees`). |
| 4 | Create products (free local AI) | **Working (local AI part)** | `generator.generate()` → `llm.OllamaClient` with a JSON schema (Ollama structured outputs). Exercised against the real Ollama 0.40.21 + `qwen3.5:4b` on the owner's laptop: 7 of 8 full pipeline runs reached `awaiting_publish` (5/5 in scripted runs, 2/3 in `tests/test_ollama_integration.py`; the failed one stopped at `qa_failed`). About 2 minutes per product on CPU. Covered by `tests/test_ollama_integration.py` (run with `YIELDFLOW_OLLAMA_IT=1`). Rendering in `render/pdf.py` and `render/images.py`. One product type: `printable_checklist`. |
| 4b | Local AI infrastructure | **Working, with one owner step pending** | Ollama answers on 127.0.0.1 only and starts at boot (currently the snap copy). `llm.py`: timeouts, retries with backoff, wait-for-server, model check and auto-download, cloud-model and remote-host refusal, thinking disabled, per-task settings (`TASK_PROFILES`). Pipeline pauses the run (no attempt used) when Ollama is down (`LLMUnavailable`). Commands `yieldflow llm-check` and `llm-bench` (`bench.py`). Unit tests: `tests/test_llm.py` (14). **Pending owner:** `sudo ./deploy/setup-local-ai.sh` to remove the crash-looping duplicate Ollama service, move to the official install, set `OLLAMA_NO_CLOUD` and install the NVIDIA driver (SETUP_CHECKLIST item 2b). GPU acceleration is **not working yet** (no NVIDIA driver; measured 0 MB in GPU memory). |
| 4c | AI analysis tasks | **Built, real-model benchmarked, not wired into the pipeline** | `ai_tasks.py`: `analyse_demand`, `evaluate_opportunity`, `explain_price`, `ad_copy`. Every number in an answer must appear in the input (`check_grounded`); otherwise re-asked once, then rejected (`GroundingError`). The model never sets prices. |
| 5 | Quality assurance | **Built (offline-tested)** | `qa.run()`. Checks for placeholders, unsupported claims (guarantees, statistics, "proven", earnings), duplicates, enough items, unique title, evidence, price, PDF validity and page count, and image sizes. Products that fail stop at `qa_failed`. |
| 6 | Publish to storefront | **Built (runtime-tested locally)**: own store automatic; Payhip by a browser helper on the owner's laptop | Own store: `store.push_product()` / `sync_products()` upload PDFs (only when changed) and title/price through the admin API (`storeworker/index.js admin()`). `yieldflow store publish`, or automatically when `[site] auto_publish = true`, which defaults to off because publishing is outward-facing. Payhip: `publishing/payhip.py` builds `listing-queue/<id>/` for a manual publish, then `yieldflow mark-published`. Payhip's API covers only coupons and licence keys (re-checked 2026-12-16). Payhip upload helper (owner request, 2026-12-17): `publishing/payhip_browser.py` `upload_queue()` (`yieldflow payhip upload [--auto]`) fills Payhip's add-product form in a visible browser the owner signed into himself, then records the link through `mark_published()`. **Tested only against a stand-in Payhip site** (`tests/test_payhip_helper.py`). Payhip's real page labels in `payhip_selectors.toml` still need confirming on the owner's account. |
| 6b | YieldFlow website | **Built (runtime-tested locally)** | `storefront.build()` renders PayPal buttons (official JS SDK, public client ID only) for store products and `payhip.js` buttons for Payhip products. It also renders `recover.html`, and a "Test store" banner in sandbox. `store_setup.setup()` creates the D1 database, KV namespace, Pages project, schema, PayPal webhook and encrypted secrets with wrangler, then `store_setup.deploy()`. `_routes.json` keeps static pages off the request quota. **Not yet deployed.** |
| 7 | Free organic marketing | **Built, offline-tested; off by default** | SEO tags, JSON-LD, sitemap and robots.txt on the own store (`storefront._seo_head`, `build`). Bluesky posting through the official API with the account self-labelled `bot` (`marketing/bluesky.py`, `marketing.run_marketing`, `yieldflow marketing preview|post`), rate-limited, pause-aware, never promotes a sandbox store. Tested against a fake Bluesky server only; needs the owner's account to run for real. Pinterest deferred (Standard access review). See `docs/MARKETING.md`. |
| 8 | Payments (PayPal) | **Built (runtime-tested locally, mock PayPal)** | `storeworker/index.js` `createOrder()` / `captureOrder()` with `paypal.js` (Orders v2, OAuth client credentials). The price comes from D1, never the browser. A claim secret binds the capture to the buyer's checkout, and capture is idempotent (`PayPal-Request-Id`, `ORDER_ALREADY_CAPTURED`). Amount, currency and product are verified, and mismatches are held for review. EU/UK buyers are routed to Payhip before capture. Sandbox by default. Live needs `mode = "live"` and `go_live = true`. **Not yet run against PayPal's sandbox** (needs the owner's app credentials). Payhip sales still pay out through Payhip. |
| 9 | Automatic delivery | **Built (runtime-tested locally)** | `issueGrant()` / `downloadFile()`: 256-bit tokens with only their hash stored, a 7-day expiry, a 10-download limit and an atomic counter. Files come from KV through the worker only. Links are revoked on refund, reversal, denial or dispute. `/api/recover` re-issues a link from the order ID plus PayPal email, with a 10-try limit. Payhip delivers its own sales. No receipt email (see limitations). |
| 10 | Sales and profit monitoring | **Built (runtime-tested locally)** | Ledger in D1 (`sales`, `sale_events`, `webhook_events`) fed by capture, PayPal webhooks (postback-verified, de-duplicated) and Payhip webhooks (`paid`/`refunded`, signature-checked). `store.sync_sales()` copies it to the laptop without buyer emails. `yieldflow sales` reports gross, PayPal's actual fees, refunds, net, per product, and disputes or mismatches needing attention. Sandbox rows are never counted as earnings. Profit per product excludes production cost, which is effectively zero (local AI). |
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
- Store: PayPal secret, webhook ID, admin token and Payhip key are stored as Cloudflare encrypted secrets and in `secrets.toml` only. `tests/test_store.py` asserts they appear in no generated file. Admin API needs a bearer token (constant-time compare). There's no CORS, so other sites can't call the API from a browser. Full list in `docs/PAYMENTS.md`, "Security measures".
- Payhip's webhook `signature` is SHA-256 of the API key and does not sign the payload. Forged Payhip events could add false Payhip sale records, but can't unlock downloads. Reconcile Payhip figures against Payhip's dashboard.

## Known gaps and risks

1. **Research found nothing to make.** The first real research run (2026-12-16 14:38 UTC) measured 8 seed topics; the busiest averaged 81 Wikipedia views/day, below `min_daily_views` = 200, so no briefs were written and the pipeline is idle until next week's run. The threshold or seed list needs tuning (separate task).
1b. Real-model QA pass rate is 7 of 8 runs so far; the failed run's exact QA check was not captured. Monitor `yieldflow list` for `qa_failed`.
1c. The laptop has 16 GB RAM, no swap, and about 7 GB used by the desktop. Models over ~5 GB left under 1 GB free in testing, so keep to 4B-class models.
2. Only one product type, `printable_checklist`.
3. The PDF accent colour is fixed, while cover colours vary by product. This is cosmetic.
4. The systemd *user* timer runs only while Roy is logged in.
5. Taxes outside EU/UK VAT remain the owner's responsibility (`SETUP_CHECKLIST.md` item 4). EU/UK buyers are routed to Payhip by PayPal account country, which won't always match where they live.
6. Store not yet deployed, and not yet run against PayPal's sandbox. PayPal buttons have not been clicked in a real browser. `_worker.js` as a folder and `_routes.json` have been confirmed only on Cloudflare's local runtime.
7. No receipt email from the own store. There's no free sending option on this stack, so buyers rely on the on-screen link, PayPal's receipt and `/recover.html`.
8. Free quotas cap the store. Abuse could exhaust a day's D1 writes, and the store would then fail until 00:00 UTC rather than pay.

## Tests

Store: `node --test tests/store/*.test.mjs` runs 20 worker tests. `pytest tests/test_store.py` runs 10 laptop-side tests. `YIELDFLOW_E2E=1 pytest tests/test_store_e2e.py` runs the end-to-end test on the real Workers runtime with a mock PayPal: publish, buy, download, refund webhook, sales sync. It passed on 2026-12-16 and runs in CI (`store` job). Test data in these is labelled TEST FIXTURE.

`pytest -q`: all non-opt-in tests pass (count in CI), plus opt-in suites: 4 live-source (`YIELDFLOW_LIVE_TESTS=1`), 1 runtime end-to-end (`YIELDFLOW_E2E=1`) and 8 real-Ollama integration tests that run on the laptop (`YIELDFLOW_OLLAMA_IT=1`; 8 of 8 passed there on 2026-12-16). All 4 live-source tests passed on 2026-12-16. The suite covers the research engine (pageview maths, seasonality, qualification with traceable evidence, each rejection rule, insufficient sources, evergreen ranking and weekly cap, duplicate detection, related-topic expansion, auto-advance off, schedule and pause, dashboard with no demo data, source registry, HTTP retry, Hacker News typo-tolerance fix), pricing (price points, undercutting, floor, precedence, override persistence, live price untouched, listing refresh), `set-price`, a full run to the listing package, mark-published plus the storefront button, pause blocking all work, resume after interruption without regenerating, stop signal handling, retry and then fail, QA blocking unsupported claims, generator retry, brief validation, the non-local LLM refusal, and the single-instance lock. CI runs the tests in `.github/workflows/tests.yml` (Python 3.10 and 3.12, plus the `store` job on Node 22).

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

- 2026-12-17, Phase 5: free organic marketing. Bluesky auto-posting (official AT Protocol API, app password, `bot` self-label, 1 post a day, owner switch `[marketing] enabled`, off by default) and SEO for the own store (canonical, Open Graph, Product JSON-LD, sitemap, robots.txt; test stores stay unindexed). 7 tests in `tests/test_marketing.py`.
- 2026-12-17: Payhip upload helper (Playwright, owner's laptop only). The merged docs now cover Phase 2d (local AI), Phase 3 (own store) and Phase 4a (research).
- 2026-12-16, Phase 3: own store on Cloudflare's free plan (`storeworker/`: PayPal Orders v2 checkout, verified webhooks, secure downloads, refunds and disputes, D1 ledger), with laptop-side publishing, price sync, sales report and one-command setup (`store.py`, `store_setup.py`, `yieldflow store`, `yieldflow sales`). Payhip is kept for EU/UK buyers. The investigation and its sources are in `docs/PAYMENTS.md`.
- 2026-12-16, Phase 4a: market research engine (`research/engine.py`, `sources.py`, `evaluate.py`, `dashboard.py`, `http.py`) replaces the Wikipedia-only `research/runner.py`. Two fixes came from the live run: the demand floor dropped from 200 to 50 views/day, and Hacker News typo tolerance is now off.
- 2026-12-16, Phase 2d: local AI infrastructure. Inspected the laptop (i7-1255U, 16 GB, MX550 2 GB on nouveau). Found two Ollama installs clashing; wrote `deploy/setup-local-ai.sh` for the owner. Benchmarked qwen2.5:7b, qwen3.5:4b, qwen3.5:9b, gemma4:e4b on real tasks and switched the default to qwen3.5:4b (owner's `config.toml` updated, backup kept as `config.toml.bak-20261216`). Resilient Ollama client, cloud-model block, schema-constrained generation, grounded analysis tasks, `llm-check`/`llm-bench`, real integration tests. Installed YieldFlow venv updated on the laptop.

- 2026-12-16, Phase 2c: per the owner, prices are set automatically below real competitor prices when known, otherwise from a labelled default. Research now prefers evergreen topics, using 12 months of page views. Added the `comps` and `reprice` commands. `set-price` is now optional.
- 2026-12-16, Phase 2b: per the owner, Payhip and PayPal only, with no Stripe. Added automatic research (`research/`), the `set-price` and `research` commands, Ollama model auto-download in the installer, and a weekly product cap. Made the website optional. Rewrote `SETUP_CHECKLIST.md` in plain English.
- 2026-12-16, Phase 2: switched the plan to Payhip Free Forever per the owner's decisions. Built the pipeline (`src/yieldflow/`), tests, laptop installer, CI, `SETUP_CHECKLIST.md` and the licence register.
- 2026-12-16, Phase 1: audit found no application code. Created the four project documents.
