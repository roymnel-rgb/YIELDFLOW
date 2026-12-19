# Where YieldFlow sells, and why not elsewhere

Checked 2026-12-19 against each platform's own terms, help pages and API
docs. Re-check before changing an adapter: terms change. The rule from
CLAUDE.md applies everywhere: official APIs first, browser automation only
where the terms allow it, never anything that costs money up front.

## In use

| Where | How YieldFlow lists | What it costs per $3.99 sale | Tax | Payout |
|---|---|---|---|---|
| **Payhip** | Browser helper on your laptop fills in the form (Payhip has no product API; its terms have no clause against automation). `publishing/payhip_browser.py` | 5% + PayPal fee | Payhip collects EU/UK VAT | PayPal |
| **Own store** (Cloudflare + PayPal) | Fully automatic (official APIs). `store.py` | PayPal fee only | Yours (EU/UK buyers routed to Payhip) | PayPal |
| **Gumroad** *(new)* | You upload (about 3 minutes) from a ready-made sheet; YieldFlow finds the product through Gumroad's official API, records the link, verifies it and copies sales. `publishing/gumroad.py` | 10% + $0.50, plus card processing (30% if the buyer came through Gumroad Discover) | **Gumroad is the merchant of record**: it handles sales tax and VAT | Bank or PayPal, as Gumroad offers in your country |
| **Ko-fi** *(new, off by default)* | You upload from a ready-made sheet and record the link with `yieldflow listed`. `publishing/manual_listing.py` | 5% + PayPal fee | **Yours**: Ko-fi does not collect or remit sales tax or VAT | Straight to PayPal |

### Why Gumroad and Ko-fi are not driven by a browser robot

- **Gumroad's API cannot create products.** `POST /v2/products` is documented
  as "not currently implemented" and returns 404 ("Please create products
  through the Gumroad dashboard"). The API can list products and sales,
  which YieldFlow uses (read-only, GET only, nothing else allowed in code).
- **Gumroad's Terms of Service** (gumroad.com/terms, last updated 15 Dec
  2026), section 14, prohibit using "manual or automated software or other
  means to access, 'scrape,' 'crawl' or 'spider' any pages contained in the
  Services" and automated downloading of data from its pages. Filling in the
  dashboard with Playwright is automated access to those pages, so it would
  put your account at risk.
- **Ko-fi's Terms** (more.ko-fi.com/terms, effective 13 July 2026): "Bots or
  other automatic means must not be used to interact with Ko-fi." Ko-fi has
  no product API (webhooks for payments only). So YieldFlow never opens or
  even fetches a Ko-fi page; the `listed` command is the record.
- **Ko-fi and AI:** Ko-fi allows AI-made products but says presenting
  AI-generated content as human-made goes against its terms
  (help.ko-fi.com "Ko-fi's stance on AI"). Every YieldFlow description
  already ends with an AI note.
- **Ko-fi and tax:** "It is the creator's responsibility to calculate and
  remit the appropriate sales tax or VAT due on their sales"
  (help.ko-fi.com "How tax works on Ko-fi"). An EU or UK buyer on Ko-fi
  creates a VAT duty that Payhip would otherwise handle. That is why Ko-fi
  stays off until you decide (ask your accountant; see SETUP_CHECKLIST step 4).

## Looked at and not used

| Where | Why not |
|---|---|
| **Facebook Marketplace / Facebook & Instagram Shops** | Meta's Commerce Policies prohibit "downloadable digital goods, subscriptions, and digital accounts" (facebook.com/policies_center/commerce). Meta's terms also forbid automated access without permission. Not possible for these products. Facebook *posts* that link to Payhip are fine and are covered by the Metricool plan. |
| **Etsy** | $0.20 listing fee per product, renewed every 4 months: an upfront cost, which your rules exclude. Its API can create listings, so this is the first one to revisit if you ever accept listing fees. |
| **Teachers Pay Teachers** | Announced in October 2026 that it is banning AI-generated resources (Chalkbeat, 15 Oct 2026). |
| **itch.io** | Built for games and creative assets; requires AI disclosure and has removed large amounts of AI-generated uploads. Printable checklists don't fit. |
| **Amazon KDP** (printed low-content books) | Free and allowed with AI disclosure, capped at 3 new titles a day, but no upload API and pays to a bank, not PayPal. Possible later as a manual channel for planner/journal books; not automated. |
| **Lemon Squeezy** | Shutting down 2027-03-31. |
| **Polar, Creem and other Stripe-based checkouts** | Pay out through Stripe; you chose PayPal only. |
| **Sellfy, Shopify, Podia paid plans, Stan** | Monthly subscriptions. |
| **Creative Market** | Shop application and review; 40% commission. Possible later, by hand. |

## Selling to companies

Large companies buy through procurement systems (SAP Ariba, Coupa), cloud
marketplaces (AWS, Microsoft, Google, which sell software, not printables)
and, for government, SAM.gov and the Georgia Procurement Registry. All of
these need a registered supplier who signs contracts, answers security and
insurance questionnaires and provides support: work only you can do, so
YieldFlow can't sell there on its own. What it *can* do is make products
small businesses buy (for example office procedures, onboarding and safety
checklists) and sell them in the same shops.
