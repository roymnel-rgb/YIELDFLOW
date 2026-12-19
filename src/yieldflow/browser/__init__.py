"""Reusable browser automation (Playwright) for sites without an official API."""
from .engine import (  # noqa: F401
    BlockedNavigation,
    BrowserEngine,
    BrowserError,
    HumanCheck,
    detect_human_check,
    is_forbidden_url,
)
