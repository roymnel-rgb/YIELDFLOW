"""Read-only business dashboard for a phone or tablet on the home Wi-Fi.

``yieldflow phone`` serves one mobile-friendly page from the laptop to
devices on the same private network (an Android phone, a Samsung tablet).
It shows revenue, listings, promotions, sales, blockers and manual actions,
from ``funnel.snapshot`` only.

Safety (the page shows money figures, so it is locked down):

- **Read-only.** There are no actions at all; start/stop/approve stay in the
  Control Center on the laptop.
- **Private networks only.** It binds to the laptop's LAN address and refuses
  any client whose address is not private (10/8, 172.16/12, 192.168/16,
  loopback). It is never exposed to the internet and no port forwarding,
  tunnel or third-party relay is used.
- **Access key.** A 32-byte random key in the URL, stored in
  ``~/yieldflow-data/phone-key`` (mode 600). Without it every request gets
  403. ``--new-key`` replaces it, which logs out every device.
- **No secrets, no buyer data.** The JSON holds counts, amounts and product
  ids only.
- Plain HTTP on the home network: someone already on your Wi-Fi could read
  the figures in transit. Don't run it on public Wi-Fi.

The laptop must be on for this view to answer. For alerts when it's off,
see ``docs/ANDROID.md`` (ntfy notifications).
"""
from __future__ import annotations

import hmac
import ipaddress
import json
import os
import secrets as _secrets
import socket
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import funnel
from .config import Config
from .db import connect

PORT = 8771
PAGE = Path(__file__).with_name("phone_page.html")


def access_key(cfg: Config, new: bool = False) -> str:
    path = cfg.home / "phone-key"
    if path.exists() and not new:
        key = path.read_text().strip()
        if len(key) >= 32:
            return key
    key = _secrets.token_urlsafe(32)
    tmp = path.with_name(".phone-key.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(key)
    tmp.replace(path)
    return key


def lan_address() -> str:
    """The laptop's address on the local network (no packets are sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.0.1", 9))  # UDP connect only picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def private_client(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def data(conn: sqlite3.Connection, cfg: Config) -> dict:
    snap = funnel.snapshot(conn, cfg)
    acts = funnel.actions(conn, cfg, snap)
    titles = {r["id"]: r["t"] for r in conn.execute("SELECT id, json_extract(content_json, '$.title') t FROM products")}
    f = snap["funnel"]
    promos = conn.execute("SELECT channel, state, COUNT(*) n FROM promotions GROUP BY channel, state").fetchall()
    return {
        "mode": snap["payments_mode"],
        "revenue": snap["revenue"]["windows"],
        "lifetime": snap["revenue"]["totals"],
        "best": [dict(b, title=titles.get(b["product"]) or b["product"]) for b in snap["revenue"]["best_products"]],
        "funnel": {k: f[k] for k, _ in funnel.LABELS if not isinstance(f[k], dict)},
        "labels": dict(funnel.LABELS),
        "unavailable": snap["unavailable"],
        "live": [{"product": titles.get(pid) or pid, "where": sorted(v)} for pid, v in snap["live"].items() if v],
        "pending": [dict(p, title=titles.get(p["product_id"]) or p["product_id"]) for p in snap["pending"]],
        "promotions": [dict(r) for r in promos],
        "blockers": acts["blockers"],
        "manual_actions": acts["manual_actions"],
    }


def make_server(cfg: Config, host: str, port: int = PORT, key: str | None = None) -> ThreadingHTTPServer:
    key = key or access_key(cfg)
    page = PAGE.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        server_version = "YieldFlowPhone"

        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'none'")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not private_client(self.client_address[0]):
                return self._send(403, b"forbidden", "text/plain")
            path, _, query = self.path.partition("?")
            params = dict(p.partition("=")[::2] for p in query.split("&") if p)
            given = params.get("k", "")
            if not (given and hmac.compare_digest(given, key)):
                return self._send(403, b"forbidden: open the address yieldflow phone printed", "text/plain")
            if path == "/":
                return self._send(200, page, "text/html; charset=utf-8")
            if path == "/api/business":
                try:
                    conn = connect(cfg.db_path)
                    try:
                        body = json.dumps(data(conn, cfg), default=list).encode()
                    finally:
                        conn.close()
                except sqlite3.Error as exc:
                    return self._send(503, json.dumps({"error": f"database busy: {exc}"}).encode(), "application/json")
                return self._send(200, body, "application/json")
            return self._send(404, b"not found", "text/plain")

        def do_POST(self):
            self._send(405, b"read-only", "text/plain")

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.key = key  # type: ignore[attr-defined]
    return server


def run(cfg: Config, port: int = PORT, new_key: bool = False) -> None:
    host = lan_address()
    key = access_key(cfg, new=new_key)
    try:
        server = make_server(cfg, host, port, key)
    except OSError as exc:
        sys.exit(f"Couldn't open port {port} ({exc}). Try: yieldflow phone --port {port + 1}")
    url = f"http://{host}:{server.server_address[1]}/?k={key}"
    print("YieldFlow business view for your phone or tablet (same Wi-Fi as this laptop):\n")
    print(f"  {url}\n")
    print("Open it in Chrome on the phone and choose ⋮ → Add to Home screen. Read-only; Ctrl+C to stop.")
    print("Keep this address private. `yieldflow phone --new-key` makes a new one and logs out old devices.")
    if host == "127.0.0.1":
        print("Note: no Wi-Fi network found, so only this laptop can open it right now.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
