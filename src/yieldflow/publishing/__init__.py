"""Publishing adapters.

Publishing is behind a small interface so the store can be swapped later
(e.g. if Payhip adds a product-creation API, or a compliant fully automated
platform appears) without touching generation or QA.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol


class Publisher(Protocol):
    name: str

    def prepare(self, product: dict, files: dict, out_root: Path) -> Path:
        """Create whatever the platform needs; return the package location."""
        ...

    def parse_product_url(self, url: str) -> str:
        """Return the platform's product key from a published product URL."""
        ...
