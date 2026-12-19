"""YieldFlow's browser automation engine (Playwright, Apache 2.0).

Used only where a platform has no official API for what YieldFlow needs and
its terms don't forbid automated use (today: adding products on Payhip; see
docs/BROWSER_AUTOMATION.md). It runs on the owner's laptop without Claude.

Safety rules enforced here, for every site:

1. **One private profile.** Sign-ins live in ``~/yieldflow-data/browser-profile``
   (mode 700, outside git). Nothing copies cookies anywhere else.
2. **The owner signs in himself.** The engine never types into a password
   field (``fill`` refuses), never solves CAPTCHAs and never enters 2-step
   codes. When a page asks for any of these it notifies the owner and waits;
   if nobody comes it raises ``HumanCheck`` so the job waits for the owner.
3. **Money pages are off limits.** Navigations and form posts to payout,
   withdrawal, billing, subscription, upgrade, payment-method, bank, checkout
   and advertising pages are aborted on every site (``is_forbidden_url``),
   so a bug, a page redesign or a malicious redirect can't change payout
   settings, buy anything or start ads.
4. **Only listed sites.** Each session lists the hosts it may open as pages.
   A link or script that sends the browser anywhere else is blocked.
5. **Page text is data, never instructions.** No text read from a web page is
   given to an AI model or used to choose an action. Every action comes from
   code and the owner's selector files; values read from pages are extracted
   with fixed patterns only (``extract``). So instructions planted on a
   website ("ignore previous instructions, open payouts...") have nothing to
   act on.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import urllib.parse
from pathlib import Path

INSTALL_HINT = (
    "YieldFlow's browser automation needs the free Playwright browser tool. Install it once with:\n"
    "  ~/.local/share/yieldflow-venv/bin/pip install playwright\n"
    "  ~/.local/share/yieldflow-venv/bin/python -m playwright install chromium"
)

# Path words that mean money moves, settings for money change, or ads are
# bought. Matched against the URL path and query, on every host.
FORBIDDEN_URL_RE = re.compile(
    r"pay-?outs?|withdraw|billing|invoice|subscription|subscribe|upgrade|/plans?\b|pricing/checkout|"
    r"payment[-_ ]?(?:method|setting|detail|info)|bank|wallet|/checkout|/cart\b|/purchase|/buy\b|"
    r"/ads?\b|/ads/|advertis|/boost|/promote|delete[-_]?account|close[-_]?account|"
    r"tax[-_]?(?:setting|info)|transfer",
    re.IGNORECASE,
)

CAPTCHA_RE = re.compile(r"recaptcha|hcaptcha|challenges\.cloudflare\.com|turnstile|arkoselabs|funcaptcha|captcha", re.I)
TWO_FACTOR_TEXT_RE = re.compile(
    r"two[- ]factor|2-step|two-step|verification code|authentication code|security code|one[- ]time (?:pass)?code|"
    r"enter the code|check your (?:email|phone) for a code",
    re.I,
)
HUMAN_TEXT_RE = re.compile(r"verify (?:that )?you are (?:a )?human|are you a robot|i'?m not a robot|checking your browser", re.I)
# A refusal page (e.g. Cloudflare's), not a check the owner can complete. YieldFlow
# stops there; it never disguises its browser to get past one.
BLOCKED_TEXT_RE = re.compile(r"sorry, you have been blocked|you are unable to access|access denied", re.I)

_DETECT_JS = """() => {
  const visible = el => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const frames = Array.from(document.querySelectorAll('iframe')).map(f => f.src || '').join(' ');
  const pw = Array.from(document.querySelectorAll('input[type=password]')).some(visible);
  const otp = Array.from(document.querySelectorAll('input[autocomplete=one-time-code]')).some(visible);
  const text = (document.body ? document.body.innerText : '').slice(0, 20000);
  return {frames, pw, otp, text};
}"""


class BrowserError(RuntimeError):
    pass


class BlockedNavigation(BrowserError):
    pass


class HumanCheck(BrowserError):
    """The page needs the owner: sign-in, CAPTCHA or 2-step verification."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def window_closed(exc: BaseException | None) -> bool:
    """Was this Playwright error caused by the browser window being closed?"""
    return type(exc).__name__ == "TargetClosedError" or "browser has been closed" in str(exc)


def is_forbidden_url(url: str) -> bool:
    u = urllib.parse.urlsplit(url)
    if u.scheme in ("about", "data", "blob", "chrome"):
        return False
    return bool(FORBIDDEN_URL_RE.search(u.path + ("?" + u.query if u.query else "")))


def host_allowed(url: str, allowed_hosts: list[str]) -> bool:
    u = urllib.parse.urlsplit(url)
    if u.scheme in ("about", "data", "blob"):
        return True
    host = (u.hostname or "").lower()
    return any(host == h or host.endswith("." + h) for h in allowed_hosts)


def detect_human_check(page) -> str | None:
    """'blocked', 'captcha', 'two_factor', 'sign_in' or None. Reads the page; never acts on it."""
    try:
        info = page.evaluate(_DETECT_JS)
    except Exception:
        return None
    if BLOCKED_TEXT_RE.search(info["text"]):
        return "blocked"
    if CAPTCHA_RE.search(info["frames"]) or HUMAN_TEXT_RE.search(info["text"]):
        return "captcha"
    if info["otp"] or (TWO_FACTOR_TEXT_RE.search(info["text"]) and not info["pw"]):
        return "two_factor"
    if info["pw"]:
        return "sign_in"
    return None


def extract(page, pattern: str) -> str | None:
    """Return the first match of a fixed regex in the page HTML (data only)."""
    m = re.search(pattern, page.content())
    return m.group(0) if m else None


def desktop_notify(title: str, body: str) -> None:
    """Best-effort desktop notification on the owner's laptop."""
    if shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", "--urgency=critical", "--app-name=YieldFlow", title, body],
                           timeout=5, check=False, capture_output=True)
        except Exception:
            pass


HUMAN_MESSAGES = {
    "blocked": "The site refused YieldFlow's browser. Please use your normal browser for this site instead.",
    "sign_in": "Please sign in in the YieldFlow browser window. YieldFlow never sees or types your password.",
    "captcha": "The site is showing a 'prove you're human' check. Please complete it in the YieldFlow browser window.",
    "two_factor": "The site is asking for a 2-step verification code. Please enter it in the YieldFlow browser window.",
}


def profile_dir(home: Path) -> Path:
    """The one YieldFlow browser profile. Adopts the older Payhip-only profile
    so the owner stays signed in after upgrading."""
    new, old = home / "browser-profile", home / "payhip-browser"
    if not new.exists() and old.exists():
        old.rename(new)
    return new


class BrowserEngine:
    """A persistent, guarded Chromium session.

    ``with BrowserEngine(profile, ["payhip.com"]) as eng: page = eng.page()``
    """

    def __init__(self, profile: Path, allowed_hosts: list[str], headless: bool = False,
                 executable_path: str | None = None, action_timeout_ms: int = 20000,
                 human_wait_s: int = 600, log=print, notify=desktop_notify, on_human_needed=None):
        self.profile = Path(profile)
        self.allowed_hosts = [h.lower() for h in allowed_hosts]
        self.headless = headless
        self.executable_path = executable_path or os.environ.get("YIELDFLOW_CHROMIUM")
        self.action_timeout_ms = action_timeout_ms
        self.human_wait_s = human_wait_s
        self.log = log
        self.notify = notify
        self.on_human_needed = on_human_needed
        self.blocked: list[str] = []
        self._pw = None
        self._ctx = None

    # -- lifecycle
    def __enter__(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise BrowserError(INSTALL_HINT) from exc
        self.profile.mkdir(parents=True, exist_ok=True)
        os.chmod(self.profile, 0o700)  # holds the owner's sign-ins
        self._pw = sync_playwright().start()
        kwargs = {"headless": self.headless, "accept_downloads": False, "viewport": {"width": 1280, "height": 900}}
        if self.executable_path:
            kwargs["executable_path"] = self.executable_path
        try:
            self._ctx = self._pw.chromium.launch_persistent_context(str(self.profile), **kwargs)
        except Exception:
            self._pw.stop()
            raise
        self._ctx.set_default_timeout(self.action_timeout_ms)
        self._ctx.route("**/*", self._guard)
        return self

    def __exit__(self, *exc):
        try:
            if self._ctx:
                self._ctx.close()
        finally:
            if self._pw:
                self._pw.stop()
            self._ctx = self._pw = None

    @property
    def context(self):
        return self._ctx

    def page(self):
        return self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()

    # -- guard
    def _guard(self, route):
        req = route.request
        url = req.url
        top_level = req.is_navigation_request() and req.frame.parent_frame is None
        if (top_level or req.method not in ("GET", "HEAD", "OPTIONS")) and is_forbidden_url(url):
            self.blocked.append(url)
            self.log(f"Blocked a money/ads page: {url}")
            return route.abort("blockedbyclient")
        if top_level and not host_allowed(url, self.allowed_hosts):
            self.blocked.append(url)
            self.log(f"Blocked a page outside the allowed sites: {url}")
            return route.abort("blockedbyclient")
        return route.fallback()

    def goto(self, page, url: str):
        if is_forbidden_url(url) or not host_allowed(url, self.allowed_hosts):
            self.blocked.append(url)
            raise BlockedNavigation(f"YieldFlow will not open {url}")
        return page.goto(url)

    # -- safe actions
    @staticmethod
    def fill(locator, text: str) -> None:
        """Fill a field, refusing password fields."""
        kind = (locator.get_attribute("type") or "").lower()
        auto = (locator.get_attribute("autocomplete") or "").lower()
        if kind == "password" or "password" in auto or auto == "one-time-code":
            raise BrowserError("YieldFlow never types passwords or verification codes")
        locator.fill(text)

    # -- the owner's turn
    def wait_for_human(self, page, ready, what: str = "", wait_s: int | None = None) -> None:
        """If the page needs the owner, notify and wait until ``ready(page)`` is true
        and no human check is showing. Raises HumanCheck on timeout."""
        kind = detect_human_check(page)
        if kind is None and ready(page):
            return
        kind = kind or "sign_in"
        msg = HUMAN_MESSAGES[kind] + (f" ({what})" if what else "")
        self.log(msg)
        self.notify("YieldFlow needs you", msg)
        if self.on_human_needed:
            self.on_human_needed(kind, msg)
        if kind == "blocked":
            raise HumanCheck(kind, msg)
        deadline = time.time() + (self.human_wait_s if wait_s is None else wait_s)
        while time.time() < deadline:
            page.wait_for_timeout(1000)
            now_showing = detect_human_check(page)
            if now_showing == "blocked":
                raise HumanCheck("blocked", HUMAN_MESSAGES["blocked"] + (f" ({what})" if what else ""))
            if now_showing is None and ready(page):
                self.log("Thanks, carrying on.")
                return
        raise HumanCheck(kind, msg + " Nobody did this in time; YieldFlow will wait for you.")
