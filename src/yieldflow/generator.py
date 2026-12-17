"""Turns a brief into structured product content using the local LLM.

The model writes the *content* (headings, checklist items, listing copy).
Layout and design are deterministic (see ``render``), so output quality does
not depend on the model's formatting ability. The model is never asked for
statistics, demand estimates or sales claims.
"""
from __future__ import annotations

from .briefs import Brief
from .llm import LLM

SYSTEM = (
    "You write practical, original printable checklists for a small digital product shop. "
    "Write in clear, plain English. Never claim statistics, studies, endorsements, earnings, "
    "medical, legal or financial outcomes. Never mention brands or copy existing products. "
    "Reply with a single JSON object only."
)

PROMPT = """Create the content for a printable checklist product.

Topic: {topic}
Intended buyer: {audience}
{hints}
Return JSON with exactly these keys:
{{
  "title": "product title, at most 70 characters",
  "subtitle": "one short line, at most 90 characters",
  "intro": "2-4 sentences explaining how to use the checklist, at most 600 characters",
  "sections": [
    {{"heading": "section heading", "items": ["actionable checklist item", "..."]}}
  ],
  "listing": {{
    "description": "store listing description, 300-1200 characters, honest, no invented claims",
    "bullet_points": ["3-6 short benefit bullets describing what is inside"],
    "tags": ["3-10 lowercase search tags"]
  }},
  "promo": {{
    "short_post": "social post under 260 characters, no hashtags spam, no false claims",
    "pin_title": "under 100 characters",
    "pin_description": "under 450 characters"
  }}
}}
Use 3 to 8 sections with 4 to 12 items each. Each item under 120 characters.
"""


def _str() -> dict:
    return {"type": "string"}


# JSON schema passed to Ollama's structured-output mode: the model can only
# produce this shape. Array sizes are enforced here; string lengths are checked
# by ``normalise`` (cutting text mid-word inside the decoder reads badly).
CONTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "title": _str(),
        "subtitle": _str(),
        "intro": _str(),
        "sections": {
            "type": "array",
            "minItems": 3,
            "maxItems": 8,
            "items": {
                "type": "object",
                "properties": {
                    "heading": _str(),
                    "items": {"type": "array", "minItems": 4, "maxItems": 12, "items": _str()},
                },
                "required": ["heading", "items"],
            },
        },
        "listing": {
            "type": "object",
            "properties": {
                "description": _str(),
                "bullet_points": {"type": "array", "minItems": 3, "maxItems": 6, "items": _str()},
                "tags": {"type": "array", "minItems": 3, "maxItems": 10, "items": _str()},
            },
            "required": ["description", "bullet_points", "tags"],
        },
        "promo": {
            "type": "object",
            "properties": {"short_post": _str(), "pin_title": _str(), "pin_description": _str()},
            "required": ["short_post", "pin_title", "pin_description"],
        },
    },
    "required": ["title", "subtitle", "intro", "sections", "listing", "promo"],
}


class ContentError(ValueError):
    pass


def build_prompt(brief: Brief) -> str:
    hints = ""
    if brief.sections_hint:
        hints = "Suggested sections (adapt as needed): " + "; ".join(brief.sections_hint) + "\n"
    return PROMPT.format(topic=brief.topic, audience=brief.audience, hints=hints)


def _s(d: dict, key: str, max_len: int, min_len: int = 1) -> str:
    v = d.get(key)
    if not isinstance(v, str) or not (min_len <= len(v.strip()) <= max_len):
        raise ContentError(f"'{key}' must be a string of {min_len}-{max_len} characters")
    return v.strip()


def normalise(raw: dict) -> dict:
    """Validate structure and trim whitespace; raise ContentError if unusable."""
    if not isinstance(raw, dict):
        raise ContentError("content is not an object")
    out = {
        "title": _s(raw, "title", 70, 5),
        "subtitle": _s(raw, "subtitle", 90),
        "intro": _s(raw, "intro", 600, 40),
    }
    sections = raw.get("sections")
    if not isinstance(sections, list) or not 3 <= len(sections) <= 8:
        raise ContentError("need 3-8 sections")
    clean_sections = []
    for sec in sections:
        if not isinstance(sec, dict):
            raise ContentError("section is not an object")
        heading = _s(sec, "heading", 60, 2)
        items = sec.get("items")
        if not isinstance(items, list) or not 4 <= len(items) <= 12:
            raise ContentError(f"section '{heading}' needs 4-12 items")
        clean_items = []
        for it in items:
            if not isinstance(it, str) or not 3 <= len(it.strip()) <= 120:
                raise ContentError(f"bad item in '{heading}'")
            clean_items.append(it.strip())
        clean_sections.append({"heading": heading, "items": clean_items})
    out["sections"] = clean_sections

    listing = raw.get("listing") or {}
    bullets = listing.get("bullet_points")
    tags = listing.get("tags")
    if not isinstance(bullets, list) or not 3 <= len(bullets) <= 6:
        raise ContentError("listing needs 3-6 bullet_points")
    if not isinstance(tags, list) or not 3 <= len(tags) <= 10:
        raise ContentError("listing needs 3-10 tags")
    out["listing"] = {
        "description": _s(listing, "description", 1500, 200),
        "bullet_points": [str(b).strip() for b in bullets],
        "tags": [str(t).strip().lower()[:40] for t in tags],
    }
    promo = raw.get("promo") or {}
    out["promo"] = {
        "short_post": _s(promo, "short_post", 280, 20),
        "pin_title": _s(promo, "pin_title", 100, 5),
        "pin_description": _s(promo, "pin_description", 500, 20),
    }
    return out


def generate(brief: Brief, llm: LLM, retries: int = 2) -> dict:
    prompt = build_prompt(brief)
    last: Exception | None = None
    for _ in range(retries + 1):
        try:
            return normalise(llm.generate_json(prompt, SYSTEM, schema=CONTENT_SCHEMA, task="product"))
        except ContentError as exc:
            last = exc
            prompt = build_prompt(brief) + f"\nYour previous answer was rejected: {exc}. Fix it.\n"
    raise ContentError(f"model failed to produce valid content: {last}")
