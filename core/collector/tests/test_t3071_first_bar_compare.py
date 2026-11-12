"""T-3071: an index future's 09:15 bar, replayed from the collector's stored ticks through the engine's builder, against
Kite's candle for that minute, from stored data only (no Kite call). bars.py's T-3000 rule was UNVERIFIED for index
futures because no tool compared them; old code: no such comparison existed (collector.first_bar_compare missing).
SIMULATED ticks and candles on a fixed session; nothing reaches the network."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from collector import first_bar_compare as fbc
from collector.bars import IST, session_open_at
from collector.store import ParquetStore, _pa, _ticks_schema
from collector.types import Bar

UTC = timezone.utc
DAY = date(2026, 10, 6)                      # a regular session of the closing-auction era
OPENS = session_open_at(DAY)
FUT = "NIFTY 50::FUT"


def write_ticks(store: ParquetStore, symbol: str, ticks: list[tuple[int, float, int]]) -> None:
    """(seconds from the open, price, day volume) rows, stored as the collector's tick compaction stores them."""
    pa, pq = _pa()
    rows = {n: [] for n in _ticks_schema(pa).names}
    for seq, (plus_s, ltp, cum) in enumerate(ticks):
        ts = (OPENS + timedelta(seconds=plus_s)).astimezone(UTC)
        for name, value in (("seq", seq), ("token", 1), ("ts_exchange", ts), ("ts_recv", ts), ("ltp", ltp),
                            ("volume_cum", cum), ("ltq", None), ("prev_close", None), ("last_trade_time", None)):
            rows[name].append(value)
    path = store.part_path("ticks", symbol, DAY)
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pydict(rows, schema=_ticks_schema(pa)), path)


@pytest.fixture
def store(tmp_path):
    s = ParquetStore(tmp_path / "collector")
    # the last pre-open tick (auction price 24000, quantity 5000) and the first two continuous minutes
    write_ticks(s, FUT, [(-400, 23990.0, 300), (-10, 24000.0, 5000), (1, 24010.0, 5100), (30, 24020.0, 5400),
                         (61, 24030.0, 5500)])
    s.write_bars("NIFTY 50", DAY, [Bar("NIFTY 50", "1m", OPENS, 23950.0, 23970.0, 23950.0, 23965.0, 400, "TICKS", 3)])
    return s


def kite(candle: list) -> dict:
    return {"NIFTY 50": [Bar("NIFTY 50", "1m", OPENS, *candle[:4], candle[4], "HIST", 0)]}


def test_a_kite_candle_on_the_t3000_rule_matches(store):
    report = fbc.compare_first_bars(store, DAY, kite([24000.0, 24020.0, 24000.0, 24020.0, 400]),
                                    tolerance_pct=0.05, volume_tolerance_pct=2.0)
    assert report["status"] == "OK" and report["minute"] == "09:15"
    (row,) = report["indices"]
    assert row["collector"] == [24000.0, 24020.0, 24000.0, 24020.0, 400]
    assert row["state"] == "MATCH" and row["stored_volume_matches_kite"] is True


def test_a_kite_candle_with_the_auction_quantity_is_a_volume_mismatch(store):
    # the T-2068 era answer: open at the first trade, auction quantity inside the volume
    report = fbc.compare_first_bars(store, DAY, kite([24010.0, 24020.0, 24010.0, 24020.0, 5400]),
                                    tolerance_pct=0.05, volume_tolerance_pct=2.0)
    (row,) = report["indices"]
    assert report["status"] == "MISMATCH" and row["state"] == "MISMATCH" and "v" in row["differs_in"]
    assert row["stored_volume_matches_kite"] is False


def test_no_kite_candle_on_disk_says_what_is_needed(store):
    report = fbc.compare_first_bars(store, DAY, {}, tolerance_pct=0.05, volume_tolerance_pct=2.0)
    assert report["status"] == "NO_DATA" and "Kite 1-minute read" in report["needs"]
    assert [r["state"] for r in report["indices"]] == ["NO_KITE_CANDLE"]


def test_the_cli_reads_a_kite_file_and_makes_no_network_call(store, tmp_path, monkeypatch, capsys):
    import socket
    monkeypatch.setattr(socket.socket, "connect", lambda *a, **k: pytest.fail("network call"))
    path = tmp_path / "fut.json"
    path.write_text(json.dumps({FUT: [["2026-10-06T09:15:00+0530", 24000.0, 24020.0, 24000.0, 24020.0, 400]]}))
    out = tmp_path / "report.json"
    code = fbc.main(["--store", str(store.root), "--session", DAY.isoformat(), "--kite", str(path), "--out", str(out),
                     "--tolerance-pct", "0.05", "--volume-tolerance-pct", "2", "--fail-on-mismatch"])
    assert code == 0 and json.loads(out.read_text())["status"] == "OK"
