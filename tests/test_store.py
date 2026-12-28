"""YieldFlow store (laptop side): publishing, price sync, sales ledger, setup.

All store responses here come from FakeStore, a TEST FIXTURE. No real sales.
"""
from __future__ import annotations

import json
import stat
import subprocess

import pytest
from conftest import FakeLLM, write_brief

from yieldflow import config, pipeline, store, store_setup
from yieldflow.db import connect


class FakeStore:
    """TEST FIXTURE standing in for the store's admin API."""

    def __init__(self):
        self.files = {}
        self.products = {}
        self.calls = []
        self.ledger = []
        self.events = []

    def health(self):
        return {"ok": True}

    def put_file(self, pid, name, data):
        self.calls.append(("file", pid, name))
        self.files[(pid, name)] = data
        return {"ok": True}

    def put_product(self, pid, payload):
        self.calls.append(("product", pid, payload["price"]))
        self.products[pid] = payload
        return {"ok": True}

    def sales(self, after_id=0):
        return [s for s in self.ledger if s["id"] > after_id]

    def sale_events(self, after_id=0):
        return [e for e in self.events if e["id"] > after_id]


def _ready_product(cfg, conn):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    return "moving-house"


def test_publish_uploads_files_once_and_syncs_price_changes(cfg, conn):
    pid = _ready_product(cfg, conn)
    fake = FakeStore()
    assert store.push_product(conn, cfg, pid, fake) == "published"
    assert sorted(n for (_, n) in fake.files) == ["moving-house-a4.pdf", "moving-house-editable-bundle.zip", "moving-house-planner-a4.pdf",
                                                  "moving-house-planner-us-letter.pdf", "moving-house-us-letter.pdf"]
    assert all(d.startswith(b"PK\x03\x04" if n.endswith(".zip") else b"%PDF-") for (_, n), d in fake.files.items())
    assert fake.products[pid]["price"] == "4.00"
    row = conn.execute("SELECT stage, store_published_at FROM products WHERE id = ?", (pid,)).fetchone()
    assert row["stage"] == "published" and row["store_published_at"]

    fake.calls.clear()
    assert store.push_product(conn, cfg, pid, fake) == "synced"
    assert fake.calls == [], "nothing changed, nothing sent"

    pipeline.reprice(conn, cfg, pid, override=5.49, override_source="owner")
    store.push_product(conn, cfg, pid, fake)
    assert fake.calls == [("product", pid, "5.49")], "price change sends only the product, not the files"


def test_unfinished_products_cannot_be_published(cfg, conn):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM(), max_steps=1)
    with pytest.raises(ValueError):
        store.push_product(conn, cfg, "moving-house", FakeStore())


def test_auto_publish_switch(cfg, conn):
    pid = _ready_product(cfg, conn)
    fake = FakeStore()
    out = store.sync_products(conn, cfg, fake, include_pending=False)
    assert out["published"] == [] and fake.calls == []
    out = store.sync_products(conn, cfg, fake, include_pending=True)
    assert out["published"] == [pid]


def test_storefront_shows_paypal_checkout_and_sandbox_banner(cfg, conn, home):
    (home / "secrets.toml").write_text('[paypal]\nsandbox_client_id = "PUBLIC-TEST-ID"\nsandbox_client_secret = "SECRET-MUST-NOT-LEAK"\n')
    cfg = config.load(home)
    pid = _ready_product(cfg, conn)
    store.push_product(conn, cfg, pid, FakeStore())
    site = pipeline.rebuild_site(conn, cfg)
    page = (site / "p" / f"{pid}.html").read_text()
    assert "paypal.com/sdk/js?client-id=PUBLIC-TEST-ID" in page
    assert 'id="paypal-buttons" data-product="moving-house"' in page
    assert "Test store" in page
    assert (site / "recover.html").exists() and (site / "store.js").exists()
    for f in site.rglob("*"):
        if f.is_file() and f.suffix in (".html", ".js", ".json"):
            assert "SECRET-MUST-NOT-LEAK" not in f.read_text()


def test_payhip_only_storefront_unchanged_without_store(cfg, conn):
    pid = _ready_product(cfg, conn)
    pipeline.mark_published(conn, cfg, pid, "https://payhip.com/b/AbC1")
    page = (cfg.site_dir / "p" / f"{pid}.html").read_text()
    assert "payhip-buy-button" in page and "paypal.com/sdk" not in page and "Test store" not in page


def _sale(i, env="live", status="completed", gross=499, fee=66, refunded=0, channel="paypal", pid="moving-house"):
    return {"id": i, "channel": channel, "external_id": f"TEST{i}", "order_id": None, "product_id": pid, "gross_cents": gross, "currency": "USD",
            "fee_cents": fee, "net_cents": None if fee is None else gross - fee, "refunded_cents": refunded, "status": status, "buyer_country": "US",
            "env": env, "created_at": "2026-12-16T00:00:00Z", "updated_at": "2026-12-16T00:00:00Z"}


def test_sales_sync_and_report_keep_test_money_separate(conn):
    fake = FakeStore()
    fake.ledger = [
        _sale(1),
        _sale(2, status="refunded", refunded=499),
        _sale(3, env="sandbox"),
        _sale(4, status="disputed"),
        _sale(5, channel="payhip", fee=None),
    ]
    fake.events = [{"id": 1, "sale_id": 4, "kind": "dispute:created", "detail": "TEST", "at": "2026-12-16T00:00:00Z"}]
    assert store.sync_sales(conn, fake) == 5
    rep = store.report(conn, "live")
    usd = rep["currencies"]["USD"]
    assert rep["count"] == 4
    assert usd["gross"] == 499 * 4
    assert usd["refunded"] == 499
    assert usd["fees_unknown"] == 1
    # completed PayPal sale + Payhip sale (fee unknown) - PayPal's fee on the refunded sale, which it keeps
    assert usd["net"] == (499 - 66) + 499 - 66 and usd["held"] == 499 - 66      # disputed: held back, not counted as earned
    assert usd["gross"] - usd["refunded"] - usd["fees"] - usd["held"] == usd["net"]
    assert [a["store_sale_id"] for a in rep["attention"]] == [4]
    text = store.format_report(rep)
    assert "REAL sales: 4" in text and "Needs your attention" in text
    assert store.report(conn, "sandbox")["count"] == 1
    (t,) = store.test_sales(conn)  # only the sandbox one, with amount, product and time
    assert t["amount"] == "4.99 USD" and t["title"] == "moving-house" and "2026" in t["at"]

    # a later refund updates the existing row instead of adding a sale
    fake.ledger[0] = _sale(1, status="refunded", refunded=499)
    store.sync_sales(conn, fake)
    assert conn.execute("SELECT COUNT(*) n FROM sales").fetchone()["n"] == 5
    assert conn.execute("SELECT status FROM sales WHERE store_sale_id = 1").fetchone()["status"] == "refunded"


def test_report_with_no_sales_says_no_data(conn):
    assert "no data yet" in store.format_report(store.report(conn))


# ------------------------------------------------------------------ setup / config

def test_live_needs_both_switches(home):
    (home / "config.toml").write_text('[payments]\nmode = "live"\n')
    assert config.load(home).paypal_env == "sandbox"
    (home / "config.toml").write_text('[payments]\nmode = "live"\ngo_live = true\n')
    assert config.load(home).paypal_env == "live"
    (home / "config.toml").write_text('[payments]\nmode = "sandbox"\ngo_live = true\n')
    assert config.load(home).paypal_env == "sandbox"


def test_missing_requirements_are_plain_english(cfg):
    missing = store_setup.missing_requirements(cfg)
    assert any("pages_project" in m for m in missing)
    assert any("Cloudflare API token" in m for m in missing)
    assert any("PayPal sandbox" in m for m in missing)


def _configured(home):
    (home / "config.toml").write_text(config.DEFAULT_CONFIG.replace('pages_project = ""', 'pages_project = "test-shop"'))
    (home / "secrets.toml").write_text(
        '# test\n[cloudflare]\napi_token = "cf-test"\naccount_id = "acc-test"\n[paypal]\nsandbox_client_id = "PUB"\nsandbox_client_secret = "PP-SECRET"\n'
        '[payhip]\napi_key = "PH-KEY"\n'
    )
    (home / "secrets.toml").chmod(0o600)
    return config.load(home)


class FakeRunner:
    """TEST FIXTURE: records wrangler commands instead of running them."""

    def __init__(self):
        self.cmds = []
        self.secrets_payload = None
        self.d1 = []
        self.kv = []

    def __call__(self, cmd, cwd=None, env=None, capture_output=True, text=True, timeout=None, input=None):
        args = cmd[3:]
        self.cmds.append((args, cwd))
        assert env["CLOUDFLARE_API_TOKEN"] == "cf-test"
        out = ""
        if args[:2] == ["d1", "list"]:
            out = json.dumps(self.d1)
        elif args[:2] == ["d1", "create"]:
            self.d1.append({"name": args[2], "uuid": "d1-test-uuid"})
        elif args[:3] == ["kv", "namespace", "list"]:
            out = json.dumps(self.kv)
        elif args[:3] == ["kv", "namespace", "create"]:
            self.kv.append({"title": args[3], "id": "kv-test-id"})
        elif args[:3] == ["pages", "secret", "bulk"]:
            self.secrets_payload = json.loads(open(args[3]).read())
        return subprocess.CompletedProcess(cmd, 0, out, "")


class FakePayPalHTTP:
    """TEST FIXTURE for the PayPal webhook registration calls."""

    def __init__(self):
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append((req.get_method(), req.full_url, req.data))
        if req.full_url.endswith("/v1/oauth2/token"):
            body = {"access_token": "T"}
        elif req.get_method() == "GET":
            body = {"webhooks": []}
        else:
            body = {"id": "WH-TEST-ID"}

        class R:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps(body).encode()

        return R()


def test_setup_creates_everything_and_keeps_secrets_out_of_files(home, monkeypatch):
    monkeypatch.setattr(store_setup.shutil, "which", lambda name: "/usr/bin/npx")
    cfg = _configured(home)
    conn = connect(cfg.db_path)
    pipeline.rebuild_site(conn, cfg)
    runner, http = FakeRunner(), FakePayPalHTTP()
    msg = store_setup.setup(cfg, runner=runner, opener=http, log=lambda *_: None)
    assert "sandbox" in msg and "https://test-shop.pages.dev" in msg

    ran = [" ".join(a[:3]) for a, _ in runner.cmds]
    assert "d1 create yieldflow-store" in ran and "kv namespace create" in ran
    assert "pages project create" in ran and "d1 execute yieldflow-store" in ran and "pages deploy --project-name" in ran
    assert not any("r2" in " ".join(a) for a, _ in runner.cmds), "R2 needs a paid-plan checkout; never used"

    # webhook registered at the store's URL, sandbox API only
    created = [r for r in http.requests if r[0] == "POST" and r[1].endswith("/v1/notifications/webhooks")][0]
    assert created[1].startswith("https://api-m.sandbox.paypal.com")
    assert json.loads(created[2])["url"] == "https://test-shop.pages.dev/api/webhooks/paypal"

    # secrets went to Cloudflare's encrypted store, not into generated files
    assert runner.secrets_payload["PAYPAL_CLIENT_SECRET"] == "PP-SECRET"
    assert runner.secrets_payload["PAYPAL_WEBHOOK_ID"] == "WH-TEST-ID"
    assert runner.secrets_payload["PAYHIP_API_KEY"] == "PH-KEY"
    token = runner.secrets_payload["ADMIN_TOKEN"]
    assert len(token) > 30
    build = home / "store-build"
    for f in build.rglob("*"):
        if f.is_file():
            text = f.read_text(errors="ignore")
            assert "PP-SECRET" not in text and token not in text and "PH-KEY" not in text
    toml = (build / "wrangler.toml").read_text()
    assert 'PAYPAL_ENV = "sandbox"' in toml and 'database_id = "d1-test-uuid"' in toml and 'id = "kv-test-id"' in toml
    assert (build / "public" / "_worker.js" / "index.js").exists()

    # admin token saved locally, file still private
    assert config.load(home).secrets["store"]["admin_token"] == token
    assert stat.S_IMODE((home / "secrets.toml").stat().st_mode) == 0o600
    assert store.ready(config.load(home))

    # running setup again reuses everything
    runner2 = FakeRunner()
    runner2.d1, runner2.kv = runner.d1, runner.kv
    store_setup.setup(config.load(home), runner=runner2, opener=FakePayPalHTTP(), log=lambda *_: None)
    assert not any(a[:2] == ["d1", "create"] for a, _ in runner2.cmds)
    assert runner2.secrets_payload["ADMIN_TOKEN"] == token
