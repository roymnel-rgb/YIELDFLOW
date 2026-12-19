# Selling to businesses: costed assessment

Written 2026-12-19 for Roy, who asked where large companies and governments buy
what they need and whether YieldFlow could make products for them. Every figure
below has a link and the date it was read. Anything that could not be evidenced
from a free, permitted source is marked **unknown**. Nothing here is a demand or
revenue forecast: the volume tables are arithmetic ("how many sales would it
take"), not predictions of what will happen.

## Short answer

- **Route A (enterprise and government procurement): not now.** Registering is
  free, but winning business needs things a solo, brand-new, $0 operation does
  not have: a sales history, insurance, a contracting officer's or buyer's
  invitation, and in some channels a paid plan. The main federal schedule
  (GSA MAS) has a $100,000 five-year minimum-sales rule and its startup path now
  needs a sponsoring federal agency.
- **Route B ($29–$99 business templates through channels YieldFlow already
  has): worth one cheap test.** It costs $0 to make and list. Listings at those
  prices exist, but the only listings found that show real sales were priced far
  lower ($10–$28). So whether buyers pay $29+ for an unknown seller is
  **unknown**, and only a real listing can answer it.

## Route A: where big organisations buy, and what it takes to get in

### Federal government

| Step | What it is | Cost / barrier | Source (read 2026-12-19) |
|---|---|---|---|
| SAM.gov registration + Unique Entity ID | Required before bidding on federal contracts. Renew every 365 days. | **Free** on SAM.gov. Third-party "registration services" charge for the same thing; avoid them. | [SBA basic requirements](https://legacy.sba.gov/federal-contracting/contracting-guide/basic-requirements); [SAM.gov entity registration](https://sam.gov/entity-registration); [SSA bulletin: "There is no charge for creating or renewing a SAM account"](https://content.govdelivery.com/accounts/USSSATTW/bulletins/4054ec9) |
| Micro-purchases | Agencies may buy small items, usually by government purchase card, below the micro-purchase threshold. | Threshold raised to **$15,000** from 1 Oct 2025. Buyers still have to find you; there is no marketplace where they browse unknown sellers' templates. | [GSA SmartPay bulletin 002](https://smartpay.gsa.gov/guidance-and-audits/smart-bulletins/002/); [Federal Register 2025-16412](https://www.federalregister.gov/documents/2025/08/27/2025-16412/federal-acquisition-regulation-inflation-adjustment-of-acquisition-related-thresholds) |
| GSA Multiple Award Schedule (MAS) | The long-term federal "catalogue" contract. | Normally needs two years of corporate experience. The **Startup Springboard** relaxes that, but since Refresh 33 (Oct 2026) only for FASt Lane (IT) offers **sponsored by a federal agency**. Minimum sales criteria still apply. | [GSA Startup Springboard](https://www.gsa.gov/buy-through-us/purchasing-programs/multiple-award-schedule/help-with-mas-contracts-to-sell-to-government/roadmap-to-get-a-mas-contract/startup-springboard) |
| MAS minimum sales | Contract can be cancelled if sales are too low. | **$100,000 in the first 60 months**, then $125,000 per 60 months (amended 2024). | [Winvale summary](https://info.winvale.com/blog/minimum-sales-criteria-conundrum?hs_amp=true) (secondary source; the primary is the MAS solicitation on SAM.gov) |
| Payment terms | When you get paid. | Federal agencies pay **30 days** after a proper invoice. | [Treasury Prompt Payment FAQ](https://fiscal.treasury.gov/payments-from-government/prompt-payment/faqs) |

### State of Georgia

| Step | Cost / barrier | Source (read 2026-12-19) |
|---|---|---|
| Register as a supplier in **Team Georgia Marketplace** to receive bid notices by NIGP code. | No fee mentioned on the state's page. Registration only gets you bid notices; you still win by bidding. | [DOAS supplier registration](https://doas.ga.gov/state-purchasing/supplier-registration-bid-notices) |
| Insurance on contracts | The state publishes insurance and bonding guidelines; the file could not be read here, so the exact limits are **unknown**. | [DOAS SPD-SP048 guidelines](https://doas.ga.gov/sites/default/files/assets/State%20Purchasing/Stage%203%20Documents/SPD-SP048InsuranceandBondingGuidelines.docx) |

### Corporations

| Channel | What it is | Cost / barrier | Source (read 2026-12-19) |
|---|---|---|---|
| SAP Business Network (Ariba) | Where many large companies send purchase orders and receive invoices from suppliers they already chose. | **Standard account free.** Enterprise account is a subscription plus volume fees (amounts not published on the page). It is not a store buyers browse for new sellers. | [SAP supplier pricing](https://www.sap.com/products/business-network/suppliers/pricing.html) |
| Amazon Business | Amazon's B2B marketplace with business pricing. | Needs a **Professional selling account at $39.99/month**, which breaks the no-subscription rule. Whether template downloads can be sold there: **unknown**. | [Sell on Amazon Business](https://sell.amazon.com/programs/amazon-business) |
| Direct vendor onboarding | Being added as an approved vendor by a company's procurement team. | Contracts commonly require insurance: "Most contracts require at least $1,000,000 worth of general liability coverage" (an insurer's page). Premium cost: **unknown** (not quoted without a paid application), and any premium breaks the zero-spend rule. Security questionnaires and references are typical but their exact demands vary by buyer: **unknown**. | [Hiscox: contract insurance requirements](https://www.hiscox.com/small-business-insurance/contract-insurance-requirements) |

### Verdict on Route A

A solo operator with no spending, no track record and no references cannot
realistically win enterprise or government contracts today. The free
registrations (SAM.gov, Team Georgia Marketplace, an Ariba standard account) cost
nothing and can be done later if a buyer asks for them, but on their own they
bring no sales. It is also not something YieldFlow can automate: bids, contracts
and vendor questionnaires are legal commitments that only Roy can sign.

If Roy ever wants to explore it, Georgia Tech's **APEX Accelerator** gives free
help with government contracting ("All of the services provided by APEX are free",
[Inquirer, 2024](https://www.inquirer.com/business/small-business/apex-accelerators-federal-government-contracts-aid-20240415.html);
[DoD on the Georgia Tech APEX Accelerator](https://business.defense.gov/Engage/News/Article/3671838/georgia-tech-apex-accelerator-hosts-osbp-leaders)).

## Route B: $29–$99 business templates and toolkits

### What it costs to make

| Item | Cost | Notes |
|---|---|---|
| Writing | $0 | Local model via Ollama (already set up, `docs/LOCAL_AI.md`). |
| DOCX / XLSX / CSV / ZIP files | $0 | Already built in Phase 6a (open-source libraries). |
| Listing | $0 | Payhip Free Forever and the own store have no listing fee. |
| Electricity | Small; exact figure **unknown** until measured | Georgia residential average: **16.27 ¢/kWh** (Sep 2026, [EIA table 5.6.A](https://www.eia.gov/electricity/monthly/epm_table_grapher.php?+t=epmt_5_6_a)). Formula: laptop watts × hours ÷ 1000 × $0.1627. Example only, not measured: 100 W for 2 hours = 0.2 kWh ≈ 3 cents. |
| Roy's review time | Not money, but real | Business templates need careful reading. See "risks" below. |

### Real listings found (read 2026-12-19)

| Listing | Channel | Price | Sales or reviews shown |
|---|---|---|---|
| [Complete HR Toolkit 2027, 490 templates](https://www.etsy.com/listing/4593236736) | Etsy | $27.99 (on sale from $39.99) | 7 ratings; shop 49 sales in 2 months |
| [Business Plan Template](https://www.etsy.com/listing/825777017/business-plan-template-business-planner) | Etsy | $10.05 | 104 reviews; shop 2.6k sales |
| [Etsy search "business plan templates"](https://www.etsy.com/market/business_plan_templates) | Etsy | $0.99–$24.00 for the 8 listings shown | 5,000+ results |
| [Employee Handbook + SOPs](https://simplesystemslab.gumroad.com/l/mhshhq) | Gumroad | $29 | Not shown |
| [Core Pack 1: Business Essentials](https://systemaflow.gumroad.com/l/rovpv) | Gumroad | £75 | Not shown (reviews section empty) |
| [Executive Operations Suite Bundle](https://townsendoperations.gumroad.com/l/executive-operations-bundle) | Gumroad | $129 | Not shown |
| [SME HR, Admin & Safety Compliance Bundle](https://www.getly.store/product/sme-hr-admin-safety-compliance-bundle) | Getly | $49 | Not shown (52 views) |
| [Standard Operating Procedure Template](https://urbackend.gumroad.com/l/standard-operating-procedure-sop) | Gumroad | $9 | Not shown |

What this shows: sellers **ask** $29–$129 for business bundles. What it does not
show: that anyone **pays** those prices. The two listings with visible sales were
$10 and $28, and the $28 one bundles 490 templates. Demand at $29+ for a new
seller is **unknown**.

### Fees per sale on each channel

Fee rules (read 2026-12-19):
own store = PayPal 3.49% + $0.49 ([PayPal US fees, Nov 2026](https://www.paypalobjects.com/marketing/ua/pdf/US/us-merchant-fees-23-november-2026.pdf));
Payhip Free Forever = 5% + PayPal ([Payhip billing](https://help.payhip.com/article/102-billing-and-upgrading));
Gumroad = 10% + $0.50 plus 2.9% + $0.30 card processing, or a flat 30% on Discover marketplace sales ([Gumroad fees](https://gumroad.com/help/article/66-gumroads-fees.html));
Etsy = $0.20 listing + 6.5% transaction + 3% + $0.25 US processing, Offsite Ads 15% when attributed (optional below $10,000/yr sales), and a set-up fee that "may be required" with no amount given ([Etsy fees policy](https://www.etsy.com/legal/fees/); [Etsy processing](https://help.etsy.com/hc/en-us/articles/115015628847-What-are-Payment-Processing-Fees-for-Selling-on-Etsy));
Notion Marketplace = 8% + $0.40, after a waitlist approval that "may take a few months" ([Notion help](https://www.notion.com/help/selling-on-marketplace)).

What Roy keeps from one sale (calculated from the rules above):

| Channel | $29 | $49 | $99 |
|---|---|---|---|
| Own store (PayPal) | $27.50 | $46.80 | $95.05 |
| Payhip Free + PayPal | $26.05 | $44.35 | $90.10 |
| Notion Marketplace | $26.28 | $44.68 | $90.68 |
| Etsy, no Offsite Ads | $25.80 | $43.89 | $89.14 |
| Gumroad direct | $24.46 | $41.88 | $85.43 |
| Etsy with Offsite Ads | $21.45 | $36.55 | $74.30 |
| Gumroad Discover | $20.30 | $34.30 | $69.30 |

Etsy's possible set-up fee would break the zero-upfront rule if charged, so Etsy
stays out unless it is waived for Roy's account.

### Volume needed to matter (arithmetic, not a forecast)

Sales per month needed on Payhip Free + PayPal to reach a given monthly amount:

| Monthly target | at $3.99 (today, ~$3.16 net) | at $29 | at $49 | at $99 |
|---|---|---|---|---|
| $100 | 32 | 4 | 3 | 2 |
| $500 | 159 | 20 | 12 | 6 |
| $1,000 | 317 | 39 | 23 | 12 |

The higher price needs far fewer buyers, which is why it is worth testing. It
does not mean those buyers exist.

### Risks specific to business templates

- **Legal content.** HR policies, employee handbooks and contracts touch
  employment law that differs by state. A local model can get it wrong and the
  QA step cannot check legal accuracy (it already missed factual errors in the
  checklists). Recommendation: avoid legal documents; stick to operational
  tools (SOPs, checklists, trackers, planners, budgets) and add a clear
  "not legal advice" note.
- **Trust.** Business buyers paying $29+ look for previews, reviews and a real
  seller. A new store has none yet.
- **Pricing code.** YieldFlow's price range is capped at $2.99–$9.99
  (`src/yieldflow/config.py`, `[pricing] min_price/max_price`). A test at $29
  needs Roy to raise `max_price` in his own `config.toml`; no code change is
  needed and none is made in this PR.

## Recommendation and cheap test

1. **Skip Route A** for now. No registrations, no insurance, no bids.
2. **Test Route B with one product for 60 days at $0 cost:** a "small business
   operations toolkit" (for example SOP templates, onboarding checklist,
   weekly planner, simple budget and KPI tracker in DOCX/XLSX) built by the
   existing pipeline, read by Roy, priced at $29, listed on Payhip and the own
   store, promoted only through the free Bluesky posts.
3. **How to judge it:** record real views and sales from Payhip and the store
   ledger. Any sale at $29 is evidence; zero sales after 60 days is evidence too
   and means staying with low-priced products. No figure from the test is to be
   estimated; YieldFlow shows "no data" until a sale exists.
4. **Roy's part:** raise `max_price` to at least 29 in `~/yieldflow-data/config.toml`
   for the test, read the toolkit before approving it, and approve it with
   `yieldflow approve <slug> --marketplace payhip` as usual.
