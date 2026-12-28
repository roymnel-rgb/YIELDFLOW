# Social media tools (optional, all switched off)

**You don't need anything on this page.** On 2026-12-28 you decided that YieldFlow
sells through marketplaces that have their own shoppers, and that you don't post
or run social accounts. How products get found now is in
[DISCOVERY.md](DISCOVERY.md).

The tools below were built earlier. They still work, but they are off by default
and nothing waits for them. Each has its own switch under `[marketing]` or
`[metricool]` in `config.toml`:

| Tool | Switch | Default |
|---|---|---|
| Bluesky posts, one a day | `[marketing] enabled` | off |
| Posts prepared for you to publish by hand | `[marketing] manual_promotions` | off |
| A picture a day for Pinterest | `[marketing] daily_pin` | off |
| Metricool file | `[metricool] enabled` | off |

Whatever is on: only free, permitted channels. No paid ads, no scraping, no
session-cookie or headless-browser posting.

## What was built

| Channel | How | Status |
|---|---|---|
| Search engines (SEO) | Each product page on the own store gets a canonical URL, Open Graph and Twitter card tags, and schema.org `Product` JSON-LD with the real price. The store publishes `sitemap.xml` and `robots.txt` (`storefront.py`, `_seo_head`). | Built, tested offline. Test (sandbox) stores tell search engines `Disallow: /` and get no sitemap. |
| Bluesky | Official AT Protocol XRPC API (`marketing/bluesky.py`): `createSession` with an **app password**, `uploadBlob` for the square promo image, `createRecord` for a post with a link card. | Built, tested against a fake Bluesky server. Not yet run against the real service (needs the owner's account). **Off by default.** |
| Pinterest | One prepared pin a day; the owner presses Save (see "Daily pins" below). Off by default. | Automatic posting deferred: Trial access pins are visible only to the creator, and Standard access needs a review with a video demo of the OAuth flow. |
| X, Reddit | Not built. | Excluded: X charges per post; Reddit's free API is non-commercial only. |

## Bluesky rules followed

- Bluesky welcomes automated accounts that are labelled as such. On first
  use YieldFlow adds the self-label `bot` to the account's profile record
  (`Bluesky.ensure_bot_label`) and leaves an existing label alone.
- An **app password** is used, never the main account password
  (Settings → Privacy and security → App passwords).
- It only posts; it never replies, follows, likes or DMs anyone.
- Posts start with "New in the … shop:" so they are clearly commercial, as the
  Community Guidelines ask for commercial content.
- Rate limit: `posts_per_day` (default 1). A product is reposted at most once
  every `repost_days` (default 30).
- Re-check the guidelines quarterly (Phase 7).

Sources (checked 2026-12-17): docs.bsky.app (bot tutorial and API reference),
bsky.social/about/support/community-guidelines, developers.pinterest.com
(access tiers).

## Which link is promoted

`marketing._buy_url`: the own store's product page only once the store is
**live** (`paypal_env == "live"`); otherwise the product's Payhip link; a
product with neither is never posted. A sandbox test store is never promoted.

## Turning it on (owner)

1. Create a free Bluesky account for the shop.
2. Settings → Privacy and security → App passwords → add one named `YieldFlow`.
3. In `~/yieldflow-data/secrets.toml`:
   ```toml
   [bluesky]
   handle = "yourshop.bsky.social"
   app_password = "xxxx-xxxx-xxxx-xxxx"
   ```
4. Preview the next post: `yieldflow marketing preview`.
5. Set `enabled = true` under `[marketing]` in `config.toml`. YieldFlow then
   posts on every scheduled run, and `yieldflow marketing post` posts now.

Every post is recorded in the `marketing_posts` table and the event log. The
global pause flag stops posting.

## Metricool (posting plan file)

_Added 2026-12-18 at the owner's request. Code: `src/yieldflow/marketing/metricool.py`._

What Metricool allows (checked 2026-12-18):
- Its API is only on the paid Advanced and Custom plans ([Plans, add-ons and API access](https://help.metricool.com/plans-add-ons-and-api-access-explained-xux1u)).
- Its [terms](https://metricool.com/legal-terms) (section 2.8) say integration is done only through the API or iFrame, and 6.4 bans scraping. So YieldFlow does not drive Metricool's website with a browser.
- The Free plan schedules up to 20 posts a month and the planner can import a CSV ([How to schedule posts in batch with a CSV file](https://help.metricool.com/how-to-schedule-posts-in-batch-with-a-csv-file-3zwxj)). Metricool's MCP connector works on Free too, but only from AI apps such as Claude, which would make YieldFlow depend on Claude.

So YieldFlow writes `~/yieldflow-data/metricool/metricool-posts-<date>.csv` every 25 days (job `metricool_export`, or `yieldflow metricool` now). The owner uploads it. Until then nothing is posted, and posts are drafts by default.

Limits: at most one post a day, at most `posts_per_month` (default 12, capped at 20), and each product at most once every `[marketing] repost_days` counting Bluesky and Metricool together. Only products with a real buy link are included, never a sandbox store. Images: the own store's cover URL once the store is live, otherwise none. Columns follow Metricool's template annex; if `~/yieldflow-data/metricool-template.csv` exists, its exact header row is used. Exported rows are kept in `scheduled_posts` with status `exported` (they are not proof of posting).

## Advertising

YieldFlow never buys advertising. There is no paid-ads code, and the browser engine blocks advertising, boosting and billing pages on every site (`docs/BROWSER_AUTOMATION.md`).

## Promotion approval queue and tracking (2026-12-21)

_Off by default since 2026-12-28 (`[marketing] manual_promotions`)._ Most channels don't allow YieldFlow to post by itself (Pinterest's API keeps pins private until Standard access is approved; Meta needs app review and removed the Groups API; Reddit's API excludes commercial use). So for every product that can really be bought, YieldFlow prepares one post per suitable channel and the owner posts it by hand: `yieldflow promotions`, then `yieldflow promoted <#> <post address>`. A post counts as published only with its public address. Channel choice, rules and sources: `MARKETING_STATUS.md`.

Every promotional link carries `utm_source` (channel), `utm_medium=social` and `utm_campaign` (product id). Gumroad attributes clicks and sales to UTM links under Analytics → Links and shows referrers ([help article 74](https://gumroad.com/help/article/74-the-analytics-dashboard)). `yieldflow funnel` and `yieldflow phone` show the funnel from YieldFlow's own records and say "unavailable" for what only the platforms can see.

## Daily pins (2026-12-26)

_Off by default since 2026-12-28 (`[marketing] daily_pin`)._ Code: `marketing/pins.py`; window: "Today's pin" in the Control Center, which opens by itself once a day when it is on.

- Each product on sale gives several different pictures: the cover, one per section (up to six of its real checklist lines) and "what's inside". A new picture counts as a fresh pin even with the same link; new words on an old picture don't ([Tailwind, a Pinterest partner](https://support.tailwindapp.com/en/articles/13853289-what-does-it-mean-to-post-duplicate-pins-on-pinterest-what-does-pinterest-consider-fresh-content), read 2026-12-26). No picture is offered twice; when all are used, pins resume with the next product.
- **Open in Pinterest** uses Pinterest's own [Save button link](https://developers.pinterest.com/docs/web-features/buttons/) with picture, link and description filled in. Pinterest has to fetch the picture from a public address, so waiting pins are copied to the own store's `/pins/` folder. A test store still tells every robot to stay out, except Pinterest's for `/pins/`. If the picture isn't online yet, or there is no own store, the window offers save-and-copy steps instead.
- YieldFlow never signs in to Pinterest or presses Save. "Done" without an address is stored as `reported` and is not counted as a published post; with the pin's address it is `published`, then `verified`.
- Not yet tried on the real Pinterest site: whether it fetches the picture and keeps the description.

## Sell mode and Bluesky

Sell mode (`sell.py`) has nothing to do with social media any more. From 2026-12-26 to 2026-12-28 it also switched on one Bluesky post a day; since the owner's decision of 2026-12-28, Bluesky follows `[marketing] enabled` only.
