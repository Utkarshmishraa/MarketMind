"""T-440: cross-page consistency check in `marketmind verify` (scripts/verify.py consistency_checks)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("mm_verify", ROOT / "scripts" / "verify.py")
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)


def monitor(n, total=None):
    body = {"active": [{"id": i} for i in range(n)], "waiting": [], "pending": []}
    if total is not None:
        body["day"] = {"total": total}
    return body


def tracker(n, total):
    return {"items": [{"status": "OPEN"} for _ in range(n)], "day": {"open_legs": n, "total": total}}


def kite(n, pnl_each):
    rows = [{"quantity": 50, "pnl": pnl_each} for _ in range(n)]
    return {"open": rows, "net": rows, "day": []}


def by_check(rows):
    return {check: (ok, detail) for ok, check, detail in rows}


def test_pass_when_all_sources_agree():
    rows = by_check(verify.consistency_checks(monitor(2, 300.0), tracker(2, 300.0), kite(2, 150.0)))
    assert rows["open positions agree (monitor / tracker / Kite)"][0] is True
    assert rows["day result agrees (monitor / tracker / Kite)"][0] is True


def test_warn_when_open_counts_differ():
    rows = by_check(verify.consistency_checks(monitor(1), tracker(2, 0.0), kite(2, 0.0)))
    ok, detail = rows["open positions agree (monitor / tracker / Kite)"]
    assert ok is False
    assert "monitor 1" in detail and "tracker 2" in detail and "kite 2" in detail


def test_warn_when_day_result_differs():
    rows = by_check(verify.consistency_checks(monitor(1), tracker(1, 500.0), kite(1, 250.0)))
    assert rows["open positions agree (monitor / tracker / Kite)"][0] is True
    ok, detail = rows["day result agrees (monitor / tracker / Kite)"]
    assert ok is False and "tracker 500.00" in detail and "kite 250.00" in detail


def test_missing_sources_are_skipped_not_warned():
    assert verify.consistency_checks(None, tracker(1, 10.0), None) == []
    rows = by_check(verify.consistency_checks(monitor(0), tracker(0, 0.0), None))
    assert rows["open positions agree (monitor / tracker / Kite)"][0] is True


def test_list_inputs_and_closed_kite_rows():
    rows = by_check(verify.consistency_checks(
        monitor(1), [{"status": "OPEN"}, {"status": "CLOSED"}], [{"quantity": 25}, {"quantity": 0}]))
    assert rows["open positions agree (monitor / tracker / Kite)"][0] is True


def test_verify_main_uses_the_consistency_check_as_a_warning():
    src = (ROOT / "scripts" / "verify.py").read_text(encoding="utf-8")
    assert "consistency_checks(" in src.split("def main()")[1]
