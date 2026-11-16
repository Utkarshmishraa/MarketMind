"""T-1552 / T-1553 stage 3 comparison harness on a SIMULATED fixture day (fixture data only, never a live record).

The fixture is test_run_day's day plus one option contract's recorded Kite 1m bars and its recorded tick tape (written
through the engine's own spool + compaction, exactly as the live engine writes a leased contract's tape)."""
from __future__ import annotations

import json
import os
from argparse import Namespace
from datetime import timedelta, timezone


from backtest.sandbox.ports import TapeOptionBars, tape_minutes
from backtest.tests.test_run_day import CORE, SESSION, ist, make_day, write_json
from backtest.tools import stage3_compare as S

import pyarrow  # noqa: F401
UTC = timezone.utc
CE, CE_TOKEN = "NIFTY26OCT22600CE", 9000


def contract_rows(count=25):
    out = []
    for i in range(count):
        o = 120 + (i % 5) * 0.5
        out.append((ist("09:15") + timedelta(minutes=i), o, o + 1.5, o - 1.0, o + 0.5, 650 + 65 * i))
    return out


def write_contract(day, rows, tape_rows, tape_start_s=20, change=None):
    """Kite 1m bars of the contract (universe/options_minute) and its tick tape from ``tape_rows`` (the lease starts
    ``tape_start_s`` seconds into the first tape minute, with one snapshot tick)."""
    from collector.spool import SpoolWriter
    from collector.store import ParquetStore
    from collector.types import Tick
    write_json(day.data / "universe" / "options_minute" / f"{CE}.json",
               {"symbol": CE, "kind": "OPTION", "instrument_token": CE_TOKEN, "interval": "minute",
                "candles": [[ts.strftime("%Y-%m-%dT%H:%M:%S+0530"), o, h, l, c, v] for ts, o, h, l, c, v in rows]})
    root = day.data / "market_minds"
    first = tape_rows[0][0] - timedelta(minutes=1) + timedelta(seconds=tape_start_s)
    cum = 10_000
    ticks = [Tick(CE_TOKEN, CE, first.astimezone(UTC), first.astimezone(UTC), tape_rows[0][1], cum, 1, 110.0)]
    for ts, o, h, l, c, v in tape_rows:
        if change and ts == change[0]:
            c = change[1]
        for k, (sec, px) in enumerate(((1, o), (2, h), (3, l), (4, c))):
            t = (ts + timedelta(seconds=sec)).astimezone(UTC)
            ticks.append(Tick(CE_TOKEN, CE, t, t, px, cum + v * (k + 1) // 4, 1, 110.0))
        cum += v
    spool = SpoolWriter(root, fsync_every_s=0)
    spool.append_many(ticks)
    spool.close()
    ParquetStore(root).compact_ticks(SESSION, spool_root=root)


def test_tape_minutes_rebuild_the_kite_bars_from_the_stream_start(tmp_path):
    day = make_day(tmp_path)
    rows = contract_rows()
    write_contract(day, rows, rows[5:])                                  # the lease starts at 09:19:20
    tape = tape_minutes(day.data, SESSION, CE)
    assert tape["stream_from"] == ist("09:20").astimezone(UTC) and tape["partial_dropped"] == 1
    assert [(c.open_time, c.open, c.high, c.low, c.close, c.volume) for c in tape["bars"]] == [
        (ts.astimezone(UTC), o, h, l, c, v) for ts, o, h, l, c, v in rows[5:]]
    recorded = TapeOptionBars(day.data, SESSION, {CE})
    spliced = recorded.minute(CE)
    assert len(spliced) == len(rows) and recorded.stream[CE]["history_bars"] == 5   # back-fill + stream
    import asyncio
    from ideas import clock as clk
    from backtest.sandbox.ports import ReplayBars
    port = ReplayBars(recorded, {CE_TOKEN: CE})
    with clk.use(clk.ManualClock(ist("09:40"))):                       # what the ideas lanes read through the port
        five = asyncio.run(port.candles(CE_TOKEN, "5m", ist("09:15"), ist("09:35")))
    assert [c.open_time for c in five] == [ist(t).astimezone(UTC) for t in ("09:15", "09:20", "09:25", "09:30", "09:35")]
    assert tape_minutes(day.data, SESSION, "NIFTY26OCT22600PE") is None             # never leased: no tape


def test_bar_diff_counts_equal_and_different_minutes(tmp_path):
    day = make_day(tmp_path)
    rows = contract_rows()
    write_contract(day, rows, rows[5:], change=(rows[10][0], 999.0))
    report = S.bar_diff(day.data, SESSION, [CE])
    row = report["contracts"][CE]
    assert row["equal"] == 19 and row["different"] == 1 and "only_history" not in row
    assert row["largest"][0]["at"] == rows[10][0].astimezone(UTC).isoformat()
    assert report["totals"] == {"equal": 19, "different": 1}


def test_no_option_tape_is_stated_plainly_and_runs_nothing(tmp_path):
    day = make_day(tmp_path)
    args = Namespace(date=SESSION.isoformat(), out=str(tmp_path / "cmp"), source=None, orchestrator_db=str(day.db),
                     data_dir=str(day.data), start="09:15", end="09:40", bars_only=False, allow_during_freeze=True)
    report = S.compare(args)
    assert report["verdict"] == "NO_OPTION_TAPES" and report["contracts_with_tape"] == 0
    assert "recorded no option-contract tick tape" in report["detail"] and "runs" not in report


def test_event_diff_names_what_only_one_arm_produced():
    a = [{"stream": "idea_event", "idea_id": "i1", "type": "PENDING", "family": "F", "symbol": "NIFTY", "kind": "OPTION",
          "side": "BUY", "bar_time": "t1", "price": 1.0},
         {"stream": "idea_event", "idea_id": "i1", "type": "ACTIVATED", "family": "F", "symbol": "NIFTY",
          "kind": "OPTION", "side": "BUY", "bar_time": "t2", "price": 2.0},
         {"stream": "idea_event", "idea_id": "i1", "type": "STOP_HIT", "family": "F", "symbol": "NIFTY",
          "kind": "OPTION", "side": "BUY", "bar_time": "t3", "price": 1.5}]
    assert S.diff_events(a, list(a))["identical"] is True
    b = a[:2] + [{**a[2], "type": "TARGET_HIT", "price": 3.0}]
    diff = S.diff_events(a, b)
    assert diff["identical"] is False and diff["entries"]["only_a"] == [] and diff["ideas"]["only_b"] == []
    assert diff["exits"]["only_a"][0][4] == "STOP_HIT" and diff["exits"]["only_b"][0][4] == "TARGET_HIT"


def test_compare_runs_the_day_both_ways_and_reports_identical(tmp_path, monkeypatch):
    """Both arms of a fixture day whose tape rebuilds the Kite bars exactly: the same events, verdict IDENTICAL. The
    fixture's lanes (the NIFTY index plan) read no option bars, so this proves the harness end to end (two fenced runs,
    their manifests, the diff), not idea equivalence on a real day: that is Monday's recorded session."""
    day = make_day(tmp_path)
    rows = contract_rows()
    write_contract(day, rows, rows[5:])
    monkeypatch.setenv("PYTHONPATH", str(CORE))
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    out = tmp_path / "cmp"
    args = Namespace(date=SESSION.isoformat(), out=str(out), source=None, orchestrator_db=str(day.db),
                     data_dir=str(day.data), start="09:15", end="09:40", bars_only=False, allow_during_freeze=True,
                     # T-3291: the fixture day is too short for the lane's qualification step; this test is about the
                     # two bar sources, so that one step is off in both arms (its own tests: test_t3291_lane_qualification)
                     override=["option_lane.qualification.enabled=false"])
    report = S.compare(args)
    assert report["contracts_with_tape"] == 1 and report["bars"]["totals"] == {"equal": 20}
    assert report["verdict"] == "IDENTICAL" and report["events"]["ideas"]["a"] == report["events"]["ideas"]["b"]
    manifest_b = json.loads((out / "B_stream" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest_b["option_bars"]["source"] == "stream" and manifest_b["status"] != "ABORTED"
    manifest_a = json.loads((out / "A_kite_history" / "manifest.json").read_text(encoding="utf-8"))
    bars_a = manifest_a["option_bars"]
    assert (bars_a["source"], bars_a["stream"]) == ("kite_history", {})
    # T-3252 label: the fixture's option bars sit in the after-close store; the options lane's replay quote read prices
    # its contract from them (no quote tape for it), so the run names it as fetched after the session
    assert bars_a["fetched_after_session"] == ["NIFTY26OCT22600CE"]


def test_t3028_a_day_past_the_tick_hot_window_is_rebuilt_from_the_d_archive(tmp_path, monkeypatch):
    """T-3028: once the collector's 5-session rule removed the day's live tick folder, the Test-a-day replay reads the
    same tape from the compressed archive on D: (kite_archive's ticks.parquet) and rebuilds the same bars."""
    import shutil
    from backtest.tools import kite_archive
    day = make_day(tmp_path)
    rows = contract_rows()
    write_contract(day, rows, rows[5:])
    live = tape_minutes(day.data, SESSION, CE)
    outbox = tmp_path / "outbox"
    monkeypatch.setenv("MIA_ARCHIVE_OUTBOX", str(outbox))
    folder = outbox / f"date={SESSION.isoformat()}"
    folder.mkdir(parents=True)
    kite_archive._partitions(day.data / "market_minds" / "ticks", SESSION.isoformat()).to_parquet(
        folder / "ticks.parquet", compression="zstd", index=False)           # exactly as write_day stores the dataset
    shutil.rmtree(day.data / "market_minds" / "ticks")                        # the live day is gone
    archived = tape_minutes(day.data, SESSION, CE)
    assert archived is not None and archived["ticks"] == live["ticks"]
    assert [(c.open_time, c.open, c.high, c.low, c.close, c.volume) for c in archived["bars"]] == \
        [(c.open_time, c.open, c.high, c.low, c.close, c.volume) for c in live["bars"]]
    assert tape_minutes(day.data, SESSION, "NIFTY26OCT22600PE") is None       # not in the archive either
