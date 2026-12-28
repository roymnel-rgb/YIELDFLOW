# Manual actions required

_Only what YieldFlow can't or mustn't do for you: account access, identity, payout and tax details, uploads that a marketplace accepts only from you, and approving anything public. In the order that gets to a first sale soonest. Updated 2026-12-28 for the marketplace-first change._

**Never paste passwords, bank details, Social Security numbers or tokens into chat or GitHub.** Fill them in on the platform's own website. The one token YieldFlow needs goes into the Control Center, which saves it only on your laptop.

You no longer have to find customers, post pins or write in groups. The shoppers come from the marketplaces.

## Once

1. **Update YieldFlow on the laptop**, after the pull request is merged:
   ```bash
   cd ~/Documents/YIELDFLOW && git pull && ./deploy/install-laptop.sh
   ```
   Then open **YieldFlow Control Center** from the app menu. If it says "stopped" or "paused", press **Start** or **Resume**. On its next run YieldFlow adds a write-in planner and an Amazon paperback to your three finished products by itself.
2. **Open a free Amazon KDP account** at [kdp.amazon.com](https://kdp.amazon.com), with your own Amazon sign-in. This matters most: a paperback is in [Amazon's search within about 3 days of going on sale](https://kdp.amazon.com/en_US/help/topic/GPYDJ3SECAVVPNVG), while Gumroad and Payhip show a product to their shoppers only after $100 and $50 of sales. Amazon asks for a **bank account** and US tax details, because it [doesn't pay to PayPal](https://kdp.amazon.com/en_US/help/topic/G200620010). Amazon [collects and pays the sales tax](https://kdp.amazon.com/terms-and-conditions) on your books itself. If you'd still like to ask your accountant first, carry on with step 4 and come back to this one.
3. **Choose the name on the book covers**: Marketplaces tab, Amazon KDP card, **Save name**. Your own name or a pen name, the same on every book. Do this before your first upload, because [Amazon locks it 72 hours after a book goes on sale](https://kdp.amazon.com/en_US/help/topic/G200736410).
4. **Connect Gumroad** (about 2 minutes), so YieldFlow can publish there and read your sales. On Gumroad: **Settings → Advanced → Applications** → create an application named `YieldFlow` with redirect URI `http://127.0.0.1` → **Generate access token**. Paste the token into the Gumroad card on the Marketplaces tab. (Payouts were already set up on 2026-12-26.)
5. **Security housekeeping.** Check that the file `PAYPAL E-MAIL AND PASSWORD.txt` is gone from `~/Documents/YIELDFLOW`. If it isn't, move what's in it into a password manager and delete the file.

## For each product

6. **Read it and approve it once**: **Review & approve** tab. Open the PDF and read every line, because the automatic checks can't tell whether a fact is right. Tick the marketplaces it may go to and press **Approve**.
   - **Gumroad** then happens by itself. YieldFlow finishes the three drafts that are already there instead of making new ones.
   - **Amazon** and **Payhip** appear under **Your turn** on the Marketplaces tab.
7. **Upload the book to Amazon** (about 10 minutes, at most 2 new books a week): press **Open Amazon KDP**, use the copy buttons for each field and **Open the files folder** for the two PDFs. "Step by step" tells you what to answer on every page, including Amazon's question about AI. Then press **I've submitted it**. When Amazon's email says the book is live, paste its Amazon link there. If Amazon says no, press **It was refused**.
8. **Show shoppers the inside** (about 5 minutes, once the book is on sale). Amazon shows no sample pages for planners without an ISBN, so people would see only the cover. YieldFlow has three pictures of the real pages ready. The next card under **Your turn** says where they go on Amazon. You can skip this, but a planner nobody can look into is harder to sell.
9. **On Gumroad, switch ratings on** for each product (its **Share** tab). Gumroad's own marketplace asks for this later, and there's no way for software to do it.

## Once a month (about 2 minutes)

10. **Import Amazon's sales report.** Amazon doesn't let software read your sales. From the 17th, the Overview page asks for last month's report: on KDP open **Reports → Prior Months' Royalties**, download the month, and import it on the **Sales** tab. Nothing sold? Press **Nothing sold that month** there instead.

## When YieldFlow tells you

11. **After $50 of sales on Payhip:** submit your products to Payhip's marketplace (each product's **Category & Tags** tab).
12. **After $100 on Gumroad:** Gumroad reviews your account for its Discover marketplace, which takes about 3 weeks. Tick it off on the Marketplaces tab when Gumroad says yes.

## Only if you want to

- **Payhip** by hand, about 3 minutes a product. Its marketplace can't bring a first buyer, so Amazon comes first.
- **Google Play Books**: a second place where new books can be found, with no printing cost. It needs a free partner account (bank account and tax details, then a review by Google). Ask your accountant first, because it isn't clear who collects US sales tax there. Then switch it on on the Marketplaces tab.
- **Your own PayPal store with real payments**: only after the accountant check ([docs/TAX_AND_LEGAL_GEORGIA.md](docs/TAX_AND_LEGAL_GEORGIA.md)). It stays in test mode until then, which is safe.
- **Bluesky, Pinterest or Metricool posts**: optional and switched off. Nothing depends on them ([docs/MARKETING.md](docs/MARKETING.md)).

Every step in more detail: [SETUP_CHECKLIST.md](SETUP_CHECKLIST.md).
