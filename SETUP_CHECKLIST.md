# Your setup checklist

This is everything that needs you. YieldFlow handles the rest. It's all free. Never paste passwords or keys into GitHub or chat.

## To start selling (about 30 minutes, done once)

1. **Payhip.** Sign in to Payhip and stay on the **Free Forever** plan. Don't start a paid trial. In **Settings → Payment**, connect your PayPal Business account. Don't connect Stripe.
2. **Install YieldFlow on your laptop.** Open a terminal and paste:
   ```bash
   git clone https://github.com/roymnel-rgb/yieldflow.git ~/Documents/YIELDFLOW
   cd ~/Documents/YIELDFLOW && ./deploy/install-laptop.sh
   ```
   This installs YieldFlow, downloads the free AI model, and sets YieldFlow to run by itself whenever the laptop is on. (Done on your laptop on 2026-12-16.)
2b. **Tidy up the local AI, once (about 10 minutes, needs your password).** Your laptop has two copies of Ollama, the free program that runs the AI. They fight over the same connection, so one of them has crashed and restarted thousands of times. This command keeps your downloaded AI models, switches to the official version, makes it start every time the laptop boots, keeps it private to your laptop and turns on your NVIDIA graphics card. Open a terminal and paste:
   ```bash
   cd ~/Documents/YIELDFLOW && sudo ./deploy/setup-local-ai.sh
   ```
   Type your laptop password when asked. When it finishes, **restart the laptop** (needed for the graphics card), then type `yieldflow llm-check`. It should say the model is installed and show a test answer. If the graphics driver ever causes display problems, open Zorin's **Additional Drivers** app and switch back to the "nouveau" driver; YieldFlow works without the graphics card, just a little slower.
   If you'd rather not touch the graphics driver, use `sudo ./deploy/setup-local-ai.sh --skip-nvidia` instead. YieldFlow already works today without this step.
3. **Prices are automatic.** YieldFlow prices each product just below comparable products when it knows their prices. It never goes under $2.99 or over $9.99. When it doesn't know them, it uses $3.99. You can always change a price with `yieldflow reprice <product> 4.49`.
4. **Check taxes once with an accountant.** Payhip collects and pays **EU and UK VAT** for you. Any other sales tax is yours to handle, such as US state sales tax or Canadian or Australian GST, and so is income tax on your profits. Please confirm what applies to you before your first sale.

## Every week (about 2 minutes per product)

5. YieldFlow researches demand, prefers topics that sell all year round, creates up to **3 products a week**, checks them, and puts each one in `~/yieldflow-data/listing-queue/`. Type `yieldflow status` to see what's ready.
6. For each product, open its `PUBLISH-ON-PAYHIP.md` and follow the steps. You'll upload 2 files, paste the title and description, set the price and add the cover image. Then type the line it gives you, which tells YieldFlow the product is live:
   ```bash
   yieldflow mark-published <product> https://payhip.com/b/XXXX
   ```
   Payhip can't accept products automatically, so this is the one manual step.
   - Optional, about 30 seconds: the instructions include links to similar products on Etsy and Gumroad. If you see 3 or more comparable prices, type them in (for example `yieldflow comps <product> 4.99 3.50 6.00`). YieldFlow will price yours just below them. This is the only way it can learn competitor prices without breaking those sites' rules.

## Optional, whenever you like

7. **Your own website** (`yourname.pages.dev`). You don't need it to sell, because Payhip gives you a store page. If you want one, create a free Cloudflare account without adding a card. Then tell me, and I'll walk you through the 2-minute token step.

## Controls

- `yieldflow pause` stops new work. Customers can still buy and download.
- `yieldflow resume` starts it again.
- Switching the laptop off is always safe. Unfinished work continues next time.
