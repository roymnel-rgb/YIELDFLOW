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
| **Gumroad** *(new)* | Fully automatic after your approval, through Gumroad's official API: draft, files, cover, publish, verify, sales. `publishing/gumroad.py` | 10% + $0.50, plus card processing (30% if the buyer came through Gumroad Discover) | **Gumroad is the merchant of record**: it handles sales tax and VAT | Bank or PayPal, as Gumroad offers in your country |
| **Ko-fi** *(new, off by default)* | You upload from a ready-made sheet and record the link with `yieldflow listed`. `publishing/manual_listing.py` | 5% + PayPal fee | **Yours**: Ko-fi does not collect or remit sales tax or VAT | Straight to PayPal |

### Gumroad: official API, never a browser robot

- **Correction (2026-12-19).** The first version of this page said Gumroad's
  API can't create products. That came from an out-of-date third-party
  mirror of Gumroad's docs (mintlify.com/antiwork/gumroad). It is wrong.
  Gumroad's own documentation (gumroad.com/api) and its public source code
  (github.com/antiwork/gumroad: `config/routes.rb`,
  `app/controllers/api/v2/links_controller.rb`, `files_controller.rb`,
  `covers_controller.rb`) show:
  - `POST /v2/products` creates a product; `draft=true` keeps it
    unpublished (otherwise it goes on sale at once). Scope `edit_products`.
  - Files: `POST /v2/files/presign`, upload the bytes to the Amazon S3
    addresses it returns, `POST /v2/files/complete`, then attach with
    `PUT /v2/products/:id` (`files[][url]`; the list replaces all files).
  - Covers: `POST /v2/products/:id/covers` with a public image `url` (its
    other option needs Gumroad's website upload flow).
  - `PUT /v2/products/:id/enable` publishes. Gumroad refuses until the
    account has a payout method, which only you can add.
  - The laptop check also found `POST /v2/products` answers 401 without a
    token, while a made-up path answers 404, so the endpoint is live.
- **How YieldFlow uses it** (`GumroadMarketplace`): only for listings you
  approved. It looks for a product with exactly the same title first and
  adopts an unpublished one rather than creating a second. It creates a
  draft, uploads and attaches the files, adds the cover when a public copy
  exists (your own store's image), checks the price Gumroad saved, then
  publishes. Each step is recorded, so a power cut resumes where it stopped.
  Verification and sales use `GET /v2/products` and `GET /v2/sales`. The
  client allows only those calls (`ALLOWED` in `publishing/gumroad.py`):
  no refunds, deleting, disabling, offer codes or payout calls, and file
  bytes go only to Amazon S3 addresses.
- **Gumroad's Terms of Service** (gumroad.com/terms, last updated 15 Dec
  2026), section 14, prohibit using "manual or automated software or other
  means to access, 'scrape,' 'crawl' or 'spider' any pages contained in the
  Services". That is about its web pages, so YieldFlow never drives
  gumroad.com in a browser; the documented API is the permitted route.
- **Gumroad's own MCP connector** (gumroad.com/mcp, listed in Claude's and
  ChatGPT's connector directories, OAuth access) lets an AI assistant draft
  products from a name, price and description, publish or unpublish them,
  and read sales and payouts. Its page says to add product files in Gumroad
  before publishing, so it doesn't upload files. It confirms Gumroad intends
  software to create and publish products. YieldFlow doesn't use it because
  it needs an AI assistant running each time, and YieldFlow must work on
  its own; the API token route does the same and also uploads files.

### Ko-fi: by hand only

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
