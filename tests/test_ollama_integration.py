"""Integration tests against the REAL local Ollama server.

Skipped unless YIELDFLOW_OLLAMA_IT=1 (CI has no Ollama). Run on the laptop:

    YIELDFLOW_OLLAMA_IT=1 pytest -q tests/test_ollama_integration.py

Model: YIELDFLOW_IT_MODEL (default: the YieldFlow default model). These tests
use a temporary data folder and never touch ~/yieldflow-data.
"""
from __future__ import annotations

import json
import os

import pytest

from yieldflow import ai_tasks, config, generator, pipeline
from yieldflow.briefs import Brief
from yieldflow.llm import LLMError, LLMUnavailable, OllamaClient

pytestmark = pytest.mark.skipif(os.environ.get("YIELDFLOW_OLLAMA_IT") != "1", reason="needs a real local Ollama")

URL = os.environ.get("YIELDFLOW_OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("YIELDFLOW_IT_MODEL", config.DEFAULT_MODEL)


@pytest.fixture(scope="module")
def llm():
    c = OllamaClient(URL, MODEL, 900)
    c.ensure_model()
    return c


def test_server_is_local_and_answers(llm):
    assert llm.wait_until_ready(max_wait=30)
    assert llm.available()


def test_unknown_model_without_download_is_reported():
    c = OllamaClient(URL, "yieldflow-no-such-model:1b", 60, auto_pull=False, retries=0)
    with pytest.raises(LLMUnavailable):
        c.generate_json("hi", "Reply with JSON only.")


def test_cloud_model_is_refused_before_any_request():
    with pytest.raises(LLMError):
        OllamaClient(URL, "gpt-oss:120b-cloud")


def test_wrong_port_fails_fast_with_clear_error():
    c = OllamaClient("http://127.0.0.1:9", MODEL, 5, retries=1, sleep=lambda s: None)
    with pytest.raises(LLMUnavailable):
        c.wait_until_ready(max_wait=0)


def test_structured_answer(llm):
    out = llm.generate_json('Return {"ok": true, "colour": "<any colour>"}', "Reply with JSON only.", task="structured")
    assert out.get("ok") is True and isinstance(out.get("colour"), str)
    assert llm.last_stats["eval_count"] > 0


def test_product_generation_passes_validation(llm):
    brief = Brief(id="it-packing", product_type="printable_checklist", topic="Holiday packing checklist",
                  audience="Families packing for a week away")
    content = generator.generate(brief, llm)
    assert 3 <= len(content["sections"]) <= 8


def test_grounded_analysis_on_sample_signals(llm):
    # Labelled TEST INPUT (shape of real signals), not research data.
    signals = [
        {"id": 1, "brief_id": "test-topic-a", "detail": "TEST INPUT: article A averaged 80 views/day; seasonality 1.2"},
        {"id": 2, "brief_id": "test-topic-b", "detail": "TEST INPUT: article B averaged 20 views/day; seasonality 4.0"},
    ]
    out = ai_tasks.analyse_demand(llm, signals)
    top = out["ranking"][0]
    # The model may reformat the name ("Test Topic A"); the cited signal is what counts.
    assert top["signal_ids"] == [1] or top["topic"].lower().replace(" ", "-") == "test-topic-a"
    assert ai_tasks.check_grounded(out, signals) == []


def test_full_pipeline_run_with_real_model(tmp_path, llm):
    home = config.init_home(tmp_path / "data")
    cfg_text = (home / "config.toml").read_text().replace(
        f'model = "{config.DEFAULT_MODEL}"', f'model = "{MODEL}"'
    ).replace("enabled = true", "enabled = false")
    (home / "config.toml").write_text(cfg_text)
    cfg = config.load(home)
    (cfg.briefs_dir / "it-desk.toml").write_text(
        'id = "it-desk"\nproduct_type = "printable_checklist"\ntopic = "Home office setup checklist"\n'
        'audience = "People setting up a desk at home"\n'
        '[[evidence]]\nsource = "integration test"\ndetail = "TEST INPUT, not research"\n'
    )
    from yieldflow.db import connect

    conn = connect(cfg.db_path)
    summary = pipeline.run_once(conn, cfg, OllamaClient(cfg.llm_base_url, cfg.llm_model, cfg.llm_timeout))
    row = conn.execute("SELECT stage, last_error, qa_report_json FROM products").fetchone()
    failed = [c for c in json.loads(row["qa_report_json"] or '{"checks": []}')["checks"] if not c["ok"]]
    assert row["stage"] == "awaiting_publish", (row["last_error"], summary, failed)
    assert (cfg.queue_dir / "it-desk" / "listing.json").exists()
