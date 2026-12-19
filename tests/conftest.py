"""Test fixtures. FakeLLM output is TEST DATA ONLY and never used at runtime."""
from __future__ import annotations

import copy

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
