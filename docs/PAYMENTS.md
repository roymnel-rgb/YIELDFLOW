# Storefront, payments and delivery

_Researched and built 2026-12-16 (Phase 3). Every platform claim below was checked against the official documentation on that date. Re-check before relying on it, because platforms change their terms._

> **Since 2026-12-28 the marketplaces come first** ([MARKETPLACES.md](MARKETPLACES.md)). This store has no shoppers of its own. It stays because it hosts the pictures Gumroad needs, receives Payhip's sales messages, and leaves the most from a sale if you ever switch it to live payments.

## Decision (2026-12-16)

YieldFlow runs **its own store on Cloudflare's free plan** with **PayPal Checkout** (official Orders v2 REST API) for payment. **Payhip stays** as a second channel: it serves EU and UK buyers, because it collects and pays their VAT, and it gives you Payhip's marketplace page.

| Requirement | How it is met |
|---|---|
| 1. No upfront spend | Cloudflare Workers/Pages free plan, D1 and Workers KV need no card. PayPal Business has no setup fee. |
| 2. No subscriptions | No monthly fee anywhere. R2 storage is not used, because it requires a subscription checkout. |
| 3. No listing fees | The own store has none. Payhip Free Forever has none. |
| 4. Automatic publishing | `yieldflow store publish`, or `auto_publish = true`, uploads files and listings through the store's admin API. Payhip still needs a 2-minute manual publish, because its API cannot create products. |
| 5. PayPal payments | PayPal Checkout buttons. Money goes straight to your PayPal Business account. |
| 6. Secure automatic delivery | After the server confirms the capture: an unguessable link that expires and has a download limit, revoked on refund or dispute. |
| 7. Open 24/7 | Everything runs on Cloudflare. The laptop is only needed to make products. |
| 8. Sales reporting | Ledger in D1 → `yieldflow sales --sync`. It shows actual PayPal fees, refunds, disputes, and test money kept separate. |
| 9. Price and listing updates | `yieldflow reprice` / `comps`. The next `yieldflow run` pushes the new price. Checkout always charges the server's current price. |
| 10. Commissions OK | PayPal's fee per sale. Payhip's 5% applies only to sales made on Payhip. |

## What was checked

| Option | Finding (official source, 2026-12-16) | Verdict |
|---|---|---|
| **Payhip API** | [API reference](https://payhip.com/api-reference): only **coupons** and **licence keys**. "Currently supports only the Coupon and License Key resources". There are no product, price or file endpoints. [Webhooks](https://help.payhip.com/article/115-webhooks): `paid`, `refunded`, `subscription.created`, `subscription.deleted`. Its `signature` field is SHA-256 of your API key. | It can't publish automatically. Kept for EU/UK buyers. Its webhooks feed the ledger. |
| **Gumroad API** | On 2026-12-16 an outdated third-party copy of its docs said products can't be created. That was wrong: [Gumroad's own API page](https://gumroad.com/api) creates products, uploads files and publishes. | Used since 2026-12-19. |
| **Ko-fi shop** | [Ko-fi fees](https://help.ko-fi.com/hc/en-us/articles/360002506494-Does-Ko-fi-take-a-fee): 5% on shop sales on the free plan, plus PayPal fees. No API for creating shop items is documented. | Manual publishing again. Built on 2026-12-19, off by default. |
| **Lemon Squeezy** | [Getting paid](https://docs.lemonsqueezy.com/help/getting-started/getting-paid): no longer accepting sign-ups; shutting down on 31 March 2027. | Excluded. |
| **PayPal** | REST APIs with sandbox and live ([get started](https://developer.paypal.com/api/rest/)). Orders v2 create and capture are called server-side ([Orders API](https://developer.paypal.com/api/rest/integration/orders-api/)). Webhooks are verified with `POST /v1/notifications/verify-webhook-signature` (the [current method](https://developer.paypal.com/community/blog/paypal-has-updated-its-webhook-verification-endpoint)). US fees ([merchant fees, 23 Nov 2026](https://www.paypalobjects.com/marketing/ua/pdf/US/us-merchant-fees-23-november-2026.pdf)): **3.49% + $0.49** per sale with no monthly fee. Refunds are free, but the original fee isn't returned. **The dispute fee is $15.** | Used. |
| **Cloudflare Workers / Pages** | [Free plan](https://developers.cloudflare.com/workers/platform/pricing/): 100,000 requests a day and 10 ms CPU per request. Static assets are free and unlimited. Pages Functions count as Workers. | Used. Only `/api/*` and `/d/*` run code (`_routes.json`). |
| **Cloudflare D1** | [Free plan](https://developers.cloudflare.com/d1/platform/pricing/): 5 M rows read and 100,000 rows written a day, 5 GB. | Used for orders, the ledger and download rights. |
| **Workers KV** | [Free plan](https://developers.cloudflare.com/kv/platform/pricing): 100,000 reads and 1,000 writes a day, 1 GB. [Values](https://developers.cloudflare.com/kv/platform/limits) up to 25 MiB. | Used for product PDFs. A few KB each. |
| **Cloudflare R2** | [Getting started](https://developers.cloudflare.com/r2/get-started/index.md): "Complete the checkout flow to add an R2 subscription". | Excluded (cost guard). |

## How a purchase works

```
Buyer's browser                     Store worker (Cloudflare)                 PayPal
  click PayPal button ───────────▶  POST /api/orders {product_id}
                                    price read from D1 (never from browser) ─▶ create order (DIGITAL_GOODS)
                     ◀── order id + one-time claim secret (hash stored in D1)
  approve in PayPal popup ─────────────────────────────────────────────────▶ buyer approves
  ───────────────────────────────▶  POST /api/orders/:id/capture {claim}
                                    claim checked; buyer country checked
                                    (EU/UK → Payhip, nothing charged)       ─▶ capture (PayPal-Request-Id = capture-:id)
                                    amount, currency, product, payee verified
                                    ledger row (UNIQUE capture id) + grant
                     ◀── /d/<token>  (only SHA-256 of token stored; 7 days, 10 downloads)
                                    webhooks ◀──────────────────────────────── capture / refund / reversal / dispute
                                    verified by PayPal postback, de-duplicated by event id
```

## Security measures (owner's list → code)

- **No banking or PayPal passwords.** YieldFlow never asks for them. PayPal access is an app's client ID and secret, which you create on PayPal's own site (the official OAuth client-credentials method).
- **Protected credentials.** Secrets live in `~/yieldflow-data/secrets.toml` (mode 600) on the laptop and in Cloudflare's encrypted secrets (`wrangler pages secret bulk`) for the store. They never go into the repository, `wrangler.toml` or the website (`tests/test_store.py` checks this). The store's admin token is generated locally, and the store compares it in constant time.
- **Server-side verification.** `index.js captureOrder()` captures on the server, then checks capture status, amount, currency and product against the order it created. Orders are created with your own app credentials, so the payee is always your account. On a mismatch the sale is recorded as `mismatch` and **nothing is delivered**.
- **Webhook authenticity.** `PayPal.verifyWebhook()` sends the exact raw event to PayPal's verification endpoint, along with your webhook ID. Unverified events get a 401 and change nothing. Payhip events must carry Payhip's signature.
- **No duplicate processing.** `webhook_events` has a primary key on the event id, and `sales` is `UNIQUE(channel, external_id)`. Capture uses a fixed `PayPal-Request-Id`, so a retried capture can't charge twice. "Already captured" is handled.
- **No unauthorised downloads.** Tokens are 256-bit random, and only their hash is stored. The token has to be presented, isn't expired, has downloads left and belongs to a completed sale, and this check-and-count is one atomic SQL statement. Files are served only by the worker from KV and are never public. A checkout claim secret stops someone who only knows an order ID from collecting the files. Recovery needs the order ID plus the buyer's PayPal email, allows 10 tries per order, and shows the same message for every failure.
- **Refund and dispute awareness.** A full refund, reversal, denial or new dispute revokes download links and is logged in `sale_events`. Partial refunds are recorded and keep access. Disputes appear under "Needs your attention" in `yieldflow sales`.
- **Accurate records.** PayPal's own reported fee and net amounts are stored. Payhip sales note that PayPal's fee is unknown. Sandbox sales are stored with `env = sandbox` and never counted as earnings. Buyer emails stay on the server, are used only for recovery and are never synced to the laptop.
- **Live payments need two switches.** `mode = "live"` *and* `go_live = true` in `config.toml`. The worker also needs both `PAYPAL_ENV=live` and `LIVE_PAYMENTS_ENABLED=yes`. Otherwise it uses PayPal's sandbox, and the store shows a "Test store" banner with `noindex`.

## Tax routing

PayPal doesn't collect sales tax or VAT. Payhip does collect EU and UK VAT. By default, buyers whose PayPal address is in the EU or UK are offered your Payhip page **before** any money is taken (`route_to_payhip_countries` in `config.toml`). Since 1 July 2026 Payhip also collects US state sales tax as a marketplace facilitator (except Colorado, Missouri, Mississippi and Wyoming) and Canadian tax, but only on sales made through Payhip. On this store you are the seller. Whether you owe tax on it, in Georgia, other US states or elsewhere, is a question for you and an accountant: see [TAX_AND_LEGAL_GEORGIA.md](TAX_AND_LEGAL_GEORGIA.md) and step 5 of `SETUP_CHECKLIST.md`. Routing uses the buyer's PayPal account country, which won't always match where they live.

## Tests

- `node --test tests/store/*.test.mjs`: 20 tests on the worker with in-memory D1/KV and a fake PayPal. They cover purchase, price tampering, claim check, idempotent capture, `ORDER_ALREADY_CAPTURED`, amount mismatch, region routing, pending captures, webhook signature, duplicates and raw-body handling, refund, partial refund, dispute, webhook-before-capture, unknown orders, recovery and its rate limit, admin auth and validation, price updates, email-free export, Payhip webhooks, the live-mode guard, and noindex.
- `pytest tests/test_store.py`: 10 tests covering publishing, file-change detection, price sync, auto-publish switch, storefront, sales sync and report, live switches, plain-English requirements, and the whole `store setup` sequence with secrets kept out of files.
- `YIELDFLOW_E2E=1 pytest tests/test_store_e2e.py` runs on **Cloudflare's real Workers runtime** locally (`wrangler pages dev`, local D1/KV), with a mock PayPal. It covers publishing from the laptop, buying, downloading the real PDF, the admin API refusing without a token, a refund webhook revoking the download, and sales syncing back as test money. It passed on 2026-12-16 and also runs in CI.

## Limitations (read before going live)

1. **Not yet run against real PayPal or Cloudflare.** Both need your accounts (see `SETUP_CHECKLIST.md`). The PayPal flow and webhook verification are tested only against a mock that follows PayPal's documented shapes. The first sandbox purchase after `yieldflow store setup` is the real test.
2. **The PayPal buttons haven't been clicked in a real browser.** PayPal's script can't be loaded in the development environment.
3. **No receipt email from the store.** Sending email for free isn't available on this stack. Buyers get the link on screen, PayPal emails its own receipt with the order ID, and `/recover.html` re-issues links.
4. **Free quotas are the ceiling.** Abuse, such as scripted order creation, could exhaust the day's free D1 writes. The store would then fail until midnight UTC. It never upgrades or pays. Workers KV allows 1,000 file uploads a day.
5. **Payhip's webhook signature is the hash of your API key.** It doesn't sign each payload, so anyone who learns that hash could forge Payhip sale records. They could not get downloads, because Payhip delivers its own files. Payhip figures should be checked against Payhip's dashboard.
6. `_worker.js` as a folder, and `_routes.json`, were confirmed with Cloudflare's local runtime, not yet on a real deployment.
7. PDFs only, 25 MiB maximum per file.
