# Implementation assessment: marketplace-first

_2026-12-28. What YieldFlow already had, what could stay, what had to change, and
what was done about it._

## The finding that shaped the work

The brief named Payhip, Gumroad and Amazon KDP, in that order. Their official pages
show that Payhip and Gumroad put a product in front of their own shoppers only
**after** it has sold ($50 and $100). A business without its own audience can't
start there. Amazon shows a new paperback in its search within about 3 days, with
no sales needed. So the order of work became: the engine, then Amazon's book
package, then the rest. Sources:
[capability matrix](MARKETPLACE_CAPABILITY_MATRIX.md).

## What could be reused, and was

| Existing part | Reused as |
|---|---|
| Job queue, 30-minute timer, crash recovery, PAUSE/STOP (`ops.py`, `autopilot.py`, `control.py`) | Unchanged. The stop switch is now also checked before every single write to a marketplace |
| Approval queue and adapters (`publishing/marketplaces.py`, `listings` table) | The core of the distribution engine |
| Gumroad API client (`publishing/gumroad.py`) | Extended with changes to live products, pictures, categories and checks through the API |
| Research engine and its free sources (`research/`) | Same sources, new scoring |
| Local AI, PDF, Word, Excel, pictures, quality checks | Unchanged. The planner and the book are built from the same checked text |
| Own store with PayPal (`storeworker/`, `store.py`) | Unchanged. It now also hosts the pictures Gumroad fetches |
| Payhip webhook, listing sheets, copy-paste helper | Kept. The Control Center has copy buttons too |
| Control Center, monitor, dashboards | Same window and safeguards, new tabs and wording |
| Credentials in `secrets.toml` | Unchanged |

## What had to change

| Problem found | What was done |
|---|---|
| No route to a first buyer without marketing | Amazon paperback packages: planner, print-ready inside and cover, checks, sheet, pictures of the inside |
| Approval was per marketplace, and nothing could be switched off | Approve once and tick marketplaces; a switch and limits for each one |
| Listing text was the same everywhere and wasn't recorded | A central catalogue with one versioned listing per marketplace, and a log |
| Changes to live products didn't reach the marketplaces | Sent automatically to Gumroad and the own store; for the others the owner gets one clear request |
| Being on sale and being findable were mixed up | Eligibility is tracked apart, per product, with its source |
| Sales lived in two tables, and Amazon and Google had no route in | One ledger, plus imports for four kinds of report |
| Fees were partly unknown, and revenue looked like earnings | Published fee rates, labelled estimates, and revenue, net and estimated profit as three figures |
| Research gave points for library books and forum talk as if they were buyers | Interest and buyers are scored apart, and the owner's own sales count most |
| Nothing was learned from sales | Daily suggestions, and results per shelf feed the next research run |
| Sell mode and the daily pin (pull request 17) relied on social media | Sell mode posts nothing; pins and prepared posts are off by default |
| Outdated facts in the docs (Gumroad's API, Payhip's taxes) | Corrected, with sources |

## The brief, section by section

| Section | Where | State |
|---|---|---|
| 1. Business requirements | `CLAUDE.md`, `publishing/fees.py` | Nothing that costs money was added |
| 2. Approve, then publish and distribute | `publishing/marketplaces.py` | Automatic on Gumroad and the own store; prepared for the others |
| 3. Payhip | `publishing/payhip.py`, `eligibility.py`, `sales_import.py` | Its API can't add products, so uploads stay by hand; sales and progress are tracked |
| 3. Gumroad | `publishing/gumroad.py` | Complete through the official API; never run against the real one |
| 3. Amazon KDP | `publishing/books.py`, `render/` | Complete package; upload by the owner, because Amazon offers no other way |
| 3. Other marketplaces | `publishing/capabilities.py` (`NOT_ADDED`) | Google Play Books prepared, off by default; 12 others looked at and left out, with reasons |
| 4. Capability matrix | `docs/MARKETPLACE_CAPABILITY_MATRIX.md` | Four classes, every rule with its source; a test keeps matrix and code in step |
| 5. Distribution engine | `catalogue.py`, `distribution.py`, `marketplaces.py`, `eligibility.py` | Built |
| 6. Free discovery | `publishing/discovery.py`, `improve.py`, `docs/DISCOVERY.md` | Built; its effect on real shoppers is unknown |
| 7. Sales and money | `finance.py`, `sales_import.py` | Built |
| 8. Research and improvement | `research/evaluate.py`, `research/market.py`, `improve.py` | Built; needs real sales to learn from |
| 9. Statuses and plain English | `distribution.py` (`LABELS`), `center_data.py`, `plain.py` | All nine, each with a sentence |
| 10. Security and cost | limits, allowlists, tokens never logged | Tested |
| 11, 12. Procedure and deliverables | `DEVELOPMENT_STATUS.md`, this page, the pull request | Done |

## What no code can solve

- Amazon, Payhip, Google and Ko-fi accept uploads only from the owner.
- Tax details, bank details and identity checks belong to the owner.
- Whether anyone buys. The next step is real products on sale, not more code.
