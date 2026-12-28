# Marketplace capability matrix

What each marketplace officially allows, read on the linked pages in the week of 2026-12-28. This file is generated from `src/yieldflow/publishing/capabilities.py` with `yieldflow marketplaces --matrix`; change that file, not this one.

## The finding that matters most

**Neither Gumroad nor Payhip can bring you your first buyer.** Both open their marketplace only after you have already sold something: $100 on Gumroad, $50 on Payhip. **Amazon KDP can.** A paperback is in Amazon's search within about 3 days of going on sale. So YieldFlow turns each product into a book as well as a download, and treats the Gumroad and Payhip marketplaces as something to unlock later. Being findable makes a first sale possible, not certain: many similar planners are already on sale there.

## Who does what

| | Amazon KDP (paperbacks) | Gumroad | Payhip | Google Play Books | Your own store | Ko-fi |
|---|---|---|---|---|---|---|
| Create the product | Partially automatable | Fully automatable | Requires owner intervention | Partially automatable | Fully automatable | Requires owner intervention |
| Upload files and cover | Partially automatable | Fully automatable | Requires owner intervention | Partially automatable | Fully automatable | Requires owner intervention |
| Change a live listing | Requires owner intervention | Fully automatable | Requires owner intervention | Requires owner intervention | Fully automatable | Requires owner intervention |
| Put it on sale | Requires owner intervention | Fully automatable | Requires owner intervention | Requires owner intervention | Fully automatable | Requires owner intervention |
| Report sales | Partially automatable | Fully automatable | Fully automatable | Partially automatable | Fully automatable | Requires owner intervention |
| Report refunds | Partially automatable | Partially automatable | Fully automatable | Partially automatable | Fully automatable | Requires owner intervention |
| Join its discovery programme | Fully automatable | Partially automatable | Requires owner intervention | Fully automatable | Unsupported | Unsupported |
| Can strangers find a brand-new product? | Yes | No | No | Yes | Not by itself | Not assessed |

The four classes: **Fully automatable**; **Partially automatable**; **Requires owner intervention**; **Unsupported**. They describe what the marketplace allows. How far YieldFlow's own code has been run for real is stated under each platform.

## Amazon KDP (paperbacks)

**In YieldFlow:** On. YieldFlow builds the whole book package; you upload it. The strongest free route to buyers who are already searching.

**Can strangers find a new product?** Yes. A paperback shows up in Amazon search [within 72 hours of going on sale](https://kdp.amazon.com/en_US/help/topic/GPYDJ3SECAVVPNVG), with no sales threshold.

**Tested so far:** The package is built and checked against KDP's published measurements in automated tests. No book has been uploaded to KDP yet.

| | |
|---|---|
| Registration costs | Free. Needs tax details and a bank account; [PayPal isn't a payout option](https://kdp.amazon.com/en_US/help/topic/G200620010). |
| Listing costs | None. Author copies and proofs cost money and are optional; YieldFlow never orders them. |
| Transaction fees | Amazon keeps its share and the printing cost out of each sale: you get [60% of the list price at $9.99 and above, 50% at $9.98 and below](https://kdp.amazon.com/en_US/help/topic/G201834330), minus [printing](https://kdp.amazon.com/en_US/help/topic/G201834340) ($2.84 for a large black-ink book of 24 to 110 pages on Amazon.com). At $9.99 that leaves about $3.15. |
| Official API | None for publishing or for reports. |
| Product creation and publishing | By hand on KDP's website. [At most 2 new titles per format per week](https://kdp.amazon.com/en_US/help/topic/G202172740), counted from Sunday 00:00 UTC. [Title, subtitle and author are locked 72 hours after a book goes on sale](https://kdp.amazon.com/en_US/help/topic/G200736410); a [pen name is allowed, the same one on all your books](https://kdp.amazon.com/en_US/help/topic/G2BWJN2BY98T5PV2). |
| Sales reporting | By hand: download the [Prior Months' Royalties report](https://kdp.amazon.com/en_US/help/topic/G200641190) and import it. |
| Marketplace discovery | Amazon search and browse categories. Placement depends on [sales history, availability, how long a book has been listed and its popularity](https://kdp.amazon.com/en_US/help/topic/GATLM5TG2NFRXQ89), plus the title, [7 keywords](https://kdp.amazon.com/en_US/help/topic/G201298500) and [3 categories](https://kdp.amazon.com/en_US/help/topic/G200652170). Books without an ISBN get [no sample pages](https://kdp.amazon.com/en_US/help/topic/GGE5T76TWKA85DJM), so you add pictures of the inside with Amazon's free [A+ Content](https://kdp.amazon.com/en_US/help/topic/G8EP5W6H9CY7T8GS); YieldFlow draws them. |
| Eligibility requirements | None to be searchable. Review takes [up to 72 hours, longer for a first book, and possibly 3 to 4 weeks for low-content books](https://kdp.amazon.com/en_US/help/topic/G202173620). |
| AI-generated content rules | Allowed, but you [must tell KDP about AI-generated text, images or translations](https://kdp.amazon.com/en_US/help/topic/G200672390) for every title, even if edited heavily. YieldFlow's sheet says exactly what to answer. |
| Authentication | Your own Amazon sign-in. One account per person. |
| Automation restrictions | The [terms](https://kdp.amazon.com/terms-and-conditions) allow one account and nobody else using it, so YieldFlow never signs in or uploads. Planners and log books must be ticked as [low-content](https://kdp.amazon.com/en_US/help/topic/GGE5T76TWKA85DJM), and [very short or repetitive books are refused](https://kdp.amazon.com/en_US/help/topic/G200952510). |
| Who collects sales tax and VAT | Amazon. Its [terms](https://kdp.amazon.com/terms-and-conditions) (5.4.9) make it responsible for collecting and paying the tax on its sales of your books. Income tax on your royalties is yours. |

| Step | Class | How |
|---|---|---|
| Create the product | Partially automatable | YieldFlow prepares every field; you paste them into KDP |
| Upload files and cover | Partially automatable | YieldFlow makes the print-ready interior and cover; you upload the two PDFs |
| Change a live listing | Requires owner intervention | you change it on KDP (title, subtitle and author can't change any more) |
| Put it on sale | Requires owner intervention | you press Publish on KDP |
| Report sales | Partially automatable | you download KDP's report; YieldFlow reads it |
| Report refunds | Partially automatable | in the same report |
| Join its discovery programme | Fully automatable | nothing to join: every live paperback is in Amazon search. The pictures of the inside are yours to upload |

## Gumroad

**In YieldFlow:** On once your access token is saved. The only marketplace where YieldFlow can publish and count sales with nothing left for you to do.

**Can strangers find a new product?** No. Gumroad's Discover marketplace opens only after $100 of your own sales, so the first buyers have to arrive another way (its product pages can appear in Google).

**Tested so far:** Automated tests against a simulated Gumroad. The account and its 3 drafts were read through Gumroad's official connector. YieldFlow's own code has not published to the real Gumroad yet, because your token isn't saved on the laptop.

| | |
|---|---|
| Registration costs | Free. |
| Listing costs | None. |
| Transaction fees | [10% + $0.50 a sale, plus 2.9% + $0.30 card processing](https://gumroad.com/help/article/66-gumroads-fees). A sale that comes through Discover costs a flat 30% instead. PayPal payouts cost [2%, from $100 up](https://gumroad.com/help/article/13-getting-paid). |
| Official API | Yes: [products, files, covers, sales](https://gumroad.com/api). |
| Product creation and publishing | Through the API: create a draft, upload files, set the category, tags and summary, publish, and change it later. Since September 2026 a new product [goes live at once unless it is created as a draft](https://github.com/antiwork/gumroad/pull/7518); YieldFlow always creates drafts first. |
| Sales reporting | Through the API, with Gumroad's own fee on each sale. |
| Marketplace discovery | [Gumroad Discover](https://gumroad.com/help/article/79-gumroad-discover): search, categories and recommendations. Products in Discover also join the [affiliate programme](https://gumroad.com/help/article/333-affiliates-on-gumroad), where other people promote them for 10% of a sale. |
| Eligibility requirements | Discover needs payout details, a [$100 balance from real sales, a risk review of about 3 weeks](https://gumroad.com/help/article/79-gumroad-discover), and for each product at least one sale, a category and ratings switched on. Buying your own product doesn't count. |
| AI-generated content rules | No rule against AI-made products. The [terms](https://gumroad.com/terms) forbid false claims about format, length, licensing or authorship. |
| Authentication | An access token you create once in your Gumroad settings. |
| Automation restrictions | The [terms](https://gumroad.com/terms) forbid automated use of its web pages, fake reviews and fake urgency. YieldFlow uses only the API. Your account can create 10 products a day (read from the account on 2026-12-28). |
| Who collects sales tax and VAT | Gumroad, [worldwide, as the merchant of record](https://gumroad.com/help/article/121-sales-tax-on-gumroad). Income tax is yours. |

| Step | Class | How |
|---|---|---|
| Create the product | Fully automatable | official API |
| Upload files and cover | Fully automatable | official API (the cover needs a public web address, so it comes from your own store's copy) |
| Change a live listing | Fully automatable | official API |
| Put it on sale | Fully automatable | official API, only after you approve |
| Report sales | Fully automatable | official API |
| Report refunds | Partially automatable | the API marks part-refunds but YieldFlow reads their amount only when Gumroad sends it |
| Join its discovery programme | Partially automatable | YieldFlow sets category and tags and tracks progress; Gumroad decides after $100 of sales |

## Payhip

**In YieldFlow:** On. Your existing store. YieldFlow prepares each listing; you add it with the copy-paste helper.

**Can strangers find a new product?** No. Payhip's marketplace opens only after $50 of store sales and a review.

**Tested so far:** The webhook receiver and CSV import pass automated tests. No real Payhip sale has happened yet, so neither has seen real data.

| | |
|---|---|
| Registration costs | Free ([Free Forever plan](https://payhip.com/pricing)). |
| Listing costs | None. |
| Transaction fees | [5% a sale](https://payhip.com/pricing) plus PayPal's fee. No extra fee for marketplace sales. |
| Official API | Yes, but only for [coupons and licence keys](https://payhip.com/api-reference). |
| Product creation and publishing | By hand on Payhip's website. The API has no product, file or price functions. |
| Sales reporting | Automatic through [webhooks](https://help.payhip.com/article/115-webhooks) (paid and refunded) to your own store's address, or by hand with the [customer CSV export](https://help.payhip.com/article/83-export-customers). |
| Marketplace discovery | The [Payhip Marketplace](https://help.payhip.com/article/307-marketplace) recommends products to shoppers outside your own following. |
| Eligibility requirements | [$50 of store sales (your own purchases don't count) and a store review](https://help.payhip.com/article/307-marketplace). Then each product is submitted from its **Category & Tags** tab and checked, usually within 10 days. Uploading a product does not put it in the marketplace. |
| AI-generated content rules | No rule found in Payhip's [terms](https://payhip.com/terms) or help pages. |
| Authentication | Your own sign-in. The API key only covers coupons, licence keys and webhook signatures. |
| Automation restrictions | The terms don't mention robots, but Payhip's security check blocked YieldFlow's browser in December 2026. YieldFlow doesn't disguise itself, so browser uploads stay off. |
| Who collects sales tax and VAT | Payhip, for the [EU, UK and Canada](https://payhip.com/features/vat-taxes) and since July 2026 for [US states except Colorado, Missouri, Mississippi and Wyoming](https://help.payhip.com/article/392-us-sales-tax). Income tax is yours. |

| Step | Class | How |
|---|---|---|
| Create the product | Requires owner intervention | no API; copy-paste helper |
| Upload files and cover | Requires owner intervention | no API; the files are ready in one folder |
| Change a live listing | Requires owner intervention | no API |
| Put it on sale | Requires owner intervention | no API |
| Report sales | Fully automatable | webhooks, once your own store is set up; otherwise CSV import |
| Report refunds | Fully automatable | webhooks; the CSV shows the status but no amount |
| Join its discovery programme | Requires owner intervention | you submit each product after $50 of sales; YieldFlow tells you when |

## Google Play Books

**In YieldFlow:** Off until you switch it on. Same planner as the Amazon book, sold as a PDF, so there is no printing cost.

**Can strangers find a new product?** Yes. Books are searchable on Google Play and Google Books once live. Whether people buy planners there is not proven.

**Tested so far:** Automated tests only. No partner account exists yet.

| | |
|---|---|
| Registration costs | Free. Needs a [bank account and US tax details](https://support.google.com/books/partner/answer/3250840?hl=en), and the account is reviewed first. |
| Listing costs | None. |
| Transaction fees | You get [70% of the list price](https://support.google.com/books/partner/answer/9331459?hl=en) in 60+ countries after accepting Google's current terms. |
| Official API | None for publishing. Bulk routes need [ISBNs or your own ONIX server](https://support.google.com/books/partner/answer/2763162?hl=en). |
| Product creation and publishing | By hand in the Partner Center. [PDF or EPUB, plus a cover at least 640 pixels wide](https://support.google.com/books/partner/answer/3424254?hl=en-IQ). |
| Sales reporting | By hand: download the [sales report](https://support.google.com/books/partner/answer/3323314?hl=en) and import it. |
| Marketplace discovery | Search in Google Play and Google Books. |
| Eligibility requirements | An approved partner account. No sales threshold. |
| AI-generated content rules | No AI rule found. The [content policy](https://support.google.com/books/partner/answer/1067634?hl=en) refuses repetitive or low-value text and misleading titles, and wants real depth. |
| Authentication | Your own Google sign-in. |
| Automation restrictions | No upload API, so YieldFlow never signs in. Write-in books must be sold [without copy protection](https://support.google.com/books/partner/answer/166501?hl=en). |
| Who collects sales tax and VAT | Not clear. Google says that for books it [may not be the seller, and that the seller then works out the sales tax](https://support.google.com/googleplay/answer/2850368). Ask your accountant before you switch this on. |

| Step | Class | How |
|---|---|---|
| Create the product | Partially automatable | YieldFlow prepares every field; you paste them |
| Upload files and cover | Partially automatable | YieldFlow makes the PDF and cover; you upload them |
| Change a live listing | Requires owner intervention | you change it in the Partner Center |
| Put it on sale | Requires owner intervention | you press Publish |
| Report sales | Partially automatable | you download the report; YieldFlow reads it |
| Report refunds | Partially automatable | in the same report |
| Join its discovery programme | Fully automatable | nothing to join: live books are searchable |

## Your own store

**In YieldFlow:** On, in PayPal test mode. It has no shoppers of its own, so it supports the marketplaces rather than replacing them.

**Can strangers find a new product?** Not by itself. It can only be found through web search, and only once you switch it to live payments.

**Tested so far:** Run for real in PayPal's sandbox: you bought a product with test money on 2026-12-19 and it reached the sales report. Never run with live payments.

| | |
|---|---|
| Registration costs | Free (Cloudflare free plan and your PayPal Business account). |
| Listing costs | None. |
| Transaction fees | PayPal's own fee only (3.49% + $0.49 in `config.toml`; check yours). |
| Official API | YieldFlow's own admin API. |
| Product creation and publishing | Automatic after you approve. |
| Sales reporting | Automatic (PayPal webhooks). |
| Marketplace discovery | None. Web search engines, once live. |
| Eligibility requirements | Both owner switches, `mode = "live"` and `go_live = true`. YieldFlow never sets them. |
| AI-generated content rules | Not applicable. |
| Authentication | A token YieldFlow generated for this laptop. |
| Automation restrictions | None. |
| Who collects sales tax and VAT | You: you are the seller here ([docs/TAX_AND_LEGAL_GEORGIA.md](TAX_AND_LEGAL_GEORGIA.md)). Buyers in the EU and UK are sent to your Payhip page. |

| Step | Class | How |
|---|---|---|
| Create the product | Fully automatable | own admin API |
| Upload files and cover | Fully automatable | own admin API |
| Change a live listing | Fully automatable | own admin API |
| Put it on sale | Fully automatable | own admin API, only after you approve |
| Report sales | Fully automatable | PayPal webhooks |
| Report refunds | Fully automatable | PayPal webhooks |
| Join its discovery programme | Unsupported | it isn't a marketplace |

## Ko-fi

**In YieldFlow:** Off by default. Built earlier and left as it was.

**Can strangers find a new product?** Not assessed. No reason found to expect shoppers searching for planners there.

**Tested so far:** Automated tests of the upload sheet only.

| | |
|---|---|
| Registration costs | Free. |
| Listing costs | None. |
| Transaction fees | 5% on the free plan plus PayPal's fee. |
| Official API | None for products. |
| Product creation and publishing | By hand. |
| Sales reporting | By hand. |
| Marketplace discovery | Not assessed this time. |
| Eligibility requirements | None known. |
| AI-generated content rules | Not assessed this time. |
| Authentication | Your own sign-in. |
| Automation restrictions | Its terms forbid robots. |
| Who collects sales tax and VAT | You: Ko-fi doesn't collect it ([docs/MARKETPLACES.md](MARKETPLACES.md)). |

| Step | Class | How |
|---|---|---|
| Create the product | Requires owner intervention | no API; upload sheet |
| Upload files and cover | Requires owner intervention | no API; upload sheet |
| Change a live listing | Requires owner intervention | no API |
| Put it on sale | Requires owner intervention | no API |
| Report sales | Requires owner intervention | no import yet |
| Report refunds | Requires owner intervention | no import yet |
| Join its discovery programme | Unsupported | not assessed |

## Looked at and not added

Nothing was built for these, so some reasons rest on news or other third-party pages instead of the marketplace's own.

| Marketplace | Why not |
|---|---|
| Etsy | Charges [$0.20 for every listing](https://alidropship.com/selling-digital-products-on-etsy/) before any sale, which breaks the zero-upfront rule. Its terms also bar AI agents from reading its pages. |
| Teachers Pay Teachers | [Announced a ban on AI-generated resources](https://www.chalkbeat.org/2026/10/15/teachers-pay-teachers-to-ban-ai-generated-teaching-resources/) in October 2026. |
| Whop | Has a [product API and a marketplace](https://docs.whop.com/api-reference/products/product), but its shoppers look for communities, courses and trading groups, its [seller terms](https://whop.com/seller-terms/) rule out lifetime access and leave most tax to the seller. Worth another look later. |
| Draft2Digital | [$20 activation and a yearly fee](https://selfpublishingadvice.org/what-the-draft2digital-fee-changes-mean-for-you-in-2026/). |
| Barnes & Noble Press | [Minimum print price of $14.99](https://press.barnesandnoble.com/bnpress-blog/may-2026-policy-updates/), too high for a short planner. |
| Creative Fabrica | Wants [fonts, graphics and craft files](https://help.creativefabrica.com/hc/en-us/articles/25796577543196-What-are-the-guidelines-for-submitting-products-on-Creative-Fabrica), which YieldFlow doesn't make. |
| Zazzle | Instant downloads are limited to [cards, invitations and prints](https://www.zazzle.com/creators/playbook/instant%20downloads%20faqs). |
| Google Shopping's free listings | Not now. They lead to your own website, so your store would need real payments first. Google [bans digital books from its adverts but not from free listings](https://support.google.com/merchants/answer/6150006); for other downloads its page doesn't say. Worth another look once your own store takes real money. |
| Facebook Marketplace | Meta's commerce policy bans downloadable goods (checked 2026-12-19). |
| itch.io, Lemon Squeezy, Creative Market, subscription shops | Wrong audience, closing, invitation-only or a monthly fee (checked 2026-12-19, see docs/MARKETPLACES.md). |
