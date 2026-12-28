# How buyers find the products

_Added 2026-12-28._ You don't look for customers, post anything or pay for
adverts. YieldFlow puts each product in front of people who are already searching
on a marketplace, and changes the listing when it doesn't sell. This page says how
that works, what it can't do, and what was looked at and left out.

What each marketplace allows, with sources, is in the
[capability matrix](MARKETPLACE_CAPABILITY_MATRIX.md).

## The short version

1. **Amazon comes first**, because it's the only marketplace YieldFlow uses today
   where a stranger can find a product that has never sold.
2. Every product is therefore made twice from the same checked content: as a
   download, and as a paperback planner.
3. Each marketplace gets its own title, description, keywords, category and
   pictures, written for the way people search there.
4. Payhip's and Gumroad's own marketplaces open after your first sales. YieldFlow
   counts towards them and tells you when.
5. A product that doesn't sell isn't left alone. After 30 days YieldFlow suggests
   something to change.

**Being searchable is not the same as being seen, and being seen is not a sale.**
Amazon already has many planners. Nobody can promise that yours will sell, and
nothing in YieldFlow says so.

## Where a new product can be found

| Marketplace | From when | What decides whether shoppers see it |
|---|---|---|
| **Amazon** (paperback) | [Up to 72 hours after it goes on sale](https://kdp.amazon.com/en_US/help/topic/GPYDJ3SECAVVPNVG). No sales needed first | [Sales history, availability, how long it has been listed and popularity](https://kdp.amazon.com/en_US/help/topic/GATLM5TG2NFRXQ89), plus the title, 7 keywords and 3 categories |
| **Gumroad Discover** | After [a $100 balance from real sales, a risk review of about 3 weeks](https://gumroad.com/help/article/79-gumroad-discover), and one sale, a category and ratings for each product | Search, categories and recommendations. Costs 30% of a sale instead of the usual fee |
| **Payhip Marketplace** | After [$50 of store sales and a review](https://help.payhip.com/article/307-marketplace); then each product is submitted once | Recommendations to shoppers outside your own followers. No extra fee |
| **Google Play Books** (off) | Once live. No sales needed first | Search in Google Play and Google Books |
| **Your own store** | Only once it takes real payments | Web search engines. It has no shoppers of its own |

Buying your own products doesn't count towards the Gumroad or Payhip thresholds,
and YieldFlow never suggests it.

## What YieldFlow writes for each listing

From `publishing/discovery.py` and `publishing/books.py`, always from facts about
the finished product:

- **Title:** the words people would type, and the format when it isn't clear
  ("Printable PDF + Excel"). If the AI gave a product a catchy name that doesn't say
  what it is about, the plain search words go in front. Books get a title and a
  subtitle.
- **Keywords:** up to 10 on Gumroad and Payhip, 7 on Amazon. For Amazon, phrases
  that repeat a word from the title come last, as Amazon advises.
- **Category:** the closest shelf, checked against Gumroad's own list. For Amazon
  you get three to pick from.
- **Description:** what it is in the first line, then exactly what's inside, with
  real counts.
- **Pictures:** the cover, two pages from the inside on Gumroad, and three ready
  pictures for Amazon's free [A+ Content](https://kdp.amazon.com/en_US/help/topic/G8EP5W6H9CY7T8GS).
  The Amazon ones matter, because planners without an ISBN have
  [no sample pages](https://kdp.amazon.com/en_US/help/topic/GGE5T76TWKA85DJM).
- **Price:** see [RESEARCH.md](RESEARCH.md) and `pricing.py`. Books are $9.99,
  because Amazon pays a bigger share from there.

The search phrases are sensible guesses about how shoppers say it. They are not
evidence that anyone searches for those words, and no product idea earns points
from them.

## The marketplaces' own programmes

| Programme | Used? |
|---|---|
| **Amazon search and categories** | Yes, nothing to join |
| **Amazon A+ Content** (pictures on the book's page) | Yes. YieldFlow draws them, you upload them once per book |
| **Gumroad Discover** | Yes, once your sales open it. YieldFlow keeps score |
| **[Gumroad Affiliates](https://gumroad.com/help/article/333-affiliates-on-gumroad)** | Yes, automatically. When a product joins Discover, Gumroad lets other people promote it for 10% of each sale they bring. YieldFlow counts that 10% as a cost. You can opt out on Gumroad |
| **[Recommendations at Gumroad's checkout](https://gumroad.com/help/article/334-more-like-this)** | Optional. One setting on Gumroad, under **Checkout**, "Recommend my products". It works from what other buyers bought, so it does nothing before you have sales |
| **Payhip Marketplace** | Yes, once your sales open it. YieldFlow keeps score |

## When something doesn't sell

Once a day `improve.py` compares how long each product has been on sale with what
was really sold, and writes suggestions. Nothing changes until you press a suggestion's button.

| What it sees | What it suggests |
|---|---|
| 30 days on a download marketplace without a sale | A new title and keywords, just as true as the first ones |
| 60 days on Amazon without a sale | New keywords. A published book's title can't change |
| 60 days without a sale anywhere | A lower price, unless it is already as cheap as its rivals |
| 120 days without a sale anywhere | Make something different next. The old product can stay on sale, because that costs nothing |
| 5 sold in 60 days | A higher price |
| 3 sold on one shelf | Another product like it |
| Still at the starting price, while similar products cost more | A price just below theirs |

- At most 5 suggestions are open at once, and one you've decided on doesn't come
  back for 90 days.
- Only days with known sales figures count. Amazon has no sales feed, so
  YieldFlow says "not known" until you import a report, never "nothing sold".
- On Gumroad and your own store, an accepted change goes out by itself. On Amazon
  and Payhip you copy it across.
- Real sales also change what gets made next. A shelf that sells scores higher in
  product research, and one that doesn't scores lower ([RESEARCH.md](RESEARCH.md)).

## What YieldFlow never does

Paid adverts, cold e-mails or messages, spam, bought or invented reviews, fake
urgency, invented popularity, other brands' names in keywords, words that aren't
true of the product, or near-copies of the same book. Listings are checked for
these before they go out, and a listing that breaks a rule is stopped.

**Social media isn't needed.** The Bluesky and Pinterest tools from earlier are
still in the code but switched off, and nothing waits for them
([MARKETING.md](MARKETING.md)).

## Looked at and left out

| Idea | Why not |
|---|---|
| Payhip's [affiliates](https://help.payhip.com/article/95-affiliates) | You would have to find the affiliates and pay each one by hand |
| Google Shopping's free listings | They lead to your own store, which would need to take real payments first. Google [allows digital books there](https://support.google.com/merchants/answer/6150006) but doesn't mention other downloads. Worth another look later |
| Amazon's Expanded Distribution and series pages | [Not available for low-content books](https://kdp.amazon.com/en_US/help/topic/GGE5T76TWKA85DJM) without an ISBN |
| Amazon Ads and any other paid promotion | They cost money before a sale |
| More marketplaces | See [the list with reasons](MARKETPLACE_CAPABILITY_MATRIX.md#looked-at-and-not-added) |

## Where to see it

- **Control Center, Marketplaces tab:** for every product and marketplace, whether
  shoppers there can find it, and what is still missing.
- **Control Center, Sales tab:** suggestions, and products with no sales yet.
- **Terminal:** `yieldflow eligibility`, `yieldflow improve`, `yieldflow listings`.
