"""T-1390 (Test a day 5/8): the run_day driver on a SIMULATED fixture day (fixture data only, never a live record).

The fixture: a decisions database made by the live IdeaStore (NIFTY 50 daily bars for six weeks, the previous evening's
scan, rows of the replayed day that the rewind must remove, one equity idea carried over from the day before with an
exit on the replayed day) and a recorded data folder (NIFTY 50 1-minute bars of the day, two NIFTY option contracts in
the day's option master snapshot). A run is its own process (the guard's audit hook cannot be removed)."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from ideas.ideas import ports
from ideas.ideas.store import IdeaStore
from ideas.watch_market import WatchMarket
from backtest.sandbox import run_day
from backtest.sandbox.ports import ReplayCatalogue

IST = timezone(timedelta(hours=5, minutes=30))
SESSION = date(2026, 10, 22)
CORE = Path(__file__).resolve().parents[2]
NIFTY_TOKEN = 256265


def ist(hhmm: str, day: date = SESSION) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


def sessions_before(day: date, n: int) -> list[date]:
    out, d = [], day - timedelta(days=1)
    while len(out) < n:
        if d.weekday() < 5 and d not in (date(2026, 10, 2), date(2026, 10, 20)):
            out.append(d)
        d -= timedelta(days=1)
    return sorted(out)


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def day(tmp_path):
    return make_day(tmp_path)


def make_day(tmp_path: Path, minutes: list[tuple[float, float, float, float, int]] | None = None,
             ban_list_loaded: bool = False, extra_contracts: tuple[tuple[int, str], ...] = ()) -> SimpleNamespace:
    """The fixture day. ``minutes``: the day's NIFTY 50 1-minute (open, high, low, close, volume) from 09:15
    (default: 120 minutes rising 3 points a minute from 22,420). ``ban_list_loaded``: the day's F&O ban list (no
    bans) was loaded the evening before (without it every pass walks the previous days' lists). ``extra_contracts``:
    (strike, CE|PE) NIFTY 27 Oct options in the day's option master besides the 22600 CE / PE."""
    db = tmp_path / "source" / "orchestrator.sqlite3"
    store = IdeaStore(db, "LIVE")
    store.initialize()
    if ban_list_loaded:
        from ideas.ban_list import BanListStore
        BanListStore(db).initialize()
        with sqlite3.connect(db) as conn:
            conn.execute("INSERT INTO fno_ban_list_loads (as_of_date, source, symbols, loaded_at)"
                         " VALUES (?, 'NSE', 0, '2026-10-21T14:00:00+00:00')", (SESSION.isoformat(),))
    bars = []
    for i, d in enumerate(sessions_before(SESSION, 30)):
        base = 22000 + 10 * i
        bars.append((d, base, base + 120, base - 80, base + 40))
    with sqlite3.connect(db) as conn:
        conn.executemany("INSERT INTO idea_daily_bars (symbol, session, open, high, low, close, volume)"
                         " VALUES ('NIFTY_50', ?, ?, ?, ?, ?, 0)", [(d.isoformat(), o, h, l, c) for d, o, h, l, c in bars])
        conn.execute("INSERT INTO idea_daily_bars (symbol, session, open, high, low, close, volume)"
                     " VALUES ('NIFTY_50', ?, 1, 1, 1, 1, 0)", (SESSION.isoformat(),))   # the day itself: look-ahead
        scan = {"scan_id": "s-prev", "as_of": "2026-10-21", "mode": "LIVE", "members": {}, "watchlist": []}
        conn.execute("INSERT INTO idea_scans (scan_id, created_at, as_of, mode, config_version, payload_json)"
                     " VALUES ('s-prev', '2026-10-21T10:17:00+00:00', '2026-10-21', 'LIVE', 'x', ?)", (json.dumps(scan),))
        conn.execute("INSERT INTO idea_scans (scan_id, created_at, as_of, mode, config_version, payload_json)"
                     " VALUES ('s-day', '2026-10-22T10:17:00+00:00', '2026-10-22', 'LIVE', 'x', ?)",
                     (json.dumps({**scan, "scan_id": "s-day", "as_of": "2026-10-22"}),))
        for event_id, received in (("before", "2026-10-21T09:00:00+00:00"), ("during", "2026-10-22T04:00:00+00:00")):
            conn.execute("INSERT INTO notification_inbox (event_id, received_at, event_at, source, category, symbol,"
                         " test, title, message, payload_json, status) VALUES (?, ?, ?, 'IDEAS', 'OPTION_IDEA', 'X', 0,"
                         " 't', 'm', '{}', 'PENDING')", (event_id, received, received))
        # an equity idea opened the day before, closed by the replayed day (the rewind reopens it)
        payload = {"idea_id": "carried", "status": "CLOSED", "symbol": "NIFTY 50", "kind": "EQUITY", "side": "BUY",
                   "family": "BREAKOUT", "horizon": "SWING", "opened_session": "2026-10-21", "events": [
            {"event_id": "c-entry", "type": "NEW_IDEA", "at": "2026-10-21T10:00:00+05:30"},
            {"event_id": "c-exit", "type": "STOP_HIT", "at": "2026-10-22T10:00:00+05:30",
             "detected_at": "2026-10-22T04:31:00+00:00"}]}
        conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, horizon, status, opened_session,"
                     " entry_at, updated_at, payload_json) VALUES ('carried', 'LIVE', 'EQUITY', 'NIFTY 50', 'BUY',"
                     " 'BREAKOUT', 'SWING', 'CLOSED', '2026-10-21', '2026-10-21T10:00:00+05:30',"
                     " '2026-10-22T10:01:00+05:30', ?)", (json.dumps(payload),))
    with sqlite3.connect(db) as conn:   # outside the store's triggers: events go in through plain inserts
        for event_id, kind, at, detected in (("c-entry", "NEW_IDEA", "2026-10-21T10:00:00+05:30", None),
                                             ("c-exit", "STOP_HIT", "2026-10-22T10:00:00+05:30",
                                              "2026-10-22T04:31:00+00:00")):
            conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message,"
                         " detected_at) VALUES (?, 'carried', 'LIVE', ?, ?, 1.0, '{}', 'm', ?)",
                         (event_id, kind, at, detected))

    data = tmp_path / "data"
    candles, price = [], 22420.0
    for prev in sessions_before(SESSION, 3):   # earlier sessions: served (closed before the clock)
        for m in range(0, 60):
            t = ist("09:15", prev) + timedelta(minutes=m)
            candles.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), price, price + 2, price - 2, price, 1000])
    if minutes is None:
        minutes = [(price + 3 * m, price + 3 * m + 4, price + 3 * m - 3, price + 3 * m + 2, 5000 + m)
                   for m in range(0, 120)]
    for m, (o, h, low, c, v) in enumerate(minutes):
        t = ist("09:15") + timedelta(minutes=m)
        candles.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), o, h, low, c, v])
    write_json(data / "minute_history" / "minute" / "NIFTY_50.json",
               {"symbol": "NIFTY 50", "kind": "INDEX", "instrument_token": NIFTY_TOKEN, "interval": "minute",
                "candles": candles})
    rows = [{"tradingsymbol": f"NIFTY26OCT{k}{s}", "instrument_token": 9000 + i, "name": "NIFTY",
             "expiry": "2026-10-27", "strike": float(k), "option_type": s, "lot_size": 65}
            for i, (k, s) in enumerate([(22600, "CE"), (22600, "PE"), *extra_contracts])]
    write_json(data / "catalogue" / "snapshots" / "nfo_options_20261021T103025.000000Z.json",
               {"fetched_at": "2026-10-21T10:30:25+00:00", "rows": rows[:1]})
    write_json(data / "catalogue" / "snapshots" / "nfo_options_20261022T103028.000000Z.json",
               {"fetched_at": "2026-10-22T10:30:28+00:00", "rows": rows})
    write_json(data / "catalogue" / "snapshots" / "nfo_options_20261023T103028.000000Z.json",
               {"fetched_at": "2026-10-23T10:30:28+00:00", "rows": []})   # a later day: never read
    return SimpleNamespace(db=db, data=data, root=tmp_path)


def launch(day, out: Path, *extra) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(CORE), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, "-m", "backtest.sandbox.run_day", "--date", SESSION.isoformat(),
                           "--out", str(out), "--orchestrator-db", str(day.db), "--data-dir", str(day.data),
                           "--start", "09:15", "--end", "09:40", "--allow-during-freeze", *extra],
                          cwd=CORE, env=env, capture_output=True, text=True, timeout=600)


def lane_decisions(out: Path) -> list[dict]:
    """The run's options-lane decisions (lane.jsonl), without the measured work seconds (wall time, not a decision)."""
    from backtest.sandbox.lane_pass import read_lane
    return [{k: v for k, v in row.items() if k != "work_s"} for row in read_lane(out)]


def test_run_day_two_runs_give_the_same_lane_decisions_and_touch_no_source(tmp_path):
    """The options alert lane on the fixture day, its one setup judgement pinned (test_lane_day.py: a My strategy call
    signal of the 09:30 candle, alerted at 09:45): two runs give the same lane decisions and Desk rows, and the source
    store is never written."""
    import test_lane_day
    day = make_day(tmp_path, ban_list_loaded=True)
    write_json(day.data / "universe" / "options_minute" / "NIFTY26OCT22600CE.json",
               {"symbol": "NIFTY26OCT22600CE", "kind": "OPTION", "instrument_token": 9000, "interval": "minute",
                "source": "KITE_HISTORICAL", "capture": "FETCHED_AFTER_SESSION", "candles": test_lane_day.premium()})
    test_lane_day.write_previous_oi(day.data)   # review C F-1: the bar-priced quote's open interest estimate
    before = (day.db.read_bytes(), day.db.stat().st_mtime_ns)
    env = {**os.environ, "PYTHONPATH": str(CORE), "PYTHONDONTWRITEBYTECODE": "1", "OPTION_PAPER_ONLY": "false"}
    runs = []
    for name in ("one", "two"):
        out = day.root / name
        done = subprocess.run([sys.executable, test_lane_day.__file__, "--date", SESSION.isoformat(), "--out", str(out),
                               "--orchestrator-db", str(day.db), "--data-dir", str(day.data), "--start", "09:15",
                               "--end", "09:55", "--allow-during-freeze"],
                              cwd=CORE, env=env, capture_output=True, text=True, timeout=600)
        assert done.returncode == 0, done.stderr[-3000:]
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        events = (out / "events.jsonl").read_text(encoding="utf-8").splitlines()
        runs.append((manifest, events, lane_decisions(out)))
    (m1, e1, l1), (m2, e2, l2) = runs
    assert l1 == l2 and any(r["state"] == "ALERTED" for r in l1), l1
    assert e1 == e2 and m1["fingerprint"] == m2["fingerprint"] and m1["events"] == len(e1) - 1
    assert (day.db.read_bytes(), day.db.stat().st_mtime_ns) == before   # the source copy is never written


def test_run_day_two_runs_give_the_same_events_and_touch_no_source(day):
    before = (day.db.read_bytes(), day.db.stat().st_mtime_ns)
    runs = []
    for name in ("one", "two"):
        out = day.root / name
        done = launch(day, out)
        assert done.returncode == 0, done.stderr[-3000:]
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        events = (out / "events.jsonl").read_text(encoding="utf-8").splitlines()
        runs.append((manifest, events, lane_decisions(out)))
    (m1, e1, l1), (m2, e2, l2) = runs
    assert e1 == e2 and l1 == l2 and m1["fingerprint"] == m2["fingerprint"] and m1["events"] == len(e1) - 1
    assert (day.db.read_bytes(), day.db.stat().st_mtime_ns) == before   # the source copy is never written
    # honest labels: every output says SIMULATED / replay of the day
    assert m1["label"].startswith("SIMULATED: replay of 2026-10-22")
    assert json.loads(e1[0])["label"] == "SIMULATED: replay of 2026-10-22"
    passes = (day.root / "one" / "passes.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(passes[0])["label"] == "SIMULATED: replay of 2026-10-22"
    # the live pass grid: the fast loop every 1-minute close + settle, the slow loop every 5-minute close + settle
    assert m1["passes"]["fast"] == 25 and m1["passes"]["slow"] == 5 and not m1["passes"]["failed"]
    assert m1["guard"]["forced_env"] == {"ORCHESTRATOR_ENGINE_BARS": "false"} and m1["guard_violations"] == []
    # every event lies inside the simulated window; the retired 09:30 index plan never comes back
    rows = [json.loads(line) for line in e1[1:]]
    assert all("2026-10-22T09:15" <= r["sim_at"] <= "2026-10-22T09:39:05" for r in rows)
    assert not [r for r in rows if r.get("category") == "INDEX_PLAN"] and not m1["sim"]["inbox"].get("INDEX_PLAN")
    # what the record lacks is a DATA_GAP, never CLEAR (no quote tape for this fixture day)
    assert m1["status"] == "DATA_GAP" and any(g["key"] == "quotes:tape" for g in m1["data_gaps"]) and "live" in m1


def test_run_day_rewind_cuts_the_copy_back_to_the_start(day, tmp_path):
    copy = tmp_path / "copy.sqlite3"
    run_day.copy_database(day.db, copy)
    report = run_day.rewind(copy, SESSION, ist("09:15"))
    with sqlite3.connect(copy) as conn:
        assert [r[0] for r in conn.execute("SELECT event_id FROM notification_inbox")] == ["before"]
        assert [r[0] for r in conn.execute("SELECT as_of FROM idea_scans")] == ["2026-10-21"]
        assert conn.execute("SELECT MAX(session) FROM idea_daily_bars").fetchone()[0] == "2026-10-21"
        assert [r[0] for r in conn.execute("SELECT event_id FROM idea_events WHERE idea_id='carried'")] == ["c-entry"]
        status, payload = conn.execute("SELECT status, payload_json FROM ideas WHERE idea_id='carried'").fetchone()
        assert status == "ACTIVE" and json.loads(payload)["status"] == "ACTIVE"
        assert [e["event_id"] for e in json.loads(payload)["events"]] == ["c-entry"]
        # the store's append-only triggers are back after the one rewind transaction
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM idea_events WHERE event_id='c-entry'")
    assert report["reopened_ideas"] == [{"idea_id": "carried", "status": "ACTIVE"}]
    assert report["triggers_restored"] > 0


def test_run_day_catalogue_port_replaces_the_insight_request(day, monkeypatch):
    catalogue = ReplayCatalogue(day.data, SESSION)
    assert catalogue.names()[NIFTY_TOKEN] == "NIFTY 50" and catalogue.names()[9001] == "NIFTY26OCT22600PE"
    assert catalogue.source["NFO"]["file"].endswith("20261022T103028.000000Z.json")   # the day's, not the next day's

    class NoClient:
        async def get(self, *a, **k):
            raise AssertionError("the Insight catalogue must not be asked under a catalogue port")
    watch = WatchMarket(SimpleNamespace(client=NoClient()))
    from ideas import clock as clk
    with clk.use(clk.ManualClock(ist("09:20"))), ports.use(catalogue=catalogue):
        rows = asyncio.run(watch.catalogue())
    assert ports.catalogue() is None
    nse = [r for r in rows if r["exchange"] == "NSE"]
    nfo = [r for r in rows if r["exchange"] == "NFO"]
    assert [(r["symbol"], r["segment"], r["instrument_token"]) for r in nse] == [("NIFTY 50", "INDICES", NIFTY_TOKEN)]
    assert sorted(r["symbol"] for r in nfo) == ["NIFTY26OCT22600CE", "NIFTY26OCT22600PE"]
    assert {r["underlying"] for r in nfo} == {"NIFTY"} and all(r["tick_size"] is None for r in nfo)
    assert "catalogue:NFO:tick_size" in catalogue.gaps


def test_run_day_refuses_in_the_freeze(day, tmp_path, monkeypatch):
    # T-1392: the one hold rule (shared.session.change_freeze) holds the wall clock now
    monkeypatch.setattr(run_day.shared.session, "change_freeze",
                        lambda now: {"held": True, "start": "08:15", "end": "15:45"})
    args = SimpleNamespace(date=SESSION.isoformat(), out=str(tmp_path / "run"), source=None,
                           orchestrator_db=str(day.db), data_dir=str(day.data), start="09:15", end="09:20", speed=0,
                           allow_during_freeze=False)
    with pytest.raises(run_day.RefusedInFreeze):
        run_day.run(args)
    assert not (tmp_path / "run").exists()


def test_run_day_pass_grid():
    grid = run_day.pass_grid(ist("09:15"), ist("09:21"), 5.0, 5)
    assert grid[:3] == [(ist("09:15"), "fast"), (ist("09:15"), "slow"), (ist("09:16") + timedelta(seconds=5), "fast")]
    assert [at for at, lane in grid if lane == "slow"] == [ist("09:15"), ist("09:20") + timedelta(seconds=5)]
    assert len([1 for _, lane in grid if lane == "fast"]) == 6


def test_run_day_sim_clock_freezes_time_during_a_pass():
    clock = run_day.SimClock(ist("09:15"), SESSION)
    assert clock.label == "SIMULATED" and clock.replay_of == "2026-10-22"
    start = clock.monotonic()
    asyncio.run(clock.sleep(30))   # a wait only yields: whoever drives the run owns time
    assert clock.monotonic() == start and clock.now() == ist("09:15")
    clock.set(ist("09:16"))
    assert clock.monotonic() - start == 60


def test_run_day_stops_at_its_memory_budget_and_takes_one_folder(day):
    out = day.root / "small"
    done = launch(day, out, "--memory-budget-mb", "1")
    assert done.returncode == 0, done.stderr[-3000:]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "ABORTED" and manifest["aborted"].startswith("ABORTED_MEMORY_BUDGET")
    assert manifest["passes"]["total"] == 1 and manifest["timing"]["memory_budget_mb"] == 1
    taken = day.root / "taken"
    taken.mkdir()
    (taken / "run.lock").write_text("")
    done = launch(day, taken)
    assert done.returncode != 0 and "run.lock" in done.stderr and not (taken / "sandbox").exists()
