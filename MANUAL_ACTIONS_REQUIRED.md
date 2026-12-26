# Manual actions required

_Only things YieldFlow can't or mustn't do for you: account access, identity, payout and tax settings, and approving anything public. In order of impact on the first sale. Updated 2026-12-26._

**Never paste passwords, bank details, Social Security numbers or tokens into chat or GitHub.** Do sensitive steps on the platform's own website. Tokens go only into `~/yieldflow-data/secrets.toml` on your laptop.

## To make the first sale possible (about 15 minutes)

1. **Gumroad payout method: done** (Gumroad reported `can_publish: true` on 2026-12-26). For reference: Open [gumroad.com/settings/payments](https://gumroad.com/settings/payments) and choose **PayPal**, using your PayPal Business email. Gumroad may ask for identity or tax details there; that's between you and Gumroad. Until this is done Gumroad refuses to publish anything (`can_publish: false`).
2. **Gumroad access token** (2 minutes), so YieldFlow can upload the product files itself, now and in future, without Claude. In Gumroad: **Settings → Advanced → Applications** → create an application named `YieldFlow`, redirect URI `http://127.0.0.1` → **Generate access token**. Then open **YieldFlow Control Center → Sell!** and paste it there (after step 3), or put it into `~/yieldflow-data/secrets.toml` by hand:
   ```toml
   [gumroad]
   access_token = "paste here"
   ```
3. **Update YieldFlow on the laptop** after the pull request is merged:
   ```bash
   cd ~/Documents/YIELDFLOW && git pull && ./deploy/install-laptop.sh
   yieldflow gumroad        # should say "Connected to Gumroad as ..."
   ```
4. **Approve the products for Gumroad.** Read each PDF once (QA can't check facts), then in **YieldFlow Control Center → Review & approve** click Approve for Gumroad, or type `yieldflow approve camping-checklist --marketplace gumroad` (and the same for `home-maintenance-checklist` and `time-management-checklist`). YieldFlow creates each product, uploads the files, adds the cover, publishes and checks the page is live.
5. **In Gumroad's product editor, for each product** (1 minute each, not available through the API): turn on **ratings** (Discover needs it later). The three drafts already exist with category, tags and description. Add a cover picture to the home-maintenance and time-management drafts by dragging in `images/cover-1600x1200.png` from each product's folder in `~/yieldflow-data/listing-queue/`.

   Then press **Sell!** in the Control Center once. From then on YieldFlow makes products, lists the ones you approve, posts on Bluesky and records sales by itself.

## To get visitors (about 10 minutes a day for the first two weeks)

6. **Pinterest (free account).** Sign up or sign in at pinterest.com, make one board per topic (Camping, Home maintenance, Productivity). Each day the Control Center opens with **Today's pin**: click **Open in Pinterest**, choose a board, press Save, then click Done. Without the window: `yieldflow promotions` lists prepared posts; each sheet in `~/yieldflow-data/promotions/<product>/` has the picture, title, description and tracked link. Then record it: `yieldflow promoted <#> <pin address>`.
7. **Facebook / LinkedIn / Reddit** posts from the same queue, only where you're comfortable and only in communities whose rules allow it. Say that you made it.
8. **Bluesky (already connected).** Sell mode switches it on. Without Sell mode: in `~/yieldflow-data/config.toml` add:
   ```toml
   [marketing]
   enabled = true
   ```
   It posts at most once a day, only for products that are really on sale.
9. **Gumroad UTM links (optional).** Gumroad already records the `utm_` tags YieldFlow puts on every link; see **Analytics → Links / Referrers**.

## Later

10. **Payhip.** Confirm your PayPal Business account is connected under Payhip **Settings → Payouts**, then use `yieldflow paste <product>` to list each product by hand (Payhip blocks automated uploads).
11. **Accountant check before the own store goes live** (`docs/TAX_AND_LEGAL_GEORGIA.md`). Until then the own store stays in PayPal test mode, which is safe.
12. **Pinterest Standard API access (optional, free).** Would let YieldFlow post pins itself; needs an app and a short screen recording reviewed by Pinterest.
13. **Security housekeeping.** Confirm the file `PAYPAL E-MAIL AND PASSWORD.txt` is gone from `~/Documents/YIELDFLOW` (move it into a password manager first).

## Checking progress

- Phone or tablet on the home Wi-Fi: run `yieldflow phone` on the laptop and open the address it prints (Chrome → ⋮ → Add to Home screen).
- Laptop: `yieldflow funnel`, Control Center, or the Gumroad app/dashboard.
