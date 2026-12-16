# Owner setup checklist

Everything that needs Roy is in this one list. Nothing here costs money. **Never** paste passwords, API tokens or your PayPal login into GitHub, chat or any file inside the repository. Secrets go only in `~/yieldflow-data/secrets.toml` on the laptop.

## A. Needed now (to make the first products and list them)

1. **Payhip (Free Forever plan, no card needed)**
   - [ ] Create or sign in to your Payhip account and stay on the **Free Forever** plan. Do not start a trial of a paid plan.
   - [ ] Go to **Settings → Payment** and connect your existing **PayPal Business** account.
   - [ ] Go to **Settings → Taxes** and leave **EU VAT** and **UK VAT** handling switched on. These are the defaults.
   - [ ] Set the store currency. This should match `currency` in `~/yieldflow-data/config.toml`, which is USD by default.

2. **Local AI (Ollama, free)**
   - [ ] If Ollama isn't installed yet, install it by following the official instructions at ollama.com. You already have a `~/.ollama` folder, so it may already be installed.
   - [ ] Run `ollama pull qwen2.5:7b-instruct`. This is about a 4.7 GB download.
   - [ ] Run `nvidia-smi` and note the GPU model and memory. That tells us whether larger models are practical.

3. **Install YieldFlow on the laptop**
   ```bash
   git clone https://github.com/roymnel-rgb/yieldflow.git ~/Documents/YIELDFLOW
   cd ~/Documents/YIELDFLOW && ./deploy/install-laptop.sh
   yieldflow status
   ```
   The installer sets up a systemd timer. It runs YieldFlow about 3 minutes after you log in and then every 30 minutes. If the laptop is switched off mid-run, unfinished work resumes on the next start.

4. **First briefs (real evidence only)**
   - [ ] Copy `examples/briefs/example-brief.toml` into `~/yieldflow-data/briefs/`, one file per product idea.
   - [ ] Replace every `REPLACE` with real observations and say where you saw them. YieldFlow rejects briefs with no evidence and briefs that still contain `REPLACE`. Automated research is planned for roadmap Phase 4. Until it lands, briefs are the input.
   - [ ] Optional: set `default_price` in `config.toml` if you want one price for briefs that don't give one.

5. **Publishing each product (about 2 minutes per product)**
   - [ ] Open `~/yieldflow-data/listing-queue/<product>/PUBLISH-ON-PAYHIP.md` and follow the steps.
   - [ ] Run `yieldflow mark-published <product> https://payhip.com/b/XXXX`.

## B. Needed for the free website (`<name>.pages.dev`)

6. **Cloudflare (free plan, no card)**
   - [ ] Create a free Cloudflare account. Do not add a payment method.
   - [ ] Create a Pages project. For example, in a terminal: `npx wrangler login`, then `npx wrangler pages project create <name>`.
   - [ ] Create an API token with the **Cloudflare Pages: Edit** permission only. Note your Account ID.
   - [ ] Put them in `~/yieldflow-data/secrets.toml`:
     ```toml
     [cloudflare]
     api_token = "..."
     account_id = "..."
     ```
   - [ ] Set `pages_project = "<name>"` in `~/yieldflow-data/config.toml`.
   - [ ] Install Node.js if `npx` isn't available. You have nvm, so `nvm install --lts` works.

## C. Tax: settle before switching on live sales

7. - [ ] Payhip **collects and remits EU and UK digital VAT** for you, which is the default.
   - [ ] Payhip **does not remit** any other tax. That covers US state sales tax, Australian or NZ GST, Canadian GST/HST and others. It can only add rates you set yourself, and you would then file and pay them. Whether you owe these depends on where you live and on sales thresholds in each place.
   - [ ] Income tax on your profits is always yours.
   - [ ] Ask an accountant or your tax authority which of these apply to you before the first live sale. YieldFlow will not run its own tax compliance.

## D. Later phases (no action yet)

8. **Sales monitoring (Phase 3):** a Payhip API key from **Settings → Developer**, stored in `secrets.toml`, so sale and refund webhooks can be recorded.
9. **Marketing (Phase 5):** a Bluesky account with an app password, and a Pinterest business account plus a developer app. Pinterest requires a demo video and a privacy policy page before pins become public.
