# Your setup checklist

This is everything that needs you. YieldFlow handles the rest. It's all free. Never paste passwords or keys into GitHub or chat.

## To start selling (about 30 minutes, done once)

1. **Payhip.** Sign in to Payhip and stay on the **Free Forever** plan. Don't start a paid trial. In **Settings → Payment**, connect your PayPal Business account. Don't connect Stripe.
2. **Install YieldFlow on your laptop.** Open a terminal and paste:
   ```bash
   git clone https://github.com/roymnel-rgb/yieldflow.git ~/Documents/YIELDFLOW
   cd ~/Documents/YIELDFLOW && ./deploy/install-laptop.sh
   ```
   This installs YieldFlow, downloads the free AI model, and sets YieldFlow to run by itself whenever the laptop is on. If it says Ollama is missing, install Ollama from ollama.com first and run the command again.
3. **Choose your default price.** This is a business decision only you can make. Low-priced printables often sell for a few dollars. Type, for example:
   ```bash
   yieldflow set-price 4.99
   ```
4. **Check taxes once with an accountant.** Payhip collects and pays **EU and UK VAT** for you. Any other sales tax is yours to handle, such as US state sales tax or Canadian or Australian GST, and so is income tax on your profits. Please confirm what applies to you before your first sale.

## Every week (about 2 minutes per product)

5. YieldFlow researches demand, creates up to **3 products a week**, checks them, and puts each one in `~/yieldflow-data/listing-queue/`. Type `yieldflow status` to see what's ready.
6. For each product, open its `PUBLISH-ON-PAYHIP.md` and follow the steps. You'll upload 2 files, paste the title and description, set the price and add the cover image. Then type the line it gives you, which tells YieldFlow the product is live:
   ```bash
   yieldflow mark-published <product> https://payhip.com/b/XXXX
   ```
   Payhip can't accept products automatically, so this is the one manual step.

## Optional, whenever you like

7. **Your own website** (`yourname.pages.dev`). You don't need it to sell, because Payhip gives you a store page. If you want one, create a free Cloudflare account without adding a card. Then tell me, and I'll walk you through the 2-minute token step.

## Controls

- `yieldflow pause` stops new work. Customers can still buy and download.
- `yieldflow resume` starts it again.
- Switching the laptop off is always safe. Unfinished work continues next time.
