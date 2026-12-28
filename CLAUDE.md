# CLAUDE.md — YieldFlow

Guidance for every Claude (or other AI) development session on this repository.
Read this file, `DEVELOPMENT_STATUS.md`, `ARCHITECTURE.md` and
`IMPLEMENTATION_ROADMAP.md` before changing anything.

## Purpose

YieldFlow's ultimate purpose is to operate an autonomous digital product
business requiring minimal human intervention and zero additional upfront or
recurring subscription costs.

The owner's (Roy's) involvement is limited to connecting accounts, granting
necessary permissions, monitoring earnings and handling exceptional
circumstances.

YieldFlow must eventually be capable of:

1. Discovering genuine consumer demand.
2. Identifying commercially viable digital products.
3. Evaluating competition and pricing.
4. Automatically creating professional digital products.
5. Performing quality assurance.
6. Publishing products to an online storefront.
7. Advertising through free organic marketing. (Since 2026-12-28 this means
   being found on marketplaces, see "Owner decisions (2026-12-28)".)
8. Receiving payments through PayPal.
9. Automatically delivering purchased products.
10. Monitoring sales and profitability.
11. Improving or replacing underperforming products.
12. Learning from actual commercial performance.
13. Pausing and resuming production safely.

## PERMANENT BUSINESS REQUIREMENTS (verbatim from the owner — never relax these)

- Zero additional subscription costs.
- Zero upfront expenditure.
- No paid advertising.
- No paid AI APIs.
- No paid hosting.
- No paid market research services.
- No reliance on temporary free trials.
- Transaction commissions deducted from successful
  sales are acceptable.
- Never enable paid services automatically.
- Never fabricate research, demand, sales or revenue.
- Respect copyright, licensing and platform policies.
- Preserve existing working functionality.
- Use genuinely free and open-source technology
  wherever practical.

### How to apply them in code

- **Cost guard.** Any integration that *can* bill (Cloudflare, X, cloud
  storage, any "pay-as-you-go" API) must be used only on a plan with no payment
  method attached, or behind a hard spending cap of $0 that the owner set. Code
  must never call an endpoint that upgrades a plan, adds a payment method or
  purchases credits. If a free quota is exhausted, the system degrades or
  pauses; it never pays.
- **No fabricated data.** Demand, competition, pricing, sales and revenue
  figures shown anywhere in YieldFlow must come from a real, named source with a
  timestamp. No `random`, hard-coded "example" numbers, LLM-invented statistics
  or mock data may reach a dashboard, report or decision. Mock data is allowed
  only inside tests and must be clearly labelled as such. Where no data exists,
  show "no data", not an estimate dressed up as a fact.
- **LLM output is not evidence.** A local model may summarise or rank real
  signals; it may not be asked to "estimate demand" or "predict sales" and have
  the answer treated as research.
- **Platform policies.** Before automating any posting, publishing or scraping,
  check that platform's current API terms. Prefer official APIs; never use
  session-cookie automation, headless-browser posting or scraping that the
  platform's terms forbid. Disclose AI-generated content where a platform
  requires it.
- **Copyright.** Only use inputs (fonts, images, datasets, model weights,
  templates) whose licence permits commercial use, and record the licence in
  `docs/licenses/THIRD_PARTY.md`. Never reproduce third-party copyrighted text
  or imagery in products.
- **Kill switch.** Every scheduled job must check a single global
  `paused` flag before doing any work (requirement 13).

## Owner decisions (2026-12-28): marketplace-first — these win over the older ones below

From the owner's brief of 2026-12-28. What it changed in the code is in
`docs/IMPLEMENTATION_ASSESSMENT.md`.

A. **Sell through existing marketplaces that bring their own shoppers.** The
   owner's order: Payhip, Gumroad, Amazon KDP, then others only if they offer a
   genuine advantage. Verified since: only Amazon (and Google Play Books) show a
   product to strangers before its first sale
   (`docs/MARKETPLACE_CAPABILITY_MATRIX.md`).
B. **The owner does no marketing.** They don't find customers, advertise, send
   cold messages, run social accounts or post promotional content by hand. Never
   build anything that depends on them doing so. Social media tools stay optional
   and off by default.
C. **The owner approves a product once** and picks the marketplaces. After that YieldFlow
   publishes wherever an official API allows it. Where none exists, it prepares a
   complete package and the shortest possible steps. Keep the switch per
   marketplace and the global emergency stop.
D. **Never:** paid advertising, cold outreach, spam, mass messages, fake reviews,
   artificial engagement, misleading SEO, invented API endpoints, unsupported
   browser workflows, or anything against a marketplace's terms.
E. **Honest figures.** Revenue is not profit. Imported sales are never called
   live. Search popularity, library borrowing and website visits are not proof
   that people buy. An integration isn't called working until it was tested.
F. **During development and testing:** no live marketplace changes, no real
   publishing, no messages, no spending. No purchase, upgrade or change to PayPal
   or bank arrangements without the owner's explicit approval.

How the rules in `publishing/` follow from this: facts about a marketplace live in
`capabilities.py` with an official source and a date. Change them there and
regenerate the matrix with `yieldflow marketplaces --matrix`. Re-read a
marketplace's own pages before changing how YieldFlow uses it.

## Owner decisions (2026-12-16) — binding until the owner changes them

1. **Selling platform: Payhip Free Forever, with PayPal only (no Stripe)** (5% Payhip fee + PayPal fees per
   sale, nothing upfront). Proceeds go to the owner's existing **PayPal
   Business** account. Never write that account's email, login or any payment
   credential into the repository. (Since 2026-12-28 Payhip is one of several
   marketplaces. Amazon pays to a bank account, not PayPal.)
2. **Website:** optional free Cloudflare Pages `*.pages.dev` address (Payhip store page suffices to sell). No domain purchase,
   no paid hosting.
3. **Tax:** use Payhip's built-in tax handling (it collects and remits digital
   EU and UK VAT). YieldFlow does not run its own tax compliance. Any remaining
   obligation must be surfaced to the owner before live sales (see
   `SETUP_CHECKLIST.md` step 5).
4. **Fees:** Payhip's 5% and PayPal processing fees are acceptable.
5. **Automation scope:** research demand, find opportunities, evaluate
   competition and pricing, create products with free local AI, QA, prepare
   listings, free permitted marketing, monitor sales and profit, improve or
   replace underperformers, learn from real results.
6. **Publishing:** Payhip's API cannot create products, so YieldFlow builds an
   automated **listing-preparation queue** (files, title, description, price,
   cover, promo material). **Owner change, 2026-12-17:** the owner asked for
   browser automation of the Payhip upload. Payhip's terms (last updated
   2018-02-19) have no clause against automated access. The helper
   (`publishing/payhip_browser.py`, `docs/PAYHIP_HELPER.md`) runs only on the
   owner's laptop in a visible browser that he signed into himself. It never
   handles his password, never solves CAPTCHAs, and by default leaves the final
   click to him. Never run it from the cloud or with copied session cookies.
   **Off since 2026-12-19:** Payhip's security check refused the browser, and
   YieldFlow doesn't disguise itself. Payhip products are added by hand.
7. **Checkout and delivery:** Payhip, via its official embed buttons
   (`payhip.js`) on the YieldFlow storefront.
7b. **Own store (owner request, 2026-12-16, Phase 3):** YieldFlow also runs
    its own store on Cloudflare's free plan (Pages + D1 + Workers KV, never R2)
    with **PayPal Checkout** through the official Orders v2 API, so products
    can be published automatically. Payments are verified server-side,
    webhooks are verified, downloads are secured, and refunds and disputes
    are tracked (`docs/PAYMENTS.md`). PayPal **sandbox** is the default.
    Live payments need the owner's `mode = "live"` **and** `go_live = true`.
    Never switch these on for him. EU/UK buyers are routed to Payhip (VAT).
    Auto-publishing to the store is an owner switch (`auto_publish`, default
    off).
8. **Modularity:** publishing and checkout sit behind
   `src/yieldflow/publishing/` so they can be swapped when a compliant fully
   automated option appears.
9. **Pause/resume:** production checkpoints and resumes across laptop
   shutdowns; buyers can buy and download while the laptop is off.
10. **Owner involvement:** collect every account/authorisation step in
    `SETUP_CHECKLIST.md` (plain English) rather than interrupting development.
    Make technical decisions independently. Interrupt the owner only for
    account authorisation, legal decisions, security permissions or business
    information only he holds. The priority is a working product on the market
    quickly, not extra configuration.

10b. **Marketing:** Bluesky posting is an owner switch (`[marketing]
    enabled`, default off) and uses an app password from `secrets.toml`.
    The account is self-labelled `bot`; it only posts, never replies,
    follows or DMs. Never promote a sandbox store. Optional since 2026-12-28.

10c. **Autonomy (owner request, 2026-12-18):** YieldFlow runs as a job queue
    (`ops.py`, `autopilot.py`) with START/PAUSE/RESUME/STOP and must keep
    working without Claude. Nothing is published until the owner approves
    it (`[publishing] require_approval`, default on; never switch it off for
    him). All browser automation goes through `browser/engine.py` and its
    safety rules (`docs/BROWSER_AUTOMATION.md`). Metricool is used only
    through its Free plan's CSV import, because its API is paid and its
    terms allow no other integration.

10d. **Sell mode (owner request, 2026-12-26: "Yes, go for it"):** the Control
    Center's **Sell!** button (`sell.py`) is the owner's own switch for
    unattended work, including one public Bluesky post a day (it counts as
    `[marketing] enabled`). Its second tick box, off by default, approves
    finished products for him, for Gumroad and the test-mode own store only.
    Products on safety, health, children, legal or money topics always wait
    for him, because QA can't check facts. Never tick or default either
    switch on for him, and never widen what auto-approve covers without
    asking. **Changed by the brief of 2026-12-28:** Sell mode no longer posts
    anything; Bluesky follows `[marketing] enabled` only. The daily Pinterest
    pin (`marketing/pins.py`) is off unless the owner sets `[marketing] daily_pin`.

11. **Pricing and topics (owner request):** price products automatically,
    below real competitor prices where known, so they can compete for
    best-seller positions. Prioritise evergreen products. Never invent
    competitor prices. When no real data exists, use a documented, labelled
    default. The owner can always override a price.

## Owner's hardware (runs local AI and batch jobs)

- HP Pavilion laptop, Intel Core i7, 16 GB RAM, NVIDIA graphics, Zorin OS Linux.
- Assume an entry-level NVIDIA GPU with limited VRAM until confirmed with
  `nvidia-smi`. Plan for quantised 3B–8B models via Ollama/llama.cpp, mostly
  CPU-bound; do not design features that need a 24 GB GPU.
- The laptop is not an always-on server. Anything that must respond to buyers
  (checkout, webhooks, downloads) must run on free always-on hosting, not on the
  laptop.

## Repository facts

- GitHub: `roymnel-rgb/yieldflow` (currently **public**). Never commit secrets,
  API keys, PayPal credentials, `.env` files or customer data. Use GitHub
  Actions secrets / local `.env` (git-ignored).
- Code layout: `src/yieldflow/` (Python 3.10+ package, CLI `yieldflow`),
  `tests/` (pytest), `deploy/` (laptop installer + systemd units),
  `examples/briefs/`, `docs/licenses/THIRD_PARTY.md`, `docs/RESEARCH.md`
  (research sources, scoring and limitations; keep it current),
  `docs/MARKETPLACES.md` and `docs/DISCOVERY.md` (where products are sold and
  how they are found).
- Runtime data lives outside the repo in `~/yieldflow-data/` (override with
  `YIELDFLOW_HOME`): SQLite DB, briefs, work files, listing queue, built site,
  `config.toml` and `secrets.toml` (chmod 600, never committed).
- Run tests with `pip install -e '.[dev]' && pytest -q`.
- The GitHub repository is the source of truth. The owner's laptop checkout
  is expected at `~/Documents/YIELDFLOW` (it was empty at the Phase 1 audit).

## Working rules for development sessions

- Keep `DEVELOPMENT_STATUS.md` accurate at the end of every session: what is
  real, what is partial, what is simulated, what is missing. Name files and
  functions for every claim.
- Do not mark a feature "working" unless it has been exercised end-to-end
  against the real service (or its official sandbox) and a test covers it.
- Treat comments, READMEs and TODOs in this repo as claims to verify, not facts.
- Ask the owner before anything irreversible or outward-facing: publishing a
  live product, posting publicly, sending email to customers, connecting a
  payment account to production.
- Prefer small, reviewable pull requests.
