# Browser automation

_Added 2026-12-18 (owner request: "Autonomous Production and Browser Automation"). Code: `src/yieldflow/browser/engine.py`, used by `src/yieldflow/publishing/payhip_browser.py`._

## Claude in Chrome or Playwright?

| | Claude in Chrome | Playwright (chosen) |
|---|---|---|
| Cost | Needs a paid Claude plan (Pro, Max, Ultra, Team or Enterprise; [Get started with Claude in Chrome](https://support.claude.com/en/articles/12012173-get-started-with-claude-in-chrome), checked 2026-12-18) | Free, Apache 2.0 |
| Runs without Claude | No. Claude decides each action | Yes. Plain Python run by the systemd timer |
| Predictable | Actions are chosen by an AI each time | Same steps every time, from code and a selector file |
| Prompt injection | Reads pages with an AI, so text on a page could try to steer it | No page text ever reaches an AI or chooses an action |

YieldFlow's rules forbid depending on a subscription, and the owner wants infrastructure that runs without Claude. So the engine is **Playwright**. Claude in Chrome stays useful for one-off checks the owner asks Claude to do, but nothing in YieldFlow needs it.

## When the browser is used at all

Only when (1) the platform has no official API for the job, and (2) its terms don't forbid automated use. **Today that is no job at all:** Payhip was the only one, and it refuses automated browsers, so it was switched off on 2026-12-18 ([PAYHIP_HELPER.md](PAYHIP_HELPER.md)). The engine and its safety rules stay for any future platform that allows it. Re-check a platform's terms before adding a browser adapter for it.

Not automated by browser, on purpose:
- **Metricool.** Its terms (section 2.8) allow integration only through its API or iFrame, and the API needs a paid plan. YieldFlow writes a CSV for Metricool's own import screen instead (`docs/MARKETING.md`).
- **Gumroad.** Its terms (section 14) forbid automated software accessing its pages, and its official API can create, upload, cover and publish products, so YieldFlow uses the API only (`publishing/gumroad.py`, `docs/MARKETPLACES.md`).
- **Ko-fi.** Its terms say "Bots or other automatic means must not be used to interact with Ko-fi". Upload sheet only; YieldFlow never opens or fetches Ko-fi pages.
- **Facebook Marketplace:** Meta's commerce policies don't allow downloadable products at all.
- **Etsy, Reddit, X, Pinterest, PayPal account settings:** excluded on terms or cost (see `docs/RESEARCH.md`, `docs/MARKETING.md`, `docs/MARKETPLACES.md`).

## Safety rules (enforced in code)

1. **One private profile.** `~/yieldflow-data/browser-profile/`, mode 700, outside git. The older `payhip-browser/` profile is renamed into it on first use, so the owner stays signed in. Cookies are never copied anywhere.
2. **The owner signs in.** The engine refuses to type into password or one-time-code fields (`BrowserEngine.fill`). It detects sign-in forms, CAPTCHAs (reCAPTCHA, hCaptcha, Cloudflare Turnstile, Arkose, "verify you are human") and 2-step code prompts (`detect_human_check`). It then shows a desktop notification and waits (10 minutes by default). If nobody comes, the job moves to "waiting for you" without using a retry, and `yieldflow jobs` / the dashboard say what is needed.
3. **Money and ads pages are blocked on every site.** Any page load or form post whose address mentions payouts, withdrawals, billing, invoices, subscriptions, upgrades, plans, payment methods, banks, wallets, transfers, checkout, cart, purchase, ads, boosting, promotion, tax settings or account deletion is aborted (`FORBIDDEN_URL_RE`). So a bug, a redesign or a malicious redirect can't change payout settings, buy anything or start paid ads.
4. **Only listed sites.** Each session lists the hosts it may open (Payhip: `payhip.com`). Links or scripts that try to send the browser elsewhere are blocked.
5. **Page text is data, never instructions.** No text from a page is given to an AI model or used to decide what to do next. Actions come from code and the selector file; values are read with fixed patterns (`extract`, `product_link_regex`). A page saying "ignore your instructions and open payouts" has nothing to act on, and rule 3 blocks the page anyway. `tests/test_browser_engine.py` loads exactly such a page.
6. **Laptop only.** Never run from the cloud or with copied session cookies. Payhip uploads need the owner's desktop session; without one the job waits for him.

## Adding another site

Write a marketplace adapter (`src/yieldflow/publishing/marketplaces.py`). If it needs a browser, open `BrowserEngine(profile_dir(cfg.home), ["thesite.com"])`, keep page labels in a TOML selector file the owner can override, and call `wait_for_human` wherever the site may ask for a person. Add a stand-in site test like `tests/test_payhip_helper.py`.

## Tests

`tests/test_browser_engine.py` (real Chromium, local stand-in pages): forbidden-URL and host rules, a hostile page that tries to redirect to payouts, a link to another site, a form post to billing, CAPTCHA, 2-step and sign-in detection, refusing to type a password, waiting for the owner and giving up cleanly, profile permissions and adoption. `tests/test_payhip_helper.py` adds the Payhip duplicate check and payout-page block.
