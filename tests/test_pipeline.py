import copy
import json

import pytest

from conftest import GOOD_CONTENT, FakeLLM, write_brief
from yieldflow import briefs, control, generator, pipeline
from yieldflow.db import connect
from yieldflow.llm import LLMError, OllamaClient


def stage(conn, pid):
    return conn.execute("SELECT stage FROM products WHERE id = ?", (pid,)).fetchone()["stage"]


def test_full_run_produces_listing_package(cfg, conn):
    write_brief(cfg)
    summary = pipeline.run_once(conn, cfg, FakeLLM())
    assert summary["brief_errors"] == []
    assert stage(conn, "moving-house") == "awaiting_publish"
    pkg = cfg.queue_dir / "moving-house"
    listing = json.loads((pkg / "listing.json").read_text())
    assert listing["price"] == 4.0 and listing["price_source"] == "override: test fixture"
    assert sorted(listing["files"]) == ["moving-house-a4.pdf", "moving-house-editable-bundle.zip", "moving-house-planner-a4.pdf",
                                        "moving-house-planner-us-letter.pdf", "moving-house-us-letter.pdf"]
    assert (pkg / "images" / "cover-1600x1200.png").exists()
    assert "mark-published moving-house" in (pkg / "PUBLISH-ON-PAYHIP.md").read_text()
    # Not on the storefront until the owner publishes it on Payhip.
    assert "moving-house" not in (cfg.site_dir / "index.html").read_text()


def test_mark_published_adds_payhip_button(cfg, conn):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    key = pipeline.mark_published(conn, cfg, "moving-house", "https://payhip.com/b/AbC1")
    assert key == "AbC1"
    page = (cfg.site_dir / "p" / "moving-house.html").read_text()
    assert 'data-product="AbC1"' in page and "payhip.js" in page
    with pytest.raises(ValueError):
        pipeline.mark_published(conn, cfg, "moving-house", "https://evil.example/b/AbC1")


def test_pause_blocks_all_work(cfg, conn):
    write_brief(cfg)
    control.pause(conn, "test")
    llm = FakeLLM()
    summary = pipeline.run_once(conn, cfg, llm)
    assert summary["paused"] and llm.calls == 0
    control.resume(conn)
    pipeline.run_once(conn, cfg, llm)
    assert stage(conn, "moving-house") == "awaiting_publish"


def test_resume_after_interruption(cfg, conn):
    """Simulates switching the laptop off mid-run: work continues where it stopped."""
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM(), max_steps=2)  # generated + rendered
    assert stage(conn, "moving-house") == "rendered"
    conn.close()
    conn2 = connect(cfg.db_path)  # fresh process
    llm = FakeLLM()
    pipeline.run_once(conn2, cfg, llm)
    assert stage(conn2, "moving-house") == "awaiting_publish"
    assert llm.calls == 0  # content was not regenerated


def test_stop_signal_stops_between_stages(cfg, conn):
    write_brief(cfg)
    stop = pipeline.StopRequested()
    stop.flag = True
    summary = pipeline.run_once(conn, cfg, FakeLLM(), stop)
    assert summary["stopped"] and stage(conn, "moving-house") == "new"


def test_errors_retry_then_fail(cfg, conn):
    write_brief(cfg)
    llm = FakeLLM([LLMError("ollama down")] * 3)
    for _ in range(3):
        pipeline.run_once(conn, cfg, llm, max_steps=1)
    row = conn.execute("SELECT stage, last_error FROM products").fetchone()
    assert row["stage"] == "failed" and "ollama down" in row["last_error"]


def test_qa_blocks_unsupported_claims(cfg, conn):
    bad = copy.deepcopy(GOOD_CONTENT)
    bad["listing"]["description"] += " Proven to cut stress, guaranteed!"
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM([bad]))
    assert stage(conn, "moving-house") == "qa_failed"
    report = json.loads(conn.execute("SELECT qa_report_json FROM products").fetchone()[0])
    failed = [c["name"] for c in report["checks"] if not c["ok"]]
    assert failed == ["no unsupported claims"]


def test_qa_blocks_calling_a_paid_product_free(cfg, conn):
    bad = copy.deepcopy(GOOD_CONTENT)
    bad["promo"]["short_post"] = "Keep your house running smoothly with our free printable maintenance checklist. Perfect for renters!"
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM([bad]))
    assert stage(conn, "moving-house") == "qa_failed"


def test_generator_retries_invalid_json_shape():
    bad = copy.deepcopy(GOOD_CONTENT)
    bad["sections"] = bad["sections"][:1]
    llm = FakeLLM([bad])
    out = generator.generate(briefs.parse(open_brief()), llm)
    assert llm.calls == 2 and len(out["sections"]) == 4


def open_brief():
    from conftest import BRIEF

    return BRIEF.format(id="x-brief")


@pytest.mark.parametrize(
    "mutate,msg",
    [
        (lambda t: t.split("[[evidence]]")[0], "evidence"),
        (lambda t: t.replace('price_source = "test fixture"', ""), "price_source"),
        (lambda t: t.replace("test fixture evidence", "REPLACE me"), "REPLACE"),
        (lambda t: t.replace("printable_checklist", "ebook"), "product_type"),
    ],
)
def test_brief_validation_rejects_unsupported_input(mutate, msg):
    with pytest.raises(briefs.BriefError, match=msg):
        briefs.parse(mutate(open_brief()))


def test_rejected_brief_is_reported_not_ingested(cfg, conn):
    (cfg.briefs_dir / "bad.toml").write_text('id = "bad-brief"\nproduct_type = "printable_checklist"\n')
    summary = pipeline.run_once(conn, cfg, FakeLLM())
    assert summary["brief_errors"] and conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0


def test_ollama_client_refuses_remote_hosts():
    with pytest.raises(LLMError):
        OllamaClient("https://api.example.com", "m")
    OllamaClient("http://localhost:11434", "m")


def test_single_instance_lock(cfg):
    with pipeline.single_instance(cfg.lock_path):
        with pytest.raises(pipeline.AlreadyRunning):
            with pipeline.single_instance(cfg.lock_path):
                pass


def test_cli_set_price_updates_config(home):
    from yieldflow import cli, config

    cli.main(["set-price", "4.99"])
    assert config.load(home).default_price == 4.99
