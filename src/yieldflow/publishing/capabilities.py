"""What each marketplace officially allows, with sources: the capability matrix.

One place answers "can YieldFlow do this by itself there?". The matrix in
``docs/MARKETPLACE_CAPABILITY_MATRIX.md`` is generated from this file
(``yieldflow marketplaces --matrix``; a test fails if the two drift apart),
and the Control Center reads the same classes, so the documentation, the
dashboard and the code cannot tell different stories.

Every statement was read on the linked official page in the week of
``CHECKED``. Marketplaces change their rules: check the page again before
relying on a line here, then update ``CHECKED``.

The four classes are the owner's own (brief of 2026-12-28):

- ``FULL``    fully automatable through an official route
- ``PARTIAL`` YieldFlow does most of it, something is left over
- ``OWNER``   the owner has to do it on the marketplace's own site
- ``NO``      the marketplace doesn't offer it

A class says what the *marketplace* allows. ``tested`` says how far
YieldFlow's own code has really been run, which is a different question.
"""
from __future__ import annotations

from dataclasses import dataclass, field

CHECKED = "2026-12-28"

FULL, PARTIAL, OWNER, NO = "full", "partial", "owner", "no"
CLASS_TEXT = {
    FULL: "Fully automatable",
    PARTIAL: "Partially automatable",
    OWNER: "Requires owner intervention",
    NO: "Unsupported",
}

# The questions the owner asked for every platform, in the same order. The last one
# was added because the answer decides where the owner is the seller for tax purposes.
FIELDS = [
    ("registration", "Registration costs"),
    ("listing", "Listing costs"),
    ("fees", "Transaction fees"),
    ("api", "Official API"),
    ("publishing", "Product creation and publishing"),
    ("sales", "Sales reporting"),
    ("discovery", "Marketplace discovery"),
    ("eligibility", "Eligibility requirements"),
    ("ai", "AI-generated content rules"),
    ("auth", "Authentication"),
    ("automation", "Automation restrictions"),
    ("tax", "Who collects sales tax and VAT"),
]

OPERATIONS = [
    ("create", "Create the product"),
    ("files", "Upload files and cover"),
    ("update", "Change a live listing"),
    ("publish", "Put it on sale"),
    ("sales", "Report sales"),
    ("refunds", "Report refunds"),
    ("discovery", "Join its discovery programme"),
]


@dataclass(frozen=True)
class Platform:
    key: str
    name: str
    role: str                     # what YieldFlow uses it for, and whether it is on
    facts: dict                   # field -> text (Markdown, links inline)
    ops: dict                     # operation -> (class, short reason)
    tested: str                   # how far YieldFlow's integration has really been run
    first_sale: str               # can a stranger find a brand-new product here?
    extra: dict = field(default_factory=dict)

    def op(self, name: str) -> str:
        return self.ops[name][0]


PLATFORMS: list[Platform] = [
    Platform(
        key="kdp", name="Amazon KDP (paperbacks)",
        role="On. YieldFlow builds the whole book package; you upload it. The strongest free route to buyers who are already searching.",
        first_sale="Yes. A paperback shows up in Amazon search [within 72 hours of going on sale](https://kdp.amazon.com/en_US/help/topic/GPYDJ3SECAVVPNVG), with no sales threshold.",
        facts={
            "registration": "Free. Needs tax details and a bank account; [PayPal isn't a payout option](https://kdp.amazon.com/en_US/help/topic/G200620010).",
            "listing": "None. Author copies and proofs cost money and are optional; YieldFlow never orders them.",
            "fees": "Amazon keeps its share and the printing cost out of each sale: you get [60% of the list price at $9.99 and above, 50% at $9.98 and below](https://kdp.amazon.com/en_US/help/topic/G201834330), minus [printing](https://kdp.amazon.com/en_US/help/topic/G201834340) ($2.84 for a large black-ink book of 24 to 110 pages on Amazon.com). At $9.99 that leaves about $3.15.",
            "api": "None for publishing or for reports.",
            "publishing": "By hand on KDP's website. [At most 2 new titles per format per week](https://kdp.amazon.com/en_US/help/topic/G202172740), counted from Sunday 00:00 UTC. [Title, subtitle and author are locked 72 hours after a book goes on sale](https://kdp.amazon.com/en_US/help/topic/G200736410); a [pen name is allowed, the same one on all your books](https://kdp.amazon.com/en_US/help/topic/G2BWJN2BY98T5PV2).",
            "sales": "By hand: download the [Prior Months' Royalties report](https://kdp.amazon.com/en_US/help/topic/G200641190) and import it.",
            "discovery": "Amazon search and browse categories. Placement depends on [sales history, availability, how long a book has been listed and its popularity](https://kdp.amazon.com/en_US/help/topic/GATLM5TG2NFRXQ89), plus the title, [7 keywords](https://kdp.amazon.com/en_US/help/topic/G201298500) and [3 categories](https://kdp.amazon.com/en_US/help/topic/G200652170). Books without an ISBN get [no sample pages](https://kdp.amazon.com/en_US/help/topic/GGE5T76TWKA85DJM), so you add pictures of the inside with Amazon's free [A+ Content](https://kdp.amazon.com/en_US/help/topic/G8EP5W6H9CY7T8GS); YieldFlow draws them.",
            "eligibility": "None to be searchable. Review takes [up to 72 hours, longer for a first book, and possibly 3 to 4 weeks for low-content books](https://kdp.amazon.com/en_US/help/topic/G202173620).",
            "ai": "Allowed, but you [must tell KDP about AI-generated text, images or translations](https://kdp.amazon.com/en_US/help/topic/G200672390) for every title, even if edited heavily. YieldFlow's sheet says exactly what to answer.",
            "auth": "Your own Amazon sign-in. One account per person.",
            "automation": "The [terms](https://kdp.amazon.com/terms-and-conditions) allow one account and nobody else using it, so YieldFlow never signs in or uploads. Planners and log books must be ticked as [low-content](https://kdp.amazon.com/en_US/help/topic/GGE5T76TWKA85DJM), and [very short or repetitive books are refused](https://kdp.amazon.com/en_US/help/topic/G200952510).",
            "tax": "Amazon. Its [terms](https://kdp.amazon.com/terms-and-conditions) (5.4.9) make it responsible for collecting and paying the tax on its sales of your books. Income tax on your royalties is yours.",
        },
        ops={
            "create": (PARTIAL, "YieldFlow prepares every field; you paste them into KDP"),
            "files": (PARTIAL, "YieldFlow makes the print-ready interior and cover; you upload the two PDFs"),
            "update": (OWNER, "you change it on KDP (title, subtitle and author can't change any more)"),
            "publish": (OWNER, "you press Publish on KDP"),
            "sales": (PARTIAL, "you download KDP's report; YieldFlow reads it"),
            "refunds": (PARTIAL, "in the same report"),
            "discovery": (FULL, "nothing to join: every live paperback is in Amazon search. The pictures of the inside are yours to upload"),
        },
        tested="The package is built and checked against KDP's published measurements in automated tests. No book has been uploaded to KDP yet.",
    ),
    Platform(
        key="gumroad", name="Gumroad",
        role="On once your access token is saved. The only marketplace where YieldFlow can publish and count sales with nothing left for you to do.",
        first_sale="No. Gumroad's Discover marketplace opens only after $100 of your own sales, so the first buyers have to arrive another way (its product pages can appear in Google).",
        facts={
            "registration": "Free.",
            "listing": "None.",
            "fees": "[10% + $0.50 a sale, plus 2.9% + $0.30 card processing](https://gumroad.com/help/article/66-gumroads-fees). A sale that comes through Discover costs a flat 30% instead. PayPal payouts cost [2%, from $100 up](https://gumroad.com/help/article/13-getting-paid).",
            "api": "Yes: [products, files, covers, sales](https://gumroad.com/api).",
            "publishing": "Through the API: create a draft, upload files, set the category, tags and summary, publish, and change it later. Since September 2026 a new product [goes live at once unless it is created as a draft](https://github.com/antiwork/gumroad/pull/7518); YieldFlow always creates drafts first.",
            "sales": "Through the API, with Gumroad's own fee on each sale.",
            "discovery": "[Gumroad Discover](https://gumroad.com/help/article/79-gumroad-discover): search, categories and recommendations. Products in Discover also join the [affiliate programme](https://gumroad.com/help/article/333-affiliates-on-gumroad), where other people promote them for 10% of a sale.",
            "eligibility": "Discover needs payout details, a [$100 balance from real sales, a risk review of about 3 weeks](https://gumroad.com/help/article/79-gumroad-discover), and for each product at least one sale, a category and ratings switched on. Buying your own product doesn't count.",
            "ai": "No rule against AI-made products. The [terms](https://gumroad.com/terms) forbid false claims about format, length, licensing or authorship.",
            "auth": "An access token you create once in your Gumroad settings.",
            "automation": "The [terms](https://gumroad.com/terms) forbid automated use of its web pages, fake reviews and fake urgency. YieldFlow uses only the API. Your account can create 10 products a day (read from the account on 2026-12-28).",
            "tax": "Gumroad, [worldwide, as the merchant of record](https://gumroad.com/help/article/121-sales-tax-on-gumroad). Income tax is yours.",
        },
        ops={
            "create": (FULL, "official API"),
            "files": (FULL, "official API (the cover needs a public web address, so it comes from your own store's copy)"),
            "update": (FULL, "official API"),
            "publish": (FULL, "official API, only after you approve"),
            "sales": (FULL, "official API"),
            "refunds": (PARTIAL, "the API marks part-refunds but YieldFlow reads their amount only when Gumroad sends it"),
            "discovery": (PARTIAL, "YieldFlow sets category and tags and tracks progress; Gumroad decides after $100 of sales"),
        },
        tested="Automated tests against a simulated Gumroad. The account and its 3 drafts were read through Gumroad's official connector. YieldFlow's own code has not published to the real Gumroad yet, because your token isn't saved on the laptop.",
    ),
    Platform(
        key="payhip", name="Payhip",
        role="On. Your existing store. YieldFlow prepares each listing; you add it with the copy-paste helper.",
        first_sale="No. Payhip's marketplace opens only after $50 of store sales and a review.",
        facts={
            "registration": "Free ([Free Forever plan](https://payhip.com/pricing)).",
            "listing": "None.",
            "fees": "[5% a sale](https://payhip.com/pricing) plus PayPal's fee. No extra fee for marketplace sales.",
            "api": "Yes, but only for [coupons and licence keys](https://payhip.com/api-reference).",
            "publishing": "By hand on Payhip's website. The API has no product, file or price functions.",
            "sales": "Automatic through [webhooks](https://help.payhip.com/article/115-webhooks) (paid and refunded) to your own store's address, or by hand with the [customer CSV export](https://help.payhip.com/article/83-export-customers).",
            "discovery": "The [Payhip Marketplace](https://help.payhip.com/article/307-marketplace) recommends products to shoppers outside your own following.",
            "eligibility": "[$50 of store sales (your own purchases don't count) and a store review](https://help.payhip.com/article/307-marketplace). Then each product is submitted from its **Category & Tags** tab and checked, usually within 10 days. Uploading a product does not put it in the marketplace.",
            "ai": "No rule found in Payhip's [terms](https://payhip.com/terms) or help pages.",
            "auth": "Your own sign-in. The API key only covers coupons, licence keys and webhook signatures.",
            "automation": "The terms don't mention robots, but Payhip's security check blocked YieldFlow's browser in December 2026. YieldFlow doesn't disguise itself, so browser uploads stay off.",
            "tax": "Payhip, for the [EU, UK and Canada](https://payhip.com/features/vat-taxes) and since July 2026 for [US states except Colorado, Missouri, Mississippi and Wyoming](https://help.payhip.com/article/392-us-sales-tax). Income tax is yours.",
        },
        ops={
            "create": (OWNER, "no API; copy-paste helper"),
            "files": (OWNER, "no API; the files are ready in one folder"),
            "update": (OWNER, "no API"),
            "publish": (OWNER, "no API"),
            "sales": (FULL, "webhooks, once your own store is set up; otherwise CSV import"),
            "refunds": (FULL, "webhooks; the CSV shows the status but no amount"),
            "discovery": (OWNER, "you submit each product after $50 of sales; YieldFlow tells you when"),
        },
        tested="The webhook receiver and CSV import pass automated tests. No real Payhip sale has happened yet, so neither has seen real data.",
    ),
    Platform(
        key="google_books", name="Google Play Books",
        role="Off until you switch it on. Same planner as the Amazon book, sold as a PDF, so there is no printing cost.",
        first_sale="Yes. Books are searchable on Google Play and Google Books once live. Whether people buy planners there is not proven.",
        facts={
            "registration": "Free. Needs a [bank account and US tax details](https://support.google.com/books/partner/answer/3250840?hl=en), and the account is reviewed first.",
            "listing": "None.",
            "fees": "You get [70% of the list price](https://support.google.com/books/partner/answer/9331459?hl=en) in 60+ countries after accepting Google's current terms.",
            "api": "None for publishing. Bulk routes need [ISBNs or your own ONIX server](https://support.google.com/books/partner/answer/2763162?hl=en).",
            "publishing": "By hand in the Partner Center. [PDF or EPUB, plus a cover at least 640 pixels wide](https://support.google.com/books/partner/answer/3424254?hl=en-IQ).",
            "sales": "By hand: download the [sales report](https://support.google.com/books/partner/answer/3323314?hl=en) and import it.",
            "discovery": "Search in Google Play and Google Books.",
            "eligibility": "An approved partner account. No sales threshold.",
            "ai": "No AI rule found. The [content policy](https://support.google.com/books/partner/answer/1067634?hl=en) refuses repetitive or low-value text and misleading titles, and wants real depth.",
            "auth": "Your own Google sign-in.",
            "automation": "No upload API, so YieldFlow never signs in. Write-in books must be sold [without copy protection](https://support.google.com/books/partner/answer/166501?hl=en).",
            "tax": "Not clear. Google says that for books it [may not be the seller, and that the seller then works out the sales tax](https://support.google.com/googleplay/answer/2850368). Ask your accountant before you switch this on.",
        },
        ops={
            "create": (PARTIAL, "YieldFlow prepares every field; you paste them"),
            "files": (PARTIAL, "YieldFlow makes the PDF and cover; you upload them"),
            "update": (OWNER, "you change it in the Partner Center"),
            "publish": (OWNER, "you press Publish"),
            "sales": (PARTIAL, "you download the report; YieldFlow reads it"),
            "refunds": (PARTIAL, "in the same report"),
            "discovery": (FULL, "nothing to join: live books are searchable"),
        },
        tested="Automated tests only. No partner account exists yet.",
    ),
    Platform(
        key="store", name="Your own store",
        role="On, in PayPal test mode. It has no shoppers of its own, so it supports the marketplaces rather than replacing them.",
        first_sale="Not by itself. It can only be found through web search, and only once you switch it to live payments.",
        facts={
            "registration": "Free (Cloudflare free plan and your PayPal Business account).",
            "listing": "None.",
            "fees": "PayPal's own fee only (3.49% + $0.49 in `config.toml`; check yours).",
            "api": "YieldFlow's own admin API.",
            "publishing": "Automatic after you approve.",
            "sales": "Automatic (PayPal webhooks).",
            "discovery": "None. Web search engines, once live.",
            "eligibility": "Both owner switches, `mode = \"live\"` and `go_live = true`. YieldFlow never sets them.",
            "ai": "Not applicable.",
            "auth": "A token YieldFlow generated for this laptop.",
            "automation": "None.",
            "tax": "You: you are the seller here ([docs/TAX_AND_LEGAL_GEORGIA.md](TAX_AND_LEGAL_GEORGIA.md)). Buyers in the EU and UK are sent to your Payhip page.",
        },
        ops={
            "create": (FULL, "own admin API"),
            "files": (FULL, "own admin API"),
            "update": (FULL, "own admin API"),
            "publish": (FULL, "own admin API, only after you approve"),
            "sales": (FULL, "PayPal webhooks"),
            "refunds": (FULL, "PayPal webhooks"),
            "discovery": (NO, "it isn't a marketplace"),
        },
        tested="Run for real in PayPal's sandbox: you bought a product with test money on 2026-12-19 and it reached the sales report. Never run with live payments.",
    ),
    Platform(
        key="kofi", name="Ko-fi",
        role="Off by default. Built earlier and left as it was.",
        first_sale="Not assessed. No reason found to expect shoppers searching for planners there.",
        facts={
            "registration": "Free.",
            "listing": "None.",
            "fees": "5% on the free plan plus PayPal's fee.",
            "api": "None for products.",
            "publishing": "By hand.",
            "sales": "By hand.",
            "discovery": "Not assessed this time.",
            "eligibility": "None known.",
            "ai": "Not assessed this time.",
            "auth": "Your own sign-in.",
            "automation": "Its terms forbid robots.",
            "tax": "You: Ko-fi doesn't collect it ([docs/MARKETPLACES.md](MARKETPLACES.md)).",
        },
        ops={
            "create": (OWNER, "no API; upload sheet"),
            "files": (OWNER, "no API; upload sheet"),
            "update": (OWNER, "no API"),
            "publish": (OWNER, "no API"),
            "sales": (OWNER, "no import yet"),
            "refunds": (OWNER, "no import yet"),
            "discovery": (NO, "not assessed"),
        },
        tested="Automated tests of the upload sheet only.",
    ),
]

BY_KEY = {p.key: p for p in PLATFORMS}

# Looked at and left out. Reason, then where it was read.
NOT_ADDED = [
    ("Etsy", "Charges [$0.20 for every listing](https://alidropship.com/selling-digital-products-on-etsy/) before any sale, which breaks the zero-upfront rule. Its terms also bar AI agents from reading its pages."),
    ("Teachers Pay Teachers", "[Announced a ban on AI-generated resources](https://www.chalkbeat.org/2026/10/15/teachers-pay-teachers-to-ban-ai-generated-teaching-resources/) in October 2026."),
    ("Whop", "Has a [product API and a marketplace](https://docs.whop.com/api-reference/products/product), but its shoppers look for communities, courses and trading groups, its [seller terms](https://whop.com/seller-terms/) rule out lifetime access and leave most tax to the seller. Worth another look later."),
    ("Draft2Digital", "[$20 activation and a yearly fee](https://selfpublishingadvice.org/what-the-draft2digital-fee-changes-mean-for-you-in-2026/)."),
    ("Barnes & Noble Press", "[Minimum print price of $14.99](https://press.barnesandnoble.com/bnpress-blog/may-2026-policy-updates/), too high for a short planner."),
    ("Creative Fabrica", "Wants [fonts, graphics and craft files](https://help.creativefabrica.com/hc/en-us/articles/25796577543196-What-are-the-guidelines-for-submitting-products-on-Creative-Fabrica), which YieldFlow doesn't make."),
    ("Zazzle", "Instant downloads are limited to [cards, invitations and prints](https://www.zazzle.com/creators/playbook/instant%20downloads%20faqs)."),
    ("Google Shopping's free listings", "Not now. They lead to your own website, so your store would need real payments first. Google "
     "[bans digital books from its adverts but not from free listings](https://support.google.com/merchants/answer/6150006); for other "
     "downloads its page doesn't say. Worth another look once your own store takes real money."),
    ("Facebook Marketplace", "Meta's commerce policy bans downloadable goods (checked 2026-12-19)."),
    ("itch.io, Lemon Squeezy, Creative Market, subscription shops", "Wrong audience, closing, invitation-only or a monthly fee (checked 2026-12-19, see docs/MARKETPLACES.md)."),
]


def matrix_markdown() -> str:
    """The whole matrix as a Markdown document."""
    out = [
        "# Marketplace capability matrix",
        "",
        f"What each marketplace officially allows, read on the linked pages in the week of {CHECKED}. "
        "This file is generated from `src/yieldflow/publishing/capabilities.py` with "
        "`yieldflow marketplaces --matrix`; change that file, not this one.",
        "",
        "## The finding that matters most",
        "",
        "**Neither Gumroad nor Payhip can bring you your first buyer.** Both open their marketplace only after you have "
        "already sold something: $100 on Gumroad, $50 on Payhip. **Amazon KDP can.** A paperback is in Amazon's search "
        "within about 3 days of going on sale. So YieldFlow turns each product into a book as well as a download, and treats the "
        "Gumroad and Payhip marketplaces as something to unlock later. Being findable makes a first sale possible, not certain: "
        "many similar planners are already on sale there.",
        "",
        "## Who does what",
        "",
        "| | " + " | ".join(p.name for p in PLATFORMS) + " |",
        "|---|" + "---|" * len(PLATFORMS),
    ]
    for key, label in OPERATIONS:
        out.append(f"| {label} | " + " | ".join(CLASS_TEXT[p.op(key)] for p in PLATFORMS) + " |")
    out.append("| Can strangers find a brand-new product? | " + " | ".join(p.first_sale.split(".")[0] for p in PLATFORMS) + " |")
    out += ["", "The four classes: " + "; ".join(f"**{t}**" for t in CLASS_TEXT.values()) + ". They describe what the "
            "marketplace allows. How far YieldFlow's own code has been run for real is stated under each platform.", ""]
    for p in PLATFORMS:
        out += [f"## {p.name}", "", f"**In YieldFlow:** {p.role}", "", f"**Can strangers find a new product?** {p.first_sale}",
                "", f"**Tested so far:** {p.tested}", "", "| | |", "|---|---|"]
        out += [f"| {label} | {p.facts[key]} |" for key, label in FIELDS]
        out += ["", "| Step | Class | How |", "|---|---|---|"]
        out += [f"| {label} | {CLASS_TEXT[p.ops[key][0]]} | {p.ops[key][1]} |" for key, label in OPERATIONS]
        out.append("")
    out += ["## Looked at and not added", "", "Nothing was built for these, so some reasons rest on news or other third-party pages "
            "instead of the marketplace's own.", "", "| Marketplace | Why not |", "|---|---|"]
    out += [f"| {name} | {why} |" for name, why in NOT_ADDED]
    out.append("")
    return "\n".join(out)
