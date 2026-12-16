# Implementation Roadmap

_Created 2026-12-16 after the Phase 1 audit found no existing application._
Phases are ordered so that each one produces something real and verifiable
before the next depends on it. Money flow (sell → pay → deliver) comes before
automation of research and creation, because without it nothing else can be
measured honestly.

## Plain-English assessment

YieldFlow does not exist yet as software: the local folder is empty and the
GitHub repository has only a one-line README. So there is nothing to fix and
nothing fake to remove; this is a fresh build.

The goal is achievable in a **narrower form** than the full vision. A free,
always-on shop that takes PayPal payments and delivers files automatically is
realistic. Generating simple, genuinely useful products (printables,
spreadsheet templates, short guides) on the laptop with a free local AI model
is realistic. Free organic marketing is possible but limited: your own website,
Bluesky and (after approval) Pinterest. X now charges per post and Reddit's
API is non-commercial, so both are out.

The hard parts are not code. Free sources of *genuine* demand data are thin,
so early products are experiments and real sales must drive later decisions.
No big marketplace lets a program create listings for free, so the shop has to
be your own. Selling directly makes you responsible for sales tax/VAT. And
fully hands-off publishing of AI-made products is risky for quality and
platform standing, so the plan keeps your approval click in the loop until the
quality checks prove themselves.

## Phase 0 — Foundations (no external accounts)
- Python project skeleton, SQLite schema, config file, `.gitignore`, gitleaks
  pre-commit, test runner, CI on GitHub Actions (free).
- Global pause flag + CLI `yieldflow pause|resume|status`.
- Cost-guard module: allow-list of integrations, each declaring "billable: no".
- **Done when:** tests pass in CI; pause/resume works; no secrets in repo.

## Phase 1 — Sell and deliver one hand-made product (PayPal sandbox)
- Static storefront on Cloudflare Pages (`*.pages.dev`).
- Worker: create order server-side, capture, verify webhook signature, record
  order, issue expiring download token, revoke on refund.
- **Owner actions:** create free Cloudflare account (no card), PayPal Business
  account + sandbox REST app.
- **Done when:** a sandbox purchase delivers the file end-to-end and a refund
  revokes access; covered by integration test against PayPal sandbox.

## Phase 2 — Go live safely
- Switch to live PayPal credentials after owner sign-off.
- Sales ledger + local dashboard (orders, gross, PayPal fees, net) built only
  from PayPal data.
- **Done when:** one real purchase is reconciled against PayPal's report.

## Phase 3 — Local product generation + QA
- Install/verify Ollama and a commercially licensed 7–8B model; benchmark speed
  on the laptop.
- Generators for 2 product types (PDF printable, XLSX template) with
  deterministic rendering; licence manifest per product.
- QA pipeline (validity, LanguageTool, duplication) + owner approval queue in
  the dashboard; approved products auto-publish to the storefront.
- **Done when:** 5 products pass QA and are published with owner approval.

## Phase 4 — Real demand signals
- Collectors for Cloudflare Web Analytics, Wikipedia Pageviews, Hacker News,
  Stack Exchange, YouTube Data API, Bluesky search; owner-seeded signals.
- Candidate scoring that cites evidence IDs; no LLM-invented numbers.
- **Done when:** every candidate shows its sources and timestamps.

## Phase 5 — Organic marketing
- SEO pages/blog generated per product.
- Bluesky posting (labelled automated account), rate-limited.
- Pinterest: apply for Standard access (privacy policy + demo video), then post.
- **Done when:** posts go out on schedule, respect pause, and are logged.

## Phase 6 — Learning loop
- Per-product funnel (views → checkouts → sales) from own analytics + orders.
- Rules for revise/unlist after configurable windows; feed winners' traits back
  into candidate scoring.
- Gradually relax the approval gate per product type once QA reject rate and
  refund rate stay low.

## Phase 7 — Hardening
- Backups of SQLite + product files; recovery runbook.
- Alerting to the owner (e.g. Bluesky DM or email) on webhook failures, quota
  exhaustion, disputes.
- Quarterly re-check of every platform's terms and free-tier limits.

## Decisions needed from the owner before Phase 1
1. PayPal Business account: available?
2. Free `*.pages.dev` address acceptable instead of a paid domain?
3. Accept merchant-of-record tax responsibility, or prefer a platform that
   handles tax for a higher commission and manual listing?
