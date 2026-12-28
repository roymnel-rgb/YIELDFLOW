"""Step-by-step upload sheets for uploads the owner does by hand.

Ko-fi has no API for adding products *and* forbids automated use of its
website, so YieldFlow must not drive it with a browser (see
docs/MARKETPLACES.md). Gumroad is normally published through its official
API; its sheet is the fallback if the API route fails. For those it does everything except the upload
itself: it writes ``PUBLISH-ON-<NAME>.md`` into the product's listing-queue
folder, next to the files and cover that the Payhip queue already holds, and
the listing waits for the owner with that file's path as its message.

Nothing here opens a website. The owner records the result himself with
``yieldflow listed <product> <marketplace> <link>`` (Ko-fi), or YieldFlow
finds it through an official API (Gumroad, publishing/gumroad.py).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Venue:
    key: str
    name: str
    where: str            # where to start, in the owner's own browser
    steps: tuple          # the marketplace's own field names, in order
    fees: str
    link_re: str          # what a product link on this marketplace looks like
    link_example: str
    finish: str           # how YieldFlow learns the product is live
    why: str = ""         # why this upload is by hand


VENUES = {
    "gumroad": Venue(
        key="gumroad", name="Gumroad",
        where="https://gumroad.com/products/new (Gumroad → Products → New product)",
        steps=(
            "Name: copy the title below. Type: **Digital product**. Price: {price} {currency}. Click **Next: Customize**.",
            "Description: copy the description below.",
            "Cover: upload `{cover}`{more}.",
            "Content: upload every file in `upload-these-files/`:\n{files}",
            "Click **Publish** (top right).",
        ),
        fees="Gumroad keeps 10% + $0.50 per sale plus card processing (sales through Gumroad Discover: 30%). "
             "Gumroad is the merchant of record, so it handles sales tax and VAT.",
        link_re=r"^https://([A-Za-z0-9-]+\.)?gumroad\.com/l/[A-Za-z0-9_-]+/?$",
        link_example="https://yourname.gumroad.com/l/abcde",
        finish="type `yieldflow approve {pid} --marketplace gumroad`. YieldFlow then finds it through Gumroad's official "
               "API by its exact title and records the link; it never creates a second one. Keep the title exactly as written here.",
        why="YieldFlow's automatic Gumroad upload stopped (the reason is in `yieldflow listings`)",
    ),
    "kofi": Venue(
        key="kofi", name="Ko-fi",
        where="https://ko-fi.com/shop/settings (Ko-fi Shop → **Add Product**)",
        steps=(
            "Choose the **digital file** option.",
            "Name: copy the title below.",
            "Description: copy the description below.",
            "Preview images: upload `{cover}`{more}.",
            "Summary: {summary}",
            "Assets: upload every file in `upload-these-files/`:\n{files}",
            "Price: {price} {currency}. Save.",
        ),
        fees="Ko-fi keeps 5% on the free plan; PayPal's own fee comes on top. Money goes straight to your PayPal. "
             "Ko-fi does NOT collect sales tax or VAT for you (see docs/MARKETPLACES.md before selling here).",
        link_re=r"^https://ko-fi\.com/s/[A-Za-z0-9]+/?$",
        link_example="https://ko-fi.com/s/1a2b3c4d5e",
        finish="Copy the item's link (Ko-fi: the item's **Share** link) and run:\n\n"
               "   ```\n   yieldflow listed {pid} kofi <link>\n   ```\n\n"
               "   Ko-fi's terms forbid robots, so YieldFlow never opens Ko-fi to check; your command is the record.",
        why="Ko-fi's terms don't allow robots and it has no way for software to add products",
    ),
}


def venue(key: str) -> Venue:
    return VENUES[key]


def check_link(key: str, url: str) -> str:
    url = url.strip()
    if not re.match(VENUES[key].link_re, url):
        raise ValueError(f"That doesn't look like a {VENUES[key].name} product link (expected something like "
                         f"{VENUES[key].link_example})")
    return url


def sheet_path(cfg, pid: str, key: str) -> Path:
    return cfg.queue_dir / pid / f"PUBLISH-ON-{VENUES[key].name.upper().replace('-', '')}.md"


def write_sheet(cfg, pid: str, key: str, details: dict | None = None) -> Path:
    """Write (or refresh) the upload sheet: files from the product's
    listing.json, wording and price from the catalogue (``details``)."""
    folder = cfg.queue_dir / pid
    data = {**json.loads((folder / "listing.json").read_text()), **(details or {})}
    v = VENUES[key]
    files = "\n".join(f"     - `upload-these-files/{f}`" for f in data["files"])
    summary = data.get("summary") or data["description"].strip().split("\n", 1)[0][:200]
    fmt = {"price": f"{float(data['price']):.2f}", "currency": data.get("currency", "USD"), "cover": data["cover_image"],
           "more": "".join(f", then `{x}`" for x in data.get("more_images", [])), "files": files, "summary": summary, "pid": pid}
    steps = "\n".join(f"{i}. {s.format(**fmt)}" for i, s in enumerate(v.steps, 1))
    finish = v.finish.format(**fmt)
    text = f"""# Put "{data['title']}" on {v.name}

You approved this product for {v.name}, and this upload is yours to do by
hand (about 3 minutes): {v.why}. Everything you need is in this folder.

Start here (in your own browser, signed in as you): {v.where}

{steps}

When it's live: {finish}

Fees: {v.fees}

---

## Title

{data['title']}

## Description

{data['description']}

## Tags

{", ".join(data.get("tags", []))}
"""
    path = sheet_path(cfg, pid, key)
    path.write_text(text)
    return path
