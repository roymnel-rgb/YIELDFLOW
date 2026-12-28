# Tax and legal duties for a Georgia (US) seller of digital products

**This is research, not legal or tax advice.** It was gathered from official
pages (Georgia Department of Revenue, IRS, Georgia Secretary of State, Payhip
and PayPal) so you know what to ask. **Have an accountant (a CPA or Enrolled
Agent) confirm it before live sales.** Laws and platform policies change; every
claim below links the page it came from and the date it was checked. Where the
official sources don't give a clear answer, this guide says so instead of
guessing.

All sources checked on **2026-12-19** unless a row says otherwise. Section 2b
(Amazon, Gumroad and Google) was added on **2026-12-28**.

---

## The short version

| # | What | Status | Confidence |
|---|------|--------|------------|
| 1 | **Georgia sales tax on your products** | Georgia taxes some digital products since 2024. Whether a printable checklist PDF, a Word template or an Excel tracker is taxable is **not settled** by the official text. | Uncertain: ask the accountant or the Department of Revenue |
| 2 | **Payhip sales** | Since 1 July 2026 Payhip collects and pays US state sales tax for you as a "marketplace facilitator", except in Colorado, Missouri, Mississippi and Wyoming. It also handles EU/UK VAT and Canada. | Clear from Payhip's own pages |
| 2b | **Amazon KDP and Gumroad sales** | Both are the seller to the customer: they collect and pay the sales tax and VAT themselves. **Google Play Books is not clear**, so ask before using it. | Clear for Amazon and Gumroad from their own pages; not settled for Google |
| 3 | **Your own store (PayPal checkout)** | **You** are the seller there. PayPal collects no tax. If your products are taxable in Georgia, sales to Georgia buyers need Georgia sales tax. | Clear that it's on you; whether tax is due depends on row 1 |
| 4 | **Other US states** | Remote sellers usually owe another state's sales tax only above that state's "economic nexus" threshold, commonly about $100,000 a year. Georgia's own threshold is $100,000 or 200 sales. | Clear for Georgia; check each state if own-store sales grow |
| 5 | **Federal income tax and self-employment tax** | Profit is taxable from the first dollar, whether or not you get a 1099-K. Self-employment tax (15.3%) applies once net profit is $400 or more. | Clear |
| 6 | **Estimated quarterly payments** | Needed if you expect to owe $1,000 or more for the year (federal), with a similar $1,000 test for Georgia. | Clear |
| 7 | **Georgia income tax** | Flat 4.99% for 2026. | Clear |
| 8 | **1099-K forms** | PayPal sends one only above $20,000 **and** more than 200 sales a year. Income is taxable either way. | Clear |
| 9 | **Business registration** | A sole proprietor using his own name doesn't register with the state. A trade name (e.g. "YieldFlow Printables") must be filed with the county Superior Court clerk. A city or county business licence / occupation tax may apply. | Clear in principle; check your county and city |

### What to do, in order

1. **Keep records from day one.** Every sale, fee and refund (YieldFlow's
   `yieldflow sales` ledger and PayPal/Payhip reports) and every business
   expense. The IRS expects this for Schedule C.
2. **Book one session with a CPA or Enrolled Agent** and take the questions at
   the end of this file. The most important one is whether your products are
   taxable in Georgia.
3. **Decide how to handle Georgia sales tax on own-store sales**, using the
   answer from step 2. The simplest option is to route all US buyers to Payhip,
   which collects US sales tax for you (see section 2). That takes one config
   line and is the accountant's call to make with you, not YieldFlow's.
4. **Check with your county and city** whether a home-based online business
   needs a business licence or occupation tax certificate.
5. **If you sell under a name other than your own legal name**, file a trade
   name with your county's Superior Court clerk.
6. **Set money aside from every sale** for income and self-employment tax, and
   pay estimated tax quarterly once you expect to owe $1,000 or more.

---

## 1. Georgia sales tax on digital products

**What the law says.** Since 1 January 2024 Georgia treats sales of "specified
digital products", "other digital goods" and "digital codes" to buyers in
Georgia as taxable retail sales, when the buyer gets permanent use (for
example, can download and keep the file).

- Statute: O.C.G.A. § 48-8-2, definitions (34.1) "specified digital products",
  (20.05) "other digital goods", (11.4) "digital code", and (31)(E.1) listing
  their sale as a retail sale. Added by SB 56 (2023).
  [Justia copy of § 48-8-2 (version effective 1 July 2026)](https://law.justia.com/codes/georgia/title-48/chapter-8/article-1/part-1/section-48-8-2/)
- Department of Revenue rule 560-12-2-.118 "Digital Products, Goods, and
  Codes". [Proposed text published by the Georgia DOR](https://dor.georgia.gov/document/document/rule-560-12-2-118-digital-products-goods-and-codes/download)
  (notice dated 1 Nov 2024). The adopted rule was filed 16 April 2025 and
  took effect 6 May 2025, per the
  [Cornell LII copy of Ga. Comp. R. & Regs. r. 560-12-2-.118](https://www.law.cornell.edu/regulations/georgia/Ga-Comp-R-Regs-R-560-12-2-.118).
  (The official Secretary of State rules site, rules.sos.ga.gov, could not be
  reached from the research environment; Cornell LII reproduces it.)

**What is taxable under the rule.**

- *Specified digital products*: digital audio-visual works, digital audio
  works and **digital books**. A digital book is a work "generally recognized
  in the ordinary and usual sense as 'books'".
- *Other digital goods*: artwork, magazines, newspapers, photographs,
  periodicals, video or audio greeting cards, video games and electronic
  entertainment.
- Exempt: prewritten computer software delivered electronically, software as a
  service, internet access, and subscriptions without permanent use.
- Same rate and rules as physical goods: 4% state plus local tax, 6% to 9%
  combined depending on where the buyer is.
  [Georgia DOR rate chart effective 1 July 2025](https://dor.georgia.gov/document/document/general-rate-chart-effective-july-1-2025-through-september-30-2025/download)
  (use the current quarter's chart from the DOR site when filing).

**What this means for YieldFlow's products. UNCERTAIN.** YieldFlow sells
printable checklists and planners (PDF), Word documents, Excel trackers, CSV
lists and ZIP bundles. None of these is named in the statute or the rule.

- A multi-page guide or e-book-like PDF could be a "digital book" (taxable).
- A one- or two-page printable checklist doesn't obviously fit "book",
  "artwork" or any other listed category, so it *may* be outside the tax.
- An Excel or Word template might be argued to be prewritten software
  (exempt), or not.

The official sources don't answer this. Options: ask the accountant, or ask the
Department of Revenue for a written answer (it publishes letter rulings, for
example [LR SUT-2024-02](https://dor.georgia.gov/document/sut-lr/lr-sut-2024-02/download)).
**Until that's confirmed, assume Georgia buyers of your own store may owe
Georgia sales tax**, and don't take live own-store sales from Georgia buyers
without a decision.

**Who must collect.** You live and work in Georgia, so you have a physical
presence here. If your products are taxable, you must register for a Sales and
Use Tax account on the Georgia Tax Center before collecting it.
[How to register a Sales and Use Tax account (Georgia DOR)](https://dor.georgia.gov/how-register-sales-and-use-tax-account).
The [Secretary of State's First Stop Business Guide (Aug 2026)](https://sos.ga.gov/sites/default/files/2026-08/First_Stop_Business_Guide.pdf)
says any business that sells taxable property must get a Sales and Use Tax
Certificate of Registration, and gives the DOR's number: (877) 423-6711.
The DOR page doesn't state a registration fee or a filing frequency.

## 2. What Payhip does and does not handle

Payhip's own pages (checked 2026-12-19):

- **EU and UK VAT on digital products: Payhip handles it.** "We're 100%
  responsible for digital EU/UK VAT." [Payhip: Sales Tax & VAT](https://payhip.com/features/vat-taxes)
- **US state sales tax: Payhip now handles it, from 1 July 2026,** as a
  marketplace facilitator. "Payhip is responsible for collecting and paying US
  sales tax and not you." **Exceptions: Colorado, Missouri, Mississippi and
  Wyoming**, where you'd add a rate and collect, report and pay yourself.
  [Payhip Help: US Sales Tax](https://help.payhip.com/article/392-us-sales-tax)
- **Canada: Payhip handles it** as a "digital platform operator".
  [Payhip: Sales Tax & VAT](https://payhip.com/features/vat-taxes)
- **Other countries (e.g. Australia GST):** not handled automatically. You can
  set your own rates and Payhip gives you a monthly report, but you file and
  pay. Same page.
- **Income tax:** never handled by Payhip. It's yours.
- Payhip's help page adds that a seller with a physical presence in a state
  may still need to file "zero dollar" returns there, and suggests a tax
  professional. **Uncertain:** whether you need a Georgia sales tax account
  if *every* Georgia sale goes through Payhip. The
  [Georgia DOR marketplace facilitator page](https://dor.georgia.gov/marketplace-facilitators)
  describes the facilitator's duties but doesn't say what the marketplace
  seller must still do. Ask the accountant.

> Note: older YieldFlow docs (`docs/PAYMENTS.md`, earlier versions of this
> checklist) say Payhip handles EU and UK VAT only. Payhip's US sales tax
> handling started 1 July 2026 and is the newer fact.

**What this means in practice.** YieldFlow's own store (PayPal checkout) sends
EU and UK buyers to Payhip by default (`route_to_payhip_countries` in
`config.toml`). Adding `"US"` and `"CA"` to that list would send US and
Canadian buyers to Payhip too, so Payhip would handle their sales tax (except
in the four states above). The cost is Payhip's 5% fee on those sales. This is
a business decision for you and the accountant. YieldFlow does not change it
for you.

## 2b. Amazon KDP, Gumroad and Google Play Books

Checked 2026-12-28, when YieldFlow moved to selling mainly through marketplaces.

- **Amazon (paperbacks): Amazon handles it.** Its KDP terms, 5.4.9, make Amazon
  "responsible for collecting and remitting any and all taxes imposed on their
  respective sales of Books to customers". Amazon also sets the final price and
  takes the payment; you receive a royalty.
  [KDP terms and conditions](https://kdp.amazon.com/terms-and-conditions)
- **Gumroad: Gumroad handles it**, as the merchant of record: "we automatically
  handle all sales tax collection and remittance worldwide."
  [Gumroad: Sales tax](https://gumroad.com/help/article/121-sales-tax-on-gumroad)
- **Google Play Books: not clear.** Google's page on purchase tax says that for
  books it may not be the seller of record, and that "individual sellers are
  responsible for determining applicable sales and use taxes".
  [Google Play: Tax information for purchases](https://support.google.com/googleplay/answer/2850368).
  We found nothing in Google's help for publishers that settles it for the US.
  This is one reason Google Play Books is switched off by default.
- **Income tax is still yours everywhere.** Amazon sends US publishers a Form
  1099-MISC by 31 January once royalties pass **$10** across all Amazon
  businesses. [KDP: Year end tax forms](https://kdp.amazon.com/en_US/help/topic/G201990460)

## 3. Sales tax in other US states (economic nexus)

When you sell through your own store, you are the seller. A state can require
an out-of-state seller to collect its sales tax once sales into that state pass
its "economic nexus" threshold, and only if it taxes the product at all (many
states don't tax digital downloads; some do).

- Georgia's own remote-seller threshold, as an example: more than **$100,000**
  in gross revenue **or 200 or more** retail sales into Georgia in the previous
  or current calendar year.
  [Georgia DOR Policy Bulletin SUT-2019-02](https://dor.georgia.gov/document/document-sut-pb/sut-2019-02/download)
  (via the [Out-of-State Sellers page](https://dor.georgia.gov/taxes/sales-use-tax/out-state-sellers)).
- Each state sets its own threshold and its own rule on digital goods. **This
  guide has not checked all 45 sales-tax states.** At early sales levels you
  are very unlikely to reach any of them, but YieldFlow's sales ledger
  records the buyer's country only, not the US state, so ask the accountant
  whether to start tracking it. Sales through Payhip don't count against you
  in the states where Payhip is the facilitator.

## 4. Federal income tax and self-employment tax

- **All profit is taxable**, from the first dollar, whether or not you get a
  1099-K. "All income, no matter the amount, is taxable unless the tax law says
  it isn't – even if you don't get a Form 1099-K."
  [IRS: Form 1099-K FAQs, general information](https://www.irs.gov/newsroom/form-1099-k-faqs-general-information) (page updated 24 Nov 2026)
- As a sole proprietor you report sales, fees and expenses on **Schedule C**
  (Form 1040). [IRS: Forms for sole proprietorship](https://www.irs.gov/businesses/small-businesses-self-employed/forms-for-sole-proprietorship),
  [IRS Publication 334, Tax Guide for Small Business](https://www.irs.gov/publications/p334)
- **Self-employment tax**: 15.3% (12.4% Social Security + 2.9% Medicare) on
  net earnings, due once net earnings from self-employment are **$400 or
  more**. Figured on Schedule SE; half of it is deductible.
  [IRS Topic 554, Self-employment tax](https://www.irs.gov/taxtopics/tc554) (page updated 9 Nov 2026)
- Payhip's 5%, PayPal's fees, and other genuine business costs are normally
  deductible business expenses (Publication 334). Ask the accountant about
  home-office use of the laptop and electricity.

## 5. Estimated quarterly tax

**Federal.** You generally must pay estimated tax if you expect to owe
**$1,000 or more** when you file, after withholding. You avoid the penalty if
your withholding plus estimated payments cover the smaller of 90% of this
year's tax or 100% of last year's (110% if last year's AGI was over $150,000).
2026 due dates: **15 April 2026, 15 June 2026, 15 September 2026, 15 January
2027.** Use Form 1040-ES.
[IRS: Estimated taxes](https://www.irs.gov/businesses/small-businesses-self-employed/estimated-taxes) (page updated 23 Nov 2026),
[2026 Form 1040-ES](https://www.irs.gov/pub/irs-pdf/f1040es.pdf),
[Publication 505](https://www.irs.gov/publications/p505).
If you also have a job, raising your W-4 withholding there is another way to
cover it (Publication 505).

**Georgia.** You must pay Georgia estimated tax if you reasonably expect gross
income above your exemptions and deductions plus **$1,000** of income not
subject to withholding. Due 15 April, 15 June, 15 September and the following
15 January, on Form 500-ES.
[Georgia 2025 Form 500-ES instructions](https://dor.georgia.gov/document/document/2025-500-es-estimated-tax-individuals-and-fiduciaries/download),
[500-ES vouchers by year](https://dor.georgia.gov/500-es-individual-and-fiduciary-estimated-tax-payment-voucher)
(the 2026 instructions weren't read; the 2025 rule is assumed unchanged).

## 6. Georgia income tax

Georgia's individual income tax is a **flat 4.99% for 2026**.
[Georgia DOR: Important tax updates](https://dor.georgia.gov/taxes/important-tax-updates).
Your Schedule C profit flows into your Georgia return (Form 500).

## 7. 1099-K forms from PayPal and Payhip

- **Federal threshold:** a payment platform must file a 1099-K only when your
  payments exceed **$20,000 and more than 200 transactions** in a calendar
  year. The One, Big, Beautiful Bill restored this threshold retroactively.
  Platforms may still send one below it, and some states set lower thresholds.
  [IRS: Form 1099-K FAQs](https://www.irs.gov/newsroom/form-1099-k-faqs-general-information)
- **PayPal** states the same federal threshold, with lower ones only for
  Vermont, Massachusetts, Virginia, Maryland ($600) and Illinois ($1,000 and 4
  transactions). **Georgia isn't listed**, so the federal threshold applies.
  [PayPal: Current Form 1099-K reporting thresholds](https://www.paypal.com/us/cshelp/article/current-form-1099-k-reporting-thresholds-2025-update-help1131)
- **Payhip** sales are paid out through your linked PayPal account.
  **Uncertain:** we found no Payhip page saying whether Payhip itself issues
  1099-Ks, or whether those PayPal payments count towards PayPal's 1099-K. Ask the
  accountant, and keep Payhip's own sales reports either way.
- A 1099-K changes nothing about what you owe. Below the threshold you still
  report all of it.

## 8. Business registration and licences in Georgia

- **State registration:** "Generally, sole proprietorships are not required to
  register with the state."
  [Georgia Secretary of State, First Stop Business Guide (Aug 2026)](https://sos.ga.gov/sites/default/files/2026-08/First_Stop_Business_Guide.pdf)
- **Trade name (DBA):** if you sell under any name other than your own legal
  name, file a trade name with the **Clerk of the Superior Court** in your
  county. It doesn't create a company or protect your personal assets.
  [Georgia.gov: File for a DBA](https://georgia.gov/file-dba-doing-business)
- **Local business licence / occupation tax:** "business licenses may be
  obtained from the county and/or city in which the primary place of business
  would be located." Home-business zoning rules are also local. **Check your
  own city and county**; they vary.
  First Stop Business Guide, above.
- **EIN:** a sole proprietor without employees can usually use their SSN. An
  EIN is free from the IRS if a platform asks for one. (Not researched in
  detail; ask the accountant.)
- **LLC:** optional; it costs a state filing fee and an annual registration,
  so it isn't part of YieldFlow's $0 plan. Ask the accountant whether it is
  worth it for you later.

## 9. Questions to take to the accountant

1. Are my products (printable PDF checklists and planners, Word templates,
   Excel trackers, CSV files, ZIP bundles) taxable in Georgia under rule
   560-12-2-.118? Should I ask the DOR for a letter ruling?
2. If they are taxable, should I register for Georgia sales tax and collect it
   on own-store sales to Georgia buyers, or route all US buyers to Payhip
   (which collects US sales tax as a marketplace facilitator)?
3. If every Georgia sale goes through Payhip, do I still need a Georgia sales
   tax account or zero returns?
4. Should YieldFlow start recording each US buyer's state, to watch other
   states' nexus thresholds?
5. How much of each sale should I set aside for federal income tax,
   self-employment tax and Georgia income tax, and when do I start estimated
   payments?
6. Which expenses can I deduct (fees, laptop, electricity, home office)?
7. Does my city or county require a business licence or occupation tax
   certificate for a home-based online business?
8. Do I need a trade name filing for the store's name?
9. Australia and other non-US, non-EU/UK, non-Canada buyers: do I owe anything
   there at small volumes?
10. Do Amazon's book royalties go on Schedule C with the other sales, and do they
    count for self-employment tax?
11. If I sell e-books on Google Play, who has to collect US sales tax on them?

## Limits of this research

- Pages were read through an automated fetch on 2026-12-19; some were cached
  copies from the previous few days. Re-check any page before relying on it.
- rules.sos.ga.gov (the official Georgia rules site) was blocked from the
  research environment, so the adopted text and dates of rule 560-12-2-.118
  come from Cornell LII's copy and the DOR's published proposed text.
- Nothing here covers states other than Georgia beyond the general nexus
  point, non-US taxes beyond what Payhip says it handles, or consumer-protection
  and privacy law for your own store.
