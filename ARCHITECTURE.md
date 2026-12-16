# Architecture

_Status: proposed target architecture (2026-12-16). Nothing below is built yet;
see `DEVELOPMENT_STATUS.md`._

## Design principles

1. **Split by availability need.** Things buyers touch (storefront, checkout,
   webhooks, downloads) run on free always-on edge hosting. Heavy, slow work
   (research, AI generation, QA, analytics) runs on the owner's laptop when it
   is on, and nothing breaks for buyers when it is off.
2. **Real data only.** Every number has a source and a timestamp
   (see CLAUDE.md). No placeholders reach decisions or dashboards.
3. **Fail closed on cost.** Free quotas exhausted → pause, never pay.
4. **Human gate first, autonomy later.** Publishing and public posting start
   behind an owner approval step; the gate is relaxed per product type only
   after QA has a track record.
5. **One kill switch.** A single `paused` flag checked by every job.

## Components

```
 Owner's laptop (Zorin OS)                         Cloudflare free plan (always on)
 ───────────────────────────                       ─────────────────────────────────
 scheduler (systemd timer / cron)                  Pages: static storefront + product pages + blog
   ├─ research    → signals table                  Worker: /api/checkout  (create PayPal order)
   ├─ ideation    → candidates table                       /api/paypal-webhook (verify + record sale)
   ├─ generator   → Ollama + renderers → files             /download/<signed-token> (expiring link)
   ├─ qa          → checks + owner approval                cron: reconcile orders, send delivery email*
   ├─ publisher   → builds site, uploads files ──────────► KV / D1: orders, tokens, catalogue
   ├─ marketer    → Bluesky / Pinterest / blog posts
   └─ analyst     ← pulls sales from Worker + PayPal ◄──── PayPal REST (Orders v2, webhooks)
 SQLite (local system of record)
 dashboard (local web UI, read-only + pause/resume)
```
`*` delivery email needs a free sending route; see Open questions.

### Suggested stack (all free / open source)

| Concern | Choice | Why |
|---|---|---|
| Language | Python 3.12 (laptop), TypeScript (Worker) | Owner's machine has the tooling; Workers run JS/TS natively. |
| Local DB | SQLite | Zero ops, file-based, easy backup. |
| Scheduling | systemd user timers | Survives reboots; no daemon to maintain. |
| Local LLM | Ollama with a 3B–8B quantised instruct model (e.g. Llama 3.x 8B / Qwen 2.5 7B Q4) | Free, runs on 16 GB RAM; check each model's licence permits commercial output. |
| Images | Deterministic SVG/vector templates first; Stable Diffusion only if VRAM allows | Entry-level NVIDIA GPUs are too small for fast SD; CPU SD is very slow. |
| Rendering | Typst or WeasyPrint (PDF), openpyxl (XLSX) | Professional, reproducible output without AI artefacts in layout. |
| Storefront | Static site (e.g. Astro or plain HTML) on Cloudflare Pages | Commercial use allowed; GitHub Pages forbids e-commerce. |
| Payments | PayPal JS SDK + Orders v2 API + webhooks | Free to integrate; only per-transaction fees. |
| File storage | Workers KV (free tier, ≤25 MB per value) or Pages assets behind signed tokens | Avoid R2 unless the owner accepts a payment method on file. |
| Dashboard | Local Flask/FastAPI page | No hosting cost, private by default. |

## Data model (initial)

- `signals(id, source, query, value, unit, fetched_at, raw_ref)` — raw evidence only.
- `candidates(id, niche, product_type, evidence_ids, score, status)`.
- `products(id, candidate_id, title, files, licence_notes, qa_status, price, published_at, status)`.
- `posts(id, product_id, channel, url, posted_at)`.
- `orders(id, paypal_order_id, product_id, gross, fee, net, currency, status, created_at)` — written only from verified PayPal data.
- `control(paused bool, reason, changed_at)`.

## Pipeline detail

### Demand (capability 1–3)
Free, terms-compliant sources that can be automated:
- Own site analytics (Cloudflare Web Analytics is free) and search queries
  people use to reach the site — the strongest real signal once traffic exists.
- Wikipedia Pageviews API, Hacker News API, Stack Exchange API, YouTube Data
  API (free daily quota), Bluesky public firehose/search.
- Manual seeding by the owner (e.g. pasting observations) stored as a signal
  with source `owner`.

Not usable: Reddit Data API (non-commercial only), scraping Etsy/Amazon/Gumroad
listings (terms), Google Trends scraping (no free official API for general
use; unofficial libraries break and are against terms), paid research tools.

Honest limitation: before YieldFlow has its own sales, demand evidence is weak
proxies. The design treats early products as experiments and lets real sales
(capability 12) dominate later decisions.

### Creation and QA (4–5)
Product types chosen to suit a small local model and deterministic rendering:
printable planners/worksheets/checklists (PDF), spreadsheet templates (XLSX),
short structured guides. QA = schema checks, spelling/grammar
(LanguageTool, open source, run locally), PDF/XLSX validity, plagiarism check
against our own catalogue, a licence manifest per product, and an owner
approval queue.

### Publishing and sales (6, 8, 9)
Publisher builds static pages and uploads files; Worker creates PayPal orders
server-side (price never trusted from the browser), verifies webhook signatures
with PayPal, records the order, and issues an expiring download token shown on
the success page. Refund/dispute webhooks revoke tokens.

### Marketing (7)
Own blog/SEO pages (always allowed), Bluesky via AT Protocol (label as
automated account), Pinterest via official API after Standard access approval.
No X (paid per post), no Reddit automation, no paid ads.

### Monitoring and learning (10–12)
Analyst pulls orders from the Worker DB and reconciles against PayPal
transaction reports. Profit = PayPal net − 0 (no running costs by design).
Underperformers (no sales after N views over M days) are revised or unlisted;
thresholds are config, not guesses.

### Pause/resume (13)
`control.paused` is checked at the start of every job and before every
outward action. Paused state still lets the storefront sell and deliver
existing products; it stops creation, publishing and posting.

## Constraints verified against current platform terms (2026-12-16)

| Assumption a naive design would make | Reality | Source |
|---|---|---|
| Gumroad can create products by API | `POST /v2/products` not implemented (404) | gumroad API docs mirror (mintlify.com/antiwork/gumroad) |
| Payhip can create products by API | API covers coupons and licence keys only | payhip.com/api-reference |
| Etsy is free to list | $0.20 per listing + possible setup fee | etsy.com/legal/fees |
| X/Twitter has a free posting tier | Pay-per-use: $0.015/post, $0.20/post with URL | docs.x.com/x-api/getting-started/pricing |
| Reddit API is free to use | Free tier is non-commercial only | Reddit Data API terms (via redditapis.com summary) |
| Pinterest API posts publicly | Trial-access pins are sandboxed; Standard needs review | developers.pinterest.com access tiers |
| GitHub Pages can host the shop | Not allowed for e-commerce | docs.github.com Pages limits |
| Cloudflare Workers free is enough | 100k req/day, 10 ms CPU/request, 5 crons | developers.cloudflare.com/workers/platform/limits |

Re-check these before building each integration; terms change.

## Security requirements

- Repository is public: secrets only in GitHub Actions secrets, Cloudflare
  secrets and a git-ignored local `.env`. Add a pre-commit secret scanner
  (gitleaks, open source).
- Verify every PayPal webhook signature; recompute prices server-side.
- Download tokens: random, single-product, expiring, revocable.
- No customer PII stored beyond what delivery and refunds require.
- PayPal sandbox for all development; live credentials only after owner sign-off.

## Open questions for the owner

1. Is a PayPal **Business** account available? (Free to open; needed for REST API.)
2. A domain costs money; is a free `*.pages.dev` address acceptable?
3. Delivery email: PayPal's own receipt plus the on-screen download link may be
   enough; a free email-sending route needs choosing if not.
4. Is the owner prepared to handle sales tax/VAT obligations as merchant of
   record, or prefer a merchant-of-record platform (higher commission, manual
   listing)?
5. Exact NVIDIA GPU model and VRAM (`nvidia-smi`).
