"""Payhip publishing via a manual listing-preparation queue.

Payhip's public API (checked 2026-12-16) only covers coupons and licence keys,
so products cannot be created programmatically. Instead, every QA-passed
product gets a self-contained folder with the files, images and copy-paste
text needed for a ~2 minute manual publish. YieldFlow never automates the
Payhip dashboard with a headless browser or session cookies.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

PAYHIP_URL_RE = re.compile(r"^https://payhip\.com/b/([A-Za-z0-9]{3,12})/?$")

AI_NOTE = "Content drafted with the help of a locally run AI model, then checked and formatted by YieldFlow."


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

    def prepare(self, product: dict, files: dict, out_root: Path) -> Path:
        content = product["content"]
        pid = product["id"]
        final = out_root / pid
        tmp = out_root / f".{pid}.tmp"
        if tmp.exists():
            shutil.rmtree(tmp)
        (tmp / "upload-these-files").mkdir(parents=True)
        (tmp / "images").mkdir()
        for key in ("pdf_letter", "pdf_a4"):
            shutil.copy2(files[key], tmp / "upload-these-files" / Path(files[key]).name)
        shutil.copy2(files["cover"], tmp / "images" / "cover-1600x1200.png")
        shutil.copy2(files["square"], tmp / "images" / "promo-square-1080.png")
        shutil.copy2(files["pin"], tmp / "images" / "promo-pin-1000x1500.png")

        listing = content["listing"]
        description = listing["description"].strip() + "\n\nWhat's inside:\n" + "\n".join(
            f"- {b}" for b in listing["bullet_points"]
        ) + "\n\nFormat: printable PDF in US Letter and A4 sizes. Instant download after purchase.\n\n" + AI_NOTE
        data = {
            "product_id": pid,
            "platform": "payhip",
            "title": content["title"],
            "price": product["price"],
            "currency": self.currency,
            "price_source": product["price_source"],
            "description": description,
            "tags": listing["tags"],
            "files": sorted(p.name for p in (tmp / "upload-these-files").iterdir()),
            "cover_image": "images/cover-1600x1200.png",
            "promo": content["promo"],
            "evidence": product["brief"]["evidence"],
        }
        (tmp / "listing.json").write_text(json.dumps(data, indent=2))
        (tmp / "PUBLISH-ON-PAYHIP.md").write_text(self._instructions(data))
        if final.exists():
            shutil.rmtree(final)
        tmp.rename(final)
        return final

    def _instructions(self, d: dict) -> str:
        tags = ", ".join(d["tags"])
        files = "\n".join(f"   - `upload-these-files/{f}`" for f in d["files"])
        return f"""# Publish "{d['title']}" on Payhip

1. Payhip dashboard → **Products → Add new product → Digital product**.
2. **Upload files:**
{files}
3. **Title:** copy from below.
4. **Price:** {d['price']:.2f} {d['currency']}  _(source: {d['price_source']})_
5. **Description:** copy from below.
6. **Product image:** `{d['cover_image']}`
7. **Tags / search keywords** (if shown): {tags}
8. Click **Add product**, then copy the product link (looks like `https://payhip.com/b/AbC1`).
9. Tell YieldFlow it is live:

   ```
   yieldflow mark-published {d['product_id']} https://payhip.com/b/XXXX
   ```

   The storefront will list it with a Payhip buy button on the next run.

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
