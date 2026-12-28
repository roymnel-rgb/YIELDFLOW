# Your setup checklist

> **In a hurry?** [MANUAL_ACTIONS_REQUIRED.md](MANUAL_ACTIONS_REQUIRED.md) has the same steps on one page.

This is everything that needs you, with the details. YieldFlow does the rest. It's all free: nothing here needs a card, a subscription or an advert. **Never paste passwords, bank details, secrets or keys into GitHub or chat.** What YieldFlow needs stays on your laptop, in `~/yieldflow-data/secrets.toml`.

- [Start selling](#start-selling-once): update, Amazon, the name on your books, Gumroad, taxes
- [For each product](#for-each-product): approve, upload the book, show its inside
- [Once a month](#once-a-month-about-2-minutes): Amazon's sales report
- [When YieldFlow tells you](#when-yieldflow-tells-you): Payhip's and Gumroad's own marketplaces
- [Optional](#optional): Payhip, Google Play Books, your own PayPal store, the local AI, posts
- [Controls](#controls)

## Start selling (once)

### 1. Install or update YieldFlow

Already installed? Open a terminal and paste:

```bash
cd ~/Documents/YIELDFLOW && git pull && ./deploy/install-laptop.sh
```

First time on a laptop:

```bash
git clone https://github.com/roymnel-rgb/yieldflow.git ~/Documents/YIELDFLOW
cd ~/Documents/YIELDFLOW && ./deploy/install-laptop.sh
```

Then open **YieldFlow Control Center** from the app menu. Everything below happens there or on the marketplace's own website. YieldFlow works by itself every 30 minutes while the laptop is on. If the Control Center says "stopped" or "paused", press **Start** or **Resume**.

After an update, your finished products get a write-in planner and an Amazon paperback on the next run, unless you had already approved them for a real marketplace. You don't have to do anything for that.

### 2. Open a free Amazon KDP account

This is the most important step. A paperback is in [Amazon's search within about 3 days of going on sale](https://kdp.amazon.com/en_US/help/topic/GPYDJ3SECAVVPNVG). Gumroad and Payhip show a product to their own shoppers only after it has already sold ($100 on Gumroad, $50 on Payhip), so they can't bring the first buyer.

1. Go to [kdp.amazon.com](https://kdp.amazon.com) and sign in with your own Amazon account. One account per person: don't open a second one.
2. Fill in **your details, your bank account and the US tax interview** yourself. [Amazon doesn't pay to PayPal.](https://kdp.amazon.com/en_US/help/topic/G200620010) YieldFlow never sees or asks for any of this.
3. In the Control Center, **Marketplaces** tab, Amazon KDP card, press **Yes: My KDP account has my tax and bank details**.

Everything is free. Amazon offers proof and author copies for money; you don't need them, and YieldFlow never orders any.

### 3. Choose the name on your books

**Marketplaces** tab, Amazon KDP card: type the name for the covers and press **Save name**. Do it before the first upload, because [Amazon locks the author name 72 hours after a book goes on sale](https://kdp.amazon.com/en_US/help/topic/G200736410).

Use your own name or a pen name, the same on every book. [Amazon allows pen names](https://kdp.amazon.com/en_US/help/topic/G2BWJN2BY98T5PV2); its help pages don't say whether a shop name is fine. If you leave the box empty, the covers carry your shop's name.

### 4. Connect Gumroad (about 2 minutes)

After this, YieldFlow puts the products you approve on Gumroad by itself: it uploads the files, sets the category and keywords, publishes, checks that the page is live, keeps it up to date and counts the sales. Gumroad handles sales tax and VAT for you.

1. On Gumroad, open **Settings → Advanced → Applications**. Create an application named `YieldFlow` with redirect URI `http://127.0.0.1`.
2. Click **Generate access token** and copy it.
3. In the Control Center, **Marketplaces** tab, paste it into the Gumroad card and save. It is stored only on your laptop.

Gumroad also needs to know how to pay you (**Settings → Payments**). You did that on 2026-12-26. Three drafts are already on your Gumroad account; YieldFlow finishes those instead of making new ones.

To disconnect: switch Gumroad off on the Marketplaces tab, or revoke the token on Gumroad.

### 5. Check your taxes with an accountant

Read [docs/TAX_AND_LEGAL_GEORGIA.md](docs/TAX_AND_LEGAL_GEORGIA.md) first. It links to the official page for each point and ends with questions to take along. It is research, not tax advice.

In short: **Amazon and Gumroad collect and pay the sales tax themselves**, so you can start there. Payhip does it for the EU, the UK, Canada and, since July 2026, most US states. On your **own PayPal store** and on **Ko-fi** you are the seller, and for **Google Play Books** it isn't clear, so ask before you sell on those three. Income tax on your profit is yours everywhere.

### 6. Keep your PayPal password out of the project folder

A file called `PAYPAL E-MAIL AND PASSWORD.txt` was in `~/Documents/YIELDFLOW` on 2026-12-19. If it's still there, move what's in it into a password manager and delete the file.

## For each product

YieldFlow researches, creates, checks and prices at most 3 products a week, and stops making more while 10 are waiting for you.

### Approve it once

**Review & approve** tab. Open the PDF and read every line: the automatic checks can't tell whether a fact is right. Tick the marketplaces it may go to and press **Approve**. Your ticks are remembered for that product, so you don't approve it again.

- **Gumroad** then happens by itself on the next run (or press **Publish approved now**).
- **Amazon, Payhip and Google Play Books** can only be done by you, because they have no way for software to add products. YieldFlow gets everything ready, and it appears under **Your turn** on the Marketplaces tab.

### Upload the book to Amazon (about 10 minutes, 2 new books a week)

1. Marketplaces tab, **Your turn**: press **Open Amazon KDP**. Create a new paperback.
2. Copy each field across with its **Copy** button. **Open the files folder** shows the two PDFs to upload: the inside and the cover.
3. Open **Step by step** for the answers to Amazon's other questions. The important ones: tick **low-content book**, choose no ISBN, and answer **Yes** to AI-generated content. [Amazon requires that answer](https://kdp.amazon.com/en_US/help/topic/G200672390).
4. Press Publish on Amazon, then **I've submitted it** in the Control Center.
5. Amazon checks the book. That usually takes up to 72 hours, longer for a first book, and [low-content books can take 3 to 4 weeks](https://kdp.amazon.com/en_US/help/topic/G202173620). When its email says the book is live, paste the book's Amazon link and press **Save link**.

If Amazon refuses a book, press **It was refused**. Its email says why. Don't send the same book again unchanged; ask Claude to look at the reason first. Your other marketplaces carry on.

Amazon allows [2 new paperbacks a week](https://kdp.amazon.com/en_US/help/topic/G202172740). YieldFlow counts them for you and says when the next one can go in.

### Show shoppers the inside (about 5 minutes, once the book is on sale)

Amazon shows [no sample pages for planners without an ISBN](https://kdp.amazon.com/en_US/help/topic/GGE5T76TWKA85DJM), so people would see only the cover. Its free [A+ Content](https://kdp.amazon.com/en_US/help/topic/G8EP5W6H9CY7T8GS) puts pictures on the book's page instead, and YieldFlow has three ready, drawn from the real pages.

Once you've saved the book's Amazon link, a new card appears under **Your turn**: **Open the files folder** has the pictures, **Step by step** says where they go, and the **Copy** buttons hold the words Amazon asks for. Amazon checks them, usually within 8 business days. Press **Done**, or **Skip, don't ask again** if you'd rather not.

### If YieldFlow asks you to change something

When you change a price, or say yes to a better title or keyword list, YieldFlow updates Gumroad and your own store by itself. For Amazon, Payhip and Google it shows the new text with a copy button. Change it there, then press **I've changed it**.

On Gumroad, switch **ratings** on for each product once (the product's **Share** tab). Software can't do that, and Gumroad's own marketplace asks for it later.

## Once a month (about 2 minutes)

Amazon doesn't let software read your sales, so YieldFlow asks for one file. From the 17th, "Needs you" on the Overview tab asks for last month's report.

1. On KDP, open **Reports → Prior Months' Royalties**, choose the month and download the file.
2. In the Control Center, **Sales** tab, choose the file under **Import a sales report**.

Nothing sold that month? Press **Nothing sold that month** instead. Until you do one or the other, YieldFlow says "not known" for that month and never treats it as zero. Importing the same file twice does no harm.

Google Play Books and Payhip work the same way, if you use them. YieldFlow reminds you once a month. Sales from an imported file are always labelled as imported, with the date, and never as live.

## When YieldFlow tells you

- **After $50 of sales on Payhip**: submit each product once to Payhip's marketplace, on its **Category & Tags** tab. Payhip checks it, usually within 10 days.
- **After $100 on Gumroad**: Gumroad reviews your account for its Discover marketplace, which takes about 3 weeks. When it says yes, tick it off on the Marketplaces tab.

The Marketplaces tab shows how far each one is.

## Optional

### The one-button way: Sell!

**Sell!** in the Control Center starts YieldFlow and keeps it going: it makes products, publishes on Gumroad what you approve, prepares the Amazon books and records sales. The window shows anything still missing. It doesn't post on social media.

**Also approve products for me** is a separate tick box, off unless you tick it. It covers Gumroad and your own store's test mode only, never Amazon. Because the automatic checks can't tell whether a fact is right, products about safety, health, children, law or money still wait for you.

To stop, use **Turn Sell mode off** in the same window, or press **Emergency stop**.

### Payhip (about 3 minutes a product)

Payhip's website blocks automated browsers, and its official connection covers only coupons and licence keys, so you add products there yourself. **Your turn** on the Marketplaces tab has a copy button for each field, or type `yieldflow paste <product>` for a small helper window. Save the product's Payhip link there afterwards.

Stay on the **Free Forever** plan. In **Settings → Payment**, connect your PayPal Business account and not Stripe. To have Payhip sales counted by themselves, copy your **API key** from **Settings → Developer** into `secrets.toml` (example below) and set the webhook address there to `https://YOUR-STORE.pages.dev/api/webhooks/payhip`. That needs your own store. Without it, import Payhip's customer export on the Sales tab.

### Google Play Books (about 5 minutes a book)

A second place where new books are searchable, with no printing cost. Whether people buy planners there isn't proven, and who collects US sales tax on them isn't clear, so ask your accountant first. Then open a free partner account at [play.google.com/books/publish](https://play.google.com/books/publish) with your bank account and US tax details, wait for Google's review, then switch **Google Play Books** on in the Marketplaces tab.

### Your own PayPal store

It runs in **test mode** at your `pages.dev` address, and that is fine: it costs nothing, and Gumroad uses its copy of the cover pictures. It has no shoppers of its own, so real payments there can wait until the accountant check (step 5).

<details>
<summary>Setting it up from nothing</summary>

1. **PayPal test app.** Sign in at **developer.paypal.com** with your PayPal Business login. Open **Apps & Credentials**, choose **Sandbox**, click **Create App**, name it `YieldFlow`, choose **Merchant**, and copy the Client ID and Secret into `secrets.toml` as `sandbox_client_id` and `sandbox_client_secret`. Under **Testing Tools → Sandbox Accounts**, note the login of the **Personal** test account for a pretend purchase.
2. **Free Cloudflare account.** Sign up at **dash.cloudflare.com**. Don't add a card and don't buy a domain. Go to **My Profile → API Tokens → Create Token → Create Custom Token** with these permissions, all **Account** and **Edit**: Cloudflare Pages, D1, Workers KV Storage. Copy the token and your **Account ID** into `secrets.toml`.
3. **Address.** In `~/yieldflow-data/config.toml`, under `[site]`, set `pages_project = "yourname-printables"`.
4. Install Node.js once: `sudo apt install nodejs npm`
5. `yieldflow store status` lists anything missing. `yieldflow store setup` creates the store.

</details>

<details>
<summary>Going live with real payments (only after the accountant check)</summary>

1. On **developer.paypal.com → Apps & Credentials**, switch to **Live**, create an app called `YieldFlow`, and copy its Client ID and Secret into `secrets.toml` as `live_client_id` and `live_client_secret`.
2. In `config.toml` under `[payments]`, set `mode = "live"` **and** `go_live = true`. Both are needed on purpose, and YieldFlow never sets them.
3. Run `yieldflow store setup` again. The test banner disappears and the store takes real PayPal payments.

PayPal's US fee is about 3.49% + $0.49 a sale, with no monthly fee. A dispute costs $15; YieldFlow shows disputes on the Sales tab and you answer them in PayPal's Resolution Center. Buyers in the EU and UK are sent to your Payhip page, because Payhip handles their VAT. If your accountant wants other countries sent there too, add them to `route_to_payhip_countries` in `config.toml`.

</details>

### Tidy up the local AI (once, needs your laptop password)

Your laptop had two copies of Ollama, the free program that runs the AI, and they fought over the same connection. This keeps your downloaded models, switches to the official version, starts it with the laptop, keeps it private and turns on your NVIDIA graphics card:

```bash
cd ~/Documents/YIELDFLOW && sudo ./deploy/setup-local-ai.sh
```

Restart the laptop afterwards and type `yieldflow llm-check`. If the graphics driver causes display problems, open Zorin's **Additional Drivers** app and go back to "nouveau". To leave the graphics driver alone, add `--skip-nvidia` to the command. YieldFlow also works without this step, only slower.

### Posts on social media (off; nothing depends on them)

- **Bluesky:** one automatic post a day about a product that is really on sale. Create an app password at **bsky.app → Settings → Privacy and security → App passwords**, put it in `secrets.toml` (never your main password), and set `enabled = true` under `[marketing]` in `config.toml`.
- **Metricool:** a ready-made posting plan once a month, which you import into Metricool's free plan. Set `enabled = true` and your `networks` under `[metricool]`.
- **Pinterest, Facebook, LinkedIn and Reddit texts, and Today's pin**, are switched off, because you'd have to post them yourself. `manual_promotions = true` and `daily_pin = true` under `[marketing]` bring them back.

Details: [docs/MARKETING.md](docs/MARKETING.md).

### Ko-fi (only after asking your accountant)

Ko-fi pays straight into PayPal and takes 5%, but doesn't collect sales tax or VAT for you, and we found no sign that people look for planners there. Switch it on in the Marketplaces tab if you still want it. Ko-fi forbids robots, so you upload by hand.

### Google Trends access

Google's official Trends connection is invitation-only and free. If you'd like YieldFlow to use it, apply at developers.google.com/search/apis/trends and tell Claude if you're accepted.

### Not possible

Facebook Marketplace doesn't allow downloadable products, and Etsy charges $0.20 per listing before any sale. The others we checked are in the [capability matrix](docs/MARKETPLACE_CAPABILITY_MATRIX.md#looked-at-and-not-added).

## Controls

| Control Center button | In the terminal | What happens |
|---|---|---|
| **Start** | `yieldflow start` | Turns YieldFlow on, with its 30-minute timer |
| **Pause** / **Resume** | `yieldflow pause` / `resume` | Finishes the current step, then waits / carries on |
| **Emergency stop** | `yieldflow stop` | Stops everything, for every marketplace, until you press Start |
| **Run now** | `yieldflow run` | Does one round straight away |
| The switch on each marketplace card | `yieldflow marketplaces off gumroad` | Leaves that marketplace alone; what's on sale stays on sale |

- Buyers can always buy and download. The shops run on Amazon, Gumroad, Payhip and Cloudflare, not on your laptop.
- Switching the laptop off is always safe. Unfinished work continues next time.
- To watch it work, open **YieldFlow Monitor** from the app menu.
- Prices: YieldFlow sets them. To choose one yourself, use the **Prices** tab, or `yieldflow reprice <product> 4.99`. If you happen to see 3 or more comparable prices somewhere, `yieldflow comps <product> 4.99 3.50 6.00` prices yours just below them.

## Example `~/yieldflow-data/secrets.toml`

You only need the lines for the parts you use. The Control Center writes the Gumroad one for you.

```toml
# Local secrets. Never commit or share this file.
[gumroad]
access_token = "saved by the Control Center"

[paypal]                     # your own store, test mode
sandbox_client_id = "paste here"
sandbox_client_secret = "paste here"
# live_client_id = ""        # only for real payments
# live_client_secret = ""

[cloudflare]                 # your own store
api_token = "paste here"
account_id = "paste here"

[payhip]
api_key = "paste here"       # optional

[bluesky]                    # optional
handle = "yourshop.bsky.social"
app_password = "paste here"  # an app password, never your main password

# [store] admin_token is added automatically by `yieldflow store setup`.
```
