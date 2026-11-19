"""T-3186: the after-close capture check. Old behaviour: the reconcile said MISMATCH every day for 19 sector indices never asked
for, nothing compared what was expected with what was stored per class, and no real loss raised anything. Simulated bar store
files and Kite archive, the real session calendar (Fri 6 Nov 2026; the Muhurat Sun 8 Nov 2026 has its own short windows)."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta


import pyarrow  # noqa: F401

import shared.session  # noqa: E402
from collector.store import ParquetStore  # noqa: E402
from collector.types import Bar  # noqa: E402
from data_quality import reconcile_day as rd  # noqa: E402

IST = shared.session.IST
DAY = date(2026, 11, 6)
INDICES = {"NIFTY_50"}


def bars(symbol: str, count: int = 360, skip=(), day: date = DAY, source="TICKS") -> list[Bar]:
    start = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [Bar(symbol, "1m", start + timedelta(minutes=i), 100.0, 101.0, 99.0, 100.0, 10, source)
            for i in range(count) if i not in skip]


def history(tmp_path, symbols: dict) -> "object":
    folder = tmp_path / "minute"
    folder.mkdir(exist_ok=True)
    for symbol, series in symbols.items():
        rows = [[b.ts_open.strftime("%Y-%m-%dT%H:%M:00+0530"), b.o, b.h, b.l, b.c, b.v] for b in series]
        (folder / f"{symbol}.json").write_text(json.dumps({"symbol": symbol, "candles": rows}), encoding="utf-8")
    return folder


def stored(tmp_path, series_by_symbol: dict):
    store = ParquetStore(tmp_path / "store")
    for symbol, series in series_by_symbol.items():
        store.replace_bars(symbol, DAY, series)
    return tmp_path / "store"


def _run(tmp_path, kite, engine, expected=frozenset()):
    root = stored(tmp_path, engine)
    out = tmp_path / "rec"
    summary = rd.run(DAY, history(tmp_path, kite), root, out, data_dir=tmp_path, indices=INDICES, expected_stocks=expected)
    return summary, json.loads((out / "2026-11-06.json").read_text()), json.loads((out / "capture-2026-11-06.json").read_text())


def test_the_session_minutes_come_from_the_session_owner():
    assert len(rd.session_grid(DAY, "CM_CAS")) == 360 and max(rd.session_grid(DAY, "CM_CAS")) == "15:14"
    assert len(rd.session_grid(DAY, "FO")) == 385 and max(rd.session_grid(DAY, "FO")) == "15:39"
    muhurat = rd.session_grid(date(2026, 11, 8), "CM_CAS")
    assert muhurat and len(muhurat) < 360


def test_indices_never_asked_for_are_left_out_and_a_full_day_is_complete(tmp_path):
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN"), "NIFTY AUTO": bars("NIFTY AUTO")}
    summary, report, capture = _run(tmp_path, kite, {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")})
    # old behaviour: status MISMATCH with 360 minutes "missing in engine" for the index nobody asked for
    assert summary["status"] == "OK" and summary["missing_in_engine"] == 0
    assert report["not_asked"] == ["NIFTY AUTO"]
    assert capture["verdict"] == "COMPLETE" and capture["stocks"]["stored"] == 1 and capture["indices"]["stored"] == 1


def test_minutes_kite_holds_and_we_do_not_are_a_loss_in_plain_words(tmp_path):
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}
    _s, _r, capture = _run(tmp_path, kite, {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN", skip={108, 109})})
    assert capture["verdict"] == "LOSS" and capture["stocks"]["lost"]["SBIN"] == ["11:03", "11:04"]
    assert "2 minutes lost" in capture["plain"] and "restart" in capture["plain"].lower()


def test_a_stock_with_no_folder_is_a_loss(tmp_path):
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}
    _s, _r, capture = _run(tmp_path, kite, {"NIFTY_50": bars("NIFTY_50")})
    assert capture["verdict"] == "LOSS" and capture["stocks"]["absent"] == ["SBIN"]


def test_a_universe_stock_that_neither_the_stream_nor_the_archive_holds_is_a_loss(tmp_path):
    """Old shape of this check: the archive alone said what to expect, so a stock missing from both was never seen."""
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}
    _s, _r, capture = _run(tmp_path, kite, {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}, expected={"SBIN", "TCS"})
    assert capture["verdict"] == "LOSS" and capture["stocks"]["absent"] == ["TCS"]


def test_a_filled_non_fno_file_is_history_never_a_missing_stock(tmp_path):
    """T-3187 adds STOCK_NONCAS files to this folder; the old walk counted each as 360 minutes missing from the engine."""
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}
    folder = history(tmp_path, kite)
    rows = [["2026-11-06T09:15:00+0530", 1, 2, 0.5, 1.5, 3]]
    (folder / "THINCO.json").write_text(json.dumps({"symbol": "THINCO", "kind": "STOCK_NONCAS", "candles": rows}), encoding="utf-8")
    root = stored(tmp_path, {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")})
    summary = rd.run(DAY, folder, root, tmp_path / "rec", data_dir=tmp_path, indices=INDICES, expected_stocks=frozenset())
    capture = json.loads((tmp_path / "rec" / "capture-2026-11-06.json").read_text())
    assert summary["status"] == "OK" and summary["missing_in_engine"] == 0 and capture["verdict"] == "COMPLETE"


def test_the_check_says_how_many_stream_only_stocks_were_stored(tmp_path):
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}
    engine = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN"), "THINCO": bars("THINCO", count=30)}
    _s, _r, capture = _run(tmp_path, kite, engine)                  # no evening list: the store still answers
    assert capture["stream_only"]["stored_any"] == 1 and "1 stream-only stocks stored (0 on the list)" in capture["plain"]


def test_a_stream_only_stock_that_sat_through_the_outage_is_named(tmp_path):
    from shared.contracts import evening_stream_list
    evening_stream_list.write(tmp_path, {"target_session": DAY.isoformat(), "names": [{"symbol": "THINCO"}]})
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}
    engine = {"NIFTY_50": bars("NIFTY_50", skip={108}), "SBIN": bars("SBIN", skip={108}), "THINCO": bars("THINCO", skip={108})}
    _s, _r, capture = _run(tmp_path, kite, engine)
    assert capture["stocks"]["outage_minutes"] == ["11:03"] and capture["stream_only"]["in_outage"] == ["THINCO"]


def test_a_minute_neither_side_holds_is_thin_trading_not_a_loss(tmp_path):
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN", skip={5})}
    _s, _r, capture = _run(tmp_path, kite, {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN", skip={5})})
    assert capture["verdict"] == "COMPLETE" and capture["stocks"]["minutes_neither_holds"] == 1


def test_options_are_counted_never_judged(tmp_path):
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}
    engine = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN"), "SBIN26NOV900CE": bars("SBIN26NOV900CE", count=40)}
    _s, _r, capture = _run(tmp_path, kite, engine)
    assert capture["verdict"] == "COMPLETE" and capture["options"]["contracts"] == 1
    assert capture["options"]["median_minutes"] == 40 and capture["options"]["minutes_each"] == 385


def test_a_stream_only_stock_missing_is_partial_not_a_loss(tmp_path):
    from shared.contracts import evening_stream_list
    evening_stream_list.write(tmp_path, {"target_session": DAY.isoformat(), "names": [{"symbol": "THINCO"}, {"symbol": "GONE"}]})
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}
    engine = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN"), "THINCO": bars("THINCO", count=30)}
    _s, _r, capture = _run(tmp_path, kite, engine)
    assert capture["verdict"] == "PARTIAL" and capture["stream_only"]["absent"] == ["GONE"]


def test_minutes_a_late_login_filled_from_kite_are_the_streams_missed_minutes(tmp_path):
    """Late-login readiness (owner 20 Nov 2026: he logs in at 15:00). The collector's re-warm then fills 09:15-14:59 of the
    F&O stocks from Kite (HIST_BACKFILL), so they are whole in the store and the check saw no outage: a stream-only stock
    that only started recording at 15:00 passed as stored and its morning was never read. Now the minutes the stream never
    built for most names are named, and a stream-only stock missing them is one the recovery reads."""
    from shared.contracts import evening_stream_list
    evening_stream_list.write(tmp_path, {"target_session": DAY.isoformat(), "names": [{"symbol": "THINCO"}]})
    late = [Bar(b.symbol, "1m", b.ts_open, b.o, b.h, b.l, b.c, b.v, "HIST_BACKFILL" if i < 345 else "TICKS")
            for i, b in enumerate(bars("SBIN"))]
    late_index = [Bar(b.symbol, "1m", b.ts_open, b.o, b.h, b.l, b.c, b.v, "TICKS") for b in bars("NIFTY_50")]
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}
    engine = {"NIFTY_50": late_index, "SBIN": late, "THINCO": bars("THINCO", count=360)[345:]}
    _s, _r, capture = _run(tmp_path, kite, engine)
    assert capture["verdict"] == "COMPLETE"                              # the F&O stocks ARE whole
    assert capture["stocks"]["outage_minutes"] == []
    assert capture["stocks"]["stream_missed_minutes"][0] == "09:15" and len(capture["stocks"]["stream_missed_minutes"]) == 345
    assert capture["stream_only"]["in_outage"] == ["THINCO"]


def test_an_ordinary_day_names_no_missed_minutes(tmp_path):
    kite = {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")}
    _s, _r, capture = _run(tmp_path, kite, {"NIFTY_50": bars("NIFTY_50"), "SBIN": bars("SBIN")})
    assert capture["stocks"]["stream_missed_minutes"] == [] and capture["indices"]["stream_missed_minutes"] == []
