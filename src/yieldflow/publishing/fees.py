"""What each marketplace takes from a sale, worked out from its published rates.

These are estimates for deciding on prices and for showing what a sale would
bring in. What was really earned comes from the marketplaces' own figures
(finance.py). Rates and sources: publishing/capabilities.py, checked on
``capabilities.CHECKED``. PayPal's and Payhip's rates are in config.toml
because they depend on the owner's account.
"""
from __future__ import annotations

from ..config import Config

GUMROAD_PERCENT, GUMROAD_FIXED = 10.0, 0.50            # direct sale, Gumroad's part
CARD_PERCENT, CARD_FIXED = 2.9, 0.30                   # direct sale, card processing
GUMROAD_DISCOVER_PERCENT = 30.0                        # sale through Discover, everything included
GUMROAD_PAYPAL_PAYOUT_PERCENT = 2.0                    # when Gumroad pays out to PayPal
GOOGLE_BOOKS_SHARE = 0.70

KDP_HIGH_ROYALTY_FROM = 9.99                           # 60% from this list price up, 50% below (Amazon.com)
KDP_SHORT_BOOK_PAGES = 110


def kdp_printing(pages: int, large: bool = True) -> float:
    """Amazon.com printing cost, black ink. ``large`` = wider than 6.12 in or
    taller than 9 in, which includes letter size."""
    if pages <= KDP_SHORT_BOOK_PAGES:
        return 2.84 if large else 2.30
    return round(1.00 + pages * (0.017 if large else 0.012), 2)


def kdp_royalty(price: float, pages: int, large: bool = True) -> float:
    rate = 0.60 if price >= KDP_HIGH_ROYALTY_FROM else 0.50
    return round(price * rate - kdp_printing(pages, large), 2)


def kdp_lowest_price(pages: int, large: bool = True) -> float:
    """Below this Amazon would owe the owner nothing."""
    return round(kdp_printing(pages, large) / 0.50 + 0.01, 2)


def net_per_sale(cfg: Config, mp: str, price: float, pages: int | None = None, discover: bool = False) -> float | None:
    """What one sale at this price would leave after the marketplace's fees."""
    if not price or price <= 0:
        return None
    if mp == "gumroad":
        if discover:
            return round(price * (1 - GUMROAD_DISCOVER_PERCENT / 100), 2)
        return round(price * (1 - (GUMROAD_PERCENT + CARD_PERCENT) / 100) - GUMROAD_FIXED - CARD_FIXED, 2)
    if mp in ("payhip", "kofi"):       # both keep 5%, PayPal's fee on top
        return round(price * (1 - (cfg.payhip_fee_percent + cfg.paypal_fee_percent) / 100) - cfg.paypal_fixed_fee, 2)
    if mp == "store":
        return round(price * (1 - cfg.paypal_fee_percent / 100) - cfg.paypal_fixed_fee, 2)
    if mp == "google_books":
        return round(price * GOOGLE_BOOKS_SHARE, 2)
    if mp == "kdp":
        return kdp_royalty(price, pages or 40)
    return None
