# Your setup checklist

> **Getting the first sale?** Start with **[MANUAL_ACTIONS_REQUIRED.md](MANUAL_ACTIONS_REQUIRED.md)**: the short, ordered list for selling on Gumroad and getting visitors (2026-12-21).

This is everything that needs you. YieldFlow handles the rest. It's all free: nothing here needs a card or a subscription. **Never paste passwords, secrets or keys into GitHub or chat.** They only go into one file on your laptop, `~/yieldflow-data/secrets.toml`.

## To start selling (about 45 minutes, done once)

1. **Payhip (you already have it).** Stay on the **Free Forever** plan and don't start a paid trial. In **Settings → Payment**, connect your PayPal Business account, and don't connect Stripe. Payhip now handles your EU and UK buyers, because it collects their VAT.
   - Optional, so Payhip sales show up in your YieldFlow sales report: in Payhip, go to **Settings → Developer**, copy your **API key** and paste it into `secrets.toml` (see the example below). After step 5, set the Payhip **webhook URL** to `https://YOUR-STORE.pages.dev/api/webhooks/payhip`.

2. **Let YieldFlow take PayPal test payments.** This uses PayPal's official developer site. You sign in on PayPal's own page, and YieldFlow never sees your PayPal or bank password.
   1. Go to **developer.paypal.com** and log in with your PayPal Business login.
   2. Open **Apps & Credentials** and make sure the switch at the top says **Sandbox**.
   3. Click **Create App**, name it `YieldFlow`, and choose **Merchant**.
   4. Copy the **Client ID** and the **Secret** into `secrets.toml` as `sandbox_client_id` and `sandbox_client_secret`.
   5. Under **Testing Tools → Sandbox Accounts**, note the email and password of the **Personal** test account. You'll use it in step 5 to make a pretend purchase. It's test money only.

3. **Free Cloudflare account for your store** (keeps it open 24/7 while your laptop is off).
   1. Sign up at **dash.cloudflare.com**. Don't add a card, and don't buy a domain.
   2. Go to **My Profile → API Tokens → Create Token → Create Custom Token**. Give it these permissions, all set to **Account** and **Edit**: **Cloudflare Pages**, **D1** and **Workers KV Storage**. Create it and copy the token.
   3. Copy your **Account ID**. It's on the right-hand side of your Cloudflare home page.
   4. Put both in `secrets.toml`. Then choose your store's address: in `~/yieldflow-data/config.toml`, under `[site]`, set `pages_project = "yourname-printables"`. Your store will be `https://yourname-printables.pages.dev`.
   5. Install Node.js once, so Cloudflare's official tool can run: `sudo apt install nodejs npm` (on Fedora: `sudo dnf install nodejs npm`)

4. **Check taxes once with an accountant, before real sales.** Read **[docs/TAX_AND_LEGAL_GEORGIA.md](docs/TAX_AND_LEGAL_GEORGIA.md)** first: it explains Georgia sales tax on digital products, other states, income and self-employment tax, quarterly payments, 1099-K forms and local business licences, with a link to the official page for each point and a list of questions to take to the accountant. It is research, not tax advice. In short: PayPal doesn't collect tax, so on your own store you are the seller. Payhip collects and pays **EU and UK VAT**, Canadian tax and, since 1 July 2026, **US state sales tax** (except Colorado, Missouri, Mississippi and Wyoming). YieldFlow sends EU and UK buyers to Payhip automatically. Income tax on your profits is always yours. If your accountant says to route other countries to Payhip too (for example `"US"` and `"CA"`), add them to `route_to_payhip_countries` in `config.toml`.

5. **Install YieldFlow, then create your store.** Open a terminal and paste:
   ```bash
   git clone https://github.com/roymnel-rgb/yieldflow.git ~/Documents/YIELDFLOW
   cd ~/Documents/YIELDFLOW && ./deploy/install-laptop.sh
   yieldflow store status     # lists anything still missing, in plain English
   yieldflow store setup      # creates the store, database and PayPal webhook, then deploys
   ```
   If you already installed YieldFlow, run `git pull` and `./deploy/install-laptop.sh` first. Then try a pretend purchase on your store using the PayPal **Personal** test account from step 2. The store shows a yellow "Test store" banner until you go live, and search engines are told not to list it.
5b. **Tidy up the local AI, once (about 10 minutes, needs your password).** Your laptop has two copies of Ollama, the free program that runs the AI. They fight over the same connection, so one of them has crashed and restarted thousands of times. This command keeps your downloaded AI models, switches to the official version, makes it start every time the laptop boots, keeps it private to your laptop and turns on your NVIDIA graphics card. Open a terminal and paste:
   ```bash
   cd ~/Documents/YIELDFLOW && sudo ./deploy/setup-local-ai.sh
   ```
   Type your laptop password when asked. When it finishes, **restart the laptop** (needed for the graphics card), then type `yieldflow llm-check`. It should say the model is installed and show a test answer. If the graphics driver ever causes display problems, open Zorin's **Additional Drivers** app and switch back to the "nouveau" driver; YieldFlow works without the graphics card, just a little slower.
   If you'd rather not touch the graphics driver, use `sudo ./deploy/setup-local-ai.sh --skip-nvidia` instead. YieldFlow already works today without this step.

### Example `~/yieldflow-data/secrets.toml`

```toml
# Local secrets. Never commit or share this file.
[paypal]
sandbox_client_id = "paste here"
sandbox_client_secret = "paste here"
# live_client_id = ""        # only for going live (step 7)
# live_client_secret = ""

[cloudflare]
api_token = "paste here"
account_id = "paste here"

[payhip]
api_key = "paste here"       # optional (step 1)

[bluesky]                    # optional (free promotion, see below)
handle = "yourshop.bsky.social"
app_password = "paste here"  # an app password, never your main password

# [store] admin_token is added automatically by `yieldflow store setup`.
```

## Every week (a few minutes)

6. YieldFlow researches demand, prefers topics that sell all year round, creates up to **3 products a week**, checks them and prices them. Each product comes as printable PDFs (US Letter and A4) plus an editable bundle: a Word document, an Excel tracker and a CSV list. **Nothing is put on sale until you approve it.**
   - **Easiest way to run YieldFlow without the terminal:** open **YieldFlow Control Center** from the app menu (or type `yieldflow center`). Start/pause/stop, review and approve products, copy-paste help for Payhip, prices, sales and problems are all there. (After `git pull`, run `./deploy/install-laptop.sh` once to get the app-menu entry.)
   - To watch YieldFlow work live (progress bars, products moving through their steps, demand checks, uploads, sales, problems), open **YieldFlow Monitor** from the app menu, or type `yieldflow monitor --web`. In a terminal, `yieldflow monitor` shows the same thing.
   - `yieldflow ops --open` shows everything on one page, including a "Needs you" list.
   - `yieldflow listings` shows each product waiting for you. Look at its folder in `~/yieldflow-data/listing-queue/` (files, cover, description, price), then type `yieldflow approve <product>`, or `yieldflow reject <product>`. To approve only one place, add `--marketplace payhip`, `store`, `gumroad` or `kofi`.
   - After you approve, YieldFlow publishes it on the next run (or straight away with `yieldflow publish`) and then checks that the product page is really live.
   - **Your own store:** publishing is automatic after approval. To skip approval for your own store only, set `auto_publish = true` under `[site]` in `config.toml`.
   - **Payhip:** you add products there yourself, because Payhip blocks automated browsers. Sign in to Payhip in your normal browser, then type `yieldflow paste <product>`. A small window copies the title, price, description and files one at a time for you to paste. When it's live, paste its Payhip link into the same window.
   - Optional, about 30 seconds: the instructions include links to similar products on Etsy and Gumroad. If you see 3 or more comparable prices, type them in (for example `yieldflow comps <product> 4.99 3.50 6.00`). YieldFlow will price yours just below them and update your store's price on the next run.
   - `yieldflow sales --sync` shows sales, PayPal's actual fees, refunds and anything that needs your attention, such as disputes. Test purchases are shown separately with `--test` and never count as earnings.

## Going live (only when you decide, after steps 4 and 5)

7. **Switch to real payments.** Until you do this, no real money can be taken.
   1. On **developer.paypal.com → Apps & Credentials**, flip the switch to **Live**, create an app called `YieldFlow`, and copy its Client ID and Secret into `secrets.toml` as `live_client_id` and `live_client_secret`.
   2. In `config.toml` under `[payments]`, set `mode = "live"` **and** `go_live = true`. Both are needed on purpose.
   3. Run `yieldflow store setup` again. The test banner disappears and the store takes real PayPal payments.
   - PayPal's US fee is about **3.49% + $0.49 per sale**, with no monthly fee. If a buyer opens a dispute, PayPal charges **$15**. YieldFlow flags disputes in `yieldflow sales`, and you answer them in PayPal's Resolution Center.

## Optional, whenever you like

- **Free promotion on Bluesky (about 5 minutes).** Once products are on sale, YieldFlow can post one a day to a Bluesky account, marked as an automated shop account. Create a free account at **bsky.app**, then go to **Settings → Privacy and security → App passwords**, add one called `YieldFlow` and paste your handle and that app password into `secrets.toml` (see the example above). Never use your main Bluesky password here. Type `yieldflow marketing preview` to see the next post, then set `enabled = true` under `[marketing]` in `config.toml` to let it post by itself. Details: `docs/MARKETING.md`.

- **Metricool (free plan, about 5 minutes a month).** Metricool's Free plan has no API, and its terms only allow connecting software through the API, so YieldFlow can't post through Metricool by itself. Instead it writes a ready-made posting plan once a month (at most 12 posts, never more than the Free plan's 20, at most one a day). To use it: connect your social accounts in Metricool, then in `config.toml` under `[metricool]` set `enabled = true` and list your networks, for example `networks = ["Facebook", "Instagram", "Threads"]`. Each month, upload the newest file from `~/yieldflow-data/metricool/` in Metricool's planner with its CSV import option. The posts arrive as drafts for you to check, unless you set `draft = false`. For a perfect match, download Metricool's CSV template once and save it as `~/yieldflow-data/metricool-template.csv`. Details: `docs/MARKETING.md`.

- **Sell on Gumroad too (free account, about 5 minutes once).** Gumroad handles sales tax and VAT for you. After this, YieldFlow puts each product you approve on Gumroad by itself through Gumroad's official API: it creates it as a draft, uploads the files, adds the cover and publishes it, then checks that it's live and counts its sales.
  1. Sign up free at **gumroad.com** (no plan to buy). In **Settings → Payments**, add where Gumroad should pay you. Gumroad won't publish anything until this is done, and YieldFlow never touches payout settings.
  2. Go to **Settings → Advanced → Applications**. Create an application named `YieldFlow`, with redirect URI `http://127.0.0.1`. Click **Generate access token** and paste the token into `secrets.toml`:
     ```toml
     [gumroad]
     access_token = "paste here"
     ```
  3. Type `yieldflow gumroad` to check the connection. From now on each product waits for your approval for Gumroad too (`yieldflow approve <product>` covers every place, or add `--marketplace gumroad`). Nothing goes on Gumroad before you approve it.
  - Gumroad only takes cover pictures from a web address. Until a product is also on your own store, it goes on Gumroad without one and YieldFlow adds it later; or add `images/cover-1600x1200.png` from its folder in Gumroad yourself.
  - If the automatic upload ever stops, `yieldflow listings` says why, and `PUBLISH-ON-GUMROAD.md` in the product's folder has the by-hand steps.
  - Stopping it: delete the `[gumroad]` lines, or revoke the token in Gumroad under **Settings → Advanced → Applications**.

- **Ko-fi (only after asking your accountant).** Ko-fi pays straight into PayPal and takes 5%, but unlike Payhip and Gumroad it doesn't collect sales tax or VAT for you, so an EU or UK buyer would leave you with a VAT bill to sort out. If your accountant is fine with that: create a free account at **ko-fi.com**, connect PayPal there, and add `"kofi"` to `marketplaces` under `[publishing]` in `config.toml`. Each approved product then gets a `PUBLISH-ON-KOFI.md` sheet. Ko-fi forbids robots, so you upload it yourself and then type the `yieldflow listed <product> kofi <link>` line the sheet gives you.

- **Not possible:** Facebook Marketplace doesn't allow downloadable products at all, and Etsy charges $0.20 per listing up front. Details and the other places checked are in `docs/MARKETPLACES.md`.

- **See what YieldFlow found.** Run `yieldflow dashboard --open`. It lists every opportunity, why it was chosen or rejected, and links to the evidence.
- **Google Trends access.** Google's official Trends API is invitation-only. If you'd like YieldFlow to use it, apply at developers.google.com/search/apis/trends with your Google account. It's free, but approval isn't guaranteed. Tell me if you're accepted.

## Controls

- `yieldflow start` turns YieldFlow on (and its 30-minute timer).
- `yieldflow pause` stops new work after the current step. `yieldflow resume` carries on.
- `yieldflow stop` stops everything safely until you type `yieldflow start`.
- Customers can always buy and download, because the shops run on Cloudflare and Payhip, not your laptop.
- Switching the laptop off is always safe. Unfinished work continues next time.

## Moving to Fedora (or reinstalling the laptop)

Your shops keep selling while you do this: Gumroad, Payhip and your Cloudflare store don't run on the laptop.

1. Stop YieldFlow: `yieldflow stop`.
2. Copy the folder `~/yieldflow-data` to a USB stick. It holds your products, sales records and `secrets.toml` (your keys), so don't put it in cloud storage.
3. Install Fedora. Then copy `yieldflow-data` back into your home folder.
4. Open a terminal and paste:
   ```bash
   git clone https://github.com/roymnel-rgb/yieldflow.git ~/Documents/YIELDFLOW
   cd ~/Documents/YIELDFLOW && sudo ./deploy/setup-local-ai.sh
   ```
   On Fedora this turns on the free RPM Fusion repositories and installs the NVIDIA driver before Ollama. If Secure Boot is on, it stops and shows three short steps to let the driver load, then you run it again (or add `--skip-nvidia`; YieldFlow works without the graphics card). Restart when it says so.
5. Then: `./deploy/install-laptop.sh`, then `yieldflow start`. The AI model downloads again by itself (a few GB).
6. Node.js for the store tools: `sudo dnf install nodejs npm`.
