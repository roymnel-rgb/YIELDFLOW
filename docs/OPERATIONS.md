# Running YieldFlow on its own

_Added 2026-12-18. Code: `src/yieldflow/ops.py` (job queue), `src/yieldflow/autopilot.py` (what runs), `src/yieldflow/control.py` (controls), `src/yieldflow/ops_dashboard.py`, `src/yieldflow/publishing/marketplaces.py` (approvals)._

## Controls

| Command | What happens |
|---|---|
| `yieldflow start` | Starts YieldFlow from any state and switches on the 30-minute timer. |
| `yieldflow pause` | Finishes the current step, then starts nothing new. Queued work waits. |
| `yieldflow resume` | Carries on after a pause. |
| `yieldflow stop` | Like pause, and also ends the running pass and stops scheduling. Only `start` undoes it. |

None of these affects buyers. The own store, Payhip checkout and downloads run on Cloudflare and Payhip, not the laptop.

## What runs, and how often

The systemd timer runs `yieldflow run` at boot and every 30 minutes. Each run is one pass of the job queue:

| Job | Every | Does |
|---|---|---|
| research | 6 h (research itself re-runs every `interval_days`) | Finds and scores opportunities from permitted free sources |
| produce | each pass | Local AI content, PDFs, DOCX, XLSX, CSV, ZIP, images, QA, listing package |
| publish | each pass | Publishes listings **you approved** |
| verify_listings | 1 h | Opens each public product page and checks it shows the title |
| store_sync | each pass | Price changes to the own store, copies the sales ledger |
| marketing | 1 h | Bluesky post if switched on (max 1 a day) |
| metricool_export | daily (file every 25 days) | Metricool CSV if switched on |
| deploy_site | each pass | Deploys the storefront when it changed |
| dashboards | each pass | `operations.html` and `dashboard.html` |

## Why shutting the laptop down is safe

- Every change is one SQLite transaction (WAL, `synchronous=FULL`). Files are written to a temporary name, then renamed.
- Products move through stages that each commit their result, so an interrupted stage simply runs again.
- A job claimed when the power went is found "running" at the next start and put back in the queue. That counts as an interruption, not a failure. After 5 interruptions the job is marked failed, so a job that crashes the machine can't loop forever.
- On shutdown systemd sends SIGTERM; YieldFlow stops between steps.

## Errors and retries

A failing job is retried with growing waits (2, 4, 8 minutes... up to 6 hours), up to its limit (3 or 5 tries), then marked failed and shown on the dashboard. A problem in one job never stops the others. If the local AI is down, production waits 15 minutes and tries again at no cost. Jobs that need you (sign-in, CAPTCHA, 2-step code, a duplicate found on Payhip) wait in "needs you" without using up tries. `yieldflow jobs` lists them; `yieldflow jobs retry <id>` runs one again.

## Approvals

Every finished product gets a listing per marketplace (Payhip, and your own store once it exists), waiting for your approval. `yieldflow listings` shows them. Look at the product's folder in `~/yieldflow-data/listing-queue/`, then `yieldflow approve <product>` (or `--marketplace payhip`), or `yieldflow reject <product>`. The next run publishes it; `yieldflow publish` does it now. Your own store's `auto_publish = true` counts as approval for the own store only. Setting `[publishing] require_approval = false` turns approvals off; it is on by default and YieldFlow never changes it.

## Dashboard

`yieldflow ops --open` opens `~/yieldflow-data/operations.html`: the current state, what needs you, products by stage, listings and their status, promotion posts and scheduled posts, real sales (test sales shown apart), the job queue and recent errors. It is rebuilt every pass. It shows "no data" rather than estimates.

## Money safeguards

- No code path can pay for anything. There is no paid API client in YieldFlow, the browser blocks billing, upgrade, checkout, payout and ads pages on every site, and Metricool is used only on its Free plan, through a file you import.
- PayPal stays the payment method (own store PayPal Checkout; Payhip pays out to PayPal). Live payments still need your own `mode = "live"` and `go_live = true`.
- YieldFlow never opens or changes payout settings.
