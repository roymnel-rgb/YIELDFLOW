"""Static storefront for Cloudflare Pages (free plan, commercial use allowed).

A product appears once it is published to YieldFlow's own store (PayPal
checkout and instant download by the store worker) and/or on Payhip (official
embed button). Both run on always-on hosting, so buyers can purchase and
download while the laptop is off.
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
{head}<link rel="stylesheet" href="{root}style.css">
</head><body>
{banner}<header><a class="brand" href="{root}index.html">{store}</a></header>
<main>{body}</main>
<footer>
<p>Payments are processed securely by PayPal; we never see your card or bank details. Your download link appears straight after payment. Lost it? <a href="{root}recover.html">Get your download again</a>.</p>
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
.banner{background:#fff4d6;border-bottom:1px solid #e8d48a;padding:10px 24px;font-weight:600}
#paypal-buttons{max-width:360px;margin:18px 0}.msg{padding:12px 16px;border-radius:8px;background:#eef5f5;margin:12px 0}
.alt{font-size:.92rem;color:#5E6B70}form.recover label{display:block;margin:10px 0}form.recover input{padding:8px;width:100%;max-width:360px}
"""

STORE_JS = """
(function () {
  var box = document.getElementById("paypal-buttons");
  if (!box || !window.paypal) return;
  var pid = box.getAttribute("data-product");
  var msg = document.getElementById("buy-msg");
  var claims = {};
  function show(html) { msg.innerHTML = html; msg.hidden = false; }
  fetch("/api/products/" + pid).then(function (r) { return r.ok ? r.json() : null; }).then(function (p) {
    if (p) { var el = document.getElementById("price"); if (el) el.textContent = p.price + " " + p.currency; }
  }).catch(function () {});
  paypal.Buttons({
    style: { layout: "vertical", label: "buynow" },
    createOrder: function () {
      return fetch("/api/orders", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ product_id: pid }) })
        .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || "Could not start checkout"); claims[j.id] = j.claim; return j.id; }); });
    },
    onApprove: function (data, actions) {
      return fetch("/api/orders/" + encodeURIComponent(data.orderID) + "/capture", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ claim: claims[data.orderID] }) })
        .then(function (r) { return r.json().then(function (j) {
          if (j.download_url) { show('Payment complete. <a href="' + j.download_url + '"><strong>Download your files</strong></a>. Your PayPal order ID is ' + data.orderID + "; keep it to download again later."); window.location.href = j.download_url; return; }
          if (j.restart) return actions.restart();
          if (j.region && j.payhip_url) { show(j.error + ' <a href="' + j.payhip_url + '">Continue on Payhip</a>.'); return; }
          show(j.message || j.error || "Something went wrong.");
        }); });
    },
    onError: function () { show("PayPal checkout could not be completed. You have not been charged. Please try again."); }
  }).render("#paypal-buttons");
})();
"""

RECOVER_JS = """
(function () {
  var f = document.getElementById("recover"); var out = document.getElementById("recover-msg");
  f.addEventListener("submit", function (e) {
    e.preventDefault();
    fetch("/api/recover", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ order_id: f.order_id.value, email: f.email.value }) })
      .then(function (r) { return r.json(); }).then(function (j) {
        out.hidden = false;
        if (j.download_url) { out.innerHTML = '<a href="' + j.download_url + '"><strong>Download your files</strong></a>'; }
        else { out.textContent = j.error || "Not found."; }
      });
  });
})();
"""


def _paypal_head(payments: dict | None, currency: str, root: str) -> str:
    if not payments or not payments.get("client_id"):
        return ""
    cid = escape(payments["client_id"])
    return (
        f'<script src="https://www.paypal.com/sdk/js?client-id={cid}&currency={escape(currency)}&intent=capture&components=buttons"></script>\n'
        f'<script defer src="{root}store.js"></script>\n'
    )


def _banner(payments: dict | None) -> str:
    if payments and payments.get("client_id") and payments.get("env") != "live":
        return '<div class="banner">Test store: payments use the PayPal sandbox, so nothing here is really sold.</div>'
    return ""


def _seo_head(site_url: str, pid: str, c: dict, price: float, currency: str, img_name: str) -> str:
    """Open Graph tags (link previews) and schema.org Product data (search
    results). Only real values: title, description, current price."""
    if not site_url:
        return ""
    page = f"{site_url}/p/{pid}.html"
    img = f"{site_url}/img/{img_name}"
    ld = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": c["title"],
        "description": c["subtitle"],
        "image": img,
        "url": page,
        "offers": {"@type": "Offer", "price": f"{price:.2f}", "priceCurrency": currency, "availability": "https://schema.org/InStock", "url": page},
    }
    ld_json = json.dumps(ld).replace("</", "<\\/")  # cannot close the script tag
    return (
        f'<link rel="canonical" href="{escape(page)}">\n'
        f'<meta property="og:type" content="product"><meta property="og:title" content="{escape(c["title"])}">\n'
        f'<meta property="og:description" content="{escape(c["subtitle"])}"><meta property="og:image" content="{escape(img)}">\n'
        f'<meta property="og:url" content="{escape(page)}"><meta name="twitter:card" content="summary_large_image">\n'
        f'<script type="application/ld+json">{ld_json}</script>\n'
    )


def build(products: list[dict], site_dir: Path, store_name: str, currency: str, payments: dict | None = None, site_url: str = "",
          pins: list[tuple[str, Path]] | None = None, covers: list[tuple[str, Path]] | None = None) -> Path:
    """payments: {"client_id": public PayPal client id, "env": "sandbox"|"live"} once the store is set up.
    site_url: the public address (https://<project>.pages.dev) for link previews and the sitemap.
    pins: (file name, picture) of pins waiting to be posted, so Pinterest can fetch them (marketing/pins.py).
    covers: (file name, picture) of products approved for Gumroad, which fetches covers from a web address."""
    tmp = site_dir.with_name(site_dir.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    (tmp / "p").mkdir(parents=True)
    (tmp / "img").mkdir()
    (tmp / "style.css").write_text(CSS)
    for name, src in covers or []:
        shutil.copy2(src, tmp / "img" / name)
    if pins:
        (tmp / "pins").mkdir()
        for name, src in pins:
            shutil.copy2(src, tmp / "pins" / name)
    banner = _banner(payments)
    payhip_head = '<script type="text/javascript" src="https://payhip.com/payhip.js"></script>\n'

    cards = []
    for p in products:
        c = p["content"]
        pid = p["id"]
        img_name = f"{pid}.png"
        shutil.copy2(p["cover_path"], tmp / "img" / img_name)
        price = f"{p['price']:.2f} {currency}"
        bullets = "".join(f"<li>{escape(b)}</li>" for b in c["listing"]["bullet_points"])
        desc = "".join(f"<p>{escape(par)}</p>" for par in c["listing"]["description"].split("\n") if par.strip())
        own = bool(p.get("store")) and bool(payments and payments.get("client_id"))
        key = escape(p["payhip_key"]) if p.get("payhip_key") else ""
        head = (_paypal_head(payments, currency, "../") if own else "") + (payhip_head if key else "") + _seo_head(site_url, pid, c, p["price"], currency, img_name)
        buy = ""
        if own:
            buy += f'<div id="paypal-buttons" data-product="{escape(pid)}"></div><div id="buy-msg" class="msg" hidden></div>'
            if key:
                buy += f'<p class="alt">Prefer Payhip? <a href="https://payhip.com/b/{key}">Buy on Payhip</a> (buyers in the EU and UK are sent there automatically).</p>'
        elif key:
            buy = f'<a href="https://payhip.com/b/{key}" class="payhip-buy-button buy" data-theme="none" data-product="{key}">Buy now</a>'
        body = f"""<article class="product">
<h1>{escape(c['title'])}</h1><p>{escape(c['subtitle'])}</p>
<img src="../img/{img_name}" alt="{escape(c['title'])} cover">
<p class="price" id="price">{price}</p>
{buy}
{desc}<h2>What's inside</h2><ul>{bullets}</ul>
<p>Format: printable PDF (US Letter and A4) plus an editable Word, Excel and CSV bundle. Instant download after payment.</p></article>"""
        (tmp / "p" / f"{pid}.html").write_text(
            PAGE.format(title=escape(c["title"]), meta=escape(c["subtitle"]), root="../", store=escape(store_name), body=body, head=head, banner=banner)
        )
        cards.append(
            f'<a class="card" href="p/{pid}.html"><img src="img/{img_name}" alt=""><div>'
            f"<strong>{escape(c['title'])}</strong><br><span class=\"price\">{price}</span></div></a>"
        )

    grid = f'<div class="grid">{"".join(cards)}</div>' if cards else '<p class="empty">New products are on the way.</p>'
    (tmp / "index.html").write_text(
        PAGE.format(title=escape(store_name), meta=escape(f"Printable checklists from {store_name}"), root="", store=escape(store_name),
                    body=f"<h1>{escape(store_name)}</h1>{grid}", head="", banner=banner)
    )
    recover = """<h1>Get your download again</h1>
<p>Enter the PayPal order ID from your PayPal receipt and the email address of your PayPal account.</p>
<form id="recover" class="recover"><label>PayPal order ID<br><input name="order_id" required autocomplete="off"></label>
<label>PayPal email<br><input name="email" type="email" required></label><button class="buy" type="submit">Get my download</button></form>
<div id="recover-msg" class="msg" hidden></div><p class="alt">Bought on Payhip? Use the link in your Payhip receipt email.</p>"""
    (tmp / "recover.html").write_text(
        PAGE.format(title="Get your download again", meta="Download recovery", root="", store=escape(store_name), body=recover,
                    head='<meta name="robots" content="noindex"><script defer src="recover.js"></script>\n', banner=banner)
    )
    test_store = bool(banner)
    if site_url:
        if test_store:
            (tmp / "robots.txt").write_text(
                "User-agent: *\nDisallow: /\n"
                # Pin pictures link to a real listing elsewhere, so Pinterest may fetch those, and only those.
                + ("\nUser-agent: Pinterestbot\nAllow: /pins/\nDisallow: /\n" if pins else ""))
        else:
            urls = [f"{site_url}/"] + [f"{site_url}/p/{p['id']}.html" for p in products]
            (tmp / "sitemap.xml").write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                + "".join(f"  <url><loc>{escape(u)}</loc></url>\n" for u in urls)
                + "</urlset>\n"
            )
            (tmp / "robots.txt").write_text(f"User-agent: *\nAllow: /\nDisallow: /d/\nDisallow: /api/\nSitemap: {site_url}/sitemap.xml\n")
    (tmp / "store.js").write_text(STORE_JS)
    (tmp / "recover.js").write_text(RECOVER_JS)
    (tmp / "products.json").write_text(json.dumps([{"id": p["id"], "payhip_key": p.get("payhip_key"), "store": bool(p.get("store"))} for p in products], indent=2))
    if site_dir.exists():
        shutil.rmtree(site_dir)
    tmp.rename(site_dir)
    return site_dir
