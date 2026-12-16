"""Product briefs: the pipeline's input.

A brief is a TOML file in ``<data>/briefs/``. Until automated research lands
(roadmap Phase 4), briefs are written by the owner or by a research module, and
each must cite at least one piece of real evidence. A brief with no evidence is
rejected: YieldFlow never invents demand.
"""
from __future__ import annotations

import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

SUPPORTED_TYPES = {"printable_checklist"}
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")


class BriefError(ValueError):
    pass


@dataclass
class Evidence:
    source: str
    detail: str
    url: str = ""
    observed_at: str = ""


@dataclass
class Brief:
    id: str
    product_type: str
    topic: str
    audience: str
    sections_hint: list[str] = field(default_factory=list)
    price: float | None = None
    price_source: str = ""
    evidence: list[Evidence] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Brief":
        d = dict(d)
        d["evidence"] = [Evidence(**e) for e in d.get("evidence", [])]
        return cls(**d)


def parse(text: str, fallback_id: str = "") -> Brief:
    raw = tomllib.loads(text)
    bid = raw.get("id", fallback_id)
    if not ID_RE.match(bid or ""):
        raise BriefError(f"id {bid!r} must be 3-64 chars of a-z, 0-9 and '-'")
    ptype = raw.get("product_type", "")
    if ptype not in SUPPORTED_TYPES:
        raise BriefError(f"{bid}: product_type must be one of {sorted(SUPPORTED_TYPES)}")
    for key in ("topic", "audience"):
        if not str(raw.get(key, "")).strip():
            raise BriefError(f"{bid}: '{key}' is required")
    evidence = []
    for e in raw.get("evidence", []):
        if not e.get("source") or not e.get("detail"):
            raise BriefError(f"{bid}: every evidence entry needs 'source' and 'detail'")
        evidence.append(Evidence(**{k: str(v) for k, v in e.items() if k in Evidence.__dataclass_fields__}))
    if not evidence:
        raise BriefError(f"{bid}: at least one [[evidence]] entry citing a real source is required")
    if "REPLACE" in text:
        raise BriefError(f"{bid}: still contains REPLACE placeholders from the example brief")
    price = raw.get("price")
    price_source = str(raw.get("price_source", "")).strip()
    if price is not None:
        price = float(price)
        if price <= 0:
            raise BriefError(f"{bid}: price must be positive")
        if not price_source:
            raise BriefError(f"{bid}: 'price_source' must say where the price came from")
    return Brief(
        id=bid,
        product_type=ptype,
        topic=raw["topic"].strip(),
        audience=raw["audience"].strip(),
        sections_hint=[str(s) for s in raw.get("sections_hint", [])],
        price=price,
        price_source=price_source,
        evidence=evidence,
    )


def load_dir(path: Path) -> tuple[list[Brief], list[str]]:
    briefs, errors = [], []
    for f in sorted(path.glob("*.toml")):
        try:
            briefs.append(parse(f.read_text(), fallback_id=f.stem))
        except Exception as exc:  # report and keep going
            errors.append(f"{f.name}: {exc}")
    return briefs, errors
