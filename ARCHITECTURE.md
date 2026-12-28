# Architecture

_Updated 2026-12-28 for the marketplace-first change (section "Marketplace Distribution Engine"). See `DEVELOPMENT_STATUS.md` for what is built and how far it was really run, `docs/MARKETPLACE_CAPABILITY_MATRIX.md` for what each marketplace allows, and `docs/PAYMENTS.md` for the own store's payment design._

## Design principles

1. **Marketplaces first.** Existing marketplaces bring the shoppers, take the payment and deliver. YieldFlow makes the products, writes each marketplace's listing, publishes where an official API allows it, prepares everything where it doesn't, and reads the sales back.
2. **Split by availability need.** Everything a buyer needs is always on and free: the marketplaces, and YieldFlow's own store (a Cloudflare Pages worker with D1 and Workers KV on the free plan). The laptop does the slow work (research, AI generation, QA, listings, analytics) whenever it is on. Nothing a buyer needs depends on it.
3. **Real data only.** Every demand, price or sales figure has a named source and a timestamp (CLAUDE.md).
4. **Fail closed on cost.** When a free quota runs out, YieldFlow pauses and never pays. The LLM client refuses non-local endpoints.
5. **Swappable integrations.** One adapter per marketplace, checkout and marketing behind small interfaces, so any of them can be replaced without touching generation or QA.
6. **Checkpointed, resumable work, plus a kill switch.**

## System overview

```
 research ─► make ─► QA ─► catalogue ─► owner approves once ─► distribution engine ─► sales ─► improve
    ▲                                                                                              │
    └─────────────────────────── what sold, and what didn't ◄──────────────────────────────────────┘

 distribution engine
   published by YieldFlow (official API):   Gumroad · own store (Cloudflare)
   package ready, the owner uploads:        Amazon KDP · Payhip · Google Play Books · Ko-fi
 sales come back through
   Gumroad's API · Payhip and PayPal webhooks · imported reports (Amazon, Google)
```

The laptop and the own store in more detail:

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
            ──► published        owner uploads by hand      Payhip sends its sales here, too
        storefront.build ──► store_setup.deploy (wrangler)  /img/: pictures Gumroad fetches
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
| `publishing/capabilities.py` | What each marketplace officially allows, with a source for every rule; the four classes; writes the capability matrix. |
| `publishing/catalogue.py` | The central catalogue: one record per product, and per marketplace the exact title, text, keywords, category and price with a version and a log. |
| `publishing/discovery.py` | Writes those listings within each marketplace's limits, from facts about the product. Banned words and claims. |
| `publishing/distribution.py` | Switches per marketplace, speed limits, the owner's nine statuses. |
| `publishing/marketplaces.py` | One adapter per marketplace: approve, publish, update, verify, retry. |
| `publishing/eligibility.py` | Progress towards Payhip's and Gumroad's own marketplaces, and what only the owner can confirm. |
| `publishing/fees.py` | Published fee rates: what one sale leaves. |
| `publishing/books.py` | The Amazon paperback and Google Play package: details, checks, upload sheets, 2-books-a-week limit. |
| `publishing/gumroad.py` | Gumroad official API client (method + path allowlist): create draft, upload files, pictures, publish, change, list products and sales. |
| `publishing/payhip.py`, `publishing/manual_listing.py` | Listing packages and upload sheets for by-hand uploads (Payhip, Ko-fi, Gumroad fallback); link checks. |
| `render/planner.py`, `render/bookcover.py`, `render/previews.py` | The write-in planner, the full paperback cover, and pictures of the real inside pages. |
| `sales_import.py` | Reads the sales reports the owner downloads (Amazon, Google, Payhip, Gumroad), without buyers' names or addresses. |
| `finance.py` | One ledger over every marketplace: gross, fees, royalties, refunds, net, estimated profit, and up to when figures are known. |
| `improve.py` | Suggestions from real sales, and each shelf's results for research. |
| `research/market.py` | Similar products seen for sale, with date and link. |
| `sell.py` | Sell mode and its narrow auto-approval. |
| `storefront.py` | Static site containing published products only: PayPal buttons (own store), Payhip buttons, recovery page, and a test-store banner in sandbox. |
| `deploy.py` | Cloudflare Pages deploy through the official wrangler CLI. Runs only when the content hash changes. With the store set up, it delegates to `store_setup.deploy`. |
| `storeworker/` | The store itself (JavaScript, runs on Cloudflare): `index.js` (routes, checkout, delivery, webhooks, admin API), `paypal.js` (Orders v2 and webhook verification), `util.js`, `schema.sql` (D1). |
| `store.py` | Laptop side of the store: `StoreClient` (admin API), `push_product` / `sync_products` (publishing and price sync), `sync_sales`, `report`. |
| `store_setup.py` | One-command setup (D1, KV, Pages project, schema, PayPal webhook, encrypted secrets) and deploy, using wrangler and the PayPal REST API. |
| `pipeline.py` | Stage machine, retries (3 tries, then `failed`), stop-signal handling, single-instance lock, site rebuild. |
| `research/http.py` | Polite HTTP: identifying User-Agent, per-host pacing, retry and backoff, URL and timestamp on every response. |
| `research/sources.py` | Source registry (used and excluded, with reasons) and collectors for Wikimedia Pageviews, MediaWiki, Open Library and Hacker News. |
| `research/evaluate.py` | 0–100 score (interest, do people pay, is it worth making), level of proof, confidence, rejection rules, plain-English answers labelled observed, estimate or no data. |
| `research/engine.py` | Discover → dedupe → collect → evaluate → advance. Scheduled, pause-aware. |
| `research/dashboard.py` | Local HTML dashboard of opportunities, evidence and sources. |
| `pricing.py` | Price decision: override → competitor prices → owner default → fallback. Records the case used. Estimates payout after fees. |
| `cli.py` | Every command (`yieldflow --help`). |

## Marketplace Distribution Engine (2026-12-28)

```
finished product (QA passed)
   └─ catalogue.details(product, marketplace)      title, text, keywords, category, price; versioned
        └─ listings row per marketplace            pending_approval
             └─ marketplaces.decide()              the owner ticks marketplaces and approves once
                  ├─ Gumroad, own store            claim row ► API calls, step by step ► published ► verified
                  │                                 later changes: pending_changes() ► push_updates()
                  └─ Amazon, Payhip, Google, Ko-fi  package built ► "Your turn" ► owner uploads ► link ► live
```

- **One row per product and marketplace** (`listings`, primary key) is what prevents duplicates. A row is claimed before anything is sent; every API step is recorded, so a crash resumes instead of starting again; a draft with the same title is adopted; a link or marketplace id can't belong to two products.
- **Retries:** busy or offline waits longer each time and stops after 8 tries; other problems stop after 3. One marketplace never holds up the others.
- **Emergency stop:** PAUSE/STOP is checked before every product and every write. Each marketplace also has its own switch (`marketplace_settings`).
- **Limits:** `[limits]` in `config.toml`, counted from `listing_log`, never above the marketplace's own ceiling.
- **Log:** `listing_log` is append-only and shown in the Control Center.
- **Eligibility is not publication:** a product can be on sale and still be invisible to the marketplace's own shoppers. `eligibility.Discovery` works that out from the ledger and from what the owner confirmed, and says "not known" otherwise.
- **Money:** `finance.ledger()` merges the own store's ledger, Gumroad's API and imported reports into one shape. Revenue, net and estimated profit are separate figures. Imported figures always say so, and sales are "known" only up to the day a report covers.

## Autonomous operation (Phase 6a, 2026-12-18)

```
systemd timer ─► yieldflow run ─► autopilot.run()
   ops.recover()  (jobs left "running" by a power cut → queued; 5 interruptions → failed)
   ops.schedule() (periodic jobs due; nothing when STOPPED)
   ops.run_worker(): claim (atomic, kill switch) → handler → done | retry w/ back-off | failed | waiting_owner
      research → produce (pipeline stages + editable DOCX/XLSX/CSV/ZIP + QA) → listings (pending_approval)
      owner approves ─► publish (marketplaces.ADAPTERS: Gumroad API, own store API; packages for the rest)
      store_sync → gumroad_sales → deploy_site → verify_listings → improve (daily)
      dashboards (operations.html, dashboard.html); social media jobs only if switched on
```

- `ops.py`: queue primitives. `autopilot.py`: which jobs, how often, in what order. `control.py`: START/PAUSE/RESUME/STOP over the single `paused` flag.
- `publishing/marketplaces.py`: approval states and the adapter registry. New marketplace = new adapter; official API first. No marketplace is opened in a browser today.
- `browser/engine.py`: the only place Playwright is launched. Not used by any scheduled job since Payhip blocked it (2026-12-19). Private profile, site allowlist, money/ads page block, human-check hand-off, no page text used as instructions (`docs/BROWSER_AUTOMATION.md`).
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
- **Competitor data source.** There is no compliant automatic source while the app runs. Prices come from dated searches made during development (`research/observations.toml`) and from what the owner types in (`yieldflow observe`, `yieldflow comps`). Price changes after real sales are suggested by `improve.py`.
- **Paperbacks** are 9.99 (`[kdp] price`), because Amazon pays 60% of the list price from there and 50% below.
- A low price helps conversion, but nothing can guarantee bestseller status.

## Selling and tax

Who collects sales tax and VAT, with sources, is in the capability matrix: Amazon and Gumroad do it themselves, Payhip does except in four US states, on the own store and Ko-fi it is the owner's job, and for Google Play Books it isn't clear. Income tax is always the owner's. Step 5 of `SETUP_CHECKLIST.md` and `docs/TAX_AND_LEGAL_GEORGIA.md` are for the owner and an accountant.

## Constraints verified against current platform terms (2026-12-16)

| Assumption | Reality | Source |
|---|---|---|
| Payhip can create products by API | No. The API covers coupons and licence keys only | payhip.com/api-reference |
| Payhip can notify sales | Yes. `paid` and `refunded` webhooks, retried hourly for 3 hours. The `signature` is SHA-256 of the API key and does not cover the payload | help.payhip.com/article/115-webhooks |
| Payhip buttons on own site | Yes, through the official `payhip.js` and `payhip-buy-button` embed | help.payhip.com/article/101-embed-buttons |
| Payhip handles all tax | Mostly, corrected 2026-12-28: EU, UK and Canada, and US states except CO, MO, MS and WY since 1 July 2026 | help.payhip.com/article/392-us-sales-tax |
| Etsy API can supply competitor prices | Not for this use. The API terms bar automated extraction or analysis of listing data without Etsy's written permission | etsy.com/legal/api |
| Gumroad can create products by API | Yes, corrected 2026-12-19: products, files, covers and publishing | gumroad.com/api |
| Amazon KDP or Google Play Books can be published by API | No (2026-12-28) | capability matrix |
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
- **Phase 6, learning:** built (`improve.py`, `research/evaluate.py`). Waiting for real sales to learn from.

## Security requirements

- No secrets in git. Secrets live in `secrets.toml` (mode 600). Do not put the PayPal account email in the repo.
- Escape all generated text in HTML. Accept only `https://payhip.com/b/<key>` product links.
- PayPal webhooks are verified with PayPal's postback API and de-duplicated by event ID. Payhip webhooks are checked against Payhip's signature, and Payhip figures are reconciled against Payhip's own dashboard.
- Least-privilege Cloudflare token: Pages, D1 and Workers KV Storage, Edit only. No R2, no billing scopes.
- Payment security measures are listed in `docs/PAYMENTS.md`.
