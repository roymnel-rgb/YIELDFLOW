# Revenue report

> **Older report**, from 2026-12-21. Today's figures are in the Control Center's **Sales** tab, or `yieldflow sales`.

_Period: all time to 2026-12-21 13:45 UTC. Real money only. Regenerate the live figures with `yieldflow funnel`._

| Measure | Value | Source |
|---|---|---|
| Revenue today | $0.00 | `funnel.revenue()` on the owner's database |
| Revenue this week | $0.00 | same |
| Revenue this month | $0.00 | same |
| Lifetime gross | $0.00 | `sales` (env live), `marketplace_sales` |
| Platform fees | $0.00 | same |
| Refunds | 0 | same |
| **Lifetime net revenue** | **$0.00** | same |
| Genuine sales | 0 | same; Gumroad balance $0 (connector `get_balance`) |
| Outstanding payouts | none ($0 unpaid on Gumroad; Payhip and PayPal not checked by YieldFlow) | Gumroad connector |
| Test purchases (not revenue) | 1 × $3.99 PayPal sandbox, 2026-12-19, camping checklist | `sales` row with `env = sandbox` |

No figure here is estimated. "Unavailable" in `yieldflow funnel` means YieldFlow can't measure it (for example listing visits), which is different from zero.

## Fees that will apply to genuine sales

See `STOREFRONT_STATUS.md` → "Fees per $3.99 sale". Fees are recorded per sale as the platform reports them (`fee_cents`); where a platform doesn't report a fee the report says so instead of guessing.
