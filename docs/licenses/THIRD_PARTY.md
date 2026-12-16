# Third-party components and licences

Every input that ends up in a product, or that the product pipeline depends on, is listed here with its licence. Commercial use must be permitted.

|Component | Used for | Licence | Commercial use |
|---|---|---|---|
|reportlab | PDF rendering | BSD | Yes |
|Pillow | Cover and promo images | MIT-CMU (HPND) | Yes |
|Helvetica (PDF standard 14 font) | Product PDFs (not embedded) | Built into PDF readers | Yes |
|DejaVu Sans (system font, if installed) | Cover and promo images | Bitstream Vera / DejaVu licence | Yes |
|Ollama | Local model runtime | MIT | Yes |
|Qwen3.5-4B (default model since 2026-12-16, `qwen3.5:4b`) | Product text and analysis | Apache 2.0 (licence file served by Ollama `/api/show`, and Qwen3.5 Hugging Face model cards, checked 2026-12-16) | Yes |
|Gemma 4 E4B (documented alternative, `gemma4:e4b`) | Product text | Apache 2.0 (Google, from Gemma 4 onward; earlier Gemma versions use different terms) | Yes |
|Qwen2.5-7B-Instruct (previous default, still installed) | Product text | Apache 2.0 | Yes |
|Payhip `payhip.js` embed | Buy buttons on storefront | Payhip terms of service | Official integration |
|wrangler | Deploying the storefront to Cloudflare Pages | MIT / Apache 2.0 | Yes |

If you change the default model, record its licence here first. Some models (e.g. Qwen2.5-3B, -72B, Gemma 1-3, Llama) use licences with extra conditions. Never pick an Ollama `-cloud` model: YieldFlow refuses them.

## Data sources

| Source | Used for | Terms |
|---|---|---|
| Wikimedia Pageviews API | Demand research (page view counts only) | Data CC0 1.0. Requests follow the Wikimedia API access policy (identifying User-Agent, sequential requests). |
