"""Static storefront for Cloudflare Pages (free plan, commercial use allowed).

Only products the owner has marked as published on Payhip appear. Checkout and
file delivery happen on Payhip through its official embed button, so buyers can
purchase and download while the laptop is off.
"""
from __future__ import annotations

import json
import shutil
from html import escape
from pathlib import Path

PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<meta name="description" content="{meta}">
<script type="text/javascript" src="https://payhip.com/payhip.js"></script>
<link rel="stylesheet" href="{root}style.css">
</head><body>
<header><a class="brand" href="{root}index.html">{store}</a></header>
<main>{body}</main>
<footer>
<p>Checkout, payment and instant download are handled securely by Payhip. Payments accepted via PayPal.</p>
<p>Products are drafted with the help of a locally run AI model, then checked and formatted before publishing.</p>
</footer>
</body></html>
"""

CSS = """
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:#1f2a2d;background:#fafbfb;line-height:1.55}
header{padding:18px 24px;border-bottom:1px solid #e3e8e9;background:#fff}.brand{font-weight:700;color:#2F5D62;text-decoration:none;font-size:1.2rem}
main{max-width:1040px;margin:0 auto;padding:28px 20px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:22px}
.card{background:#fff;border:1px solid #e3e8e9;border-radius:12px;overflow:hidden;text-decoration:none;color:inherit}.card img{width:100%;display:block}
.card div{padding:14px 16px}.price{font-weight:700;color:#2F5D62}.product img{max-width:100%;border-radius:12px;border:1px solid #e3e8e9}
.buy{display:inline-block;margin:18px 0;padding:12px 22px;background:#2F5D62;color:#fff;border-radius:8px;text-decoration:none;font-weight:600}
footer{max-width:1040px;margin:40px auto;padding:0 20px;color:#5E6B70;font-size:.9rem}
.empty{color:#5E6B70}
"""


def build(products: list[dict], site_dir: Path, store_name: str, currency: str) -> Path:
    tmp = site_dir.with_name(site_dir.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    (tmp / "p").mkdir(parents=True)
    (tmp / "img").mkdir()
    (tmp / "style.css").write_text(CSS)

    cards = []
    for p in products:
        c = p["content"]
        pid = p["id"]
        img_name = f"{pid}.png"
        shutil.copy2(p["cover_path"], tmp / "img" / img_name)
        price = f"{p['price']:.2f} {currency}"
        bullets = "".join(f"<li>{escape(b)}</li>" for b in c["listing"]["bullet_points"])
        desc = "".join(f"<p>{escape(par)}</p>" for par in c["listing"]["description"].split("\n") if par.strip())
        key = escape(p["payhip_key"])
        body = f"""<article class="product">
<h1>{escape(c['title'])}</h1><p>{escape(c['subtitle'])}</p>
<img src="../img/{img_name}" alt="{escape(c['title'])} cover">
<p class="price">{price}</p>
<a href="https://payhip.com/b/{key}" class="payhip-buy-button buy" data-theme="none" data-product="{key}">Buy now</a>
{desc}<h2>What's inside</h2><ul>{bullets}</ul>
<p>Format: printable PDF, US Letter and A4.</p></article>"""
        (tmp / "p" / f"{pid}.html").write_text(
            PAGE.format(title=escape(c["title"]), meta=escape(c["subtitle"]), root="../", store=escape(store_name), body=body)
        )
        cards.append(
            f'<a class="card" href="p/{pid}.html"><img src="img/{img_name}" alt=""><div>'
            f"<strong>{escape(c['title'])}</strong><br><span class=\"price\">{price}</span></div></a>"
        )

    grid = f'<div class="grid">{"".join(cards)}</div>' if cards else '<p class="empty">New products are on the way.</p>'
    (tmp / "index.html").write_text(
        PAGE.format(title=escape(store_name), meta=escape(f"Printable checklists from {store_name}"), root="", store=escape(store_name), body=f"<h1>{escape(store_name)}</h1>{grid}")
    )
    (tmp / "products.json").write_text(json.dumps([{"id": p["id"], "payhip_key": p["payhip_key"]} for p in products], indent=2))
    if site_dir.exists():
        shutil.rmtree(site_dir)
    tmp.rename(site_dir)
    return site_dir
