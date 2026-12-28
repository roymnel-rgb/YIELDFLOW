# Storefront status

> **Older report.** It describes 2026-12-21. Where products are sold now: [docs/MARKETPLACES.md](docs/MARKETPLACES.md). Today's state: [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).

_Checked 2026-12-21 13:45 UTC. Nothing here is inferred from code alone._

| Storefront | Account | Products live | Can take real money? | Tax handled | Evidence |
|---|---|---|---|---|---|
| Own store `yieldflow-printables.pages.dev` | Cloudflare free + PayPal sandbox app | 1 (camping) in **test mode** | **No** (PayPal sandbox) | No (owner is seller) | Page answers 200, shows "Test store: payments use the PayPal sandbox"; `robots.txt` = `Disallow: /`; `store-state.json` `deployed_env: sandbox`; `secrets.toml` has only sandbox PayPal keys. |
| Gumroad `royalmanor.gumroad.com` | exists, email confirmed | **0** | **No**: `can_publish: false`, missing payout method | Yes (merchant of record) | Gumroad connector `get_account` / `list_products`, 2026-12-21. Balance $0, minimum payout $100. |
| Payhip | exists (API key saved) | **0** | Unknown: PayPal connection on Payhip not confirmed | Yes (EU/UK VAT, most US states) | `listings` rows for Payhip all `pending_approval`; no `payhip_url` on any product. |
| Ko-fi | not set up | 0 | No | **No** | Off by default (no tax handling). |

## Gumroad drafts (created 2026-12-21 with the owner's approval, "Option A")

Created through Gumroad's official connector as **unpublished drafts** (not for sale, not public): title, $3.99, category, summary, 10 tags, a fuller "What's inside / Who it's for / Files you get" description with an AI-assistance note.

| Product | Draft URL (live once published) | Category | Cover | Files |
|---|---|---|---|---|
| Family Camping Trip Prep Checklist | https://royalmanor.gumroad.com/l/family-camping-checklist | Self Improvement → Outdoors | yes | not yet |
| Home Maintenance Planner: Monthly, Seasonal & Yearly Tasks | https://royalmanor.gumroad.com/l/home-maintenance-planner | Self Improvement → Crafts & DIY | not yet | not yet |
| Daily and Weekly Time Management Planner Checklist | https://royalmanor.gumroad.com/l/time-management-planner | Self Improvement → Productivity | not yet | not yet |

The titles match YieldFlow's listings exactly, so once the owner adds a Gumroad token and approves for Gumroad, YieldFlow's adapter **adopts** these drafts (no duplicates), uploads the PDF and ZIP files from the laptop, and publishes. Covers for the other two need a public image address: the owner can drag `images/cover-1600x1200.png` from each product folder into Gumroad's editor.

## Checkout verification

- **Own store:** the full flow (PayPal sandbox payment → download page → files → `yieldflow sales --sync`) worked on 2026-12-19 with the owner's sandbox buyer account. This is PayPal's official test mechanism. Live mode has never been used.
- **Gumroad:** can't be tested until a product is published. Gumroad has no sandbox; per the owner's instruction, nobody may buy his products to fake a sale. Verification will be: product page answers 200 for a logged-out visitor, shows price and a working "I want this!" button, and the file list appears in Gumroad's product editor. Optionally a **100% discount code** used once by the owner tests delivery without any money moving; it must be excluded from sales figures (Gumroad reports it as a $0 sale, which YieldFlow's ledger keeps at $0).
- **Payhip:** same as Gumroad once listed.

## Product pages publicly accessible?

| Product | Own store (test) | Gumroad | Payhip |
|---|---|---|---|
| Family Camping Trip Prep Checklist | 200, test banner | none | none |
| Home Maintenance Planner | not published | none | none |
| Daily and Weekly Time Management Planner Checklist | not published | none | none |

## Fees per $3.99 sale (documented, deducted only from genuine sales)

- Gumroad direct sale: 10% + $0.50 + payment processing (about 2.9% + $0.30) → roughly **$2.67** net. Discover sales: 30% flat (Gumroad pricing page).
- Payhip Free plan: 5% + PayPal 3.49% + $0.49 → roughly **$3.16** net.
- Own store, PayPal live: 3.49% + $0.49 → roughly **$3.36** net, but no sales-tax collection.

Fee figures are from the platforms' public pricing pages as recorded in `docs/MARKETPLACES.md` and `docs/PAYMENTS.md`; recheck before relying on them.
