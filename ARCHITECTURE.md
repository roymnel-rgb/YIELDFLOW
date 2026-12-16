# Architecture

_Updated 2026-12-16 for the owner's Payhip decision. See `DEVELOPMENT_STATUS.md` for what is built._

## Design principles

1. **Split by availability need.** Payhip runs checkout, payment (PayPal only, no Stripe, per the owner) and delivery, and its store page works on its own. Cloudflare Pages serves the storefront. Both are always on and free. The laptop does the slow work (research, AI generation, QA, preparing listings, analytics) whenever it is on. Nothing a buyer needs depends on the laptop.
2. **Real data only.** Every demand, price or sales figure has a named source and a timestamp (CLAUDE.md).
3. **Fail closed on cost.** When a free quota runs out, YieldFlow pauses and never pays. The LLM client refuses non-local endpoints.
4. **Swappable integrations.** Publishing, checkout and marketing sit behind small interfaces (`publishing.Publisher`), so they can be replaced without touching generation or QA.
5. **Checkpointed, resumable work, plus a kill switch.**

## System overview

```
 Owner's laptop (Zorin OS)                               Always on, free
 ───────────────────────────────                         ───────────────────────────────
 systemd user timer (boot+3 min, every 30 min)
   └─ yieldflow run  (single-instance lock, pause-aware)
        research (weekly) ──► briefs/*.toml ◄── Wikimedia Pageviews API
        briefs/*.toml ──► ingest (evidence required)      Cloudflare Pages  <name>.pages.dev
        new ──► generated   Ollama (local, Qwen3.5-4B)      static storefront, product pages
            ──► rendered    reportlab PDFs, Pillow images   payhip.js buy buttons
            ──► qa_passed / qa_failed                              │
            ──► awaiting_publish  listing-queue/<id>/              ▼
                                 │  owner: ~2 min manual    Payhip (Free Forever)
                                 ▼  publish on Payhip       checkout → PayPal Business
            ──► published ◄── yieldflow mark-published      instant file delivery
        storefront.build ──► deploy (wrangler, on change) ► EU/UK VAT collected+remitted
 SQLite ~/yieldflow-data/yieldflow.sqlite3                  webhooks (Phase 3) ─► Pages Function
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
| `storefront.py` | Static site containing published products only. |
| `deploy.py` | Cloudflare Pages deploy through the official wrangler CLI. Runs only when the content hash changes. |
| `pipeline.py` | Stage machine, retries (3 tries, then `failed`), stop-signal handling, single-instance lock, site rebuild. |
| `research/wikipedia.py` | Wikimedia Pageviews client. Sequential requests with an identifying User-Agent. |
| `research/runner.py` | Seeds → measurements (`signals`) → qualifying briefs, evergreen first. Respects the weekly cap, the interval and pause. |
| `pricing.py` | Price decision: override → competitor prices → owner default → fallback. Records the case used. Estimates payout after fees. |
| `cli.py` | `yieldflow init/status/list/show/pause/resume/run/retry/mark-published/set-price/comps/reprice/research/deploy-site`. |

## Local AI runtime

Ollama runs as a system service on the laptop, bound to `127.0.0.1:11434`, with `OLLAMA_NO_CLOUD=1`, one model loaded at a time, and starts at boot (`deploy/setup-local-ai.sh`). Default model Qwen 3.5 4B (Apache 2.0). Details and measurements: `docs/LOCAL_AI.md`. YieldFlow never needs Claude or any paid AI service at runtime.

## Pause, shutdown and resume

- **Pause** (`yieldflow pause`): stops new stages, while the storefront and Payhip keep selling.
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

- **Phase 3, sales ledger:** a Cloudflare Pages Function at a secret path receives Payhip `paid` and `refunded` webhooks. It checks the signature and stores each event in Workers KV (free). The laptop pulls events into a `sales` table, and a local read-only dashboard shows gross, Payhip fee, PayPal fee and net from real events only.
- **Phase 4, more demand collectors** (official APIs only). Wikipedia Pageviews is built. Planned: Stack Exchange, Hacker News, YouTube Data API (free quota), Bluesky search, and the site's own Cloudflare Web Analytics. Collectors write to `signals`. Candidate scoring cites signal IDs, and briefs are generated from candidates that clear thresholds.
- **Phase 5, marketing:** a Bluesky adapter (AT Protocol, account labelled as automated) and a Pinterest adapter (official API after Standard approval). Both are rate-limited and pause-aware. SEO pages are built per product.
- **Phase 6, learning:** a funnel per product (views → Payhip clicks → sales). Configurable rules decide when to revise or unlist, and winning traits feed back into scoring.

## Security requirements

- No secrets in git. Secrets live in `secrets.toml` (mode 600). Do not put the PayPal account email in the repo.
- Escape all generated text in HTML. Accept only `https://payhip.com/b/<key>` product links.
- Webhooks get a secret URL path plus a signature check, and the sales ledger reconciles against Payhip's sales export.
- Least-privilege Cloudflare token (Pages: Edit only).
