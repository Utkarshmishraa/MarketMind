"""T-3737 (D-6): the per-root data-quality row from stored bars. Simulated bar store files, the real session calendar
(Fri 6 Nov 2026, a regular session). Old behaviour: nothing said, per index root, how complete its stored bars were, how late
its first bar came or whether a stored bar failed the candle check; the nightly capture check judged indices and stocks only."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pyarrow  # noqa: F401

import shared.session
from collector.store import ParquetStore
from collector.types import Bar
from data_quality import root_sla

IST = shared.session.IST
DAY = date(2026, 11, 6)


def bar(symbol, hhmm, o=100.0, h=101.0, l=99.0, c=100.0, v=10):
    h_, m_ = int(hhmm[:2]), int(hhmm[3:])
    return Bar(symbol, "1m", datetime(DAY.year, DAY.month, DAY.day, h_, m_, tzinfo=IST), o, h, l, c, v, "TICKS")


def minutes(start, count, skip=()):
    first = datetime(DAY.year, DAY.month, DAY.day, int(start[:2]), int(start[3:]), tzinfo=IST)
    return [(first + timedelta(minutes=i)).strftime("%H:%M") for i in range(count) if i not in skip]


def put(root, symbol, series):
    ParquetStore(root).replace_bars(symbol, DAY, series)


def test_an_option_contract_belongs_to_the_longest_root_its_name_starts_with():
    assert root_sla.root_of("NIFTY26NOV24500CE") == "NIFTY"
    assert root_sla.root_of("NIFTYNXT5026NOV70000PE") == "NIFTYNXT50"
    assert root_sla.root_of("BANKNIFTY26NOV55000CE") == "BANKNIFTY"
    assert root_sla.root_of("SENSEX5026NOV90000CE") == "SENSEX50"
    assert root_sla.root_of("SENSEX26NOV85000CE") == "SENSEX"
    assert root_sla.root_of("NIFTY_50") is None and root_sla.root_of("SBIN26NOV800CE") is None


def test_each_root_row_reports_index_minutes_first_bar_delay_option_holes_and_failing_bars(tmp_path):
    store = tmp_path / "store"
    put(store, "NIFTY_50", [bar("NIFTY_50", m) for m in minutes("09:15", 360, skip=(10, 11))])
    put(store, "SENSEX", [bar("SENSEX", m) for m in minutes("09:20", 355)])           # first bar five minutes late
    put(store, "NIFTY26NOV24500CE", [bar("NIFTY26NOV24500CE", m) for m in minutes("09:15", 11, skip=(5,))])
    put(store, "NIFTY26NOV24500PE", [bar("NIFTY26NOV24500PE", m) for m in minutes("09:15", 4)]
        + [bar("NIFTY26NOV24500PE", "09:19", h=98.0)])                              # a high below the open: impossible
    put(store, "NIFTYNXT5026NOV70000CE", [bar("NIFTYNXT5026NOV70000CE", m) for m in minutes("09:15", 3)])
    report = root_sla.build(DAY, ParquetStore(store))
    nifty = report["roots"]["NIFTY"]
    assert nifty["index"] == {"expected": 360, "stored": 358, "missing": 2, "complete_pct": 99.44,
                              "first_bar": "09:15", "first_bar_delay_min": 0}
    assert nifty["options"]["contracts"] == 2                                          # NIFTYNXT50's contract is not NIFTY's
    assert nifty["options"]["contracts_with_gaps"] == 1 and nifty["options"]["minutes_missing_in_spans"] == 1
    assert nifty["options"]["worst"] == [{"contract": "NIFTY26NOV24500CE", "missing": 1, "first_missing": "09:20"}]
    assert nifty["integrity"]["suspect_bars"] == 1 and nifty["integrity"]["examples"][0]["symbol"] == "NIFTY26NOV24500PE"
    assert report["roots"]["NIFTYNXT50"]["options"]["contracts"] == 1
    sensex = report["roots"]["SENSEX"]
    assert sensex["index"]["first_bar"] == "09:20" and sensex["index"]["first_bar_delay_min"] == 5
    assert "BSE" in sensex["grid_note"] and "grid_note" not in nifty
    assert report["status"] == "UNCALIBRATED" and "no target is set" in report["note"]
    assert report["roots"]["BANKEX"]["index"]["stored"] == 0 and "no index bars stored" in report["roots"]["BANKEX"]["plain"]


def test_a_bar_outside_the_fo_window_and_a_repeated_minute_are_counted(tmp_path):
    window = shared.session.load().window(DAY, "FO", any_day=True)
    late = [bar("X", "15:45"), bar("X", "09:15"), bar("X", "09:15")]
    got = root_sla.integrity_row({"X": late}, window)
    assert got["bars"] == 3 and got["suspect_bars"] == 1 and got["repeated_minutes"] == 1
    assert list(got["reasons"]) == ["outside the session"]
    assert root_sla.integrity_row({}, window)["suspect_bars"] == 0


def test_the_report_is_written_by_the_sla_only_run_and_a_missing_store_is_exit_2(tmp_path):
    from data_quality import reconcile_day as rd
    store = tmp_path / "store"
    put(store, "NIFTY_50", [bar("NIFTY_50", m) for m in minutes("09:15", 360)])
    out = tmp_path / "rec"
    assert rd.main(["--session", DAY.isoformat(), "--sla-only", "--store-root", str(store), "--out-dir", str(out)]) == 0
    written = json.loads((out / "sla-2026-11-06.json").read_text(encoding="utf-8"))
    assert written["schema"] == "mm.root_sla.v1" and written["roots"]["NIFTY"]["index"]["complete_pct"] == 100.0
    assert rd.main(["--session", DAY.isoformat(), "--sla-only", "--store-root", str(tmp_path / "none"), "--out-dir", str(out)]) == 2


def test_the_nightly_reconcile_writes_the_per_root_row_beside_the_capture_check(tmp_path):
    from data_quality import reconcile_day as rd
    series = [bar("NIFTY_50", m) for m in minutes("09:15", 360)]
    store, history, out = tmp_path / "store", tmp_path / "minute", tmp_path / "rec"
    put(store, "NIFTY_50", series)
    history.mkdir()
    rows = [[b.ts_open.strftime("%Y-%m-%dT%H:%M:00+0530"), b.o, b.h, b.l, b.c, b.v] for b in series]
    (history / "NIFTY_50.json").write_text(json.dumps({"symbol": "NIFTY_50", "candles": rows}), encoding="utf-8")
    rd.run(DAY, history, store, out, data_dir=tmp_path, indices={"NIFTY_50"}, expected_stocks=frozenset())
    assert (out / "capture-2026-11-06.json").is_file()
    assert json.loads((out / "sla-2026-11-06.json").read_text(encoding="utf-8"))["roots"]["NIFTY"]["index"]["stored"] == 360
