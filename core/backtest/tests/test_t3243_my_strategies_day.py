"""T-3243: a Test-a-day replay runs the My strategies pass too (config/my_strategies.yaml live rows), through the live
signal route on the sandbox store and the simulated clock; each signal is a SIMULATED event of events.jsonl and the
report has a "My strategies (SIMULATED)" table per strategy with its paper outcome.

Before T-3243 the sandbox left ``IdeasService.my_strategy_sink`` None, so the pass returned at once: no signal event,
no My strategy idea and no such table. The fixture day (test_run_day.make_day) is far too short for a real setup to
qualify (21 days of 15-minute warm bars), so the setup's judgement (``my_strategies.scan``) is pinned to one signal of
MY_NIFTY_TREND_CALLS_SAME_DAY on the 09:30 candle; everything after it (route, contract, premium, levels, risk gate,
store, stop watch, report) is the real code. A run is its own process (the guard's audit hook cannot be removed), so the
pins are applied by running this file as a script. Fixture data only; no Kite, no network, no orders."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from test_run_day import MIA, SESSION, ist, make_day, write_json

FAMILY = "MY_NIFTY_TREND_CALLS_SAME_DAY"
CANDLE = "09:30"          # the 15-minute candle 09:30-09:45 (closes 09:45)
SPOT = 22509.0            # the fixture's NIFTY close at 09:44 (22420 + 3 * 29 + 2)


def pinned_scan(settings, rows, nifty, at, seen):
    """my_strategies.scan with the judgement pinned: one call signal of FAMILY once its 09:30 candle closed."""
    from ideas.ideas import my_strategies
    close = my_strategies.latest_close(15, at)
    stats = {"symbols": len(list(rows)), "judged": 0, "signals": 0, "no_data": 0, "failed": 0, "no_bars_today": 0,
             "by_family": {}}
    if close is None or close < ist("09:45") or seen.get((FAMILY, "NIFTY")):
        return [], stats
    seen[(FAMILY, "NIFTY")] = close
    bar_open = ist(CANDLE)
    signal = {"schema_version": 1, "source": my_strategies.SOURCE, "mode": "LIVE",
              "signal_id": my_strategies.signal_id(FAMILY, "NIFTY", "CE", bar_open, SESSION), "family": FAMILY,
              "family_status": "UNPROVEN", "calibrated": False, "symbol": "NIFTY", "token": 256265, "side": "CE",
              "session": SESSION.isoformat(),
              "trigger_bar": {"tf": "15m", "ts_open": bar_open.isoformat(), "o": 22462.0, "h": 22513.0, "l": 22459.0,
                              "c": SPOT, "v": 0, "source": "BARS"},
              "trigger_close": SPOT, "invalidation": 22440.0,
              "conditions": [{"id": "pinned", "label": "fixture: judgement pinned (T-3243 test)", "ok": True}],
              "config_hash": "fixture", "engine_version": "my-strategies-1", "gateway_mode": "submit",
              "data_quality": {"gap_open": False, "warm": True, "minutes_held": 15}}
    stats.update(judged=1, signals=1, by_family={FAMILY: 1})
    return [signal], stats


def premium() -> list[list]:
    """NIFTY 27 Oct 22600 CE 1-minute candles 09:15-11:15: rising 1 a minute from 120."""
    rows = []
    for m in range(0, 121):
        p = 120.0 + m
        t = ist("09:15") + timedelta(minutes=m)
        rows.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), p, p + 0.5, p - 0.5, p, 2000])
    return rows


def replay(root: Path, *, with_premium: bool = True, after_close: bool = False) -> dict:
    """One fixture-day run with the judgement pinned; ``with_premium`` False: the chosen contract has no recorded bars;
    ``after_close``: its bars exist only in the after-close store (universe/options_minute, T-3252)."""
    day = make_day(root, ban_list_loaded=True)
    if with_premium:
        folder = ("universe", "options_minute") if after_close else ("minute_history", "minute")
        write_json(day.data.joinpath(*folder) / "NIFTY26OCT22600CE.json",
                   {"symbol": "NIFTY26OCT22600CE", "kind": "OPTION", "instrument_token": 9000, "interval": "minute",
                    "source": "KITE_HISTORICAL", "capture": "FETCHED_AFTER_SESSION", "candles": premium()}
                   if after_close else
                   {"symbol": "NIFTY26OCT22600CE", "kind": "OPTION", "instrument_token": 9000, "interval": "minute",
                    "candles": premium()})
    out = root / "run"
    env = {**os.environ, "PYTHONPATH": str(MIA), "PYTHONDONTWRITEBYTECODE": "1", "OPTION_PAPER_ONLY": "false"}
    done = subprocess.run([sys.executable, __file__, "--date", SESSION.isoformat(), "--out", str(out),
                           "--orchestrator-db", str(day.db), "--data-dir", str(day.data), "--start", "09:15",
                           "--end", "10:15", "--allow-during-freeze"],
                          cwd=MIA, env=env, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-3000:]
    report = subprocess.run([sys.executable, "-m", "backtest.sandbox.report", "--run", str(out)],
                            cwd=MIA, env=env, capture_output=True, text=True, timeout=600)
    assert report.returncode == 0, report.stderr[-3000:]
    lines = (out / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return {"out": out, "events": [json.loads(x) for x in lines[1:]],
            "manifest": json.loads((out / "manifest.json").read_text(encoding="utf-8")),
            "report": json.loads((out / "report.json").read_text(encoding="utf-8")),
            "md": (out / "REPORT.md").read_text(encoding="utf-8")}


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    return replay(tmp_path_factory.mktemp("t3243"))


@pytest.fixture(scope="module")
def gap_run(tmp_path_factory):
    return replay(tmp_path_factory.mktemp("t3251"), with_premium=False)


def test_my_strategy_signal_is_a_simulated_event_of_the_run(run):
    mine = [e for e in run["events"] if e["stream"] == "my_strategy_signal"]
    assert len(mine) == 1, [e["stream"] for e in run["events"]]
    event = mine[0]
    assert event["label"] == "SIMULATED" and event["family"] == FAMILY and event["symbol"] == "NIFTY"
    assert "2026-10-22T09:45" <= event["sim_at"] < "2026-10-22T09:50"   # on the replayed clock, after the candle closed
    assert event["status"] in ("accepted", "blocked"), event
    assert run["manifest"]["sim"]["my_strategy_signals"] == {FAMILY: 1}
    assert not run["manifest"]["passes"]["failed"]


def test_an_accepted_signal_is_a_tracked_paper_idea(run):
    event = next(e for e in run["events"] if e["stream"] == "my_strategy_signal")
    assert event["status"] == "accepted", event["reason"]
    entries = [e for e in run["events"] if e["stream"] == "idea_event" and e["idea_id"] == event["idea_id"]]
    assert entries and entries[0]["family"] == FAMILY and entries[0]["data_source"] == "SANDBOX_REPLAY"


def test_report_has_the_my_strategies_table(run):
    my = run["report"]["sim"]["my_strategies"]
    row = my["by_strategy"][FAMILY]
    assert row["signals"] == 1 and row["entered"] == 1
    assert row["hit_t1"] + row["hit_stop"] + row["neither"] + row["open"] == 1
    assert row["score"]["status"] == "INSUFFICIENT_SAMPLE"
    assert my["totals"]["signals"] == 1 and my["totals"]["entered"] == 1
    # every live row of config/my_strategies.yaml is listed, with no signal where none fired
    assert len(my["by_strategy"]) >= 20 and all(r["signals"] == 0 for f, r in my["by_strategy"].items() if f != FAMILY)
    assert "## My strategies (SIMULATED, paper)" in run["md"]
    assert f"| {row['name']} | 1 |" in run["md"] and "| Total | 1 |" in run["md"]


def test_t3251_a_premium_with_nothing_recorded_is_a_named_data_gap(gap_run, run):
    """T-3251: the 6 Nov replay blocked 110 signals 'EVALUATION_ERROR: DataGap' with no word of which read failed: the
    premium read (service._history of the chosen contract, 1m) of a contract the day never recorded. The block now
    names the read's gap; the same signal with the contract's recorded bars is accepted (``run``)."""
    event = next(e for e in gap_run["events"] if e["stream"] == "my_strategy_signal")
    assert event["status"] == "blocked" and event["idea_id"] is None, event
    assert event["reason"] == ("EVALUATION_ERROR: DataGap: DATA_GAP: no recorded 1-minute bars for NIFTY26OCT22600CE "
                               f"on {SESSION.isoformat()}"), event["reason"]
    assert "bars:1m:NIFTY26OCT22600CE" in {g["key"] for g in gap_run["manifest"]["data_gaps"]}
    served = next(e for e in run["events"] if e["stream"] == "my_strategy_signal")
    assert served["signal_id"] == event["signal_id"] and served["status"] == "accepted", served


@pytest.fixture(scope="module")
def after_close_run(tmp_path_factory):
    return replay(tmp_path_factory.mktemp("t3252"), after_close=True)


def test_t3252_a_premium_only_in_the_after_close_store_is_accepted_and_labelled(after_close_run, run):
    """T-3252: the 6 Nov replay blocked 110 signals whose contract was never recorded live. The after-close job
    (signal_contracts) stores the day's Kite 1-minute bars in universe/options_minute; the replay now serves them, the
    signal is accepted, and the manifest names the contract as fetched after the session, not recorded live."""
    event = next(e for e in after_close_run["events"] if e["stream"] == "my_strategy_signal")
    assert event["status"] == "accepted", event["reason"]
    bars = after_close_run["manifest"]["option_bars"]
    assert bars["fetched_after_session"] == ["NIFTY26OCT22600CE"]
    assert "fetched from Kite history after the session" in bars["fetched_after_session_note"]
    assert "bars:1m:NIFTY26OCT22600CE" not in {g["key"] for g in after_close_run["manifest"]["data_gaps"]}
    assert run["manifest"]["option_bars"]["fetched_after_session"] == []   # a recorded premium is not labelled


if __name__ == "__main__":   # one run_day process with the setup judgement pinned (see the module docstring)
    from ideas.alerts import service as alert_service
    from ideas.ideas import my_strategies
    from backtest.sandbox import run_day
    tiers = alert_service.inbox_tiers()   # T-3200's alert filter (its own tests) is off, as in test_sandbox_report
    alert_service.inbox_tiers = lambda: {**(tiers or {}), "alert_filter": None}
    my_strategies.scan = pinned_scan
    sys.exit(run_day.main(sys.argv[1:]))
