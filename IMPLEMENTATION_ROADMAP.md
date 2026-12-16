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
- Next: tune research thresholds so real topics qualify (none did on the first run), and wire `ai_tasks` (demand ranking, opportunity verdict) into research in Phase 4.

## Phase 3: Sales ledger and profit monitoring (next)
- A Cloudflare Pages Function webhook receiver for Payhip `paid` and `refunded` events, stored in Workers KV.
- A laptop sync into a `sales` table. Reconciliation against Payhip's CSV export.
- A local dashboard (read-only, plus pause and resume) showing gross, fees and net per product, from real events only.
- Owner action: a Payhip API key in `secrets.toml` (to be added to the checklist when Phase 3 starts).

## Phase 4: Broader demand and pricing research
- More official-API collectors (Stack Exchange, YouTube Data API, Bluesky search, own analytics) alongside Wikipedia Pageviews.
- Automatic seed discovery: related articles and seasonal timing.
- Candidate scoring with cited evidence, and auto-generated briefs from qualifying candidates.
- Pricing tuned from YieldFlow's own sales history once it exists. A free, terms-compliant automated competitor-price source gets added if one appears.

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
