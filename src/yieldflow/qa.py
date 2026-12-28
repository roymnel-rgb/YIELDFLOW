"""Automated quality assurance for generated products.

QA is a gate, not a score: any failed check blocks the product from the
listing queue, and the report says exactly why. The owner's final look when
publishing on Payhip is the human check on top of this.
"""
from __future__ import annotations

import re
from pathlib import Path

from PIL import Image

PLACEHOLDER_RE = re.compile(
    r"lorem ipsum|\[insert|\binsert (?:here|name)\b|\bTODO\b|\bTBD\b|xxx|\{\{|\}\}|your (?:name|brand) here|as an ai\b",
    re.IGNORECASE,
)
# Claims we must never make: invented evidence, outcomes, or endorsements.
RISKY_CLAIM_RE = re.compile(
    r"\bguarantee[sd]?\b|\bproven\b|\bstudies (?:show|prove)|\bscientifically\b|\bclinically\b|"
    r"\bbest[- ]?sell(?:er|ing)\b|#1\b|\bnumber one\b|\bcure[sd]?\b|\bdoctor[- ]approved\b|"
    r"\bmake \$|\bearn \$|\d+\s?% (?:of|more|less|increase|off)|\bthousands of (?:happy )?customers\b|"
    r"\bbestseller\b|\baward[- ]winning\b|"
    # The products are sold, so calling them free is false advertising (seen live 2026-12-17).
    # "Stress-free" says nothing about the price.
    r"(?<![-\w])free (?:\w+ )?(?:printable|checklist|download|planner|pdf|template)",
    re.IGNORECASE,
)


def _check(name: str, ok: bool, detail: str = "") -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


def _all_text(content: dict) -> list[tuple[str, str]]:
    out = [("title", content["title"]), ("subtitle", content["subtitle"]), ("intro", content["intro"])]
    for s in content["sections"]:
        out.append(("section heading", s["heading"]))
        out += [("item", i) for i in s["items"]]
    out.append(("listing description", content["listing"]["description"]))
    out += [("listing bullet", b) for b in content["listing"]["bullet_points"]]
    out += [("promo", v) for v in content["promo"].values()]
    return out


def _pdf_pages(path: Path) -> int:
    data = path.read_bytes()
    return len(re.findall(rb"/Type\s*/Page[^s]", data))


# Originality: share of 5-word sequences this product has in common with any
# other product in the catalogue. Above this, it's too close to sell twice.
MAX_OVERLAP = 0.35


def _shingles(content: dict, n: int = 5) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9']+", " ".join(t for _, t in _all_text(content) if _ != "promo").lower())
    return {tuple(words[i:i + n]) for i in range(max(0, len(words) - n + 1))}


def overlap(a: dict, b: dict) -> float:
    sa, sb = _shingles(a), _shingles(b)
    return len(sa & sb) / len(sa) if sa else 0.0


def run(content: dict, files: dict, price: float | None, evidence_count: int, existing_titles: set[str],
        others: list[dict] | None = None) -> dict:
    checks = []
    texts = _all_text(content)

    hits = [f"{where}: {t[:60]}" for where, t in texts if PLACEHOLDER_RE.search(t)]
    checks.append(_check("no placeholder text", not hits, "; ".join(hits[:5])))

    hits = [f"{where}: {t[:80]}" for where, t in texts if RISKY_CLAIM_RE.search(t)]
    checks.append(_check("no unsupported claims", not hits, "; ".join(hits[:5])))

    items = [i.lower().strip(" .") for s in content["sections"] for i in s["items"]]
    dupes = sorted({i for i in items if items.count(i) > 1})
    checks.append(_check("no duplicate checklist items", not dupes, "; ".join(dupes[:5])))

    total = len(items)
    checks.append(_check("enough substance (>= 20 items)", total >= 20, f"{total} items"))

    checks.append(_check("title is unique in catalogue", content["title"].lower() not in existing_titles, content["title"]))

    checks.append(_check("demand evidence cited", evidence_count > 0, f"{evidence_count} evidence entries"))
    checks.append(_check("price set from a named source", bool(price and price > 0), f"price={price}"))

    for key in ("pdf_letter", "pdf_a4"):
        p = Path(files.get(key, ""))
        ok = p.is_file() and p.read_bytes()[:5] == b"%PDF-" and p.stat().st_size > 3000
        pages = _pdf_pages(p) if ok else 0
        checks.append(_check(f"{key} valid PDF with >= 2 pages", ok and pages >= 2, f"{p.name}: {pages} pages"))

    expected = {"cover": (1600, 1200), "square": (1080, 1080), "pin": (1000, 1500)}
    for key, dims in expected.items():
        p = Path(files.get(key, ""))
        ok = False
        if p.is_file():
            with Image.open(p) as im:
                ok = im.size == dims
        checks.append(_check(f"{key} image {dims[0]}x{dims[1]}", ok, p.name))

    worst = max((overlap(content, o) for o in (others or [])), default=0.0)
    checks.append(_check(f"original (<= {MAX_OVERLAP:.0%} shared wording with other products)", worst <= MAX_OVERLAP,
                         f"closest match shares {worst:.0%}"))

    # Editable formats must open and contain the same, complete content.
    if files.get("docx"):
        from .render import office

        for key, fn in (("docx", office.check_docx), ("xlsx", office.check_xlsx), ("csv", office.check_csv)):
            p = Path(files[key])
            ok, detail = fn(p, content) if p.is_file() else (False, "missing")
            checks.append(_check(f"{key} opens and matches content", ok, detail))
        p = Path(files["zip"])
        members = [Path(files[k]).name for k in ("docx", "xlsx", "csv")]
        ok, detail = office.check_zip(p, members) if p.is_file() else (False, "missing")
        checks.append(_check("zip bundle complete", ok, detail))

    return {"passed": all(c["ok"] for c in checks), "checks": checks}
