"""A Test-a-day replay runs the options alert lane at every 1-minute close, My strategies included (the lane reads
config/my_strategies.yaml live rows through my_strategies.scan), on the sandbox store and the simulated clock.

The fixture day (test_run_day.make_day) is far too short for a real setup to qualify (21 days of 15-minute warm bars),
so the setup's judgement (``my_strategies.scan``) is pinned to one signal of MY_NIFTY_TREND_CALLS_SAME_DAY on the
09:30 candle; everything after it (the lane's trigger, contract, quote read, check, levels, record, inbox, alert
service, report) is the real code. The day has no quote tape, so the replay prices the contract from its 1-minute bar
closed by the decision, when it has one (fetched after the session): JUDGED_ON_BARS, every check run on the measured
spread estimate and the previous session's open interest (review C F-1); without one the trigger is NO_TAPE. Before this change the replay never ran the lane, a contract with no tape
quote was never priced, and the lane's check failed a bar-priced quote on its missing bid and ask. A run is its own
process (the guard's audit hook cannot be removed), so the pins are applied by running this file as a script. Fixture
data only; no Kite, no network, no orders."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from backtest.sandbox import lane_check
from test_run_day import CORE, SESSION, ist, make_day, write_json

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


def write_previous_oi(data: Path) -> None:
    """Review C F-1: the previous session's NSE open interest of the fixture contract (fo_eod store), the bar-priced
    quote's OI estimate (2,000 lots of 65)."""
    from backtest.tools.fo_bhavcopy import COLUMNS, Store
    with Store(data / "fo_eod" / "fo_eod.sqlite3").connect() as conn:
        row = dict.fromkeys(COLUMNS) | {"trade_date": "2026-10-21", "symbol": "NIFTY", "instrument": "OPTIDX",
                                        "expiry": "2026-10-27", "strike": 22600.0, "option_type": "CE", "close": 118.0,
                                        "open_interest": 65 * 2000, "source_format": "UDIFF"}
        conn.execute(f"INSERT INTO fo_eod ({', '.join(COLUMNS)}) VALUES ({', '.join('?' for _ in COLUMNS)})",
                     tuple(row[c] for c in COLUMNS))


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
    write_previous_oi(day.data)
    out = root / "run"
    env = {**os.environ, "PYTHONPATH": str(CORE), "PYTHONDONTWRITEBYTECODE": "1", "OPTION_PAPER_ONLY": "false"}
    done = subprocess.run([sys.executable, __file__, "--date", SESSION.isoformat(), "--out", str(out),
                           "--orchestrator-db", str(day.db), "--data-dir", str(day.data), "--start", "09:15",
                           "--end", "10:15", "--allow-during-freeze"],
                          cwd=CORE, env=env, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-3000:]
    report = subprocess.run([sys.executable, "-m", "backtest.sandbox.report", "--run", str(out)],
                            cwd=CORE, env=env, capture_output=True, text=True, timeout=600)
    assert report.returncode == 0, report.stderr[-3000:]
    lines = (out / "events.jsonl").read_text(encoding="utf-8").splitlines()
    return {"out": out, "events": [json.loads(x) for x in lines[1:]],
            "manifest": json.loads((out / "manifest.json").read_text(encoding="utf-8")),
            "report": json.loads((out / "report.json").read_text(encoding="utf-8")),
            "md": (out / "REPORT.md").read_text(encoding="utf-8")}


@pytest.fixture(scope="module")
def on_bars(tmp_path_factory):
    return replay(tmp_path_factory.mktemp("lane_bars"), after_close=True)


@pytest.fixture(scope="module")
def no_bars(tmp_path_factory):
    return replay(tmp_path_factory.mktemp("lane_none"), with_premium=False)


def lane_rows(run: dict) -> list[dict]:
    lines = (run["out"] / "lane.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(x) for x in lines[1:] if x.strip()]


def mine(run: dict) -> list[dict]:
    return [r for r in lane_rows(run) if r["source"] == "my_strategy" and r["family"] == FAMILY]


def judged(run: dict) -> dict:
    """The lane check of this trigger on the run's own Desk rows (the report's expected side runs the real, unpinned
    setup judgement, which no fixture-day candle passes)."""
    from backtest.sandbox import run_day
    inbox, fired = lane_check.desk_rows(run["out"] / run_day.SANDBOX_DB)
    expected = {"source": "my_strategy", "root": "NIFTY", "side": "CE", "family": FAMILY, "level": None,
                "bar_close_at": ist("09:45")}
    return lane_check.judge_trigger(expected, mine(run), inbox, fired, 15)


def test_the_lane_decides_the_my_strategy_signal_on_the_replay_clock(on_bars):
    rows = mine(on_bars)
    assert rows, lane_rows(on_bars)[:5]
    first = rows[0]
    assert first["label"] == "SIMULATED" and first["symbol"] == "NIFTY" and first["side"] == "CE"
    assert first["bar_close_at"] == ist("09:45").isoformat()
    assert "2026-10-22T09:45" <= first["fired_at"] < "2026-10-22T09:46"   # the first close after the candle
    assert not on_bars["manifest"]["option_lane"]["errors"] and not on_bars["manifest"]["passes"]["failed"]


def test_a_contract_off_the_tape_is_priced_from_its_closed_bar_and_reaches_the_desk(on_bars):
    first = mine(on_bars)[0]
    assert first["tape"] == "BARS" and first["state"] == "ALERTED", first
    quote = first["quote"]
    # review C F-1: every check ran on the estimates (measured spread, the previous session's OI), labelled so
    from ideas.ideas.option_lane.check import BARS_ESTIMATED
    from option_charges import friction_for
    h = friction_for("NIFTY26OCT22600CE", 149.0, ist("09:45"))["pct"]
    assert quote["judged_on"] == BARS_ESTIMATED and quote["half_spread_pct"] == round(h, 2) and quote["oi_lots"] == 2000
    # no look-ahead: the 09:44 bar (closed 09:45:00) prices the 09:45:05 decision, never a later minute
    assert quote["estimated"]["bar_close"] == 120.0 + 29 and datetime.fromisoformat(quote["quote_at"]) == ist("09:45")
    assert abs(quote["ask"] - 149.0 * (1 + h / 100)) < 1e-3   # the entry pays the measured half-spread
    row = judged(on_bars)
    assert row["status"] == "JUDGED_ON_BARS" and row["outcome"] == "reached"   # its Desk row and fired alert exist
    assert on_bars["manifest"]["option_lane"]["lookahead"] == 0                # workstream A7: nothing dated later
    assert lane_check._quote_words(row["quote"]).endswith(f"5 s old ({BARS_ESTIMATED})")
    # the bars were fetched after the session, and the manifest says so
    assert on_bars["manifest"]["option_bars"]["fetched_after_session"] == ["NIFTY26OCT22600CE"]


def test_the_bar_priced_alerts_outcome_enters_at_the_bar_close_plus_the_half_spread(on_bars):
    """Review C F-2: the run's outcome pass reads the bar close from the alert's quote facts (every model)."""
    from backtest.sandbox import lane_outcome
    alert = next(a for a in lane_outcome.run_outcomes(on_bars["out"]) if a["family"] == FAMILY)
    for model in ("base", "stress"):
        assert alert["execution"][model]["entry_basis"] == "bar close + half-spread"
    base = alert["execution"]["base"]
    assert base["entry_fill"] >= 149.0 * (1 + base["half_spread"]) - 1e-6


def test_report_has_the_my_strategies_table_from_the_lane(on_bars):
    my = on_bars["report"]["sim"]["my_strategies"]
    row = my["by_strategy"][FAMILY]
    assert row["signals"] == 1 and row["answers"] == {"ALERTED": 1} and row["entered"] == 1
    assert row["score"]["status"] == "INSUFFICIENT_SAMPLE"
    assert len(my["by_strategy"]) >= 20 and all(r["signals"] == 0 for f, r in my["by_strategy"].items() if f != FAMILY)
    assert "## My strategies (SIMULATED, paper)" in on_bars["md"] and "| Total | 1 |" in on_bars["md"]


def test_with_no_tape_and_no_bar_the_trigger_is_no_tape_and_nothing_is_sent(no_bars):
    first = mine(no_bars)[0]
    assert first["tape"] == "NO_TAPE" and first["state"] == "RETRY"
    assert first["check"]["words"].startswith("Price could not be read")
    assert judged(no_bars)["status"] == "NO_TAPE"
    assert not any(r["state"] == "ALERTED" for r in mine(no_bars))

if __name__ == "__main__":   # one run_day process with the setup judgement pinned (see the module docstring)
    # T-3291: the fixture day is too short for the qualification step (28 closed 15-minute candles); these tests are
    # about pricing, reaching the Desk and the report, so that one step is switched off here (its own tests: test_option_lane_qualify*)
    from ideas.ideas.option_lane import qualify
    qualify.settings = lambda params: None
    # T-4054: the day's index level alerts NIFTY26OCT22600CE at 09:20 and that idea still runs at 09:45, so the pinned My
    # strategy signal would join it (one contract = one alert); these tests are about the My strategy's own pricing and
    # report row, so the join is switched off here (its own tests: ideas/tests/test_t4054_one_card_per_contract.py)
    from ideas.ideas.option_lane import agree
    agree.alerted_contract = lambda *args, **kwargs: None
    # 9 Dec 2026: a live alert needs a graded edge (family_standing.edge_gate) and the fixture's My strategy family has none; these tests are about
    # pricing and the Desk row of an alert, so the edge rule is switched off here (its own tests: ideas/tests/test_edge_only_live_ideas.py)
    from ideas import family_standing
    family_standing.edge_gate = lambda family, grade: None
    from ideas.ideas import my_strategies
    from backtest.sandbox import run_day
    my_strategies.scan = pinned_scan
    sys.exit(run_day.main(sys.argv[1:]))
