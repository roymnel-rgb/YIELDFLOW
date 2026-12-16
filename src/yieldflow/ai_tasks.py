"""Grounded local-AI tasks beyond product writing.

Each task gives the model *real* input (measured signals, real competitor
prices, the price YieldFlow's own rules chose) and asks it to analyse,
summarise or write copy about that input only. The model is never asked to
estimate demand, invent prices or predict sales (CLAUDE.md: LLM output is not
evidence). ``check_grounded`` verifies that every number in the answer already
appears in the input, so invented statistics are caught mechanically.

The pipeline currently uses only ``generator.generate``; these tasks exist so
the model choice and settings are tuned and benchmarked for every job
YieldFlow will hand to it (``yieldflow llm-bench``).
"""
from __future__ import annotations

import json
import re

from .llm import LLM

NUM_RE = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?")

GROUNDING_RULES = (
    "Use only the facts and numbers given in the input. Never invent statistics, "
    "market sizes, sales figures, prices or percentages. If the input does not support "
    "a conclusion, say the data is insufficient. Reply with a single JSON object only."
)


def _numbers(text: str) -> set[str]:
    out = set()
    for n in NUM_RE.findall(text):
        n = n.replace(",", "")
        try:
            f = float(n)
        except ValueError:
            continue
        out.add(f"{f:g}")
    return out


def check_grounded(output: dict, source: object, allowed: tuple[str, ...] = ()) -> list[str]:
    """Numbers in ``output`` that do not occur in ``source``. Empty list = grounded.

    Small counting numbers (1-10) are allowed because the model naturally uses
    them for ranks and list positions.
    """
    have = _numbers(json.dumps(source)) | {f"{i:g}" for i in range(0, 11)} | set(allowed)
    return sorted(_numbers(json.dumps(output)) - have)


class GroundingError(ValueError):
    """The model kept using numbers that are not in its input."""


def grounded_call(llm: LLM, prompt: str, schema: dict, task: str, source: object, retries: int = 1) -> dict:
    """Ask, check every number against ``source``, and re-ask once if needed.

    An answer that still contains invented numbers is rejected, never used.
    """
    ask = prompt
    for _ in range(retries + 1):
        out = llm.generate_json(ask, GROUNDING_RULES, schema=schema, task=task)
        bad = check_grounded(out, source)
        if not bad:
            return out
        ask = (
            prompt
            + f"\n\nYour previous answer used numbers that are not in the input: {', '.join(bad)}. "
            "Rewrite it using only numbers that appear in the input, or no numbers."
        )
    raise GroundingError(f"model kept inventing numbers: {', '.join(bad)}")


def _arr(items: dict, lo: int, hi: int) -> dict:
    return {"type": "array", "minItems": lo, "maxItems": hi, "items": items}


S = {"type": "string"}

DEMAND_SCHEMA = {
    "type": "object",
    "properties": {
        "ranking": _arr(
            {
                "type": "object",
                "properties": {"topic": S, "signal_ids": _arr({"type": "integer"}, 1, 5), "reason": S},
                "required": ["topic", "signal_ids", "reason"],
            },
            1,
            10,
        ),
        "caveats": S,
    },
    "required": ["ranking", "caveats"],
}


def analyse_demand(llm: LLM, signals: list[dict]) -> dict:
    """Rank candidate topics from measured signals, citing signal ids."""
    prompt = (
        "Market research task. Below are measured demand signals (JSON). Rank the topics "
        "from most to least promising for an evergreen printable digital product. Prefer steady "
        "year-round interest (low seasonality) and higher traffic. Cite the signal ids you relied on. "
        "In 'caveats' say what this data cannot tell us (for example purchase intent).\n\n"
        f"Signals:\n{json.dumps(signals, indent=1)}"
    )
    return grounded_call(llm, prompt, DEMAND_SCHEMA, "analysis", signals)


OPPORTUNITY_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["pursue", "watch", "skip"]},
        "strengths": _arr(S, 1, 4),
        "risks": _arr(S, 1, 4),
        "product_angle": S,
    },
    "required": ["verdict", "strengths", "risks", "product_angle"],
}


def evaluate_opportunity(llm: LLM, topic: str, signals: list[dict], competitor_prices: list[float]) -> dict:
    data = {"topic": topic, "signals": signals, "competitor_prices_usd": competitor_prices}
    prompt = (
        "Commercial opportunity evaluation. Decide whether YieldFlow should make a printable "
        "checklist product on this topic: 'pursue', 'watch' or 'skip'. Base it only on the input. "
        "Suggest one specific product angle that differs from a generic checklist.\n\n"
        + json.dumps(data, indent=1)
    )
    return grounded_call(llm, prompt, OPPORTUNITY_SCHEMA, "analysis", data)


PRICE_SCHEMA = {
    "type": "object",
    "properties": {"summary": S, "owner_note": S},
    "required": ["summary", "owner_note"],
}


def explain_price(llm: LLM, decision: dict) -> dict:
    """Pricing analysis: explain a price that ``pricing.decide`` already chose.

    The model never picks the price; YieldFlow's documented rules do.
    """
    prompt = (
        "Pricing analysis. YieldFlow's rules already chose the price below. Explain in plain "
        "English, in 2-3 sentences, why this price was chosen and how it compares with the "
        "competitor prices given. Then write a one-sentence note for the owner. Do not suggest "
        "a different number.\n\n" + json.dumps(decision, indent=1)
    )
    return grounded_call(llm, prompt, PRICE_SCHEMA, "analysis", decision)


AD_SCHEMA = {
    "type": "object",
    "properties": {
        "variants": _arr(
            {
                "type": "object",
                "properties": {"platform": {"type": "string", "enum": ["bluesky", "pinterest", "email"]}, "text": S},
                "required": ["platform", "text"],
            },
            3,
            3,
        )
    },
    "required": ["variants"],
}


def ad_copy(llm: LLM, product: dict) -> dict:
    """Organic marketing copy: one post each for Bluesky, Pinterest and an email blurb."""
    prompt = (
        "Write honest organic marketing copy for this printable product: one Bluesky post "
        "(under 280 characters), one Pinterest description (under 450 characters) and one short "
        "email blurb (under 400 characters). Describe only what is inside the product. No "
        "hashtag spam, no urgency tricks, no claims of popularity, results or guarantees.\n\n"
        + json.dumps(product, indent=1)
    )
    return grounded_call(llm, prompt, AD_SCHEMA, "copy", product)
