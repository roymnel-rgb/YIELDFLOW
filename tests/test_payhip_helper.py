"""Payhip upload helper against a STAND-IN Payhip site (TEST FIXTURE).

Every payhip.com request is answered locally by the fake pages below, so no
real Payhip account or network is used. The real Payhip form must still be
checked once with the owner (see docs/PAYHIP_HELPER.md).
Needs Playwright with Chromium; skipped otherwise.
"""
from __future__ import annotations

import os
import urllib.parse

import pytest
from conftest import FakeLLM, write_brief

from yieldflow import pipeline
from yieldflow.publishing import payhip_browser as pb

playwright = pytest.importorskip("playwright.sync_api")

LOGIN = """<html><body><h1>Log in</h1><form><label>Email <input name=email></label>
<label>Password <input type=password name=pw></label></form>
<script>setTimeout(function(){document.cookie='signed_in=1; path=/'; location.href='/products'}, %d)</script></body></html>"""
PRODUCTS = """<html><body><h1>Products</h1><a href="/product/add">Add new product</a></body></html>"""
CHOOSER = """<html><body><a href="/product/add/digital">Digital Product</a> <a href="#">Physical Product</a></body></html>"""
FORM = """<html><body><h1>Add digital product</h1>
<button type=button onclick="document.getElementById('files').click()">Upload product file</button>
<input id=files type=file multiple style="display:none">
<label for=t>Title</label><input id=t>
<label for=p>Price</label><input id=p>
<label>Cover image <input id=cover type=file accept="image/*"></label>
<div id=desc contenteditable="true" style="min-height:40px;border:1px solid #ccc"></div>
<h3>Advanced options</h3>
<button type=button id=save onclick="save()">Add Product</button>
<script>
function save(){
  var f=document.getElementById('files').files;
  var q=new URLSearchParams({title:document.getElementById('t').value, price:document.getElementById('p').value,
    files:Array.from(f).map(function(x){return x.name}).join(','), cover:document.getElementById('cover').files.length,
    desc:document.getElementById('desc').innerText});
  location.href='/product/saved?'+q.toString();
}
</script></body></html>"""
SAVED = """<html><body><p>Product added!</p><p>Share link: <a href="https://payhip.com/b/TeSt1">https://payhip.com/b/TeSt1</a></p></body></html>"""


def _chromium():
    return os.environ.get("YIELDFLOW_CHROMIUM") or None


class FakePayhip:
    """TEST FIXTURE: routes payhip.com to local pages and records what was saved."""

    def __init__(self, login_delay_ms=500, form=FORM):
        self.saved = None
        self.login_delay_ms = login_delay_ms
        self.form = form

    def install(self, context):
        context.route("https://payhip.com/**", self.handle)

    def handle(self, route):
        url = urllib.parse.urlparse(route.request.url)
        cookies = route.request.headers.get("cookie", "")
        signed = "signed_in=1" in cookies
        html = None
        if url.path == "/auth/login":
            html = LOGIN % self.login_delay_ms
        elif not signed:
            html = "<html><body><script>location.href='/auth/login'</script></body></html>"
        elif url.path == "/products":
            html = PRODUCTS
        elif url.path == "/product/add":
            html = CHOOSER
        elif url.path == "/product/add/digital":
            html = self.form
        elif url.path == "/product/saved":
            self.saved = dict(urllib.parse.parse_qsl(url.query))
            html = SAVED
        if html is None:
            return route.fulfill(status=404, body="not found")
        route.fulfill(status=200, content_type="text/html", body=html)


def _uploader(cfg, fake, mode="auto", **kw):
    up = pb.PayhipUploader(cfg.home / "payhip-browser", pb.load_selectors(cfg.home), mode=mode, headless=True,
                           executable_path=_chromium(), log=lambda *_: None, action_timeout_ms=4000, **kw)
    up.__enter__()
    fake.install(up.context)
    return up


def _queued(cfg, conn):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    return "moving-house"


def test_auto_mode_fills_everything_saves_and_records_link(cfg, conn):
    pid = _queued(cfg, conn)
    fake = FakePayhip()
    up = _uploader(cfg, fake)
    try:
        results = pb.upload_queue(conn, cfg, uploader=up)
    finally:
        up.__exit__(None, None, None)
    assert [r.status for r in results] == ["uploaded"], results
    assert results[0].url == "https://payhip.com/b/TeSt1"
    assert fake.saved["title"] == "Moving House Checklist (Printable PDF + Excel)"
    assert fake.saved["price"] == "4.00"
    assert fake.saved["files"] == ("moving-house-a4.pdf,moving-house-editable-bundle.zip,moving-house-planner-a4.pdf,"
                                   "moving-house-planner-us-letter.pdf,moving-house-us-letter.pdf")
    assert fake.saved["cover"] == "1"
    assert "printable moving house checklist" in fake.saved["desc"]
    row = conn.execute("SELECT stage, payhip_url, payhip_key FROM products WHERE id = ?", (pid,)).fetchone()
    assert (row["stage"], row["payhip_url"], row["payhip_key"]) == ("published", "https://payhip.com/b/TeSt1", "TeSt1")
    # profile folder holding the sign-in is private
    assert oct((cfg.home / "payhip-browser").stat().st_mode & 0o777) == "0o700"
    # already on Payhip: nothing left to do
    assert pb.upload_queue(conn, cfg, uploader=up) == []


def test_waits_for_owner_to_sign_in_and_never_types_a_password(cfg, conn):
    _queued(cfg, conn)
    fake = FakePayhip(login_delay_ms=1500)
    up = _uploader(cfg, fake)
    typed = []
    try:
        page = up.page()
        page.on("request", lambda r: typed.append(r.post_data or ""))
        results = pb.upload_queue(conn, cfg, uploader=up)
    finally:
        up.__exit__(None, None, None)
    assert results[0].status == "uploaded"
    assert not any("pw=" in t for t in typed)


def test_review_mode_stops_before_saving(cfg, conn):
    pid = _queued(cfg, conn)
    fake = FakePayhip()
    up = _uploader(cfg, fake, mode="review", review_wait_s=2)
    try:
        results = pb.upload_queue(conn, cfg, uploader=up)
    finally:
        up.__exit__(None, None, None)
    assert results[0].status == "left_for_review"
    assert fake.saved is None, "the owner makes the final click in review mode"
    assert conn.execute("SELECT payhip_url FROM products WHERE id = ?", (pid,)).fetchone()["payhip_url"] is None


def test_changed_page_fails_safely_with_screenshot(cfg, conn):
    pid = _queued(cfg, conn)
    fake = FakePayhip(form=FORM.replace("Add Product", "Create listing"))
    up = _uploader(cfg, fake)
    try:
        results = pb.upload_queue(conn, cfg, uploader=up)
    finally:
        up.__exit__(None, None, None)
    assert results[0].status == "failed"
    assert results[0].screenshot and os.path.exists(results[0].screenshot)
    assert conn.execute("SELECT stage FROM products WHERE id = ?", (pid,)).fetchone()["stage"] == "awaiting_publish"


def test_selector_override_file_fixes_a_renamed_button(cfg, conn):
    _queued(cfg, conn)
    (cfg.home / "payhip-selectors.toml").write_text('add_product_button = "role=button[name=\'Create listing\']"\n')
    fake = FakePayhip(form=FORM.replace("Add Product", "Create listing"))
    up = _uploader(cfg, fake)
    try:
        results = pb.upload_queue(conn, cfg, uploader=up)
    finally:
        up.__exit__(None, None, None)
    assert results[0].status == "uploaded"


def test_duplicate_title_on_payhip_is_not_added_again(cfg, conn):
    pid = _queued(cfg, conn)
    fake = FakePayhip()
    global PRODUCTS
    listed = PRODUCTS.replace("</body>", "<ul><li>Moving House Checklist</li></ul></body>")
    original, PRODUCTS = PRODUCTS, listed
    up = _uploader(cfg, fake)
    try:
        results = pb.upload_queue(conn, cfg, uploader=up)
    finally:
        up.__exit__(None, None, None)
        PRODUCTS = original
    assert results[0].status == "duplicate"
    assert fake.saved is None
    assert conn.execute("SELECT stage FROM products WHERE id = ?", (pid,)).fetchone()["stage"] == "awaiting_publish"


def test_payout_pages_are_blocked_on_payhip(cfg, conn):
    fake = FakePayhip()
    up = _uploader(cfg, fake)
    try:
        page = up.page()
        with pytest.raises(Exception):
            up._engine.goto(page, "https://payhip.com/settings/payouts")
    finally:
        up.__exit__(None, None, None)


def test_refusal_page_stops_at_once_with_manual_steps(tmp_path):
    """TEST FIXTURE of the Cloudflare page Payhip showed on 2026-12-19."""
    import time

    with pb.PayhipUploader(tmp_path / "p", pb.load_selectors(), headless=True, executable_path=_chromium(),
                           sign_in_wait_s=60, log=lambda m: None) as up:
        up.context.route("https://payhip.com/**", lambda r: r.fulfill(
            status=403, content_type="text/html", body="<h1>Sorry, you have been blocked</h1><h2>You are unable to access payhip.com</h2>"))
        start = time.time()
        with pytest.raises(pb.PayhipOwnerNeeded, match="mark-published"):
            up.ensure_signed_in(up.page())
        assert time.time() - start < 30


@pytest.mark.parametrize("step", ["signin", "upload"])
def test_closing_the_window_gives_a_plain_message(cfg, conn, monkeypatch, step):
    real = pb.PayhipUploader
    up_kwargs = dict(headless=True, executable_path=_chromium(), sign_in_wait_s=60)

    class Closing(real):
        def ensure_signed_in(self, page):
            self.context.close()  # the owner closes the window
            page.wait_for_timeout(1000)

    monkeypatch.setattr(pb, "PayhipUploader", lambda *a, **k: Closing(*a, **{**k, **up_kwargs}))
    if step == "signin":
        with pytest.raises(pb.PayhipWindowClosed, match="Nothing was lost"):
            pb.sign_in_only(cfg, log=lambda m: None)
        return
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    with pytest.raises(pb.PayhipWindowClosed, match="yieldflow paste moving-house"):
        pb.upload_queue(conn, cfg, log=lambda m: None)
    row = conn.execute("SELECT stage, payhip_url FROM products").fetchone()
    assert row["stage"] == "awaiting_publish" and row["payhip_url"] is None
