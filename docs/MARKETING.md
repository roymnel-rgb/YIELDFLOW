# Free organic marketing

YieldFlow promotes each published product with free, permitted channels only.
No paid ads, no scraping, no session-cookie or headless-browser posting.

## What runs today

| Channel | How | Status |
|---|---|---|
| Search engines (SEO) | Each product page on the own store gets a canonical URL, Open Graph and Twitter card tags, and schema.org `Product` JSON-LD with the real price. The store publishes `sitemap.xml` and `robots.txt` (`storefront.py`, `_seo_head`). | Built, tested offline. Test (sandbox) stores tell search engines `Disallow: /` and get no sitemap. |
| Bluesky | Official AT Protocol XRPC API (`marketing/bluesky.py`): `createSession` with an **app password**, `uploadBlob` for the square promo image, `createRecord` for a post with a link card. | Built, tested against a fake Bluesky server. Not yet run against the real service (needs the owner's account). **Off by default.** |
| Pinterest | Not built. | Deferred: Trial access pins are visible only to the creator, and Standard access needs a review with a video demo of the OAuth flow. |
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

Most channels don't allow YieldFlow to post by itself (Pinterest's API keeps pins private until Standard access is approved; Meta needs app review and removed the Groups API; Reddit's API excludes commercial use). So for every product that can really be bought, YieldFlow prepares one post per suitable channel and the owner posts it by hand: `yieldflow promotions`, then `yieldflow promoted <#> <post address>`. A post counts as published only with its public address. Channel choice, rules and sources: `MARKETING_STATUS.md`.

Every promotional link carries `utm_source` (channel), `utm_medium=social` and `utm_campaign` (product id). Gumroad attributes clicks and sales to UTM links under Analytics → Links and shows referrers ([help article 74](https://gumroad.com/help/article/74-the-analytics-dashboard)). `yieldflow funnel` and `yieldflow phone` show the funnel from YieldFlow's own records and say "unavailable" for what only the platforms can see.
