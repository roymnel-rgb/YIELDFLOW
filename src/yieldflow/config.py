"""Configuration loading.

All runtime state lives in a data directory outside the git repository
(default ``~/yieldflow-data``; override with ``YIELDFLOW_HOME``). Secrets are
read from ``secrets.toml`` in that directory, which is never committed.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

# Chosen by benchmark on the owner's laptop (docs/LOCAL_AI.md). Apache 2.0.
DEFAULT_MODEL = "qwen3.5:4b"

DEFAULT_CONFIG = """\
# YieldFlow configuration. This file lives outside the git repository.

[llm]
# Local Ollama server. No paid AI APIs are supported, by design.
base_url = "http://127.0.0.1:11434"
model = "%(model)s"
timeout_seconds = 900

[store]
# Name shown on the storefront and covers.
name = "YieldFlow Printables"
currency = "USD"
# Optional owner default, used only when there is no competitor data. 0 = unset.
default_price = 0

[pricing]
# Used when there is no competitor data and no owner default. Documented
# YieldFlow default for low-cost printables; always labelled "fallback".
fallback_price = 3.99
# Never price below/above these, whatever competitors charge.
min_price = 2.99
max_price = 9.99
# Fee rates used only to estimate payout per sale (check paypal.com/merchantfees
# and payhip.com/pricing for your current rates).
payhip_fee_percent = 5.0
paypal_fee_percent = 3.49
paypal_fixed_fee = 0.49

[research]
# Automatic research from free official data. It measures interest (Wikipedia
# readers) and, separately, whether people pay (similar products on sale and
# your own sales). See docs/RESEARCH.md for the scoring.
enabled = true
# A topic is rejected unless its Wikipedia article averages at least this many
# human page views per day over the last 60 days. Calibrated on the first live
# run (2026-12-16): practical how-to topics get far fewer Wikipedia readers than
# web searches, so 50/day (about 1,500 readers a month) is the floor.
min_daily_views = 50
# Evergreen preference: busiest month / median month over the past year.
# Topics at or below this are "evergreen" and are always chosen first.
max_seasonality = 1.6
# Opportunities scoring at least this (0-100), with medium or high confidence,
# qualify for production.
min_score = 60
# Move qualifying opportunities into production automatically.
auto_advance = true
# Google Trends "Trending now" RSS (Google's own export, cited as "Data source:
# Google Trends"). Read once per run. Trending searches are mostly news, sport
# and celebrities, so ideas from it must pass every normal check AND be
# evergreen to qualify. It never adds score points.
google_trends = true
trends_geo = "US"
# At most this many new ideas per run come from trending searches.
max_trend_candidates = 3
# Politeness: at most this many new topics are investigated per run.
max_new_candidates_per_run = 15
max_new_products_per_week = 3
# No new products are started while this many finished ones wait for your yes.
max_waiting_approval = 10
interval_days = 7
# Optional contact (website or email) sent in the User-Agent, as Wikimedia's
# API access policy asks. Leave blank to send none.
contact = ""

[site]
# Free Cloudflare Pages project name -> https://<project>.pages.dev
# This is YieldFlow's own store: PayPal checkout and instant download, running
# on Cloudflare's free plan so it works while the laptop is off.
# Leave blank to sell only from your Payhip store page.
pages_project = ""
# Publish finished products to your own store without asking (owner switch).
auto_publish = false

[payments]
# "sandbox" = PayPal test money only (default). "live" = real payments, and
# only takes effect when go_live is also true. See docs/PAYMENTS.md.
mode = "sandbox"
go_live = false
# Buyers whose PayPal country is listed are sent to your Payhip page instead,
# before any money is taken, because Payhip collects their VAT. Default: the
# EU and UK. Empty list = sell to everyone directly (ask an accountant first).
route_to_payhip_countries = [
  "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE",
  "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE", "GB",
]
# Download links last this many days and allow this many downloads.
download_days = 7
max_downloads = 10

[publishing]
# Where finished products are listed. "store" = your own PayPal store (needs
# [site] pages_project), "payhip" = Payhip via the copy-paste helper,
# "kdp" = Amazon paperbacks (YieldFlow makes the book, you upload it).
# "gumroad" switches itself on when secrets.toml has a [gumroad] access_token.
# Also available: "google_books", and "kofi" (Ko-fi does not handle sales
# tax/VAT for you: read docs/MARKETPLACES.md).
# The switches on the Control Center's Marketplaces tab win over this list.
marketplaces = ["payhip", "store", "kdp"]
# Nothing is published until you approve it: yieldflow approve <product>.
# (auto_publish above still approves your own store automatically.)
require_approval = true

[limits]
# Safety limits on automatic work, so a mistake can never flood a marketplace
# or get your account flagged. For one marketplace only, add a section such as
# [limits.gumroad] with the same names.
new_listings_per_day = 3
listing_updates_per_day = 20
seconds_between_requests = 1

[kdp]
# Amazon paperbacks. The author name is printed on the cover and shown on
# Amazon (blank = your store name). Choose it before the first upload, because
# Amazon locks it 72 hours after a book goes on sale. The Control Center's
# Marketplaces tab has a box for it. At 9.99 and above Amazon pays 60% instead
# of 50% of the list price, before printing costs.
author = ""
price = 9.99

[metricool]
# Metricool's Free plan has no API, and its terms allow integration only
# through the API, so YieldFlow writes a CSV for Metricool's "import CSV"
# planner screen instead. You upload it; nothing is posted until you do.
enabled = false
# Metricool Free allows 20 scheduled posts a month. Stay below it.
posts_per_month = 12
# Networks to tick in the CSV, using Metricool's column names, e.g.
# ["Facebook", "Instagram", "Threads", "Bluesky", "Pinterest"].
networks = []
# Local posting time (24h) written into the CSV.
post_time = "10:00:00"
# Leave as drafts in Metricool so you can check them there first.
draft = true

[marketing]
# Free organic marketing on Bluesky (official API, account self-labelled as a
# bot). Posting is public, so it stays off until you switch it on. Only
# products that can really be bought are promoted (on Payhip, or on your own
# store once it takes live payments).
enabled = false
posts_per_day = 1
# Promote each product again at most this often.
repost_days = 30
# Posts YieldFlow writes for YOU to put up by hand (Pinterest, Facebook,
# LinkedIn, Reddit), and the daily Pinterest pin window. Off: the business does
# not depend on you promoting anything.
manual_promotions = false
daily_pin = false
"""

EU_UK = [
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE",
    "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE", "GB",
]


@dataclass
class Config:
    home: Path
    llm_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = DEFAULT_MODEL
    llm_timeout: int = 900
    store_name: str = "YieldFlow Printables"
    currency: str = "USD"
    default_price: float = 0.0
    pages_project: str = ""
    auto_publish: bool = False
    payments_mode: str = "sandbox"          # sandbox | live (live needs go_live too)
    go_live: bool = False
    route_to_payhip_countries: list = field(default_factory=lambda: list(EU_UK))
    download_days: int = 7
    max_downloads: int = 10
    marketing_enabled: bool = False
    marketing_posts_per_day: int = 1
    marketing_repost_days: int = 30
    marketing_manual_promotions: bool = False
    marketing_daily_pin: bool = False
    marketplaces: list = field(default_factory=lambda: ["payhip", "store", "kdp"])
    require_approval: bool = True
    limits: dict = field(default_factory=dict)      # [limits], read through distribution.limit()
    kdp_author: str = ""
    kdp_price: float = 9.99
    metricool_enabled: bool = False
    metricool_posts_per_month: int = 12
    metricool_networks: list = field(default_factory=list)
    metricool_post_time: str = "10:00:00"
    metricool_draft: bool = True
    fallback_price: float = 3.99
    min_price: float = 2.99
    max_price: float = 9.99
    payhip_fee_percent: float = 5.0
    paypal_fee_percent: float = 3.49
    paypal_fixed_fee: float = 0.49
    max_seasonality: float = 1.6
    research_min_score: float = 60
    auto_advance: bool = True
    max_new_candidates_per_run: int = 15
    research_enabled: bool = True
    research_min_daily_views: float = 50
    max_new_products_per_week: int = 3
    max_waiting_approval: int = 10
    research_interval_days: int = 7
    research_contact: str = ""
    research_google_trends: bool = True
    research_trends_geo: str = "US"
    max_trend_candidates: int = 3
    secrets: dict = field(default_factory=dict)

    @property
    def db_path(self) -> Path:
        return self.home / "yieldflow.sqlite3"

    @property
    def briefs_dir(self) -> Path:
        return self.home / "briefs"

    @property
    def work_dir(self) -> Path:
        return self.home / "work"

    @property
    def queue_dir(self) -> Path:
        return self.home / "listing-queue"

    @property
    def site_dir(self) -> Path:
        return self.home / "site"

    @property
    def paypal_env(self) -> str:
        """Live only with both owner switches; anything else is sandbox."""
        return "live" if self.payments_mode == "live" and self.go_live else "sandbox"

    @property
    def store_url(self) -> str:
        return f"https://{self.pages_project}.pages.dev" if self.pages_project else ""

    @property
    def lock_path(self) -> Path:
        return self.home / "run.lock"


def home_dir() -> Path:
    return Path(os.environ.get("YIELDFLOW_HOME", Path.home() / "yieldflow-data")).expanduser()


def init_home(home: Path | None = None) -> Path:
    home = home or home_dir()
    for sub in ("briefs", "work", "listing-queue", "site"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    cfg = home / "config.toml"
    if not cfg.exists():
        cfg.write_text(DEFAULT_CONFIG.replace("%(model)s", DEFAULT_MODEL))
    secrets = home / "secrets.toml"
    if not secrets.exists():
        secrets.write_text("# Local secrets. Never commit or share this file.\n")
        secrets.chmod(0o600)
    return home


def set_value(path: Path, section: str, key: str, value: str) -> None:
    """Write one text value into config.toml or secrets.toml, leaving every
    other line as it is. Nothing is written unless the new text parses and
    differs only in this value."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    line = f"{key} = {json.dumps(value, ensure_ascii=False)}"
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if re.match(rf"\s*\[\s*{re.escape(section)}\s*\]", ln)), None)
    if start is None:
        lines += ([""] if lines else []) + [f"[{section}]", line]
    else:
        end = next((i for i in range(start + 1, len(lines)) if re.match(r"\s*\[", lines[i])), len(lines))
        old = next((i for i in range(start + 1, end) if re.match(rf"\s*{re.escape(key)}\s*=", lines[i])), None)
        if old is None:
            lines.insert(start + 1, line)
        else:
            lines[old] = line
    new = "\n".join(lines) + "\n"
    try:
        want = tomllib.loads(text)
        want[section] = {**want.get(section, {}), key: value}
        safe = tomllib.loads(new) == want
    except (tomllib.TOMLDecodeError, TypeError, AttributeError):
        safe = False
    if not safe:
        raise ValueError(f"{path.name} has something unusual in it, so YieldFlow left it alone.")
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(new)
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(path)


def load(home: Path | None = None) -> Config:
    home = home or home_dir()
    raw: dict = {}
    cfg_file = home / "config.toml"
    if cfg_file.exists():
        raw = tomllib.loads(cfg_file.read_text())
    secrets: dict = {}
    sec_file = home / "secrets.toml"
    if sec_file.exists():
        secrets = tomllib.loads(sec_file.read_text())
    llm = raw.get("llm", {})
    store = raw.get("store", {})
    site = raw.get("site", {})
    research = raw.get("research", {})
    pricing_cfg = raw.get("pricing", {})
    payments = raw.get("payments", {})
    return Config(
        home=home,
        llm_base_url=llm.get("base_url", "http://127.0.0.1:11434"),
        llm_model=llm.get("model", DEFAULT_MODEL),
        llm_timeout=int(llm.get("timeout_seconds", 900)),
        store_name=store.get("name", "YieldFlow Printables"),
        currency=store.get("currency", "USD"),
        default_price=float(store.get("default_price", 0)),
        pages_project=site.get("pages_project", ""),
        auto_publish=bool(site.get("auto_publish", False)),
        payments_mode=str(payments.get("mode", "sandbox")).strip().lower(),
        go_live=payments.get("go_live", False) is True,
        route_to_payhip_countries=[str(c).upper() for c in payments.get("route_to_payhip_countries", EU_UK)],
        download_days=int(payments.get("download_days", 7)),
        max_downloads=int(payments.get("max_downloads", 10)),
        marketing_enabled=raw.get("marketing", {}).get("enabled", False) is True,
        marketing_posts_per_day=int(raw.get("marketing", {}).get("posts_per_day", 1)),
        marketing_repost_days=int(raw.get("marketing", {}).get("repost_days", 30)),
        marketing_manual_promotions=raw.get("marketing", {}).get("manual_promotions", False) is True,
        marketing_daily_pin=raw.get("marketing", {}).get("daily_pin", False) is True,
        marketplaces=[str(m) for m in raw.get("publishing", {}).get("marketplaces", ["payhip", "store", "kdp"])],
        # Only an explicit `false` turns approvals off.
        require_approval=raw.get("publishing", {}).get("require_approval", True) is not False,
        limits=dict(raw.get("limits", {})),
        kdp_author=str(raw.get("kdp", {}).get("author", "")).strip(),
        kdp_price=float(raw.get("kdp", {}).get("price", 9.99)),
        metricool_enabled=raw.get("metricool", {}).get("enabled", False) is True,
        metricool_posts_per_month=min(20, int(raw.get("metricool", {}).get("posts_per_month", 12))),
        metricool_networks=[str(n) for n in raw.get("metricool", {}).get("networks", [])],
        metricool_post_time=str(raw.get("metricool", {}).get("post_time", "10:00:00")),
        metricool_draft=raw.get("metricool", {}).get("draft", True) is not False,
        fallback_price=float(pricing_cfg.get("fallback_price", 3.99)),
        min_price=float(pricing_cfg.get("min_price", 2.99)),
        max_price=float(pricing_cfg.get("max_price", 9.99)),
        payhip_fee_percent=float(pricing_cfg.get("payhip_fee_percent", 5.0)),
        paypal_fee_percent=float(pricing_cfg.get("paypal_fee_percent", 3.49)),
        paypal_fixed_fee=float(pricing_cfg.get("paypal_fixed_fee", 0.49)),
        max_seasonality=float(research.get("max_seasonality", 1.6)),
        research_min_score=float(research.get("min_score", 60)),
        auto_advance=bool(research.get("auto_advance", True)),
        max_new_candidates_per_run=int(research.get("max_new_candidates_per_run", 15)),
        research_enabled=bool(research.get("enabled", True)),
        research_min_daily_views=float(research.get("min_daily_views", 50)),
        max_new_products_per_week=int(research.get("max_new_products_per_week", 3)),
        max_waiting_approval=max(1, int(research.get("max_waiting_approval", 10))),
        research_interval_days=int(research.get("interval_days", 7)),
        research_contact=str(research.get("contact", "")),
        research_google_trends=bool(research.get("google_trends", True)),
        research_trends_geo=str(research.get("trends_geo", "US")),
        max_trend_candidates=int(research.get("max_trend_candidates", 3)),
        secrets=secrets,
    )
