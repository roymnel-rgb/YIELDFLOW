# Commercial readiness

> **Older report.** It describes 2026-12-21, before YieldFlow moved to selling through marketplaces. Today's state is in [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md), and what to do is in [MANUAL_ACTIONS_REQUIRED.md](MANUAL_ACTIONS_REQUIRED.md).

_Audit date: 2026-12-21. Sources: the owner's live database (`~/yieldflow-data/yieldflow.sqlite3`, read-only copy), his Gumroad account through Gumroad's official connector, the public store at `yieldflow-printables.pages.dev`, and this repository. Every claim below names what was checked._

**Bottom line: YieldFlow cannot take real money today.** There are 0 live listings, 0 published promotions, 0 genuine sales and $0.00 net revenue. The production machinery works; the selling and marketing ends are not switched on.

Legend: **Code** = implemented. **Tested** = automated tests cover it. **Real** = exercised against the real service and seen working.

| # | Capability | Code | Tested | Real | Evidence / gap |
|---|---|---|---|---|---|
| 1 | Market research | yes | yes | **yes** | `research/engine.py`; last live run 2026-12-21 12:25 UTC (jobs table); 30 opportunities, 225 evidence rows with URLs. Proxies for interest only, no purchase-intent data. |
| 2 | Demand validation | yes | yes | partial | Wikipedia median views/day (camping 796, time management 274, home improvement 86). No free permitted source measures buying intent. Gumroad catalogue search (official connector) added as a competitor check on 2026-12-21. |
| 3 | Automated product creation | yes | yes | **yes** | 3 products made by local `qwen3.5:4b` on the laptop. |
| 4 | Quality assurance | yes | yes | partial | `qa.run()` passed all 3. QA can't check facts; 13 wrong items were fixed by hand on 2026-12-19. |
| 5 | Packaging | yes | yes | **yes** | PDF (Letter + A4), DOCX, XLSX, CSV, ZIP in `listing-queue/<slug>/upload-these-files`. |
| 6 | Listing generation | yes | yes | **yes** | Title, description, tags, cover, pin image per product (`listing.json`). |
| 7 | Payhip publishing | manual sheet | yes | **no** | 0 Payhip listings. Browser automation blocked by Payhip's security (2026-12-19); manual `yieldflow paste` helper never used. |
| 8 | Gumroad publishing | yes (API) | yes | **no** | Gumroad account `royalmanor`: 0 products, `can_publish: false` (no payout method), no API token in `secrets.toml`. |
| 9 | Payment processing | yes | yes | sandbox only | Own store takes PayPal **sandbox** payments; 1 sandbox capture (owner's test, 2026-12-19). No live PayPal app. |
| 10 | Delivery | yes | yes | sandbox only | Owner's sandbox purchase downloaded PDFs and ZIP (2026-12-19). Gumroad/Payhip deliver their own sales. |
| 11 | Marketing | yes | yes | **no** | 0 rows in `marketing_posts`. Bluesky credentials saved but `[marketing] enabled` is off. Until 2026-12-21 the code could only promote Payhip or a live own store, so Gumroad listings would never have been promoted (fixed). |
| 12 | Traffic generation | partial | yes | **no** | No promotion has reached anyone. Store robots.txt is `Disallow: /` (correct while in test mode). |
| 13 | Sales tracking | yes | yes | sandbox only | Store ledger + Gumroad `/v2/sales` sync. 0 genuine sales recorded. |
| 14 | Revenue reporting | yes | yes | n/a | `yieldflow sales`, `yieldflow funnel` (new), phone dashboard (new). Reports $0.00 correctly. |
| 15 | Automated improvement | no | no | no | Deliberately unbuilt until real sales exist. |

## Most important blockers to genuine revenue

1. **No live checkout.** Store is in PayPal sandbox, Payhip has no products, Gumroad has no products and no payout method. → Owner steps 1–3 in `MANUAL_ACTIONS_REQUIRED.md`.
2. **No promotion has ever been published.** Even a live listing would get almost no visitors. → New promotion approval queue (`yieldflow promotions`) and Bluesky switch.
3. **Gumroad Discover won't bring the first buyer.** It needs payout settings, **$100 of genuine sales**, then a risk review of about 3 weeks; each product needs 1 sale, a category and ratings enabled ([Gumroad help 79](https://gumroad.com/help/article/79-gumroad-discover), read 2026-12-21). First buyers must come from the owner's own promotion.
4. **Weak offer against free alternatives.** Gumroad's catalogue (searched 2026-12-21) shows simple checklists mostly offered free as lead magnets; paid comparables are larger planners ($7 camping planner, $19–37 home binders). See `MARKETING_STATUS.md`.
5. **Tax readiness on the own store.** PayPal collects no sales tax; Gumroad and Payhip do. So Gumroad/Payhip are the right first channels, and the own store should stay in test mode until the accountant check (`docs/TAX_AND_LEGAL_GEORGIA.md`).

## First-sale plan (Phase 6)

- **Products:** the 3 existing ones only. No more products until one sells.
- **Channel:** Gumroad first (merchant of record, collects US sales tax, official API and connector). Payhip second, by hand.
- **Price:** $3.99, labelled fallback. Real Gumroad comparables are higher, so $3.99 is competitive; keep it until there are views to learn from.
- **Promotion:** Pinterest first (printables are a Pinterest-native category), own Facebook profile, LinkedIn for the time-management planner, Reddit only where community rules allow, Bluesky automatic. All links carry UTM tags, which Gumroad reports under Analytics → Links.
- **Measurement:** Gumroad Analytics (views, referrers, UTM links), `yieldflow funnel`, phone dashboard.
- **No guarantee of sales.** Success is measured only by genuine purchases from independent buyers.

## What changed in this pass (2026-12-21)

- `marketing/links.py`: one rule for "can this really be bought?" (Gumroad/Payhip/Ko-fi published or verified, own store only when live) and UTM tagging.
- Bluesky and Metricool now promote Gumroad listings too, with UTM links.
- `marketing/promotions.py`: approval queue of ready-to-post sheets per channel; a post counts as published only when the owner pastes its public URL; hourly check of that URL.
- `funnel.py` + `yieldflow funnel`: funnel and revenue windows that print "unavailable" (with a reason) instead of 0 when YieldFlow can't measure something.
- `phone.py` + `yieldflow phone`: read-only business dashboard for phone, tablet and laptop on the home Wi-Fi.
- Tests: `tests/test_commercial.py` (10).
