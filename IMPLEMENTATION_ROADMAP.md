# Implementation Roadmap

_Updated 2026-12-16 after the owner chose Payhip Free Forever._

## Plain-English assessment

Phase 1 found no existing app, so YieldFlow is being built from scratch. The first working piece now exists. It takes a product idea backed by real evidence and uses a free AI model on your laptop to write the content. It then lays out a professional printable PDF, makes the cover and promo images, checks quality, and prepares everything for Payhip. It also builds a free website with Payhip buy buttons. Payhip handles checkout, PayPal payouts, delivery, and EU/UK VAT, so buyers can buy and download while your laptop is off.

What still needs you (all in `SETUP_CHECKLIST.md`):
- One manual step per product, because Payhip's API can't create products. Each one takes about two minutes, and the instructions are generated for you.
- A one-time setup, in `SETUP_CHECKLIST.md`.
- A decision on taxes outside EU/UK VAT.

Basic automatic research now runs by itself, using real Wikipedia page views. Marketing, sales tracking and the learning loop come next. Real sales data will matter more than any free research source.

## Phase 1: Audit ✅ (2026-12-16)
No existing code found. Project documents created.

## Phase 0: Foundations ✅ (2026-12-16, built with Phase 2)
Python package, SQLite, pause switch, single-instance lock, CI, licence register, secrets kept out of git.

## Phase 2: First production pipeline ✅ built, offline-tested (2026-12-16)
Brief → local AI content → PDFs and images → QA → Payhip listing package → storefront → Cloudflare deploy. Resumable across shutdowns, with 15 tests.
**Done when it's live:** the owner completes checklist items 1-4, one real run produces a product, and it is published on Payhip. Then DEVELOPMENT_STATUS can move items to **Working**.

## Phase 2b: Automatic research and simpler setup ✅ built, offline-tested (2026-12-16)
Wikipedia page-view research writes evidence-backed briefs, up to 3 products a week. Adds `set-price`, auto-download of the AI model, and makes the website optional. This pulls the basic part of Phase 4 forward, so the owner no longer writes briefs.

## Phase 2c: Automatic pricing and evergreen preference ✅ built, offline-tested (2026-12-16)
- Prices sit below real competitor prices when known, within 2.99–9.99. Otherwise they use a labelled default. The owner can override any price.
- Research ranks evergreen topics (steady readership all year) ahead of seasonal ones.

## Phase 2d: Local AI infrastructure ✅ working on the laptop (2026-12-16)
- Hardware inspected, model benchmarked and chosen (Qwen 3.5 4B, Apache 2.0), resilient local-only client, real integration tests passing.
- Owner step left: `sudo ./deploy/setup-local-ai.sh` (one official Ollama, boot start, no cloud, NVIDIA driver). Then re-run `yieldflow llm-bench` to measure the GPU.
- Research thresholds were recalibrated in Phase 4a (50 views/day floor). Next: wire `ai_tasks` (demand ranking, opportunity verdict) into research as a ranking aid, never as evidence.

## Phase 4a: Market research engine ✅ live-tested (2026-12-16)
Discovery, deduplication, evidence from 4 permitted free sources (with URLs, timestamps and confidence), a transparent 0–100 score, rejection rules, a dashboard and auto-advance. Details and limitations are in `docs/RESEARCH.md`.

## Phase 3: Own store, PayPal payments, delivery and sales ledger ✅ built, runtime-tested locally (2026-12-16)
The owner asked for automatic publishing with PayPal and no subscriptions. Payhip's API can't create products, so YieldFlow now runs its own store on Cloudflare's free plan with PayPal Checkout. Payhip is kept for EU/UK buyers. Covered: verified server-side capture, verified and de-duplicated webhooks, expiring and limited downloads, refund and dispute handling, a D1 ledger, laptop publishing, price sync and `yieldflow sales`. Investigation, design and limitations are in `docs/PAYMENTS.md`.
- **Next (needs the owner's accounts, `SETUP_CHECKLIST.md` steps 2, 3 and 5):** `yieldflow store setup`, then a real PayPal sandbox purchase through the browser. Fix whatever that shows, then mark capabilities 8–10 "Working".
- Going live is the owner's decision (`SETUP_CHECKLIST.md` step 7), after the tax check (step 4).
- Later: a local sales dashboard page, and reconciliation against PayPal's transaction report.

## Phase 4b: Research improvements
- Google Trends adapter if the owner is granted alpha access.
- The site's own analytics, and Payhip sales, fed back as the strongest demand signal.
- Seasonal timing: produce seasonal products shortly before their peak instead of only ranking them lower.
- Candidate scoring with cited evidence, and auto-generated briefs from qualifying candidates.
- Pricing tuned from YieldFlow's own sales history once it exists. A free, terms-compliant automated competitor-price source gets added if one appears.

## Phase 5: Free organic marketing ✅ built, offline-tested (2026-12-17)
- Done: SEO tags, Product JSON-LD, sitemap and robots.txt for the own store; Bluesky posting through the official API (account self-labelled `bot`, app password, 1 post a day, owner switch, off by default). See `docs/MARKETING.md`.
- Next: first real Bluesky post once the owner adds the account. Pinterest only after Standard access approval.

## Phase 6a: Autonomous operation and browser automation ✅ built, offline-tested (2026-12-18)
Owner request of 2026-12-18. Audit found the store, PayPal checkout, delivery, research, local AI, Payhip helper and Bluesky in place, so they were kept and built on. Built in this order, each with tests:
1. Operations core: persistent job queue, retries with back-off and limits, crash recovery, START / PAUSE / RESUME / STOP (`docs/OPERATIONS.md`).
2. Browser engine: Playwright (chosen over Claude in Chrome: free, runs without Claude), private profile, human-check hand-off, money/ads page block, prompt-injection-proof design (`docs/BROWSER_AUTOMATION.md`). Payhip helper moved onto it.
3. Publishing: approval queue, marketplace adapter registry (own store, Payhip), duplicate guards, live-page verification.
4. Product formats: DOCX, XLSX, CSV and ZIP next to the PDFs, with functionality and originality checks.
5. Marketing: Metricool CSV posting plan within the Free plan (API is paid; terms forbid other integration).
6. Operations dashboard.
- **Next (needs the owner):** sign in once with `yieldflow payhip signin`, approve the first product and watch its upload; confirm `payhip_selectors.toml` labels. Optionally enable Metricool and import the first file.

## Phase 6: Learning loop
- Funnel metrics per product. Configurable revise and unlist rules.
- More product types (spreadsheet templates, planners) chosen by real performance.

## Phase 7: Hardening
- Backups of the data folder, alerts to the owner (failed runs, webhook errors, refunds), and a quarterly re-check of platform terms.
- Re-evaluate whether any compliant platform now offers automated product creation. If one does, add a new `Publisher` adapter.
