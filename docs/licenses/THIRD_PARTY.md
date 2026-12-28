# Third-party components and licences

Every input that ends up in a product, or that the product pipeline depends on, is listed here with its licence. Commercial use must be permitted.

|Component | Used for | Licence | Commercial use |
|---|---|---|---|
|reportlab | PDF rendering | BSD | Yes |
|Pillow | Cover and promo images | MIT-CMU (HPND) | Yes |
|python-docx (+ lxml) | Editable Word (DOCX) products | MIT (python-docx), BSD (lxml) | Yes |
|openpyxl | Excel (XLSX) tracker products | MIT | Yes |
|Helvetica (PDF standard 14 font) | Product PDFs (not embedded) | Built into PDF readers | Yes |
|Bitstream Vera Sans (comes with reportlab) | Write-in planners and book covers, embedded in the PDF as Amazon asks | Bitstream Vera licence: free to use and to sell as part of something larger, not to sell by itself. Read on 2026-12-28 in the licence file that comes with reportlab (`fonts/bitstream-vera-license.txt`) | Yes |
|DejaVu Sans (system font, if installed) | Cover and promo images | Bitstream Vera / DejaVu licence | Yes |
|Ollama | Local model runtime | MIT | Yes |
|Qwen3.5-4B (default model since 2026-12-16, `qwen3.5:4b`) | Product text and analysis | Apache 2.0 (licence file served by Ollama `/api/show`, and Qwen3.5 Hugging Face model cards, checked 2026-12-16) | Yes |
|Gemma 4 E4B (documented alternative, `gemma4:e4b`) | Product text | Apache 2.0 (Google, from Gemma 4 onward; earlier Gemma versions use different terms) | Yes |
|Qwen2.5-7B-Instruct (previous default, still installed) | Product text | Apache 2.0 | Yes |
|Payhip `payhip.js` embed | Buy buttons on storefront | Payhip terms of service | Official integration |
|wrangler | Deploying the storefront and store to Cloudflare Pages; local runtime for tests | MIT / Apache 2.0 | Yes |
|Playwright (Python) + Chromium | Browser engine and Payhip upload helper on the owner's laptop | Apache 2.0 (Playwright), BSD-style (Chromium) | Yes |
|PayPal JavaScript SDK (loaded from paypal.com) | PayPal checkout buttons on the storefront | PayPal developer and user agreements | Official integration |
|PayPal REST APIs (Orders v2, Webhooks v1) | Server-side payment capture and webhook verification | PayPal developer agreement | Official integration |
|Gumroad API (api.gumroad.com) | Creating, publishing and changing the owner's own products, and reading their sales | Gumroad terms of service | Official API |
|Bluesky AT Protocol API (bsky.social) | Free promotional posts from the owner's labelled bot account | Bluesky terms of service and community guidelines | Official API |
|Cloudflare Pages, D1, Workers KV (free plan) | Hosting the store, database and product files | Cloudflare terms (free plan, no card) | Yes |

If you change the default model, record its licence here first. Some models (e.g. Qwen2.5-3B, -72B, Gemma 1-3, Llama) use licences with extra conditions. Never pick an Ollama `-cloud` model: YieldFlow refuses them.

## Data sources

| Source | Used for | Terms |
|---|---|---|
| Wikimedia Pageviews API | Demand research (page view counts only) | Data CC0 1.0. Requests follow the Wikimedia API access policy (identifying User-Agent, sequential requests). |
| MediaWiki Action API (en.wikipedia.org) | Related titles and categories only, no article text | API etiquette followed. Titles and categories are facts, and no CC BY-SA text is reused. |
| Open Library Search API | Count of matching books | Low volume, identifying User-Agent, as its usage guidelines ask. |
| Hacker News Search API (Algolia) | Count of matching story titles | Public API, low volume. |
| Gumroad catalogue search | 16 dated searches of what similar products cost (title, asking price, link), in `src/yieldflow/research/observations.toml` | Made on 2026-12-28 during development through Gumroad's official connector (gumroad.com/mcp). Titles and prices are facts; no descriptions or pictures are copied. The running app doesn't search Gumroad. |
| The owner's own sales reports (Amazon KDP, Google Play Books, Payhip, Gumroad) | Sales, fees and refunds | The owner's own data, downloaded by the owner. Buyers' names and e-mail addresses are not kept. |
| Google Trends "Trending now" RSS (trends.google.com/trending/rss) | Trending search terms and Google's traffic buckets, for idea discovery and a "trending now" note | Google's own export option. Google allows use of Trends information subject to the Google Terms of Service, with the citation "Data source: Google Trends" (support.google.com/trends/answer/4365538), which every stored item carries. robots.txt does not disallow the feed. One request per research run. News headlines in the feed are not stored or reused. |
