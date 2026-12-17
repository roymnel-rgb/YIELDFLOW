# Payhip upload helper

_Added 2026-12-17 at the owner's request. Code: `src/yieldflow/publishing/payhip_browser.py`. Page labels: `src/yieldflow/publishing/payhip_selectors.toml`._

## Why a browser helper

Payhip's public API manages only coupons and licence keys ([API reference](https://payhip.com/api-reference), checked 2026-12-16), so there is no official way to create a product by code. Payhip's [terms of service](https://payhip.com/terms) (last updated 19 February 2018) contain no clause about automated access. The owner asked for the upload to be automated, so YieldFlow fills in Payhip's normal "add product" form the way a person would.

## What it does

`yieldflow payhip upload [product ...] [--auto]`

1. It opens a **visible** Chromium window with its own profile at `~/yieldflow-data/payhip-browser/` (mode 700).
2. If Payhip asks for a sign-in, the helper waits up to 10 minutes for the owner to sign in by hand. It never types, stores or reads a password, and never solves a CAPTCHA or bot check.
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
