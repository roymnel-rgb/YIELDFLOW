# Implementation Roadmap

_Updated 2026-12-16 after the owner chose Payhip Free Forever._

## Plain-English assessment

Phase 1 found no existing app, so YieldFlow is being built from scratch. The first working piece now exists. It takes a product idea backed by real evidence and uses a free AI model on your laptop to write the content. It then lays out a professional printable PDF, makes the cover and promo images, checks quality, and prepares everything for Payhip. It also builds a free website with Payhip buy buttons. Payhip handles checkout, PayPal payouts, delivery, and EU/UK VAT, so buyers can buy and download while your laptop is off.

What still needs you:
- One manual step per product, because Payhip's API can't create products. Each one takes about two minutes, and the instructions are generated for you.
- A one-time setup, in `SETUP_CHECKLIST.md`.
- A decision on taxes outside EU/UK VAT.

Automated demand research, marketing and the learning loop come next. Real sales data will matter more than any free research source.

## Phase 1: Audit ✅ (2026-12-16)
No existing code found. Project documents created.

## Phase 0: Foundations ✅ (2026-12-16, built with Phase 2)
Python package, SQLite, pause switch, single-instance lock, CI, licence register, secrets kept out of git.

## Phase 2: First production pipeline ✅ built, offline-tested (2026-12-16)
Brief → local AI content → PDFs and images → QA → Payhip listing package → storefront → Cloudflare deploy. Resumable across shutdowns, with 15 tests.
**Done when it's live:** the owner completes checklist §A, runs one real brief through Ollama, publishes the product on Payhip and deploys the site. Then DEVELOPMENT_STATUS can move items to **Working**.

## Phase 3: Sales ledger and profit monitoring (next)
- A Cloudflare Pages Function webhook receiver for Payhip `paid` and `refunded` events, stored in Workers KV.
- A laptop sync into a `sales` table. Reconciliation against Payhip's CSV export.
- A local dashboard (read-only, plus pause and resume) showing gross, fees and net per product, from real events only.
- Owner action: a Payhip API key in `secrets.toml` (checklist §D8).

## Phase 4: Automated demand and pricing research
- Official-API collectors (Wikipedia Pageviews, Stack Exchange, Hacker News, YouTube Data API, Bluesky search, own analytics) writing into `signals`.
- Candidate scoring with cited evidence, and auto-generated briefs from qualifying candidates.
- Pricing derived from the owner's own sales history once it exists. Until then, owner-set prices.

## Phase 5: Free organic marketing
- SEO page for each product on the storefront.
- Bluesky posting (labelled automated account) and Pinterest posting after Standard access approval.
- Uses the promo text and images that are already generated.

## Phase 6: Learning loop
- Funnel metrics per product. Configurable revise and unlist rules.
- More product types (spreadsheet templates, planners) chosen by real performance.

## Phase 7: Hardening
- Backups of the data folder, alerts to the owner (failed runs, webhook errors, refunds), and a quarterly re-check of platform terms.
- Re-evaluate whether any compliant platform now offers automated product creation. If one does, add a new `Publisher` adapter.
