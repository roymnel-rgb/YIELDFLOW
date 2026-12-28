"""Known problems, in plain English, with what to do about each.

Shared by the Control Center and the marketplace statuses so the owner reads
the same advice everywhere. Matched case-insensitively against an error's
text; the first match wins.
"""
from __future__ import annotations

import re

HINTS = [
    (r"cloudflare|ray id|blocked|security check|captcha",
     "The website's security check stopped the automated browser. Upload this one by hand with the copy-paste helper "
     "(Marketplaces tab, Your turn), then paste the product link there."),
    (r"ollama|local ai|llm_unavailable|connection refused.*11434",
     "The local AI (Ollama) isn't answering. Restarting the laptop usually fixes it; YieldFlow retries by itself."),
    (r"database is locked",
     "YieldFlow was busy saving something. Try again in a minute."),
    (r"not set up|not configured|store setup|admin_token",
     "Your own store isn't set up yet. Follow SETUP_CHECKLIST.md (free Cloudflare and PayPal test app), then run the store setup once."),
    (r"access token",
     "Gumroad no longer accepts the saved access token. Make a new one in Gumroad (Settings, Advanced, Applications) and paste it in the "
     "Marketplaces tab."),
    (r"payout method|payment method",
     "Gumroad publishes only when it knows how to pay you. In Gumroad, open Settings, then Payments, and add a payout method."),
    (r"sign[ -]?in|log[ -]?in|session expired|2fa|two-factor",
     "A website needs you to sign in. Sign in yourself in the YieldFlow browser window, then press Retry."),
    (r"originality|original|shared 5-word",
     "The product was too similar to another one. Press Retry to have it rewritten, or Reject it."),
    (r"answered (?:429|5\d\d)|too many requests|busy",
     "The website was busy. YieldFlow waits a while and tries again by itself."),
    (r"timed? ?out|temporarily unavailable|urlopen error|name or service not known|network is unreachable|not reachable",
     "A website didn't answer. Check the laptop is online; YieldFlow retries by itself."),
    (r"duplicate|already listed|already recorded|already belongs",
     "This looks like it is already listed there. Check the marketplace and delete any extra copy yourself."),
]


def hint(text: str | None) -> str | None:
    """What to do about a known problem, or None."""
    for pattern, advice in HINTS if text else ():
        if re.search(pattern, text, re.IGNORECASE):
            return advice
    return None
