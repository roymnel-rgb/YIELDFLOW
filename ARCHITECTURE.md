# Architecture

_Updated 2026-12-18 for Phase 6a (job queue, approvals, browser engine, editable formats, Metricool plan; section "Autonomous operation"). Earlier: Phase 3 (own store with PayPal). See `DEVELOPMENT_STATUS.md` for what is built and `docs/PAYMENTS.md` for the payment design._

## Design principles

1. **Split by availability need.** YieldFlow's own store (a Cloudflare Pages worker with D1 and Workers KV, all on the free plan) runs PayPal checkout, delivery and the sales ledger. Payhip runs checkout and delivery for EU/UK buyers and its own store page. Both are always on and free. Neither uses Stripe, per the owner. The laptop does the slow work (research, AI generation, QA, preparing listings, analytics) whenever it is on. Nothing a buyer needs depends on the laptop.
2. **Real data only.** Every demand, price or sales figure has a named source and a timestamp (CLAUDE.md).
3. **Fail closed on cost.** When a free quota runs out, YieldFlow pauses and never pays. The LLM client refuses non-local endpoints.
4. **Swappable integrations.** Publishing, checkout and marketing sit behind small interfaces (`publishing.Publisher`), so they can be replaced without touching generation or QA.
5. **Checkpointed, resumable work, plus a kill switch.**

## System overview

```
 Owner's laptop (Zorin OS)                               Always on, free (Cloudflare)
 ───────────────────────────────                         ───────────────────────────────────────────
 systemd user timer (boot+3 min, every 30 min)           <name>.pages.dev
   └─ yieldflow run  (single-instance lock, pause-aware)   static pages (free, unlimited)
        research engine (weekly) ──► opportunities DB      _worker.js  (/api/*, /d/* only)
             ▲ Wikimedia · MediaWiki · Open Library · HN     POST /api/orders ─────► PayPal Orders v2
        briefs/*.toml ──► ingest (evidence required)         POST /api/orders/:id/capture (verified)
        new ──► generated   Ollama (local, Qwen3.5-4B)       GET /d/<token>  ◄── KV: product PDFs
            ──► rendered    reportlab PDFs, Pillow images    POST /api/webhooks/paypal ◄── PayPal
            ──► qa_passed / qa_failed                        POST /api/webhooks/payhip ◄── Payhip
            ──► awaiting_publish  listing-queue/<id>/        D1: products, orders, sales ledger,
                 │                       │                       grants, webhook_events, sale_events
                 │ store.push_product ───┼──► /api/admin/* (bearer token) ◄── store.sync_sales
                 ▼                       ▼
            ──► published        owner: manual Payhip       Payhip (Free Forever): EU/UK buyers,
        storefront.build ──► store_setup.deploy (wrangler)  VAT collected and remitted
 SQLite ~/yieldflow-data/yieldflow.sqlite3 (incl. synced sales)
```

## Modules (`src/yieldflow/`)

| Module | Responsibility |
|---|---|
| `config.py` | Data folder (`~/yieldflow-data`, or `YIELDFLOW_HOME`), `config.toml`, `secrets.toml` (mode 600). |
| `db.py` | SQLite schema: `control`, `signals`, `products`, `events`. WAL mode with `synchronous=FULL`. |
| `control.py` | Global pause and resume. |
| `briefs.py` | Parses and validates briefs. Evidence is required, and a price requires a `price_source`. |
| `llm.py` | `OllamaClient`: localhost only, refuses Ollama cloud models, JSON-schema outputs, per-task settings, timeouts, retries with backoff, wait-for-server, model check and auto-download. `LLMUnavailable` pauses a run without failing products. `LLM` protocol for swapping the runtime. |
| `ai_tasks.py` | Grounded analysis jobs (demand ranking, opportunity verdict, price explanation, ad copy). Numbers must come from the input. |
| `bench.py` | `yieldflow llm-bench`: measures speed, CPU, RAM, GPU and quality gates on real inputs. |
| `generator.py` | Prompt and schema validation for product content, with up to 2 corrective retries. The model never produces statistics or demand estimates. |
| `render/pdf.py` | Checklist PDF in US Letter and A4, standard fonts, atomic write. |
| `render/images.py` | 1600×1200 cover, 1080² square and 1000×1500 pin. Deterministic artwork, no stock or AI images. |
| `qa.py` | Gate checks (see DEVELOPMENT_STATUS). |
| `publishing/payhip.py` | `PayhipManualPublisher`: listing package plus Payhip link parsing. |
| `publishing/gumroad.py` | Gumroad official API client (method + path allowlist): create draft, upload files, cover, publish, list products and sales into `marketplace_sales`. |
| `publishing/manual_listing.py` | Upload sheets for by-hand uploads (Ko-fi; Gumroad fallback); link checks for `yieldflow listed`. See `docs/MARKETPLACES.md`. |
| `storefront.py` | Static site containing published products only: PayPal buttons (own store), Payhip buttons, recovery page, and a test-store banner in sandbox. |
| `deploy.py` | Cloudflare Pages deploy through the official wrangler CLI. Runs only when the content hash changes. With the store set up, it delegates to `store_setup.deploy`. |
| `storeworker/` | The store itself (JavaScript, runs on Cloudflare): `index.js` (routes, checkout, delivery, webhooks, admin API), `paypal.js` (Orders v2 and webhook verification), `util.js`, `schema.sql` (D1). |
| `store.py` | Laptop side of the store: `StoreClient` (admin API), `push_product` / `sync_products` (publishing and price sync), `sync_sales`, `report`. |
| `store_setup.py` | One-command setup (D1, KV, Pages project, schema, PayPal webhook, encrypted secrets) and deploy, using wrangler and the PayPal REST API. |
| `pipeline.py` | Stage machine, retries (3 tries, then `failed`), stop-signal handling, single-instance lock, site rebuild. |
| `research/http.py` | Polite HTTP: identifying User-Agent, per-host pacing, retry and backoff, URL and timestamp on every response. |
| `research/sources.py` | Source registry (used and excluded, with reasons) and collectors for Wikimedia Pageviews, MediaWiki, Open Library and Hacker News. |
| `research/evaluate.py` | 0–100 score, confidence, rejection rules, plain-English answers labelled observed, estimate or no data. |
| `research/engine.py` | Discover → dedupe → collect → evaluate → advance. Scheduled, pause-aware. |
| `research/dashboard.py` | Local HTML dashboard of opportunities, evidence and sources. |
| `pricing.py` | Price decision: override → competitor prices → owner default → fallback. Records the case used. Estimates payout after fees. |
| `cli.py` | `yieldflow init/status/list/show/pause/resume/run/retry/mark-published/set-price/comps/reprice/research/opportunities/dashboard/store/sales/deploy-site`. |

## Autonomous operation (Phase 6a, 2026-12-18)

```
systemd timer ─► yieldflow run ─► autopilot.run()
   ops.recover()  (jobs left "running" by a power cut → queued; 5 interruptions → failed)
   ops.schedule() (periodic jobs due; nothing when STOPPED)
   ops.run_worker(): claim (atomic, kill switch) → handler → done | retry w/ back-off | failed | waiting_owner
      research → produce (pipeline stages + editable DOCX/XLSX/CSV/ZIP + QA) → listings (pending_approval)
      owner: yieldflow approve ─► publish (marketplaces.ADAPTERS: store API | Payhip via BrowserEngine)
      verify_listings (public page shows title) → store_sync → marketing (Bluesky) → metricool_export (CSV)
      deploy_site → dashboards (operations.html, dashboard.html)
```

- `ops.py`: queue primitives. `autopilot.py`: which jobs, how often, in what order. `control.py`: START/PAUSE/RESUME/STOP over the single `paused` flag.
- `publishing/marketplaces.py`: approval states and the adapter registry. New marketplace = new adapter; official API first, browser only where the API lacks the feature and terms allow it.
- `browser/engine.py`: the only place Playwright is launched. Private profile, site allowlist, money/ads page block, human-check hand-off, no page text used as instructions (`docs/BROWSER_AUTOMATION.md`).
- `progress.py` + `progress` table: research, production and publishing record live progress (real item counts; `total` NULL when unknown). `autopilot.run()` marks leftovers from a dead worker "interrupted".
- `control_center.py`: the owner's control window (`yieldflow center`). 127.0.0.1-only server on port 8770 serving `control_center_page.html`; reuses `monitor.snapshot()` for status and calls the same library functions as the CLI for actions (`control`, `publishing.marketplaces`, `pipeline`, `store`, `ops`). Every `/api/*` and `/file/*` request needs a per-launch random token; POSTs must be JSON with a matching Origin; Host header checked; one action at a time; idle shutdown after 15 minutes. Never reads or writes the go-live switches or secrets.
- `monitor.py`: read-only snapshot of jobs, progress, product journeys, research scores, uploads, sales and events. Terminal view (`yieldflow monitor`) and a 127.0.0.1-only page (`yieldflow monitor --web`, `monitor_page.html`, textContent rendering, Host check, GET only, idle shutdown). Opens the database read-only; probes the run lock with a momentary shared lock.
- Details for the owner: `docs/OPERATIONS.md`.

## Local AI runtime

Ollama runs as a system service on the laptop, bound to `127.0.0.1:11434`, with `OLLAMA_NO_CLOUD=1`, one model loaded at a time, and starts at boot (`deploy/setup-local-ai.sh`). Default model Qwen 3.5 4B (Apache 2.0). Details and measurements: `docs/LOCAL_AI.md`. YieldFlow never needs Claude or any paid AI service at runtime.

## Pause, shutdown and resume

- **Pause** (`yieldflow pause`): stops new stages, while the own store and Payhip keep selling and delivering.
- **Shutdown:** systemd sends SIGTERM and YieldFlow finishes or abandons the current stage. Committed stages are never redone. An abandoned stage re-runs from the beginning, which is safe because stages are idempotent and files are written atomically.
- **Boot:** the timer starts a run 3 minutes after login, and the run picks up the oldest unfinished product.

## Pricing and topic choice

- **Evergreen first.** A topic counts as evergreen when its busiest month over the past year is at most 1.6× its median month, measured from real Wikipedia page views. Evergreen topics are always picked before seasonal ones.
- **Price.** Prices are set just below the cheaper end of real competitor prices, never below `min_price` (2.99) or above `max_price` (9.99). Without competitor data, YieldFlow uses the owner default, or else the labelled fallback (3.99).
- **Competitor data source.** There is no compliant automatic source, so the owner types in prices they saw (`yieldflow comps`). Each listing package links to the relevant searches. Phase 6 adds price tuning from YieldFlow's own sales.
- A low price helps conversion, but nothing can guarantee bestseller status.

## Selling and tax (Payhip)

- Payhip Free Forever takes 5% per sale, plus PayPal fees. There is no monthly fee.
- Payhip collects and remits **EU and UK digital VAT**. Other taxes (US sales tax, AU/NZ/CA GST and others) are only collected if the owner configures rates, and the owner remits them. This is listed in `SETUP_CHECKLIST.md` item 4 and must be resolved before live sales.
- Payhip is not a merchant of record, so the owner is the seller.

## Constraints verified against current platform terms (2026-12-16)

| Assumption | Reality | Source |
|---|---|---|
| Payhip can create products by API | No. The API covers coupons and licence keys only | payhip.com/api-reference |
| Payhip can notify sales | Yes. `paid` and `refunded` webhooks, retried hourly for 3 hours. The `signature` is SHA-256 of the API key and does not cover the payload | help.payhip.com/article/115-webhooks |
| Payhip buttons on own site | Yes, through the official `payhip.js` and `payhip-buy-button` embed | help.payhip.com/article/101-embed-buttons |
| Payhip handles all tax | No, only EU and UK digital VAT | help.payhip.com/article/174, /127 |
| Etsy API can supply competitor prices | Not for this use. The API terms bar automated extraction or analysis of listing data without Etsy's written permission | etsy.com/legal/api |
| Gumroad can create products by API | No. `POST /v2/products` is not implemented | Gumroad API docs |
| Etsy is free to list | No. It charges $0.20 per listing and may charge a setup fee | etsy.com/legal/fees |
| X has a free posting tier | No. It is pay-per-use: $0.015 per post, $0.20 per post with a URL | docs.x.com pricing |
| The Reddit API is free for this | No. The free tier is non-commercial only | Reddit Data API terms |
| The Pinterest API posts publicly | Only with Standard access, which requires review | developers.pinterest.com access tiers |
| GitHub Pages can host the shop | No. E-commerce is not allowed | docs.github.com Pages limits |
| The Cloudflare Workers/Pages free plan is enough | Yes for a static site. Workers allow 100k requests a day, 10 ms CPU per request and 5 crons | developers.cloudflare.com |

Re-check before building each integration.

## Planned components

- **Phase 3, own store and sales ledger:** built (see `docs/PAYMENTS.md`). Next: a first real sandbox purchase once the owner has connected PayPal and Cloudflare.
- **Phase 4, research engine:** built (see `docs/RESEARCH.md`). Possible later sources, each only if its terms permit: Google Trends (if alpha access is granted), Stack Exchange, Hacker News, YouTube Data API (free quota), Bluesky search, and the site's own Cloudflare Web Analytics. Collectors write to `signals`. Candidate scoring cites signal IDs, and briefs are generated from candidates that clear thresholds.
- **Phase 5, marketing:** built (see `docs/MARKETING.md`). `marketing/bluesky.py` (AT Protocol, account self-labelled `bot`) and `marketing.run_marketing` (rate-limited, pause-aware, owner switch, posts recorded in `marketing_posts`), plus SEO tags, sitemap and robots.txt from `storefront.build`. A Pinterest adapter waits on Standard access approval.
- **Phase 6, learning:** a funnel per product (views → Payhip clicks → sales). Configurable rules decide when to revise or unlist, and winning traits feed back into scoring.

## Security requirements

- No secrets in git. Secrets live in `secrets.toml` (mode 600). Do not put the PayPal account email in the repo.
- Escape all generated text in HTML. Accept only `https://payhip.com/b/<key>` product links.
- PayPal webhooks are verified with PayPal's postback API and de-duplicated by event ID. Payhip webhooks are checked against Payhip's signature, and Payhip figures are reconciled against Payhip's own dashboard.
- Least-privilege Cloudflare token: Pages, D1 and Workers KV Storage, Edit only. No R2, no billing scopes.
- Payment security measures are listed in `docs/PAYMENTS.md`.
