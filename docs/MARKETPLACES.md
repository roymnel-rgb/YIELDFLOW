# Where YieldFlow sells, and how each place works

_Rewritten 2026-12-28 for the marketplace-first change._ What every marketplace
officially allows, what it costs and where that was read is in the
[capability matrix](MARKETPLACE_CAPABILITY_MATRIX.md). How shoppers find the
products is in [DISCOVERY.md](DISCOVERY.md). This page is the practical side:
what happens on each marketplace, who does it, and what a sale leaves.

The rule from `CLAUDE.md` applies everywhere: official APIs first, no robot where
the terms or the site refuse one, and nothing that costs money up front.

## At a glance

| Marketplace | Who publishes | Can a stranger find a new product? | Left from one sale (estimate) | Who collects sales tax |
|---|---|---|---|---|
| **Amazon KDP** (paperback) | You, about 10 minutes a book, 2 new books a week | **Yes**, within about 3 days of going on sale | $3.15 at $9.99 | Amazon |
| **Gumroad** | YieldFlow, after you approve | No, only after $100 of sales | $2.68 at $3.99 ($2.79 if found through Discover) | Gumroad |
| **Payhip** | You, about 3 minutes a product | No, only after $50 of sales and a review | $3.16 at $3.99 | Payhip, except in four US states |
| **Google Play Books** (off) | You, about 5 minutes a book | **Yes**, once live | $2.79 at $3.99 | Not clear: ask your accountant first |
| **Your own store** (test mode) | YieldFlow, after you approve | Not by itself | $3.36 at $3.99 | You |
| **Ko-fi** (off) | You, about 3 minutes a product | Not assessed | $3.16 at $3.99 | You |

The amounts come from the published rates in `publishing/fees.py`. The minutes
are our estimates, not measurements. Gumroad takes another 2% when it pays out to
PayPal.

## How one approval becomes several listings

1. A finished product gets one line per marketplace you have switched on, all
   "Waiting for approval".
2. In the Control Center you tick marketplaces and approve once. The ones you
   leave out are marked "Not selected"; you can add them later.
3. `publishing/catalogue.py` writes each marketplace's own title, description,
   keywords, category and price from the one product record, and keeps a version
   and a log of every change.
4. Gumroad and your own store are done by YieldFlow on the next run. For the
   others, YieldFlow finishes the files and the text, and the product appears
   under **Your turn**.
5. YieldFlow keeps checking what is live, sends out later changes itself where it
   can, and asks you to copy them across where it can't.

Statuses, retries, limits and the emergency stop: [OPERATIONS.md](OPERATIONS.md).

## Amazon KDP

**What YieldFlow makes** (`publishing/books.py`, `render/planner.py`,
`render/bookcover.py`): a write-in planner built from the product's checked
content, as a print-ready inside and a full cover (back, spine and front) in
8.5 x 11 inches, plus title, subtitle, description, 7 keywords, categories, price
and a step-by-step sheet. The checks before you see it: page count, page and cover
size, embedded fonts, characters that can't be printed, text that doesn't fit,
title length, allowed formatting, banned words, and that the price leaves you a
royalty. Passing them is not a promise that Amazon accepts the book.

**What only you can do:** the account, the upload and the Publish button. KDP has
no way for software to upload books, and its terms let nobody else use your
account, so YieldFlow never opens KDP in a browser.

**Rules that shape the books**

- Tell Amazon the text is AI-generated, every time. The sheet says what to answer.
- Planners are **low-content** books and must be ticked as such. That also means no
  ISBN is needed.
- Title, subtitle and author are locked 72 hours after a book goes on sale.
  YieldFlow never asks you to change them on a live book. The description,
  keywords, categories and price stay changeable.
- Amazon refuses [very short or repetitive books](https://kdp.amazon.com/en_US/help/topic/G200952510).
  That's why the same planner isn't split into many near-copies, and why YieldFlow
  keeps to the 2 books a week. If Amazon refuses one, press **It was refused**: its
  email says why, and the other marketplaces carry on.
- Without an ISBN there are [no sample pages](https://kdp.amazon.com/en_US/help/topic/GGE5T76TWKA85DJM),
  so shoppers would see only the cover. YieldFlow draws three pictures of the real
  pages for Amazon's free A+ Content, and shows you where to put them once the book
  is on sale (`render/previews.py`).
- The price is 9.99 (`[kdp] price` in `config.toml`), because Amazon pays 60% of
  the list price from $9.99 up and 50% below. The lowest price that pays anything
  is about $5.69.

**Sales:** Amazon has no sales feed. Import the monthly report (Sales tab), or
press **Nothing sold that month**.

## Gumroad

**What YieldFlow does** (`publishing/gumroad.py`), only for products you approved:
creates the product as a draft, or adopts an unpublished one with the same title;
uploads the files; adds category, up to 10 tags, a summary, the cover and two
pictures of real pages; checks the price Gumroad saved; publishes; then checks that the page is live. Every step
is recorded, so a power cut resumes where it stopped. Later changes go out by
themselves, and sales are read every hour with Gumroad's own fee.

**Limits:** at most 3 new products a day (Gumroad itself allows your account 10),
20 changes a day and a pause between requests. Change them under `[limits]` or
`[limits.gumroad]` in `config.toml`.

**What it can't do:** refunds, deleting, payouts, discount codes and e-mails are
not in the list of calls the client is allowed to make (`ALLOWED`). The pictures
have to come from a public web address, so they are your own store's copies; without
one, the product goes on sale without pictures and gets them later. Ratings can only
be switched on by you.

**Never a browser:** Gumroad's [terms](https://gumroad.com/terms) forbid automated
use of its web pages. The documented API is the permitted route.

**Wrong in older notes:** the first version of this page said Gumroad's API can't
create products. That came from an outdated third-party copy of its docs.
[Gumroad's own API page](https://gumroad.com/api) and its public source code show
that it can.

## Payhip

Payhip stays connected as before. Its API covers
[coupons and licence keys](https://payhip.com/api-reference) only, so there is
nothing to create, change or price products with. Its security check also blocked
YieldFlow's browser in December 2026, and YieldFlow doesn't disguise itself. So
you add products by hand with the copy buttons under **Your turn** (or
`yieldflow paste <product>`).

**Sales** arrive by themselves through Payhip's webhook if your own store is set up
and its API key is saved. Otherwise import Payhip's customer export. The export
says that part of a sale was refunded but not how much, so YieldFlow marks such a
sale and says that its net amount is really a bit less.

**Being on Payhip is not being in Payhip's marketplace.** That opens after $50 of
sales (your own purchases don't count) and a review, and then each product is
submitted once. YieldFlow counts the $50 and tells you when.

## Google Play Books

The same planner as a PDF, so no printing cost. Off by default for three reasons:
Google reviews new accounts first, nobody has shown that people buy planners there,
and it isn't clear who collects US sales tax on books
([tax guide, section 2b](TAX_AND_LEGAL_GEORGIA.md)). If you switch it on, YieldFlow
prepares the files and the sheet, and you upload them.

## Your own store

Cloudflare's free plan and PayPal's official checkout ([PAYMENTS.md](PAYMENTS.md)).
It has no shoppers of its own, so the marketplaces come first. It earns its place
because it hosts the pictures Gumroad needs and the address Payhip reports
sales to. It stays in PayPal test mode until you switch on both live settings.

## Ko-fi

Built on 2026-12-19 and left as it was. [Its terms](https://more.ko-fi.com/terms)
say "Bots or other automatic means must not be used to interact with Ko-fi", so
YieldFlow never opens a Ko-fi page: you upload from a sheet and save the link.
Ko-fi allows AI-made products if they aren't presented as human-made, and every
YieldFlow description ends with an AI note. It doesn't collect sales tax or VAT
("It is the creator's responsibility to calculate and remit the appropriate sales
tax or VAT due on their sales", help.ko-fi.com), which is why it stays off until
you've asked your accountant.

## Looked at and not used

The list with the reasons and links is in the
[matrix](MARKETPLACE_CAPABILITY_MATRIX.md#looked-at-and-not-added). In more detail
for the ones checked on 2026-12-19:

| Where | Why not |
|---|---|
| **Facebook Marketplace, Facebook and Instagram Shops** | Meta's Commerce Policies prohibit "downloadable digital goods, subscriptions, and digital accounts". |
| **Etsy** | $0.20 listing fee per product, renewed every 4 months: an upfront cost, which your rules exclude. The first one to revisit if you ever accept listing fees. |
| **Teachers Pay Teachers** | Announced in October 2026 that it is banning AI-generated resources. |
| **itch.io** | Built for games and creative assets, and has removed large amounts of AI-generated uploads. |
| **Lemon Squeezy** | Shutting down 2027-03-31. |
| **Polar, Creem and other Stripe-based checkouts** | Pay out through Stripe; you chose PayPal only. |
| **Sellfy, Shopify, Podia paid plans, Stan** | Monthly subscriptions. |
| **Creative Market** | Shop application and review; 40% commission. |

## Adding or removing a marketplace

One adapter per marketplace in `publishing/marketplaces.py` (`ADAPTERS`), its facts
in `capabilities.py`, its text limits in `discovery.py`, its fee in `fees.py`. The
engine does the rest: approval, retries, limits, logs, the emergency stop. The test
`test_the_matrix_says_what_the_code_does` fails if a marketplace is called
automatic without code that publishes there, or the other way round.

## Selling to companies

Large companies buy through procurement systems (SAP Ariba, Coupa), cloud
marketplaces and, for government, SAM.gov and the Georgia Procurement Registry. All
of these need a registered supplier who signs contracts, answers security and
insurance questionnaires and provides support: work only you can do. Details:
[BUSINESS_BUYERS.md](BUSINESS_BUYERS.md).
