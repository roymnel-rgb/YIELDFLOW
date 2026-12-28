# Implementation Roadmap

_Updated 2026-12-28 for the marketplace-first change._

## Where things stand, in plain English

YieldFlow researches ideas, makes products with a free AI on your laptop, checks them, writes a listing for every marketplace, publishes on Gumroad through its official API after you approve, and prepares complete packages for Amazon, Payhip and Google. It counts sales from all of them, works out what is left after fees and refunds, and suggests what to change.

Nothing has been sold for real yet. What stands between here and a first sale is in [MANUAL_ACTIONS_REQUIRED.md](MANUAL_ACTIONS_REQUIRED.md): your Amazon KDP account, your Gumroad token, and your approval of the first products.

## Next: Phase 8, first real sales

Nothing here costs money. In this order:

1. **Run the new version on the laptop** and look at the three books it makes from the existing products. Watch the first pass, because this is the first time all of it runs there.
2. **First Amazon upload.** Whatever KDP's own previewer or review says goes into the checks in `publishing/books.py`.
3. **First real Gumroad publication** from the saved token. Confirm the three things only the real API can show: that the token may edit products, that prices are in cents, and that the uploaded files open.
4. **First real reports.** Import the first Amazon report and the first Payhip export, and compare the totals with the marketplaces' own pages.
5. **Then more products, not more marketplaces.** At most 3 a week, best-proven ideas first. The first 30 days of listings give `improve.py` something to work with.

Later, only if real sales ask for it: Google Play Books, more product types (chosen by what sells), your own store with live payments.

# What was built, in order

## Phase 1: Audit ✅ (2026-12-16)
No existing code found. Project documents created.

## Phase 0: Foundations ✅ (2026-12-16, built with Phase 2)
Python package, SQLite, pause switch, single-instance lock, CI, licence register, secrets kept out of git.

## Phase 2: First production pipeline ✅ built, offline-tested (2026-12-16)
Brief → local AI content → PDFs and images → QA → Payhip listing package → storefront → Cloudflare deploy. Resumable across shutdowns, with 15 tests.
One real run has since produced three products on the owner's laptop. Publishing them is Phase 8.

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
- Set up for real on 2026-12-19, with one sandbox purchase by the owner.
- Going live is the owner's decision (`SETUP_CHECKLIST.md`, "Your own PayPal store"), after the tax check. Not needed for the marketplaces.

## Phase 4b: Research improvements (mostly built 2026-12-28)
- Done: scoring that separates interest from buyers, similar products seen for sale, the owner's own sales as the strongest signal, and price suggestions from real sales.
- Open: a Google Trends adapter if the owner is granted alpha access. Seasonal timing: make seasonal products shortly before their peak instead of only ranking them lower.

## Phase 5: Free organic marketing ✅ built, offline-tested (2026-12-17)
- Done: SEO tags, Product JSON-LD, sitemap and robots.txt for the own store; Bluesky posting through the official API (account self-labelled `bot`, app password, 1 post a day, owner switch, off by default). See `docs/MARKETING.md`.
- Off since 2026-12-28, by the owner's decision not to depend on social media. The search-engine part stays.

## Phase 6a: Autonomous operation and browser automation ✅ built, offline-tested (2026-12-18)
Owner request of 2026-12-18. Audit found the store, PayPal checkout, delivery, research, local AI, Payhip helper and Bluesky in place, so they were kept and built on. Built in this order, each with tests:
1. Operations core: persistent job queue, retries with back-off and limits, crash recovery, START / PAUSE / RESUME / STOP (`docs/OPERATIONS.md`).
2. Browser engine: Playwright (chosen over Claude in Chrome: free, runs without Claude), private profile, human-check hand-off, money/ads page block, prompt-injection-proof design (`docs/BROWSER_AUTOMATION.md`). Payhip helper moved onto it.
3. Publishing: approval queue, marketplace adapter registry (own store, Payhip), duplicate guards, live-page verification.
4. Product formats: DOCX, XLSX, CSV and ZIP next to the PDFs, with functionality and originality checks.
5. Marketing: Metricool CSV posting plan within the Free plan (API is paid; terms forbid other integration).
6. Operations dashboard.
- Payhip's security check blocked the browser on 2026-12-19, so uploads by browser stay off.

## Phase 6: Marketplace-first ✅ built, offline-tested (2026-12-28)
Owner request of 2026-12-28. What was reused and what changed: `docs/IMPLEMENTATION_ASSESSMENT.md`.
- Capability matrix from official pages; Marketplace Distribution Engine with one approval, a switch per marketplace, limits, retries, no duplicates, logs and nine plain statuses.
- Amazon KDP as the first route to buyers: write-in planner, print-ready inside and cover, checks, upload sheet, pictures of the inside.
- One sales ledger over every marketplace, report imports, net revenue and estimated profit.
- Learning loop: suggestions from real sales, and research scores that follow them.
- Social media switched off.

## Phase 7: Hardening (open)
- Backups of the data folder, alerts to the owner (failed runs, refunds), and a check of every marketplace's rules every few months: `publishing/capabilities.py` says when each was last read.
