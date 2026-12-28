"""Test fixtures. FakeLLM output is TEST DATA ONLY and never used at runtime."""
from __future__ import annotations

import copy
import json
import os
import shutil
import socket
from collections import namedtuple

import pytest

from yieldflow import config
from yieldflow.db import connect

GOOD_CONTENT = {
    "title": "Moving House Checklist",
    "subtitle": "A calm, week-by-week plan from packing to settling in",
    "intro": "Work through one section at a time and tick each task as you finish it. "
    "Use the notes page at the back for phone numbers, meter readings and anything else you need to remember.",
    "sections": [
        {"heading": f"Stage {n}", "items": [f"Stage {n} task {i}: do the thing properly" for i in range(1, 7)]}
        for n in range(1, 5)
    ],
    "listing": {
        "description": "A printable moving house checklist that breaks the move into clear stages. "
        "Each stage lists practical tasks so nothing gets forgotten, from booking the van to updating your address. "
        "Print it, pin it to the fridge and tick tasks off as you go.",
        "bullet_points": ["Four stages from planning to settling in", "24 tick-box tasks", "Notes page"],
        "tags": ["moving house", "checklist", "printable"],
    },
    "promo": {
        "short_post": "Moving soon? This printable checklist breaks the whole move into simple stages you can tick off.",
        "pin_title": "Printable moving house checklist",
        "pin_description": "A week-by-week printable checklist for moving home, with a notes page.",
    },
}

BRIEF = """
id = "{id}"
product_type = "printable_checklist"
topic = "Moving house checklist"
audience = "First-time movers"
price = 4.0
price_source = "test fixture"
[[evidence]]
source = "test"
detail = "test fixture evidence"
"""


class FakeLLM:
    def __init__(self, responses=None, unique_titles=False):
        self.responses = list(responses or [])
        self.calls = 0
        self.unique_titles = unique_titles

    def generate_json(self, prompt, system, **kwargs):
        self.calls += 1
        if self.responses:
            r = self.responses.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
        out = copy.deepcopy(GOOD_CONTENT)
        if self.unique_titles:
            out["title"] = f"{out['title']} {self.calls}"
        return out


@pytest.fixture(autouse=True)
def no_desktop_notifications(monkeypatch):
    """Tests run on the owner's laptop: one once told him "YieldFlow needs you" (2026-12-18)."""
    import shutil

    real = shutil.which
    monkeypatch.setattr(shutil, "which", lambda cmd, *a, **k: None if cmd == "notify-send" else real(cmd, *a, **k))


@pytest.fixture(autouse=True)
def only_this_computer(monkeypatch):
    """No test may reach a real marketplace, whatever goes wrong in it. The opt-in live tests only read public pages."""
    if os.environ.get("YIELDFLOW_LIVE_TESTS") == "1" or os.environ.get("YIELDFLOW_E2E") == "1":
        return
    real = socket.socket.connect

    def connect_local(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise OSError(f"tests may not connect to {address[0]}")
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect_local)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("YIELDFLOW_HOME", str(tmp_path / "data"))
    h = config.init_home()
    return h


@pytest.fixture
def cfg(home):
    return config.load(home)


@pytest.fixture
def conn(cfg):
    c = connect(cfg.db_path)
    yield c
    c.close()


def write_brief(cfg, bid="moving-house"):
    (cfg.briefs_dir / f"{bid}.toml").write_text(BRIEF.format(id=bid))


Ready = namedtuple("Ready", "cfg conn pid")


@pytest.fixture(scope="session")
def _made_once(tmp_path_factory):
    """One product made by the real pipeline, with every file. Each test gets its own copy."""
    from yieldflow import pipeline

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("YIELDFLOW_HOME", str(tmp_path_factory.mktemp("made") / "data"))
        cfg = config.load(config.init_home())
        c = connect(cfg.db_path)
        write_brief(cfg)
        pipeline.run_once(c, cfg, FakeLLM())
        c.close()
        return cfg.home


@pytest.fixture
def ready(_made_once, tmp_path, monkeypatch):
    """(cfg, conn, product id): a finished product with all its files, waiting for the owner's decision."""
    from yieldflow.publishing import marketplaces

    home = tmp_path / "ready"
    shutil.copytree(_made_once, home)
    monkeypatch.setenv("YIELDFLOW_HOME", str(home))
    cfg = config.load(home)
    c = connect(cfg.db_path)
    marketplaces.ensure_listings(c, cfg)
    yield Ready(cfg, c, "moving-house")
    c.close()


# ---- finished products, listings and sales written straight into the database: TEST DATA, quick to make

def _ago(days: float) -> str:
    from datetime import datetime, timedelta, timezone

    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def finished(conn, pid="moving-house", topic="Moving house checklist", title=None, price=3.99, source="fallback: test fixture",
             stage="awaiting_publish"):
    """A finished product without any files."""
    content = copy.deepcopy(GOOD_CONTENT)
    content["title"] = title or topic
    brief = {"id": pid, "product_type": "printable_checklist", "topic": topic, "audience": "First-time movers", "evidence": []}
    with conn:
        conn.execute("INSERT INTO products (id, brief_json, product_type, stage, content_json, price, price_source, created_at, updated_at)"
                     " VALUES (?, ?, 'printable_checklist', ?, ?, ?, ?, ?, ?)",
                     (pid, json.dumps(brief), stage, json.dumps(content), price, source, _ago(0), _ago(0)))
    return pid


def on_sale(conn, pid, mp="gumroad", days=0, state="published", url=None, key=None):
    """A listing that went live this many days ago (and a few minutes, so a slow test doesn't count one day less)."""
    at = _ago(days + 0.01)
    with conn:
        conn.execute("INSERT OR REPLACE INTO listings (product_id, marketplace, state, url, external_key, approved_at, approved_by, published_at, updated_at)"
                     " VALUES (?, ?, ?, ?, ?, ?, 'owner', ?, ?)",
                     (pid, mp, state, url or f"https://example.test/{mp}/{pid}", key, at, at, at))


def sold(conn, pid, mp="gumroad", cents=399, fee=132, units=1, days=0, status="completed", refunded=0, env="live", currency="USD", ext=None,
         source="api", royalty=None, title=None):
    """One recorded sale."""
    n = conn.execute("SELECT COUNT(*) FROM marketplace_sales").fetchone()[0]
    with conn:
        conn.execute("INSERT INTO marketplace_sales (channel, external_id, product_id, gross_cents, currency, fee_cents, refunded_cents, status, env,"
                     " created_at, synced_at, units, source, royalty_cents, title) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (mp, ext or f"sale{n}", pid, cents, currency, fee, refunded, status, env, _ago(days), _ago(0), units, source, royalty, title))


def gumroad_known(conn, cfg, days=0):
    """Gumroad is connected, and its sales were last read this many days ago."""
    from yieldflow import sell

    cfg.secrets["gumroad"] = {"access_token": "TEST-TOKEN-0123456789"}
    with conn:
        sell.put(conn, "fetched:gumroad", _ago(days))
