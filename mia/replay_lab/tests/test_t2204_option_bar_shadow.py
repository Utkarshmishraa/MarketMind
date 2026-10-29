"""T-2204: option_bar_shadow on a SIMULATED fixture (fixture data only, never a live record).

The stream side is a tick tape written through the engine's own spool + compaction (test_t1552_stage3_compare's
write_contract); the Kite side is market-data's history_days store written by its own DiskStore."""
from __future__ import annotations

import json
from datetime import timedelta, timezone
from types import SimpleNamespace

import pytest

from insight_data.history_days import DiskStore, Piece
from replay_lab.tests.test_run_day import SESSION, ist
from replay_lab.tools import option_bar_shadow as S

pytest.importorskip("pyarrow")
CE, CE_TOKEN = "NIFTY26OCT22600CE", 9000
UTC = timezone.utc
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


def write_two_leases(tmp_path):
    """T-2265 fixture (SIMULATED): the contract is leased 09:19:20-09:25:02, the lease ends (the tape goes silent, as
    the collector stops taping an unleased contract), and a new lease starts 09:30:20 and runs to 09:39. Ticks at
    seconds 1-4 of each minute carry its o, h, l, c. Kite holds every minute 09:15-09:39."""
    from signal_engine.spool import SpoolWriter
    from signal_engine.store import ParquetStore
    from signal_engine.types import Tick
    minute = rows()
    root = tmp_path / "data" / "market_minds"
    cum, ticks = 10_000, []

    def tick(at, px):
        t = at.astimezone(UTC)
        ticks.append(Tick(CE_TOKEN, CE, t, t, px, cum, 1, 110.0))

    def lease(start, bars, cut_last=False):
        nonlocal cum
        tick(start, bars[0][1])                                   # the subscription's snapshot tick
        for n, (ts, o, h, l, c, v) in enumerate(bars):
            prices = (o, h) if cut_last and n == len(bars) - 1 else (o, h, l, c)   # the lease ends inside the minute
            for k, px in enumerate(prices):
                cum += v * (k + 1) // 4 - v * k // 4
                tick(ts + timedelta(seconds=k + 1), px)
    lease(ist("09:19") + timedelta(seconds=20), minute[5:11], cut_last=True)     # 09:20 .. 09:25 (cut at 09:25:02)
    lease(ist("09:30") + timedelta(seconds=20), minute[16:25])                   # 09:31 .. 09:39
    spool = SpoolWriter(root, fsync_every_s=0)
    spool.append_many(ticks)
    spool.close()
    ParquetStore(root).compact_ticks(SESSION, spool_root=root)
    cache = tmp_path / "cache"
    cache.mkdir()
    write_kite(cache, "minute", minute)
    write_kite(cache, "5minute", five_minute(minute))
    return tmp_path / "data", cache


def test_t2265_each_lease_gets_its_own_runtime_and_the_lease_end_minute_is_no_bar(tmp_path):
    from replay_lab.sandbox.ports import tape_minutes
    data, _ = write_two_leases(tmp_path)
    tape = tape_minutes(data, SESSION, CE)
    assert [(lease["stream_from"], lease["last_tick"].replace(second=0)) for lease in tape["leases"]] == [
        (ist("09:20").astimezone(UTC), ist("09:25").astimezone(UTC)),
        (ist("09:31").astimezone(UTC), ist("09:39").astimezone(UTC))]
    opens = [c.open_time.astimezone(ist("09:15").tzinfo).strftime("%H:%M") for c in tape["bars"]]
    # the 09:25 minute the first lease ended in and the 09:30 minute the second began in are never bars (live: the
    # ended runtime drops its open minute; the new one drops its first as partial)
    assert "09:25" not in opens and "09:30" not in opens
    assert opens[:5] == ["09:20", "09:21", "09:22", "09:23", "09:24"] and opens[5] == "09:31"
    assert tape["partial_dropped"] == 2 and tape["stream_from"] == ist("09:20").astimezone(UTC)


def test_t2265_minutes_between_two_leases_are_not_missing_stream_minutes(tmp_path):
    data, cache = write_two_leases(tmp_path)
    report = S.shadow(SESSION, data, cache, CFG)
    one = report["intervals"]["1m"]["totals"]
    row = report["intervals"]["1m"]["contracts"][CE]
    # compared: 09:20-09:24 and 09:31-09:38 (the last tick's minute 09:39 is not proved); 09:25-09:30 had no lease
    assert (one["bars_compared"], one["identical"], one["ohlc_mismatch"]) == (13, 13, 0)
    assert one["missing_in_stream"] == 0 and row["outside_lease"] == 6 and row["leases"] == 2
    assert one["outside_lease"] == 6 and one["re_leased_contracts"] == 1 and one["verdict"] == "MATCH"
    five = report["intervals"]["5m"]["totals"]
    # only 09:20 lies wholly inside one lease (09:25 spans the end of the first, 09:30 the start of the second, 09:35
    # ends after the last tick): no bucket mixes two leases or a partial minute
    assert (five["bars_compared"], five["identical"], five["ohlc_mismatch"]) == (1, 1, 0)


def write_boundary_tape(tmp_path):
    """T-2275 fixture (SIMULATED): the T-2204 contract leased 09:19:20 onwards, each minute's o, h, l, c at seconds 1-4,
    plus one extra tick stamped :59 in three minutes that changes that minute's close against Kite: 09:29:59 whose
    last_trade_time is 09:28:30 (the minute before its stamp's), 09:33:59 traded 09:33:58 (same minute) and 09:35:59
    without last_trade_time (as on a tape written before T-2275)."""
    from signal_engine.spool import SpoolWriter
    from signal_engine.store import ParquetStore
    from signal_engine.types import Tick
    minute = rows()
    extra = {ist("09:29"): (121.6, ist("09:28") + timedelta(seconds=30)),
             ist("09:33"): (121.0, ist("09:33") + timedelta(seconds=58)), ist("09:35"): (119.5, None)}
    root = tmp_path / "data" / "market_minds"
    first = (ist("09:19") + timedelta(seconds=20)).astimezone(UTC)
    cum = 10_000
    ticks = [Tick(CE_TOKEN, CE, first, first, minute[5][1], cum, 1, 110.0, first)]
    for ts, o, h, l, c, v in minute[5:]:
        for k, (sec, px) in enumerate(((1, o), (2, h), (3, l), (4, c))):
            at = (ts + timedelta(seconds=sec)).astimezone(UTC)
            ticks.append(Tick(CE_TOKEN, CE, at, at, px, cum + v * (k + 1) // 4, 1, 110.0, at))
        cum += v
        if ts in extra:
            px, traded = extra[ts]
            at = (ts + timedelta(seconds=59)).astimezone(UTC)
            ticks.append(Tick(CE_TOKEN, CE, at, at, px, cum, 0, 110.0, traded and traded.astimezone(UTC)))
    spool = SpoolWriter(root, fsync_every_s=0)
    spool.append_many(ticks)
    spool.close()
    ParquetStore(root).compact_ticks(SESSION, spool_root=root)
    cache = tmp_path / "cache"
    cache.mkdir()
    write_kite(cache, "minute", minute)
    write_kite(cache, "5minute", five_minute(minute))
    return tmp_path / "data", cache


def test_t2275_counts_mismatches_with_a_59_stamp_traded_in_the_previous_minute(tmp_path):
    data, cache = write_boundary_tape(tmp_path)
    report = S.shadow(SESSION, data, cache, CFG)
    one = report["intervals"]["1m"]["totals"]
    assert one["ohlc_mismatch"] == 3 and one["bars_compared"] == 19        # the bars themselves: unchanged rules
    assert {k: v for k, v in one["minute_boundary"].items() if k != "label"} == {
        "mismatches": 3, "with_59_stamp": 3, "ltt_previous_minute": 1, "ltt_other_minute": 1, "ltt_unknown": 1}
    assert "DIAGNOSTIC" in one["minute_boundary"]["label"]
    assert report["intervals"]["1m"]["contracts"][CE]["minute_boundary"]["ltt_previous_minute"] == 1
    assert "minute_boundary" not in report["intervals"]["5m"]["totals"]
    assert "1 with last_trade_time in the previous minute" in S.verdict_line(report)


def test_t2275_a_mismatch_without_a_59_tick_is_not_a_boundary_case(tmp_path):
    data, cache = fixture(tmp_path, change=(rows()[14][0], 121.6))       # the close tick is at second 4
    one = S.shadow(SESSION, data, cache, CFG)["intervals"]["1m"]["totals"]
    assert one["ohlc_mismatch"] == 1 and one["minute_boundary"]["mismatches"] == 1
    assert one["minute_boundary"]["with_59_stamp"] == 0
