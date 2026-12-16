"""Configuration loading.

All runtime state lives in a data directory outside the git repository
(default ``~/yieldflow-data``; override with ``YIELDFLOW_HOME``). Secrets are
read from ``secrets.toml`` in that directory, which is never committed.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

DEFAULT_CONFIG = """\
# YieldFlow configuration. This file lives outside the git repository.

[llm]
# Local Ollama server. No paid AI APIs are supported, by design.
base_url = "http://127.0.0.1:11434"
model = "qwen2.5:7b-instruct"
timeout_seconds = 900

[store]
# Name shown on the storefront and covers.
name = "YieldFlow Printables"
currency = "USD"
# Price used only when a brief gives none. Set by the owner, recorded as
# price_source = "owner default". Leave 0 to force every brief to set a price.
default_price = 0

[research]
# Automatic demand research from free official data (Wikipedia page views).
enabled = true
# A topic qualifies only if its Wikipedia article averages at least this many
# human page views per day over the last 60 days.
min_daily_views = 200
# Keeps the manual Payhip publishing step manageable.
max_new_products_per_week = 3
interval_days = 7
# Optional contact (website or email) sent in the User-Agent, as Wikimedia's
# API access policy asks. Leave blank to send none.
contact = ""

[site]
# Optional. Free Cloudflare Pages project name -> https://<project>.pages.dev
# Leave blank to sell only from your Payhip store page.
pages_project = ""
"""


@dataclass
class Config:
    home: Path
    llm_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen2.5:7b-instruct"
    llm_timeout: int = 900
    store_name: str = "YieldFlow Printables"
    currency: str = "USD"
    default_price: float = 0.0
    pages_project: str = ""
    research_enabled: bool = True
    research_min_daily_views: float = 200
    max_new_products_per_week: int = 3
    research_interval_days: int = 7
    research_contact: str = ""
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
        cfg.write_text(DEFAULT_CONFIG)
    secrets = home / "secrets.toml"
    if not secrets.exists():
        secrets.write_text("# Local secrets. Never commit or share this file.\n")
        secrets.chmod(0o600)
    return home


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
    return Config(
        home=home,
        llm_base_url=llm.get("base_url", "http://127.0.0.1:11434"),
        llm_model=llm.get("model", "qwen2.5:7b-instruct"),
        llm_timeout=int(llm.get("timeout_seconds", 900)),
        store_name=store.get("name", "YieldFlow Printables"),
        currency=store.get("currency", "USD"),
        default_price=float(store.get("default_price", 0)),
        pages_project=site.get("pages_project", ""),
        research_enabled=bool(research.get("enabled", True)),
        research_min_daily_views=float(research.get("min_daily_views", 200)),
        max_new_products_per_week=int(research.get("max_new_products_per_week", 3)),
        research_interval_days=int(research.get("interval_days", 7)),
        research_contact=str(research.get("contact", "")),
        secrets=secrets,
    )
