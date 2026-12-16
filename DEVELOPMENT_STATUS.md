# Development Status

_Last updated: 2026-12-16 (Phase 2d: local AI infrastructure on the owner's laptop)_

## Summary

The first production pipeline exists. Automatic research measures real Wikipedia page views for candidate topics and writes evidence-backed briefs. The pipeline then turns each brief into a QA-checked printable PDF product (US Letter + A4), a cover and promo images, and a Payhip listing package ready to publish by hand. It also builds a static storefront with Payhip buy buttons.

The local AI now runs for real on the owner's laptop: Ollama with **Qwen 3.5 4B** (Apache 2.0), chosen by benchmark (`docs/LOCAL_AI.md`). Real end-to-end runs (brief → real model → PDFs/images → QA → Payhip listing package) passed 7 of 8 times; the one failure was stopped by QA as designed. **Payhip and Cloudflare have still not been exercised.** Nothing is live and no sales have happened.

## Status by capability

Legend: **Built (offline-tested)** = code exists and automated tests cover it, but it has not been exercised against the real service. Per CLAUDE.md, it is not "working" until it has been. **Working** = exercised end-to-end against the real service and covered by tests. Nothing has reached this state yet.

| # | Capability | Status | Where / notes |
|---|---|---|---|
| 1 | Discover genuine demand | **Built (offline-tested)** | `research/wikipedia.py` `fetch_stats()` (Wikimedia Pageviews API, free, CC0) measures 60-day average human views against the previous 60 days. Every measurement is stored in `signals`. Owner briefs are still accepted. `briefs.parse()` requires evidence. This is a *proxy* for interest, not proof of purchase intent. Not yet run against the live API. |
| 2 | Identify viable products | **Built (offline-tested), basic** | `research/runner.py` `run_research()`: seed topics (`research/seeds.toml`, extendable via `~/yieldflow-data/seeds.toml`) qualify when 60-day views reach `min_daily_views` (default 200). **Evergreen first**: `PageviewStats.seasonality` (busiest 30-day block divided by the median block over 360 days of real data) at or below `max_seasonality` (1.6) ranks ahead of seasonal topics, then by traffic. Capped at `max_new_products_per_week` (3), at most every 7 days. |
| 3 | Competition and pricing | **Built (offline-tested), partial** | `pricing.decide()` applies, in order: owner override, then **real competitor prices** (3 or more, priced at min(lower quartile, 85% of median), rounded down to .49/.99, clamped 2.99–9.99), then owner `default_price`, then a labelled `fallback_price` (3.99). The case used is stored in `price_source`. Competitor prices come only from the owner (`yieldflow comps`, with a 30-second optional step and search links in each listing package), because no free API permits automated collection (Etsy API terms bar extraction and analysis without written permission, and Payhip and Gumroad have no search API). Estimated payout per sale is shown (`pricing.net_after_fees`). |
| 4 | Create products (free local AI) | **Working (local AI part)** | `generator.generate()` → `llm.OllamaClient` with a JSON schema (Ollama structured outputs). Exercised against the real Ollama 0.40.21 + `qwen3.5:4b` on the owner's laptop: 7 of 8 full pipeline runs reached `awaiting_publish` (5/5 in scripted runs, 2/3 in `tests/test_ollama_integration.py`; the failed one stopped at `qa_failed`). About 2 minutes per product on CPU. Covered by `tests/test_ollama_integration.py` (run with `YIELDFLOW_OLLAMA_IT=1`). Rendering in `render/pdf.py` and `render/images.py`. One product type: `printable_checklist`. |
| 4b | Local AI infrastructure | **Working, with one owner step pending** | Ollama answers on 127.0.0.1 only and starts at boot (currently the snap copy). `llm.py`: timeouts, retries with backoff, wait-for-server, model check and auto-download, cloud-model and remote-host refusal, thinking disabled, per-task settings (`TASK_PROFILES`). Pipeline pauses the run (no attempt used) when Ollama is down (`LLMUnavailable`). Commands `yieldflow llm-check` and `llm-bench` (`bench.py`). Unit tests: `tests/test_llm.py` (14). **Pending owner:** `sudo ./deploy/setup-local-ai.sh` to remove the crash-looping duplicate Ollama service, move to the official install, set `OLLAMA_NO_CLOUD` and install the NVIDIA driver (SETUP_CHECKLIST item 2b). GPU acceleration is **not working yet** (no NVIDIA driver; measured 0 MB in GPU memory). |
| 4c | AI analysis tasks | **Built, real-model benchmarked, not wired into the pipeline** | `ai_tasks.py`: `analyse_demand`, `evaluate_opportunity`, `explain_price`, `ad_copy`. Every number in an answer must appear in the input (`check_grounded`); otherwise re-asked once, then rejected (`GroundingError`). The model never sets prices. |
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

1. **Research found nothing to make.** The first real research run (2026-12-16 14:38 UTC) measured 8 seed topics; the busiest averaged 81 Wikipedia views/day, below `min_daily_views` = 200, so no briefs were written and the pipeline is idle until next week's run. The threshold or seed list needs tuning (separate task).
1b. Real-model QA pass rate is 7 of 8 runs so far; the failed run's exact QA check was not captured. Monitor `yieldflow list` for `qa_failed`.
1c. The laptop has 16 GB RAM, no swap, and about 7 GB used by the desktop. Models over ~5 GB left under 1 GB free in testing, so keep to 4B-class models.
2. Only one product type, `printable_checklist`.
3. The PDF accent colour is fixed, while cover colours vary by product. This is cosmetic.
4. The systemd *user* timer runs only while Roy is logged in.
5. Taxes outside EU/UK VAT remain the owner's responsibility (`SETUP_CHECKLIST.md` item 4).

## Tests

`pytest -q`: 47 tests pass, 8 skipped (the real-Ollama integration tests, which run on the laptop with `YIELDFLOW_OLLAMA_IT=1`: 8 of 8 passed there on the final run). They cover pricing (price points, undercutting, floor, precedence, override persistence, live price untouched, listing refresh), evergreen detection, research (window maths, evergreen-first ranking, weekly cap, interval, pause, API errors, research to listing queue), `set-price`, a full run to the listing package, mark-published plus the storefront button, pause blocking all work, resume after interruption without regenerating, stop signal handling, retry and then fail, QA blocking unsupported claims, generator retry, brief validation, the non-local LLM refusal, and the single-instance lock. CI runs the tests in `.github/workflows/tests.yml` (Python 3.10 and 3.12).

## Change log

- 2026-12-16, Phase 2d: local AI infrastructure. Inspected the laptop (i7-1255U, 16 GB, MX550 2 GB on nouveau). Found two Ollama installs clashing; wrote `deploy/setup-local-ai.sh` for the owner. Benchmarked qwen2.5:7b, qwen3.5:4b, qwen3.5:9b, gemma4:e4b on real tasks and switched the default to qwen3.5:4b (owner's `config.toml` updated, backup kept as `config.toml.bak-20261216`). Resilient Ollama client, cloud-model block, schema-constrained generation, grounded analysis tasks, `llm-check`/`llm-bench`, real integration tests. Installed YieldFlow venv updated on the laptop.

- 2026-12-16, Phase 2c: per the owner, prices are set automatically below real competitor prices when known, otherwise from a labelled default. Research now prefers evergreen topics, using 12 months of page views. Added the `comps` and `reprice` commands. `set-price` is now optional.
- 2026-12-16, Phase 2b: per the owner, Payhip and PayPal only, with no Stripe. Added automatic research (`research/`), the `set-price` and `research` commands, Ollama model auto-download in the installer, and a weekly product cap. Made the website optional. Rewrote `SETUP_CHECKLIST.md` in plain English.
- 2026-12-16, Phase 2: switched the plan to Payhip Free Forever per the owner's decisions. Built the pipeline (`src/yieldflow/`), tests, laptop installer, CI, `SETUP_CHECKLIST.md` and the licence register.
- 2026-12-16, Phase 1: audit found no application code. Created the four project documents.
