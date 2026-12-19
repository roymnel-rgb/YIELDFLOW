# Payhip upload helper

_Added 2026-12-17 at the owner's request. Code: `src/yieldflow/publishing/payhip_browser.py`. Page labels: `src/yieldflow/publishing/payhip_selectors.toml`._

## Status: refused by Payhip at sign-in (2026-12-19)

On the first real attempt the login page loaded, but submitting it in YieldFlow's browser returned Cloudflare's "Sorry, you have been blocked" page 16 seconds later. Payhip's login page opened normally in another browser on the same connection, so it isn't a block on the owner's internet address. The likely cause is that Payhip's protection recognises an automated browser; only Payhip can confirm that (Ray ID a6c2dacb1916c025). Plain scripted requests get the same refusal.

**Switched off since 2026-12-18:** no command, approval or scheduled run opens this browser any more. `yieldflow approve` for Payhip points to `yieldflow paste`.

YieldFlow does not disguise its browser to get past this. The helper now stops at once and points to the manual steps: add the product in a normal browser with `yieldflow paste <product>` (`docs/PASTE_HELPER.md`). Treat everything below as built but not usable on Payhip unless Payhip allows it.

## Why a browser helper

Payhip's public API manages only coupons and licence keys ([API reference](https://payhip.com/api-reference), checked 2026-12-16), so there is no official way to create a product by code. Payhip's [terms of service](https://payhip.com/terms) (last updated 19 February 2018) contain no clause about automated access. The owner asked for the upload to be automated, so YieldFlow fills in Payhip's normal "add product" form the way a person would.

## What it does

`yieldflow payhip upload [product ...] [--auto]` by hand, or automatically after `yieldflow approve <product>` (the publish job uses auto mode, because the approval is the owner's check).

1. It opens a **visible** Chromium window with YieldFlow's profile at `~/yieldflow-data/browser-profile/` (mode 700; the older `payhip-browser/` folder is adopted automatically), through the guarded engine described in `docs/BROWSER_AUTOMATION.md`.
2. If Payhip asks for a sign-in, a CAPTCHA or a 2-step code, the helper notifies the owner and waits up to 10 minutes. It never types, stores or reads a password, and never solves a CAPTCHA or bot check. If nobody comes, the publish job waits in "needs you".
2b. Before adding a product it checks the owner's Payhip product list. If a product with the same title is already there, it stops and asks the owner instead of adding a duplicate.
3. For each product waiting for Payhip, it goes to Products → Add new product → Digital Product, attaches the two PDFs and the cover, and fills in the title, price and description from the listing package.
4. **Review mode (default):** the owner checks the form and clicks Add Product. **`--auto`:** the helper clicks it.
5. It reads the new `https://payhip.com/b/...` link from the page and calls `mark_published()`, so the storefront, the store's EU/UK routing and the reports pick it up.
6. If anything goes wrong, such as a renamed button or a missing field, it stops, saves `payhip-helper-error.png` in the product's listing folder and records the failure. It doesn't try the remaining products, because they would fail the same way.

`yieldflow payhip signin` just opens the window, so the owner can sign in ahead of time.

## Limitations

- **Not yet run against the real Payhip site.** Payhip doesn't publish its page structure. The labels come from its help article "Add Digital Products" (help.payhip.com/article/59) and need confirming on the owner's account. The first real run should be in review mode. If a label differs, copy `payhip_selectors.toml` to `~/yieldflow-data/payhip-selectors.toml` and change just that line, with no code change needed.
- If Payhip redesigns its dashboard, the helper stops safely, and the manual `PUBLISH-ON-PAYHIP.md` steps still work.
- Visibility, tags and the "Advanced options" (such as the ebook tax setting) are left at Payhip's defaults.
- It runs only on the owner's laptop, never in the cloud, and never with copied cookies.

## Tests

`tests/test_payhip_helper.py` runs a real Chromium against a **stand-in** Payhip site (TEST FIXTURE) that answers every payhip.com request locally. It covers: filling and saving in auto mode with the link recorded, waiting for the owner's sign-in without typing a password, review mode stopping before saving, a changed page failing safely with a screenshot, and a selector override fixing a renamed button. CI runs it in the `store` job.
