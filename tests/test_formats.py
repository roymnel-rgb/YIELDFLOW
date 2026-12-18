"""Editable product formats (DOCX, XLSX, CSV, ZIP) and the QA checks on them."""
from __future__ import annotations

import copy
import json
import zipfile

from conftest import GOOD_CONTENT, FakeLLM, write_brief
from docx import Document
from openpyxl import load_workbook

from yieldflow import pipeline, qa
from yieldflow.render import office


def _files(tmp_path):
    return {k: tmp_path / n for k, n in
            (("docx", "p.docx"), ("xlsx", "p.xlsx"), ("csv", "p.csv"), ("zip", "p-bundle.zip"))}


def test_all_formats_open_and_match_content(tmp_path):
    files = _files(tmp_path)
    office.render_all(GOOD_CONTENT, files, "Test Shop")
    tasks = office.rows(GOOD_CONTENT)

    doc = Document(str(files["docx"]))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert GOOD_CONTENT["title"] in text and all(t in text for _, t in tasks)
    assert doc.core_properties.title == GOOD_CONTENT["title"]

    wb = load_workbook(str(files["xlsx"]))
    ws = wb["Checklist"]
    assert ws["E1"].value.startswith("=IFERROR(COUNTIF(C5:C28")
    assert ws.cell(row=5, column=2).value == tasks[0][1]
    assert ws.freeze_panes == "A5"
    assert wb["Summary"]["C2"].value.startswith("=COUNTIFS(")

    with zipfile.ZipFile(files["zip"]) as zf:
        assert sorted(zf.namelist()) == ["README.txt", "p.csv", "p.docx", "p.xlsx"]
        assert "personal use" in zf.read("README.txt").decode()

    for key, fn in (("docx", office.check_docx), ("xlsx", office.check_xlsx), ("csv", office.check_csv)):
        assert fn(files[key], GOOD_CONTENT)[0], key
    assert office.check_zip(files["zip"], ["p.docx", "p.xlsx", "p.csv"])[0]
    assert not list(tmp_path.glob(".*.tmp")), "no temporary files left behind"


def test_checks_catch_broken_files(tmp_path):
    files = _files(tmp_path)
    office.render_all(GOOD_CONTENT, files, "Test Shop")
    other = copy.deepcopy(GOOD_CONTENT)
    other["sections"][0]["items"][0] = "A different task entirely"
    assert not office.check_docx(files["docx"], other)[0]
    assert not office.check_xlsx(files["xlsx"], other)[0]
    assert not office.check_csv(files["csv"], other)[0]
    files["xlsx"].write_bytes(b"not a spreadsheet")
    assert not office.check_xlsx(files["xlsx"], GOOD_CONTENT)[0]
    files["zip"].write_bytes(files["zip"].read_bytes()[:200])
    assert not office.check_zip(files["zip"], ["p.docx"])[0]
    # a workbook whose formula was broken
    office.render_xlsx(GOOD_CONTENT, files["xlsx"], "Test Shop")
    wb = load_workbook(str(files["xlsx"]))
    wb["Checklist"]["E1"] = 0.5
    wb.save(str(files["xlsx"]))
    assert not office.check_xlsx(files["xlsx"], GOOD_CONTENT)[0]


def test_pipeline_ships_editable_bundle_and_qa_checks_it(cfg, conn):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    row = conn.execute("SELECT stage, qa_report_json FROM products").fetchone()
    assert row["stage"] == "awaiting_publish"
    names = [c["name"] for c in json.loads(row["qa_report_json"])["checks"]]
    assert {"docx opens and matches content", "xlsx opens and matches content", "csv opens and matches content",
            "zip bundle complete"} <= set(names)
    assert any(n.startswith("original") for n in names)
    listing = json.loads((cfg.queue_dir / "moving-house" / "listing.json").read_text())
    assert "moving-house-editable-bundle.zip" in listing["files"]
    assert "Excel progress tracker" in listing["description"]


def test_qa_blocks_near_copies_of_existing_products(cfg, conn):
    write_brief(cfg, "first")
    write_brief(cfg, "second")
    # same wording, different title: must not pass as a new product
    pipeline.run_once(conn, cfg, FakeLLM(unique_titles=True))
    stages = dict(conn.execute("SELECT id, stage FROM products").fetchall())
    assert stages == {"first": "awaiting_publish", "second": "qa_failed"}
    report = json.loads(conn.execute("SELECT qa_report_json FROM products WHERE id = 'second'").fetchone()[0])
    bad = [c for c in report["checks"] if not c["ok"]]
    assert [c["name"].split(" ")[0] for c in bad] == ["original"]


def test_overlap_measure():
    other = copy.deepcopy(GOOD_CONTENT)
    assert qa.overlap(GOOD_CONTENT, other) == 1.0
    other["intro"] = "Completely unrelated words about astronomy and telescopes for beginners at night."
    other["sections"] = [{"heading": f"Part {n}", "items": [f"Look at planet number {n} {i} through lenses" for i in range(6)]}
                         for n in range(4)]
    other["listing"]["description"] = "A guide for stargazers."
    other["listing"]["bullet_points"] = ["Stars", "Moons", "Planets"]
    assert qa.overlap(GOOD_CONTENT, other) < 0.1


def test_products_from_older_versions_get_editable_files(cfg, conn):
    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM(), max_steps=2)  # generated + rendered
    z = cfg.work_dir / "moving-house" / "moving-house-editable-bundle.zip"
    z.unlink()  # as if rendered before this feature existed
    pipeline.run_once(conn, cfg, FakeLLM())
    assert z.exists()
    assert conn.execute("SELECT stage FROM products").fetchone()["stage"] == "awaiting_publish"
