"""T-2204: option_bar_shadow on a SIMULATED fixture (fixture data only, never a live record).

The stream side is a tick tape written through the engine's own spool + compaction (test_t1552_stage3_compare's
write_contract); the Kite side is market-data's history_days store written by its own DiskStore."""
from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from insight_data.history_days import DiskStore, Piece
from replay_lab.tests.test_run_day import SESSION, ist
from replay_lab.tools import option_bar_shadow as S

pytest.importorskip("pyarrow")
CE, CE_TOKEN = "NIFTY26OCT22600CE", 9000
CFG = {"status": "UNCALIBRATED", "within_ticks": 1, "min_within_share_pct": 99.5, "max_missing_share_pct": 0.5,
       "tick_fallback": 0.05, "worst_contracts": 10}


def rows(count=25):
    out = []
    for i in range(count):
        o = 120 + (i % 5) * 0.5
        out.append((ist("09:15") + timedelta(minutes=i), o, o + 1.5, o - 1.0, o + 0.5, 650 + 65 * i))
    return out


def kite_row(ts, o, h, l, c, v):
    return [ts.strftime("%Y-%m-%dT%H:%M:%S+0530"), o, h, l, c, v]


def five_minute(minute_rows):
    out = []
    for k in range(0, len(minute_rows) - len(minute_rows) % 5, 5):
        g = minute_rows[k:k + 5]
        out.append((g[0][0], g[0][1], max(r[2] for r in g), min(r[3] for r in g), g[-1][4], sum(r[5] for r in g)))
    return out


def write_kite(cache, interval, kite_rows):
    store = DiskStore(cache / "history_days.sqlite3", 10_000_000)
    lo, hi = kite_rows[0][0].replace(tzinfo=None), kite_rows[-1][0].replace(tzinfo=None)
    store.save((str(CE_TOKEN), interval, 0), {SESSION: Piece(lo, hi, hi, 0.0, [kite_row(*r) for r in kite_rows])})


def fixture(tmp_path, change=None, drop_kite_minute=None, nfo=True):
    from replay_lab.tests.test_t1552_stage3_compare import write_contract
    day = SimpleNamespace(data=tmp_path / "data")
    minute = rows()
    write_contract(day, minute, minute[5:], change=change)              # the lease starts 09:19:20, stream 09:20
    cache = tmp_path / "cache"
    cache.mkdir()
    write_kite(cache, "minute", [r for r in minute if r[0] != drop_kite_minute])
    write_kite(cache, "5minute", five_minute(minute))
    if nfo:
        (cache / f"instruments-NFO-{SESSION.isoformat()}.csv").write_text(
            "instrument_token,tradingsymbol,instrument_type,tick_size\n"
            f"{CE_TOKEN},{CE},CE,0.05\n", encoding="utf-8")
    return day.data, cache


def test_matching_stream_and_kite_bars_are_identical_and_match(tmp_path):
    data, cache = fixture(tmp_path)
    report = S.shadow(SESSION, data, cache, CFG)
    one, five = report["intervals"]["1m"]["totals"], report["intervals"]["5m"]["totals"]
    # 1m: 09:20 (stream start) .. 09:38 (the last tick's minute 09:39 is not proved by the stream)
    assert (one["windows"], one["bars_compared"], one["identical"], one["ohlc_mismatch"]) == (1, 19, 19, 0)
    assert one["missing_in_stream"] == one["missing_in_kite"] == one["volume_mismatch"] == 0
    # 5m: only buckets wholly inside the stream: 09:20, 09:25, 09:30 (09:15 began before it, 09:35 after the last tick)
    assert (five["bars_compared"], five["identical"]) == (3, 3)
    assert report["verdict"] == "MATCH" and one["verdict"] == five["verdict"] == "MATCH"
    row = report["intervals"]["1m"]["contracts"][CE]
    assert row["tick_source"] == "kite tick_size" and row["overlap_from"] == "2026-10-22T09:20:00"
    assert "MATCH" in S.verdict_line(report) and "UNCALIBRATED" in S.verdict_line(report)


def test_a_price_and_a_missing_minute_make_the_verdict_different(tmp_path):
    data, cache = fixture(tmp_path, change=(rows()[14][0], 121.6), drop_kite_minute=rows()[12][0], nfo=False)
    report = S.shadow(SESSION, data, cache, CFG)
    one = report["intervals"]["1m"]["totals"]
    assert one["ohlc_mismatch"] == 1 and one["missing_in_kite"] == 1 and one["bars_compared"] == 18
    assert one["max_abs"] == pytest.approx(0.9) and one["within_tolerance"] == 17
    assert one["verdict"] == "DIFFERENT" and report["verdict"] == "DIFFERENT"
    worst = one["worst_contracts"][0]
    assert worst["contract"] == CE and worst["largest"][0]["at"] == "2026-10-22T09:29:00"
    assert report["intervals"]["1m"]["contracts"][CE]["tick_source"] == "fallback (UNCALIBRATED)"
    assert report["intervals"]["5m"]["totals"]["ohlc_mismatch"] == 1       # the 09:25 bucket closes on the changed minute


def test_missing_inputs_say_unavailable_and_exit_2(tmp_path, monkeypatch):
    out = tmp_path / "out"
    code = S.main(["--session", SESSION.isoformat(), "--data-dir", str(tmp_path / "none"),
                   "--cache-dir", str(tmp_path / "none"), "--out", str(out)])
    body = json.loads((out / f"option_bar_shadow-{SESSION.isoformat()}.json").read_text(encoding="utf-8"))
    assert code == 2 and body["status"] == "UNAVAILABLE" and "input missing" in body["reason"]
    assert body["verdict"] == "NO_DATA" and body["threshold"]["status"] == "UNCALIBRATED"


def test_settings_carry_the_uncalibrated_threshold():
    cfg = S.settings()
    assert cfg["status"] == "UNCALIBRATED" and cfg["within_ticks"] == 1 and cfg["min_within_share_pct"] == 99.5
