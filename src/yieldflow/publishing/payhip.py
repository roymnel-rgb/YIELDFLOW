"""Payhip publishing via a manual listing-preparation queue.

Payhip's public API (checked 2026-12-28) only covers coupons and licence keys,
so products cannot be created by software. Instead, every QA-passed product
gets a self-contained folder with the files, images and copy-paste text for a
manual upload of about 2 minutes, helped by the Control Center's copy buttons
or ``yieldflow paste``. The browser helper (payhip_browser.py) is switched off,
because Payhip's security check blocks it and YieldFlow doesn't disguise itself.
"""
from __future__ import annotations

import json
import re
import shutil
import urllib.parse
from pathlib import Path

from .discovery import AI_NOTE

PAYHIP_URL_RE = re.compile(r"^https://payhip\.com/b/([A-Za-z0-9]{3,12})/?$")



class PayhipManualPublisher:
    name = "payhip-manual"

    def __init__(self, store_name: str, currency: str):
        self.store_name = store_name
        self.currency = currency

    def parse_product_url(self, url: str) -> str:
        m = PAYHIP_URL_RE.match(url.strip())
        if not m:
            raise ValueError("expected a Payhip product link like https://payhip.com/b/AbC1")
        return m.group(1)

    def prepare(self, product: dict, files: dict, out_root: Path, listing: dict | None = None, extras=None) -> Path:
        """Build the product's listing-queue folder, then swap it in whole.

        ``listing`` is what the catalogue says to tell Payhip (title,
        description, tags); ``extras(folder)`` adds the book packages."""
        content = product["content"]
        pid = product["id"]
        final = out_root / pid
        tmp = out_root / f".{pid}.tmp"
        if tmp.exists():
            shutil.rmtree(tmp)
        (tmp / "upload-these-files").mkdir(parents=True)
        (tmp / "images").mkdir()
        for key in ("pdf_letter", "pdf_a4", "planner_letter", "planner_a4", "zip"):
            if key in files and Path(files[key]).is_file():
                shutil.copy2(files[key], tmp / "upload-these-files" / Path(files[key]).name)
        shutil.copy2(files["cover"], tmp / "images" / "cover-1600x1200.png")
        more = [f"images/{Path(files[k]).name}" for k in ("inside_1", "inside_2") if k in files and Path(files[k]).is_file()]
        for k, name in zip(("inside_1", "inside_2"), more):
            shutil.copy2(files[k], tmp / name)
        shutil.copy2(files["square"], tmp / "images" / "promo-square-1080.png")
        shutil.copy2(files["pin"], tmp / "images" / "promo-pin-1000x1500.png")

        own = content["listing"]
        listing = listing or {"title": content["title"], "tags": own["tags"], "category": "", "description": (
            own["description"].strip() + "\n\nWhat's inside:\n" + "\n".join(f"- {b}" for b in own["bullet_points"])
            + "\n\nFormat: printable PDF in US Letter and A4 sizes. Instant download after purchase.\n\n" + AI_NOTE)}
        data = {
            "product_id": pid,
            "platform": "payhip",
            "title": listing["title"],
            "product_title": content["title"],
            "price": product["price"],
            "currency": self.currency,
            "price_source": product["price_source"],
            "estimated_payout_per_sale": product.get("net_estimate"),
            "competitor_search": self._search_links(content),
            "description": listing["description"],
            "tags": listing["tags"],
            "category": listing.get("category", ""),
            "files": sorted(p.name for p in (tmp / "upload-these-files").iterdir()),
            "cover_image": "images/cover-1600x1200.png",
            "more_images": more,
            "promo": content["promo"],
            "evidence": product["brief"]["evidence"],
        }
        (tmp / "listing.json").write_text(json.dumps(data, indent=2))
        (tmp / "PUBLISH-ON-PAYHIP.md").write_text(self._instructions(data))
        if extras:
            extras(tmp)
        if final.exists():
            shutil.rmtree(final)
        tmp.rename(final)
        return final

    @staticmethod
    def _search_links(content: dict) -> dict:
        q = " ".join(content["listing"]["tags"][:2]) + " printable checklist"
        enc = urllib.parse.quote_plus(q)
        return {
            "query": q,
            "etsy": f"https://www.etsy.com/search?q={enc}",
            "gumroad": f"https://gumroad.com/discover?query={enc}",
        }

    def _instructions(self, d: dict) -> str:
        tags = ", ".join(d["tags"])
        payout = f"\n   Estimated payout per sale after Payhip and PayPal fees: about {d['estimated_payout_per_sale']:.2f} {d['currency']}." if d.get("estimated_payout_per_sale") else ""
        cs = d["competitor_search"]
        files = "\n".join(f"   - `upload-these-files/{f}`" for f in d["files"])
        more = "".join(f", then `{x}`" for x in d["more_images"]) + (", so shoppers can see real pages" if d["more_images"] else "")
        return f"""# Publish "{d['title']}" on Payhip

1. Payhip dashboard → **Products → Add new product → Digital product**.
2. **Upload files:**
{files}
3. **Title:** copy from below.
4. **Price:** {d['price']:.2f} {d['currency']}  _(how it was set: {d['price_source']})_{payout}
5. **Description:** copy from below.
6. **Product image:** `{d['cover_image']}`{more}
7. **Category & Tags** tab: pick the category closest to "{d['category'] or 'home and lifestyle'}" and add these tags: {tags}.
   Shoppers in Payhip's marketplace find products this way, and it can't be listed there without them.
8. Click **Add product**, then copy the product link (looks like `https://payhip.com/b/AbC1`).
9. Tell YieldFlow it is live:

   ```
   yieldflow mark-published {d['product_id']} https://payhip.com/b/XXXX
   ```

   The storefront will list it with a Payhip buy button on the next run.

### Optional: let YieldFlow undercut the competition (about 30 seconds, before step 4)

Look at similar digital checklists: [Etsy]({cs['etsy']}) · [Gumroad]({cs['gumroad']}).
If you see 3 or more comparable products, type their prices and YieldFlow
will price this one just below the cheaper end of the market (never under
the minimum in config.toml) and refresh this folder:

```
yieldflow comps {d['product_id']} 4.99 3.50 6.00
```

---

## Title

{d['title']}

## Description

{d['description']}

## Promo text (used later by the marketing module)

- Short post: {d['promo']['short_post']}
- Pin title: {d['promo']['pin_title']}
- Pin description: {d['promo']['pin_description']}
"""
