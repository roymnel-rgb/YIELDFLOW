"""Automatic pricing.

Order of precedence (the case that applied is always recorded):

1. ``override``      - a price the owner fixed for this product (brief ``price``
                       or ``yieldflow reprice``).
2. ``competitors``   - at least ``MIN_COMPS`` real competitor prices exist for the
                       product or its topic: price just below the cheaper end of the market
                       (min of 25th percentile and 85% of the median), rounded
                       down to a .49/.99 price point and kept within bounds.
3. ``owner-default`` - ``default_price`` from config.toml.
4. ``fallback``      - ``fallback_price`` from config.toml (documented default,
                       labelled as "no competitor data").

Where competitor prices come from: real, dated asking prices only. Either the
owner typed them in (``yieldflow comps`` for one product, ``yieldflow observe``
for a topic), or they were read from Gumroad's own search during development
(research/observations.toml). The app can't collect them itself: no marketplace
has a free API that allows it (Etsy's terms bar automated extraction, and
Payhip's and Gumroad's APIs have no search). YieldFlow never invents
comparison prices. Once a product has been on sale for a while, improve.py
suggests a different price from its real sales.

Lower prices tend to convert better, but no price can guarantee a bestseller.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

MIN_COMPS = 3


@dataclass
class PriceDecision:
    price: float
    case: str
    detail: str

    @property
    def source(self) -> str:
        return f"{self.case}: {self.detail}"


def price_point(x: float) -> float:
    """Round *down* to the nearest .49 or .99 price point."""
    halves = math.floor(x * 2) / 2
    return round(max(halves - 0.01, 0.49), 2)


def from_competitors(prices: list[float], floor: float, ceiling: float, undercut: float = 0.85) -> PriceDecision | None:
    prices = sorted(p for p in prices if p > 0)
    if len(prices) < MIN_COMPS:
        return None
    median = statistics.median(prices)
    p25 = prices[max(0, math.ceil(0.25 * len(prices)) - 1)]
    target = min(p25, median * undercut)
    price = min(max(price_point(target), floor), ceiling)
    detail = (
        f"{len(prices)} competitor prices, median {median:.2f}, lower quartile {p25:.2f}; "
        f"priced below the cheaper end of the market"
    )
    if price >= median:
        detail += f" (minimum price {floor:.2f} applies, so not below the median)"
    return PriceDecision(price, "competitors", detail)


def decide(
    override: float | None,
    override_source: str,
    comps: list[float],
    owner_default: float,
    fallback: float,
    floor: float,
    ceiling: float,
) -> PriceDecision:
    if override and override > 0:
        return PriceDecision(round(override, 2), "override", override_source or "owner-set price")
    d = from_competitors(comps, floor, ceiling)
    if d:
        return d
    if owner_default > 0:
        return PriceDecision(round(owner_default, 2), "owner-default", "default_price in config.toml (no competitor data)")
    return PriceDecision(round(fallback, 2), "fallback", "YieldFlow documented fallback price (no competitor data yet)")


def net_after_fees(price: float, payhip_pct: float, paypal_pct: float, paypal_fixed: float) -> float:
    """Estimated payout per sale using the fee rates in config.toml."""
    return round(price * (1 - payhip_pct / 100 - paypal_pct / 100) - paypal_fixed, 2)
