"""Payhip upload helper: fills in Payhip's "add product" form for the owner.

The owner chose this on 2026-12-17 to remove the manual Payhip step. Why it is
done in a browser: Payhip's public API cannot create products (it covers only
coupons and licence keys; payhip.com/api-reference, checked 2026-12-16).
Payhip's terms of service (payhip.com/terms, last updated 19 February 2018)
contain no clause about automated access; re-check them before changing this.

Rules this helper keeps:
- It runs only on the owner's laptop, in a visible browser window with its
  own profile folder (~/yieldflow-data/payhip-browser, private to the user).
- It never types, stores or reads a password. The owner signs in by hand the
  first time (including any CAPTCHA or 2-step code); the profile remembers it.
- It never solves CAPTCHAs or bot checks. If Payhip shows one, it waits for
  the owner.
- In "review" mode (the default) it fills everything in and leaves the final
  "Add Product" click to the owner. In "auto" mode it clicks it.
- It reads the new product's link from the page and records it with
  pipeline.mark_published(), so the store and reports know it is live.
"""
from __future__ import annotations

import json
import os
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

INSTALL_HINT = (
    "The Payhip upload helper needs the free Playwright browser tool. Install it once with:\n"
    "  ~/.local/share/yieldflow-venv/bin/pip install playwright\n"
    "  ~/.local/share/yieldflow-venv/bin/python -m playwright install chromium"
)


class PayhipHelperError(RuntimeError):
    pass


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
        )


@dataclass
class Result:
    product_id: str
    url: str | None = None
    status: str = "pending"          # uploaded | left_for_review | failed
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
    _pw: object = field(default=None, repr=False)
    _ctx: object = field(default=None, repr=False)

    def __post_init__(self):
        if self.mode not in ("review", "auto"):
            raise ValueError("mode must be 'review' or 'auto'")

    # -- browser lifecycle
    def __enter__(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise PayhipHelperError(INSTALL_HINT) from exc
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self.profile_dir, 0o700)  # holds the owner's Payhip sign-in
        self._pw = sync_playwright().start()
        kwargs = {"headless": self.headless, "accept_downloads": False, "viewport": {"width": 1280, "height": 900}}
        if self.executable_path or os.environ.get("YIELDFLOW_CHROMIUM"):
            kwargs["executable_path"] = self.executable_path or os.environ["YIELDFLOW_CHROMIUM"]
        self._ctx = self._pw.chromium.launch_persistent_context(str(self.profile_dir), **kwargs)
        self._ctx.set_default_timeout(self.action_timeout_ms)
        return self

    def __exit__(self, *exc):
        try:
            if self._ctx:
                self._ctx.close()
        finally:
            if self._pw:
                self._pw.stop()

    @property
    def context(self):
        return self._ctx

    def page(self):
        return self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()

    # -- steps
    def _url_matches(self, url: str, key: str) -> bool:
        return any(p in url for p in self.selectors[key])

    def ensure_signed_in(self, page) -> None:
        page.goto(self.selectors["products_url"])
        page.wait_for_timeout(1500)  # let any sign-in redirect happen first
        if not self._url_matches(page.url, "sign_in_url_patterns") and self._url_matches(page.url, "signed_in_url_patterns"):
            return
        self.log("Please sign in to Payhip in the browser window that just opened. "
                 "YieldFlow never sees your password. It will carry on by itself once you're in.")
        deadline = time.time() + self.sign_in_wait_s
        while time.time() < deadline:
            page.wait_for_timeout(1000)
            if self._url_matches(page.url, "signed_in_url_patterns") and not self._url_matches(page.url, "sign_in_url_patterns"):
                return
        raise PayhipHelperError("Not signed in to Payhip in time. Run the command again when you're ready.")

    def _set_file(self, page, key: str, index_key: str, paths: list[Path]) -> None:
        loc = find(page, self.selectors[key])
        loc.nth(int(self.selectors.get(index_key, 0))).set_input_files([str(p) for p in paths])

    def fill_form(self, page, listing: Listing) -> None:
        s = self.selectors
        page.goto(s["products_url"])
        find(page, s["add_new_product"]).first.click()
        find(page, s["digital_product"]).first.click()
        page.wait_for_load_state()
        self._set_file(page, "product_files_input", "product_files_index", listing.files)
        find(page, s["title"]).first.fill(listing.title)
        find(page, s["price"]).first.fill(f"{listing.price:.2f}")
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
            self.fill_form(page, listing)
            if self.mode == "auto":
                find(page, self.selectors["add_product_button"]).first.click()
                page.wait_for_load_state()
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
    with PayhipUploader(cfg.home / "payhip-browser", load_selectors(cfg.home), log=log) as up:
        up.ensure_signed_in(up.page())
        log("Signed in. YieldFlow's Payhip browser will remember this.")


def upload_queue(conn, cfg, ids: list[str] | None = None, mode: str = "review", uploader: PayhipUploader | None = None, log=print) -> list[Result]:
    """Upload products waiting in the listing queue and record their links."""
    from .. import pipeline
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
    uploader = uploader or PayhipUploader(cfg.home / "payhip-browser", load_selectors(cfg.home), mode=mode, log=log)
    results = []
    if own:
        uploader.__enter__()
    try:
        for pid in todo:
            listing = Listing.from_queue(cfg.queue_dir / pid)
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
