# Development Status

_Last updated: 2026-12-16 (Phase 2c: automatic pricing, evergreen preference)_

## Summary

The first production pipeline exists. Automatic research measures real Wikipedia page views for candidate topics and writes evidence-backed briefs. The pipeline then turns each brief into a QA-checked printable PDF product (US Letter + A4), a cover and promo images, and a Payhip listing package ready to publish by hand. It also builds a static storefront with Payhip buy buttons.

All of this is tested with a fake LLM. **It has not yet been run against a real Ollama model, Payhip or Cloudflare.** Nothing is live and no sales have happened.

## Status by capability

Legend: **Built (offline-tested)** = code exists and automated tests cover it, but it has not been exercised against the real service. Per CLAUDE.md, it is not "working" until it has been. **Working** = exercised end-to-end against the real service and covered by tests. Nothing has reached this state yet.

| # | Capability | Status | Where / notes |
|---|---|---|---|
| 1 | Discover genuine demand | **Built (offline-tested)** | `research/wikipedia.py` `fetch_stats()` (Wikimedia Pageviews API, free, CC0) measures 60-day average human views against the previous 60 days. Every measurement is stored in `signals`. Owner briefs are still accepted. `briefs.parse()` requires evidence. This is a *proxy* for interest, not proof of purchase intent. Not yet run against the live API. |
| 2 | Identify viable products | **Built (offline-tested), basic** | `research/runner.py` `run_research()`: seed topics (`research/seeds.toml`, extendable via `~/yieldflow-data/seeds.toml`) qualify when 60-day views reach `min_daily_views` (default 200). **Evergreen first**: `PageviewStats.seasonality` (busiest 30-day block divided by the median block over 360 days of real data) at or below `max_seasonality` (1.6) ranks ahead of seasonal topics, then by traffic. Capped at `max_new_products_per_week` (3), at most every 7 days. |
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

`pytest -q`: 33 tests pass. They cover pricing (price points, undercutting, floor, precedence, override persistence, live price untouched, listing refresh), evergreen detection, research (window maths, evergreen-first ranking, weekly cap, interval, pause, API errors, research to listing queue), `set-price`, a full run to the listing package, mark-published plus the storefront button, pause blocking all work, resume after interruption without regenerating, stop signal handling, retry and then fail, QA blocking unsupported claims, generator retry, brief validation, the non-local LLM refusal, and the single-instance lock. CI runs the tests in `.github/workflows/tests.yml` (Python 3.10 and 3.12).

## Change log

- 2026-12-16, Phase 2c: per the owner, prices are set automatically below real competitor prices when known, otherwise from a labelled default. Research now prefers evergreen topics, using 12 months of page views. Added the `comps` and `reprice` commands. `set-price` is now optional.
- 2026-12-16, Phase 2b: per the owner, Payhip and PayPal only, with no Stripe. Added automatic research (`research/`), the `set-price` and `research` commands, Ollama model auto-download in the installer, and a weekly product cap. Made the website optional. Rewrote `SETUP_CHECKLIST.md` in plain English.
- 2026-12-16, Phase 2: switched the plan to Payhip Free Forever per the owner's decisions. Built the pipeline (`src/yieldflow/`), tests, laptop installer, CI, `SETUP_CHECKLIST.md` and the licence register.
- 2026-12-16, Phase 1: audit found no application code. Created the four project documents.
