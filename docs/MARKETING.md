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
