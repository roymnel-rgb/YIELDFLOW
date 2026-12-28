"""NOT USED since 2026-12-18: Payhip refuses automated browsers, so nothing in
YieldFlow opens this any more (docs/PAYHIP_HELPER.md). Kept, with its tests, in
case Payhip ever allows it.

Payhip upload helper: fills in Payhip's "add product" form for the owner.

The owner chose this on 2026-12-17 to remove the manual Payhip step. Why it is
done in a browser: Payhip's public API cannot create products (it covers only
coupons and licence keys; payhip.com/api-reference, checked 2026-12-16).
Payhip's terms of service (payhip.com/terms, last updated 19 February 2018)
contain no clause about automated access; re-check them before changing this.

Rules this helper keeps:
- It runs only on the owner's laptop, in a visible browser window with
  YieldFlow's own profile folder (~/yieldflow-data/browser-profile, private
  to the user), through the guarded engine in ``yieldflow.browser``.
- It never types, stores or reads a password. The owner signs in by hand the
  first time (including any CAPTCHA or 2-step code); the profile remembers it.
- It never solves CAPTCHAs, bot checks or 2-step codes. If Payhip shows one,
  it notifies the owner and waits.
- It never adds a product whose exact title (or the listing's title) is
  already on Payhip.
- In "review" mode (the default) it fills everything in and leaves the final
  "Add Product" click to the owner. In "auto" mode it clicks it.
- It reads the new product's link from the page and records it with
  pipeline.mark_published(), so the store and reports know it is live.
"""
from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

from ..browser.engine import INSTALL_HINT, BrowserEngine, BrowserError, HumanCheck, detect_human_check, profile_dir, window_closed

class PayhipHelperError(RuntimeError):
    pass


BLOCKED_HELP = (
    "Payhip's security service refused YieldFlow's browser, so it can't add products there. Add the product in your "
    "normal browser with the steps in its PUBLISH-ON-PAYHIP.md (in ~/yieldflow-data/listing-queue/), then run: "
    "yieldflow mark-published <product> <its link>"
)


class PayhipOwnerNeeded(PayhipHelperError):
    """Sign-in, CAPTCHA or 2-step check that only the owner can do."""


class PayhipWindowClosed(PayhipOwnerNeeded):
    """The owner closed YieldFlow's browser window."""


SIGN_IN_CLOSED = (
    "The YieldFlow browser window was closed, so sign-in stopped. Nothing was lost and nothing was uploaded.\n"
    "Payhip has been refusing this window, so the easier way is: yieldflow paste <product>\n"
    "To try the window again: yieldflow payhip signin"
)
UPLOAD_CLOSED = (
    "The YieldFlow browser window was closed, so the upload stopped. Your product files are safe.\n"
    "If 'Add Product' had already been clicked, check your Payhip products first. If it's there, run: "
    "yieldflow mark-published {pid} <its link>\n"
    "Otherwise try again with: yieldflow payhip upload {pid}   or add it yourself with: yieldflow paste {pid}"
)


def manual_steps(pid: str) -> str:
    return f"Add it to Payhip in your normal browser with: yieldflow paste {pid}"


def load_selectors(home: Path | None = None) -> dict:
    sel = tomllib.loads((resources.files("yieldflow") / "publishing" / "payhip_selectors.toml").read_text())
    if home is not None:
        override = home / "payhip-selectors.toml"
        if override.exists():
            sel.update(tomllib.loads(override.read_text()))
    return sel


def find(page, spec: str):
    """Turn a selector spec from payhip_selectors.toml into a Playwright locator."""
    if spec.startswith("label="):
        return page.get_by_label(spec[6:], exact=False)
    m = re.fullmatch(r"role=(\w+)\[name=['\"](.+)['\"]\]", spec)
    if m:
        return page.get_by_role(m.group(1), name=m.group(2))
    if spec.startswith("text="):
        return page.get_by_text(spec[5:], exact=False)
    return page.locator(spec)


@dataclass
class Listing:
    product_id: str
    title: str
    price: float
    description: str
    files: list[Path]
    cover: Path
    folder: Path
    product_title: str = ""         # what an older listing of the same product may be called

    @classmethod
    def from_queue(cls, folder: Path) -> "Listing":
        data = json.loads((folder / "listing.json").read_text())
        files = [folder / "upload-these-files" / f for f in data["files"]]
        for f in files:
            if not f.exists():
                raise PayhipHelperError(f"missing file {f}")
        return cls(
            product_id=data["product_id"],
            title=data["title"],
            price=float(data["price"]),
            description=data["description"],
            files=files,
            cover=folder / data["cover_image"],
            folder=folder,
            product_title=data.get("product_title", ""),
        )


@dataclass
class Result:
    product_id: str
    url: str | None = None
    status: str = "pending"          # uploaded | left_for_review | duplicate | failed
    detail: str = ""
    screenshot: str | None = None


@dataclass
class PayhipUploader:
    profile_dir: Path
    selectors: dict
    mode: str = "review"              # review | auto
    headless: bool = False            # always visible on the laptop; headless only in tests
    sign_in_wait_s: int = 600
    review_wait_s: int = 900
    action_timeout_ms: int = 20000
    log: object = print
    executable_path: str | None = None
    check_duplicates: bool = True     # never add a second product with the same title
    _engine: object = field(default=None, repr=False)

    def __post_init__(self):
        if self.mode not in ("review", "auto"):
            raise ValueError("mode must be 'review' or 'auto'")

    # -- browser lifecycle (BrowserEngine adds the money-page and site guards)
    def __enter__(self):
        self._engine = BrowserEngine(
            self.profile_dir, ["payhip.com"], headless=self.headless, executable_path=self.executable_path,
            action_timeout_ms=self.action_timeout_ms, human_wait_s=self.sign_in_wait_s, log=self.log,
        )
        try:
            self._engine.__enter__()
        except BrowserError as exc:
            raise PayhipHelperError(str(exc)) from exc
        return self

    def __exit__(self, *exc):
        if self._engine:
            self._engine.__exit__(*exc)

    @property
    def context(self):
        return self._engine.context

    def page(self):
        return self._engine.page()

    # -- steps
    def _url_matches(self, url: str, key: str) -> bool:
        return any(p in url for p in self.selectors[key])

    def _signed_in(self, page) -> bool:
        return self._url_matches(page.url, "signed_in_url_patterns") and not self._url_matches(page.url, "sign_in_url_patterns")

    def ensure_signed_in(self, page) -> None:
        self._engine.goto(page, self.selectors["products_url"])
        page.wait_for_timeout(1500)  # let any sign-in redirect happen first
        try:
            self._engine.wait_for_human(page, self._signed_in, "Payhip", wait_s=self.sign_in_wait_s)
        except HumanCheck as exc:
            if exc.kind == "blocked":
                raise PayhipOwnerNeeded(BLOCKED_HELP) from exc
            raise PayhipOwnerNeeded("Not signed in to Payhip in time (sign-in, CAPTCHA or 2-step check). "
                                    "Run `yieldflow payhip signin` when you're ready.") from exc

    def _human_pause(self, page) -> None:
        """A CAPTCHA or 2-step check mid-way: hand over to the owner."""
        if detect_human_check(page) in ("blocked", "captcha", "two_factor"):
            try:
                self._engine.wait_for_human(page, lambda p: True, "Payhip", wait_s=self.sign_in_wait_s)
            except HumanCheck as exc:
                raise PayhipOwnerNeeded(BLOCKED_HELP if exc.kind == "blocked" else str(exc)) from exc

    def already_listed(self, page, title: str) -> bool:
        """Duplicate guard: is a product with exactly this title on the products page?"""
        self._engine.goto(page, self.selectors["products_url"])
        page.wait_for_load_state()
        return page.get_by_text(title, exact=True).count() > 0

    def _set_file(self, page, key: str, index_key: str, paths: list[Path]) -> None:
        loc = find(page, self.selectors[key])
        loc.nth(int(self.selectors.get(index_key, 0))).set_input_files([str(p) for p in paths])

    def fill_form(self, page, listing: Listing) -> None:
        s = self.selectors
        self._engine.goto(page, s["products_url"])
        find(page, s["add_new_product"]).first.click()
        find(page, s["digital_product"]).first.click()
        page.wait_for_load_state()
        self._set_file(page, "product_files_input", "product_files_index", listing.files)
        BrowserEngine.fill(find(page, s["title"]).first, listing.title)
        BrowserEngine.fill(find(page, s["price"]).first, f"{listing.price:.2f}")
        editor = find(page, s["description"]).first
        editor.click()
        page.keyboard.insert_text(listing.description)
        if listing.cover.exists():
            self._set_file(page, "cover_image_input", "cover_image_index", [listing.cover])

    def _find_link(self, page) -> str | None:
        m = re.search(self.selectors["product_link_regex"], page.content())
        return m.group(0) if m else None

    def upload(self, listing: Listing) -> Result:
        page = self.page()
        res = Result(listing.product_id)
        try:
            self.ensure_signed_in(page)
            same = next((t for t in dict.fromkeys([listing.title, listing.product_title]) if t and self.already_listed(page, t)),
                        None) if self.check_duplicates else None
            if same:
                res.status = "duplicate"
                res.detail = (f"A Payhip product called '{same}' already exists, so YieldFlow did not add "
                              f"another. If it is this one, run: yieldflow mark-published {listing.product_id} <its link>")
                return res
            self.fill_form(page, listing)
            self._human_pause(page)
            if self.mode == "auto":
                find(page, self.selectors["add_product_button"]).first.click()
                page.wait_for_load_state()
                self._human_pause(page)
                deadline = time.time() + 60
            else:
                self.log(f"'{listing.title}' is filled in. Check it in the browser window, then click Add Product. "
                         "YieldFlow will notice and record the link.")
                deadline = time.time() + self.review_wait_s
            while time.time() < deadline:
                link = self._find_link(page)
                if link:
                    res.url, res.status = link, "uploaded"
                    return res
                page.wait_for_timeout(1000)
            res.status = "left_for_review" if self.mode == "review" else "failed"
            res.detail = "No Payhip product link appeared. If you saved it, run: yieldflow mark-published " \
                         f"{listing.product_id} <link>"
        except PayhipHelperError:
            raise
        except Exception as exc:  # page changed, element missing, timeout...
            if window_closed(exc):
                raise PayhipWindowClosed(UPLOAD_CLOSED.format(pid=listing.product_id)) from None
            res.status = "failed"
            res.detail = f"{type(exc).__name__}: {str(exc)[:400]}"
            shot = listing.folder / "payhip-helper-error.png"
            try:
                page.screenshot(path=str(shot), full_page=True)
                res.screenshot = str(shot)
            except Exception:
                pass
        return res


def sign_in_only(cfg, log=print) -> None:
    """Open the helper's browser so the owner can sign in to Payhip once."""
    with PayhipUploader(profile_dir(cfg.home), load_selectors(cfg.home), log=log) as up:
        try:
            up.ensure_signed_in(up.page())
        except PayhipHelperError:
            raise
        except Exception as exc:
            if window_closed(exc):
                raise PayhipWindowClosed(SIGN_IN_CLOSED) from None
            raise
        log("Signed in. YieldFlow's Payhip browser will remember this.")


def upload_queue(conn, cfg, ids: list[str] | None = None, mode: str = "review", uploader: PayhipUploader | None = None, log=print) -> list[Result]:
    """Upload products waiting in the listing queue and record their links."""
    from .. import pipeline, progress
    from ..db import log_event

    sql = "SELECT id FROM products WHERE stage IN ('awaiting_publish', 'published') AND payhip_url IS NULL"
    rows = [r["id"] for r in conn.execute(sql + " ORDER BY created_at, id")]
    todo = [i for i in rows if not ids or i in ids]
    if ids:
        unknown = set(ids) - set(rows)
        if unknown:
            raise PayhipHelperError(f"not waiting for Payhip: {', '.join(sorted(unknown))}")
    if not todo:
        return []
    own = uploader is None
    uploader = uploader or PayhipUploader(profile_dir(cfg.home), load_selectors(cfg.home), mode=mode, log=log)
    results = []
    if own:
        uploader.__enter__()
    try:
        for pid in todo:
            listing = Listing.from_queue(cfg.queue_dir / pid)
            progress.update(conn, "publish", detail=f"Payhip: uploading {listing.title}")
            res = uploader.upload(listing)
            if res.url:
                pipeline.mark_published(conn, cfg, pid, res.url)
            with conn:
                log_event(conn, pid, f"payhip_helper:{res.status}", res.url or res.detail)
            results.append(res)
            if res.status == "failed":
                break  # a page change will fail the rest the same way
    finally:
        if own:
            uploader.__exit__(None, None, None)
    return results
