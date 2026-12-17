"""End-to-end store test on the real Cloudflare Workers runtime (workerd), run
locally with `wrangler pages dev` and local D1/KV. PayPal is a local mock
(TEST FIXTURE); nothing touches a real account or real money.

Opt in: YIELDFLOW_E2E=1 pytest tests/test_store_e2e.py  (needs Node.js; the
first run downloads wrangler from npm).
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from conftest import FakeLLM, write_brief

from yieldflow import config, pipeline, store, store_setup
from yieldflow.db import connect

pytestmark = pytest.mark.skipif(os.environ.get("YIELDFLOW_E2E") != "1" or not shutil.which("npx"), reason="set YIELDFLOW_E2E=1 (needs Node.js)")
HERE = Path(__file__).parent
ADMIN = "e2e-admin-token-not-secret-0123456789"


def _port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _wait(url, proc, seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        if proc.poll() is not None:
            raise RuntimeError(f"process exited: {proc.stdout.read() if proc.stdout else ''}")
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except urllib.error.HTTPError:
            return
        except Exception:
            time.sleep(0.5)
    raise TimeoutError(url)


def _http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
    req = urllib.request.Request(url, data=data, method=method, headers={"content-type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


@pytest.fixture
def running_store(tmp_path, monkeypatch):
    home = tmp_path / "data"
    monkeypatch.setenv("YIELDFLOW_HOME", str(home))
    config.init_home(home)
    (home / "config.toml").write_text(config.DEFAULT_CONFIG.replace('pages_project = ""', 'pages_project = "e2e-shop"'))
    (home / "secrets.toml").write_text(f'[paypal]\nsandbox_client_id = "PUBLIC-E2E"\nsandbox_client_secret = "e2e"\n[store]\nadmin_token = "{ADMIN}"\n')
    cfg = config.load(home)
    conn = connect(cfg.db_path)
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    pipeline.rebuild_site(conn, cfg)
    build = store_setup.build(cfg, {"d1_id": "00000000-0000-0000-0000-000000000000", "kv_id": "0" * 32})

    pp_port, store_port = _port(), _port()
    (build / ".dev.vars").write_text(
        f'PAYPAL_CLIENT_SECRET="e2e"\nPAYPAL_WEBHOOK_ID="E2E-HOOK"\nADMIN_TOKEN="{ADMIN}"\nPAYHIP_API_KEY="e2e-payhip"\nPAYPAL_API_BASE="http://127.0.0.1:{pp_port}"\n'
    )
    mock = subprocess.Popen(["node", str(HERE / "store" / "mock_paypal_server.mjs"), str(pp_port)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    npx = shutil.which("npx")
    monkeypatch.setenv("WRANGLER_SEND_METRICS", "false")
    subprocess.run([npx, "--yes", store_setup.WRANGLER, "d1", "execute", store_setup.DB_NAME, "--local", "--file", "schema.sql", "--yes"],
                   cwd=build, check=True, capture_output=True, timeout=300)
    dev = subprocess.Popen([npx, "--yes", store_setup.WRANGLER, "pages", "dev", "--port", str(store_port), "--ip", "127.0.0.1"],
                           cwd=build, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        _wait(f"http://127.0.0.1:{pp_port}/__calls", mock)
        _wait(f"http://127.0.0.1:{store_port}/index.html", dev, 180)
        yield cfg, conn, f"http://127.0.0.1:{store_port}", f"http://127.0.0.1:{pp_port}"
    finally:
        dev.terminate()
        mock.terminate()
        dev.wait(timeout=20)
        mock.wait(timeout=20)


def test_publish_buy_download_refund_report(running_store):
    cfg, conn, base, mock = running_store
    client = store.StoreClient(base, ADMIN)
    assert client.health()["paypal_env"] == "sandbox"
    assert store.push_product(conn, cfg, "moving-house", client) == "published"

    # storefront static page served by the same worker, marked noindex in sandbox
    status, page, headers = _http("GET", f"{base}/recover.html")
    assert status == 200 and b"Get your download again" in page
    assert headers.get("X-Robots-Tag", headers.get("x-robots-tag")) == "noindex"

    # buyer checks out (browser calls replayed over HTTP)
    status, body, _ = _http("POST", f"{base}/api/orders", {"product_id": "moving-house"})
    assert status == 200, body
    order = json.loads(body)
    status, body, _ = _http("POST", f"{base}/api/orders/{order['id']}/capture", {"claim": order["claim"]})
    assert status == 200, body
    result = json.loads(body)
    assert result["status"] == "completed"

    status, pdf, headers = _http("GET", f"{base}{result['download_url']}/0")
    assert status == 200 and pdf.startswith(b"%PDF-")
    assert pdf == (cfg.work_dir / "moving-house" / "moving-house-us-letter.pdf").read_bytes()

    # without the admin token nothing is exposed
    assert _http("GET", f"{base}/api/admin/sales")[0] == 401

    # PayPal refund webhook (mock verification) revokes the download
    capture_id = store.StoreClient(base, ADMIN).sales()[0]["external_id"]
    event = {"id": "WH-E2E-1", "event_type": "PAYMENT.CAPTURE.REFUNDED",
             "resource": {"id": "R-E2E", "amount": {"value": "4.00", "currency_code": "USD"},
                          "links": [{"rel": "up", "href": f"https://api.sandbox.paypal.com/v2/payments/captures/{capture_id}"}]}}
    hdrs = {"paypal-auth-algo": "SHA256withRSA", "paypal-cert-url": "https://api.sandbox.paypal.com/cert", "paypal-transmission-id": "t",
            "paypal-transmission-sig": "s", "paypal-transmission-time": "2026-12-16T00:00:00Z"}
    status, body, _ = _http("POST", f"{base}/api/webhooks/paypal", json.dumps(event).encode(), hdrs)
    assert status == 200, body
    assert _http("GET", f"{base}{result['download_url']}/0")[0] == 404

    # the laptop pulls the ledger; sandbox money is never reported as earnings
    assert store.sync_sales(conn, client) == 1
    assert store.report(conn, "live")["count"] == 0
    sandbox = store.report(conn, "sandbox")
    assert sandbox["count"] == 1 and sandbox["currencies"]["USD"]["refunded"] == 400
