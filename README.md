# YIELDFLOW

YieldFlow makes original digital products on your own laptop and sells them on marketplaces that already have shoppers. It costs nothing up front: no subscriptions, no adverts, no paid AI. You approve products and do the few steps a marketplace allows only to you.

```
Research → make the product → check it → you approve it once → marketplaces → sales → learn from them
```

- **What it makes:** checklists and write-in planners, as printable PDFs, editable Word, Excel and CSV files, and a print-ready paperback.
- **Where it sells:** Amazon KDP (paperbacks, the best route to a first sale), Gumroad (published by YieldFlow itself), Payhip, and if you want them Google Play Books, your own PayPal store and Ko-fi. Each one has its own switch.
- **How buyers find it:** through the marketplaces' own search and recommendations. No posting, no cold messages, no paid promotion.
- **What you see:** where every product stands, what waits for you, real sales, fees, refunds and what is left.

## Start here

| | |
|---|---|
| What you need to do, on one page | [MANUAL_ACTIONS_REQUIRED.md](MANUAL_ACTIONS_REQUIRED.md) |
| The same with every detail | [SETUP_CHECKLIST.md](SETUP_CHECKLIST.md) |
| What each marketplace allows, with sources | [docs/MARKETPLACE_CAPABILITY_MATRIX.md](docs/MARKETPLACE_CAPABILITY_MATRIX.md) |
| Where YieldFlow sells and what a sale leaves | [docs/MARKETPLACES.md](docs/MARKETPLACES.md) |
| How buyers find the products | [docs/DISCOVERY.md](docs/DISCOVERY.md) |
| How it chooses what to make | [docs/RESEARCH.md](docs/RESEARCH.md) |
| How it runs, stops and retries | [docs/OPERATIONS.md](docs/OPERATIONS.md) |
| What really works and what isn't proven yet | [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) |

For development: [ARCHITECTURE.md](ARCHITECTURE.md), [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md), [CLAUDE.md](CLAUDE.md), [docs/IMPLEMENTATION_ASSESSMENT.md](docs/IMPLEMENTATION_ASSESSMENT.md), [docs/LOCAL_AI.md](docs/LOCAL_AI.md), [docs/PAYMENTS.md](docs/PAYMENTS.md).

## Install or update

```bash
git clone https://github.com/roymnel-rgb/yieldflow.git ~/Documents/YIELDFLOW   # first time only
cd ~/Documents/YIELDFLOW && git pull && ./deploy/install-laptop.sh
```

Then open **YieldFlow Control Center** from the app menu. Everything can be done there. YieldFlow works by itself every 30 minutes while the laptop is on.

## Commands, if you prefer a terminal

```bash
yieldflow center                 # the Control Center window
yieldflow status                 # what is ready and what is missing
yieldflow listings               # where every product stands on every marketplace
yieldflow approve <product>      # approve once, for all marketplaces that are on
yieldflow marketplaces           # switch marketplaces on or off (--matrix: what each one allows)
yieldflow eligibility            # can shoppers find your products there yet?
yieldflow import-sales <file>    # read a sales report from Amazon, Google, Payhip or Gumroad
yieldflow sales                  # sales, fees, refunds and what is left
yieldflow improve                # suggestions from your real sales
yieldflow pause / resume / stop  # the emergency stop; buyers can still buy and download
```
