"""T-4336: the calibration inventory table is built from the registry and ties out with the report on the System page.
Fails on the old code (no such tool, no class or state on a row)."""
from __future__ import annotations

import csv
import json

from backtest.tools import calibration_inventory as inv
from ideas import settings_overview as so


def test_every_open_or_classified_row_is_in_the_table_with_its_class_and_state():
    table = inv.inventory(with_code_names=False)
    registry = so.load_registry()
    expect = {e["id"] for e in registry["settings"] if e.get("calibration") or e["status"] in so.CALIBRATION_STATUSES}
    assert {t["id"] for t in table} == expect and len(table) == len(expect)
    assert all(t["class"] in so.CALIBRATION_CLASSES and t["state"] in so.CALIBRATION_OPEN + so.CALIBRATION_CLOSED for t in table)


def test_the_summary_ties_out_with_the_report_the_page_shows():
    table = inv.inventory(with_code_names=False)
    s = inv.summary(table)
    rows = so.build_rows(so.load_registry(), so.Files(), {})
    report = so.calibration_due(rows)
    assert s["still_open"] == report["count"] and s["still_open_decides"] == report["decides"]
    assert s["rows"] == s["still_open"] + s["closed"]
    assert sum(s["by_class"].values()) == s["rows"]


def test_a_key_is_found_in_the_code_that_names_it_and_a_missing_one_is_empty():
    texts = inv._code_files()
    assert any(f.endswith("ideas/family_ladder.py") for f in inv.named_in("min_sessions", texts, top=10)) or inv.named_in("min_sessions", texts)
    assert inv.named_in("zz_no_such_key_anywhere_zz", texts) == [] and inv.named_in("", texts) == []


def test_the_files_written_are_json_and_csv_with_the_same_rows(tmp_path):
    table = inv.inventory(with_code_names=False)
    jpath, cpath = inv.write(table, tmp_path, today="2026-11-22")
    doc = json.loads(jpath.read_text(encoding="utf-8"))
    assert doc["generated"] == "2026-11-22" and doc["summary"]["rows"] == len(doc["rows"]) == len(table)
    with open(cpath, encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert tuple(rows[0]) == inv.COLUMNS and len(rows) == len(table) + 1
