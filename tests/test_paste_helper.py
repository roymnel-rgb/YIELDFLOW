from conftest import FakeLLM, write_brief

from yieldflow import autopilot, pipeline
from yieldflow.publishing import paste_helper


def test_fields_come_from_the_listing_and_files_exist(cfg, conn):
    from pathlib import Path

    write_brief(cfg)
    pipeline.run_once(conn, cfg, FakeLLM())
    fields = paste_helper.load_fields(cfg.queue_dir / "moving-house")
    assert fields[0] == ("Title", "Moving House Checklist (Printable PDF + Excel)") and fields[1] == ("Price", "4.00")
    paths = [t for label, t in fields if label.startswith("File") or label == "Cover image"]
    assert len(paths) == 6 and all(Path(p).is_file() for p in paths)


def test_copier_walks_the_fields_in_order():
    clip = []
    c = paste_helper.Copier([("Title", "a"), ("Price", "1")], clip.append)
    c.copy()
    assert not c.done
    c.copy()
    assert clip == ["a", "1"] and c.done
    c.copy(0)  # copying one again continues from there
    assert clip[-1] == "a" and c.next == 1


def test_listings_are_verified_after_the_store_is_deployed():
    order = {p.kind: p.priority for p in autopilot.PERIODIC}
    assert order["verify_listings"] > order["deploy_site"]
