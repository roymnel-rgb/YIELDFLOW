# Running YieldFlow on its own

_Added 2026-12-18, updated 2026-12-28 for the marketplaces. Code: `src/yieldflow/ops.py` (job queue), `src/yieldflow/autopilot.py` (what runs), `src/yieldflow/control.py` (controls), `src/yieldflow/ops_dashboard.py`, `src/yieldflow/publishing/distribution.py` (switches, limits, statuses), `src/yieldflow/publishing/marketplaces.py` (approve, publish, update, check)._

## Controls

| Command | What happens |
|---|---|
| `yieldflow start` | Starts YieldFlow from any state and switches on the 30-minute timer. |
| `yieldflow pause` | Finishes the current step, then starts nothing new. Queued work waits. |
| `yieldflow resume` | Carries on after a pause. |
| `yieldflow stop` | Like pause, and also ends the running pass and stops scheduling. Only `start` undoes it. |

**Pause and Stop are the emergency stop for every marketplace.** They are checked before every product and before every write, so a pause takes effect in the middle of a pass. To stop only one marketplace, switch it off: `yieldflow marketplaces off gumroad`, or the switch in the Marketplaces tab. YieldFlow then leaves it alone.

None of these affects buyers. What is on sale stays on sale: the marketplaces, the own store and the downloads don't run on the laptop.

## What runs, and how often

The systemd timer runs `yieldflow run` at boot and every 30 minutes. Each run is one pass of the job queue:

| Job | Every | Does |
|---|---|---|
| research | 6 h (research itself re-runs every `interval_days`) | Finds and scores opportunities from permitted free sources |
| produce | each pass | Local AI content, PDFs, DOCX, XLSX, CSV, ZIP, images, QA, listing package |
| publish | each pass | Publishes listings **you approved** where a marketplace has an API, gets the upload files ready for the others, and sends out changes to live listings |
| verify_listings | 1 h | Checks that each live product is still there and shows the right title |
| store_sync | each pass | Price changes to the own store, copies its sales |
| gumroad_sales | 1 h | Copies your products' Gumroad sales, with Gumroad's own fee (read-only) |
| deploy_site | each pass | Deploys the storefront when it changed |
| improve | daily | Suggestions from your real sales ([DISCOVERY.md](DISCOVERY.md#when-something-doesnt-sell)) |
| marketing, metricool_export, promotions | off | Social media tools, only if you switch them on ([MARKETING.md](MARKETING.md)) |
| dashboards | each pass | `operations.html` (reloads itself every minute) and `dashboard.html` |

## Why shutting the laptop down is safe

- Every change is one SQLite transaction (WAL, `synchronous=FULL`). Files are written to a temporary name, then renamed.
- Products move through stages that each commit their result, so an interrupted stage simply runs again.
- A job claimed when the power went is found "running" at the next start and put back in the queue. That counts as an interruption, not a failure. After 5 interruptions the job is marked failed, so a job that crashes the machine can't loop forever.
- On shutdown systemd sends SIGTERM; YieldFlow stops between steps.

## Errors and retries

A failing job is retried with growing waits (2, 4, 8 minutes... up to 6 hours), up to its limit (3 or 5 tries), then marked failed and shown on the dashboard. A problem in one job never stops the others. If the local AI is down, production waits 15 minutes and tries again at no cost. `yieldflow jobs` lists them; `yieldflow jobs retry <id>` runs one again.

Each product on each marketplace also has its own tries, so one problem never holds up the rest. If the marketplace is busy or offline, YieldFlow waits a little longer each time and stops after 8 tries, about two days in all. Any other problem stops after 3. Then the product says **Publication failed**, why, and has a **Try again** button. A listing that needs you (a missing access token, for example) waits without using up tries.

## Approvals

Every finished product gets one line per marketplace that is switched on, waiting for your approval. In the Control Center you read the product, tick the marketplaces and approve **once**. In a terminal: `yieldflow approve <product>`, or `--marketplace kdp,gumroad` for some of them, or `yieldflow reject <product>`.

After that, Gumroad and your own store happen by themselves on the next run (`yieldflow publish` does it now). For Amazon, Payhip, Google Play Books and Ko-fi, YieldFlow gets everything ready and the product appears under **Your turn**, because those sites give software no way to add products.

Your own store's `auto_publish = true` counts as approval for the own store only. Setting `[publishing] require_approval = false` turns approvals off; it is on by default and YieldFlow never changes it. While 10 finished products wait for you, YieldFlow doesn't start new ones.

## What the statuses mean

| Status | What it means |
|---|---|
| Waiting for approval | Finished and checked. Nothing happens until you say yes |
| Approved for publication | Your yes is noted. It goes out on the next run, or waits its turn because of a limit |
| Publishing | YieldFlow is uploading it now, or you sent a book in and Amazon is checking it |
| Published successfully | On sale |
| Publication failed | YieldFlow stopped trying, or Amazon said no. The reason is next to it |
| Awaiting account authentication | Something has to be connected once, such as your Gumroad access token |
| Awaiting marketplace eligibility | On sale, but the marketplace doesn't show it to its own shoppers yet. It says what is missing |
| Sales detected | At least one real copy was sold there |
| Action required | Your turn: an upload, or a change to copy across |

"Rejected by you", "Not selected" and "Switched off" mean that nothing happens, by your choice.

**If Amazon refuses a book,** press **It was refused** (or `yieldflow submitted <product> kdp --refused`). The book then counts as failed, with the date. **Try again** gets the files once more if you can put the reason right. The other marketplaces carry on either way.

## Limits

Safety limits, so that a mistake can never flood a marketplace. In `config.toml` under `[limits]`, or `[limits.gumroad]` for one marketplace:

| Limit | Default |
|---|---|
| New products a day, for each marketplace | 3 (Gumroad itself allows your account 10) |
| Changes to live listings a day | 20 |
| Pause between requests | 1 second |
| New paperbacks a week | 2, [Amazon's own rule](https://kdp.amazon.com/en_US/help/topic/G202172740) |

The same product can't be listed twice: there is one record per product and marketplace, it is claimed before anything is sent, a draft with the same title is taken over instead of copied, and one link can't belong to two products. Everything that happens to a listing is written to a log (`listing_log`), shown in the Marketplaces tab.

## Sales

Gumroad, Payhip and your own store report sales by themselves (Payhip only through your own store's address). Amazon and Google don't let software read sales, so you download their report once a month and import it in the **Sales** tab, or with `yieldflow import-sales <file>`. An imported figure always says that it was imported, and up to which day it counts. How the money is worked out: `src/yieldflow/finance.py`, and [MARKETPLACES.md](MARKETPLACES.md).

## Live monitor (watch it work)

_Added 2026-12-19. Code: `src/yieldflow/monitor.py`, `src/yieldflow/monitor_page.html`, `src/yieldflow/progress.py`._

| Command | What you get |
|---|---|
| `yieldflow monitor` | A live view in the terminal, refreshed every 2 seconds. Ctrl+C closes it; YieldFlow keeps running. |
| `yieldflow monitor --web` | The same as a live page in your browser, refreshed every 3 seconds. Also in the app menu as **YieldFlow Monitor**. |
| `yieldflow monitor --once` | One snapshot, printed once. |

What it shows:

- **What YieldFlow is doing now**: the job that is running and for how long, or "idle, waiting for the next run", and when the timer starts the next run.
- **Progress bars** for market research (ideas checked out of ideas due, and which one), making products (steps done out of steps left, and which product and step) and uploads (products handled out of approved). When the amount of work isn't known yet, the bar moves without a percentage instead of guessing one.
- **Each product's journey** in 7 steps: Written → Designed → Checked → Listing ready → Approved by you → Uploaded → Live, with the command to run when it needs you.
- **Market demand**: when research last ran, how many ideas are worth making or rejected, and the best scores with the sources they came from (Wikipedia page views per day, Open Library, Hacker News).
- **Uploads**, **real sales** (test sales shown apart), **what needs you**, and **recent activity** in plain English.

Everything comes from YieldFlow's own database on the laptop. It needs no internet and no paid service. The page is served only to this laptop (`127.0.0.1`), can't change anything, and closes itself 10 minutes after you close the browser tab. If the laptop was switched off in the middle of a job, the monitor says the job was interrupted and resumes on the next run, rather than pretending it is still working.

## Dashboard

`yieldflow ops --open` opens `~/yieldflow-data/operations.html`: the current state, what needs you, products by stage, listings and their status, real sales (test sales shown apart), the job queue and recent errors. It is rebuilt every pass. It shows "no data" rather than estimates.

## Money safeguards

- No code path can pay for anything. There is no paid API client in YieldFlow, the browser blocks billing, upgrade, checkout, payout and ads pages on every site, and Metricool is used only on its Free plan, through a file you import.
- PayPal stays the payment method (own store PayPal Checkout; Payhip pays out to PayPal). Live payments still need your own `mode = "live"` and `go_live = true`.
- YieldFlow never opens or changes payout settings.
