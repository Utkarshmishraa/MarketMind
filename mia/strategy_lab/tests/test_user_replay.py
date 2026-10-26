"""T-1243: night replay of user strategies on the development split only. Synthetic bars, temp files, fake clock."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from strategy_lab import user_replay as ur
from strategy_lab.user_spec import load_bounds, parse_spec
from strategy_lab.user_store import UserStrategyStore

IST = timezone(timedelta(hours=5, minutes=30))
BOUNDS = load_bounds()
SPEC = {"name": "close above EMA9", "instrument": "NIFTY 50", "direction": "CE", "timeframe": "5m",
        "entry_from": "09:30", "entry_until": "14:30", "exit_by": "15:10", "stop_atr": 1.0, "target_r": 1.0,
        "conditions": [{"kind": "compare_indicator", "left": {"indicator": "close"}, "op": ">",
                        "right": {"indicator": "ema", "length": 9}}]}
NIGHT_CLOCK = lambda: datetime(2026, 10, 22, 2, 30, tzinfo=IST)     # noqa: E731


def day_bars(day: date, drift: float, base: float = 100.0) -> list[ur.Candle]:
    out, px = [], base
    t = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    for _ in range(75):                                              # 09:15-15:30, 5-minute bars
        o = px
        px = px + drift
        out.append(ur.Candle(t, o, max(o, px) + 0.2, min(o, px) - 0.2, px, 0.0))
        t += timedelta(minutes=5)
    return out


def history(n_days: int, drift: float = 0.1) -> list[ur.Candle]:
    first = date(2026, 6, 1)
    days = [first + timedelta(days=i) for i in range(n_days * 2) if (first + timedelta(days=i)).weekday() < 5][:n_days]
    return [b for d in days for b in day_bars(d, drift)]


def no_calibration_split(sessions):
    from replay_lab.splits import embargoed_split
    return embargoed_split(sessions, holdout_fraction=0.25, calibration=[], embargo=1)


def test_rising_market_hits_the_target_and_numbers_are_server_side():
    trades = ur.evaluate(parse_spec(SPEC, BOUNDS), history(5))
    assert trades and all(t.outcome == "TARGET" and t.r == 1.0 for t in trades)
    assert len({t.session for t in trades}) == len(trades)           # one trade per session
    s = ur.summarise(trades)
    assert s["target_rate"] == 1.0 and s["mean_r"] == 1.0 and s["trades"] == len(trades)


def test_pe_on_a_rising_market_stops():
    trades = ur.evaluate(parse_spec({**SPEC, "direction": "PE"}, BOUNDS), history(3))
    assert trades and all(t.outcome == "STOP" and t.r == -1.0 for t in trades)


def test_entry_is_the_next_bar_open_after_the_signal_bar():
    trades = ur.evaluate(parse_spec(SPEC, BOUNDS), history(1))
    entry_at = datetime.fromisoformat(trades[0].entry_at)
    assert entry_at.time() >= datetime(2026, 1, 1, 9, 30).time()     # signal bar closed inside the window


def test_holdout_bars_never_reach_the_evaluation():
    bars = history(20)
    dev, info = ur.development_only(bars, no_calibration_split)
    seen = {b.ts_open.date().isoformat() for b in dev}
    split = no_calibration_split(sorted({b.ts_open.date().isoformat() for b in bars}))
    assert seen == set(split["development"]) and not seen & set(split["holdout"]) and not seen & set(split["embargo"])
    assert info["holdout_sessions_excluded"] == len(split["holdout"]) > 0


def _store(tmp_path, active=True):
    store = UserStrategyStore(tmp_path / "u.sqlite3", BOUNDS)
    sid = store.save(SPEC)["strategy_id"]
    if active:
        store.set_active(sid, True)
    return store, sid


def test_night_pass_records_one_run_and_one_trial_per_strategy(tmp_path):
    store, sid = _store(tmp_path)
    ledger = tmp_path / "backtest" / "trials.jsonl"
    ledger.parent.mkdir()
    ledger.write_text(json.dumps({"family": "STAGED_BREAKOUT", "trial_number": 1}) + "\n", encoding="utf-8")
    seen_bars = []

    def loader(symbol, tf):
        assert (symbol, tf) == ("NIFTY 50", "5m")
        return history(20)

    def spy_split(sessions):
        out = no_calibration_split(sessions)
        seen_bars.append(out)
        return out

    out = ur.run_night("2026-10-21", store, clock=NIGHT_CLOCK, loader=loader, split=spy_split, ledger=ledger)
    assert out["runs"] == [{"strategy_id": sid, "version": 1, "status": "COMPLETE"}]
    run = store.runs(sid)[0]
    assert run["split"] == "DEVELOPMENT" and run["result"]["scope"] == "RESEARCH/USER"
    assert run["result"]["split"]["holdout_sessions_excluded"] > 0
    last_dev = seen_bars[0]["development"][-1]
    assert all(e["session"] <= last_dev for e in run["result"]["examples"])
    rows = [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["scope"] == "USER" and rows[-1]["family"] == f"USER:{sid}" and rows[-1]["trial_number"] == 2
    again = ur.run_night("2026-10-21", store, clock=NIGHT_CLOCK, loader=loader, split=spy_split, ledger=ledger)
    assert again["runs"] == [{"strategy_id": sid, "status": "ALREADY_RUN"}]      # one run per strategy per night
    assert len(ledger.read_text(encoding="utf-8").splitlines()) == 2


@pytest.mark.parametrize("when", [datetime(2026, 10, 23, 8, 45), datetime(2026, 10, 23, 12, 0),
                                  datetime(2026, 10, 23, 15, 44),          # a trading Friday: the market-day hold
                                  datetime(2026, 11, 8, 14, 30),           # Muhurat Sunday (old rule: by clock only)
                                  datetime(2027, 1, 4, 10, 0)])            # UNKNOWN weekday: fail closed
def test_never_runs_in_the_market_day_hold(tmp_path, when):
    """G8 item 7: the one blackout rule (market_schedule's tri-state day answer), not an own 08:15-15:45 clock."""
    store, _ = _store(tmp_path)
    out = ur.run_night("2026-10-23", store, clock=lambda: when.replace(tzinfo=IST),
                       loader=lambda *_: pytest.fail("must not load"), ledger=tmp_path / "t.jsonl")
    assert out["status"] == "DEFERRED" and not store.runs() and "market hours" in out["reason"]


def test_a_weekend_or_holiday_day_is_not_held(tmp_path):
    """Old: DEFERRED at 12:00 on any day (Saturday, holiday) although no session can use Kite or the CPU then."""
    for when in (datetime(2026, 10, 24, 12, 0), datetime(2026, 11, 10, 12, 0)):   # Saturday; NSE holiday
        assert ur.hold_reason(when.replace(tzinfo=IST)) is None


def test_inactive_strategies_and_bad_data_never_stop_the_pass(tmp_path):
    store, sid = _store(tmp_path, active=False)
    out = ur.run_night("2026-10-21", store, clock=NIGHT_CLOCK, loader=lambda *_: [], ledger=tmp_path / "t.jsonl")
    assert out["runs"] == []
    store.set_active(sid, True)
    out = ur.run_night("2026-10-21", store, clock=NIGHT_CLOCK, loader=lambda *_: 1 / 0, ledger=tmp_path / "t.jsonl")
    assert out["runs"][0]["status"] == "FAILED"


def test_the_night_job_is_scheduled_outside_market_hours():
    import yaml
    from pathlib import Path
    jobs = yaml.safe_load((Path(ur.__file__).resolve().parents[1] / "config" / "batches.yaml").read_text("utf-8"))
    job = next(j for j in jobs["jobs"] if j["name"] == "user_strategies_replay")
    # T-2063: in the after-close chain under the night hold (never inside the market-day hold), after the backtest
    assert job["module"] == "strategy_lab.user_replay" and job["schedule"]["hold"] == "night"
    assert job["kite_heavy"] is True and "at_ist" not in job["schedule"]
    names = [j["name"] for j in jobs["jobs"]]
    assert names.index("backtest_certify") < names.index("user_strategies_replay")


def test_load_bars_reads_a_stored_kite_file_into_complete_bars(tmp_path):
    candles = [[f"2026-10-14T09:{15 + i:02d}:00+0530", 100 + i, 101 + i, 99 + i, 100.5 + i, 0] for i in range(12)]
    path = tmp_path / "NIFTY_50.json"
    path.write_text(json.dumps({"symbol": "NIFTY 50", "candles": candles}), encoding="utf-8")
    five = ur.load_bars(path, "5m")
    assert [b.ts_open.strftime("%H:%M") for b in five] == ["09:15", "09:20"]       # the 09:25 bucket is incomplete
    assert five[0].o == 100 and five[0].c == 104.5 and five[0].h == 105
    assert len(ur.load_bars(path, "1m")) == 12 and ur.load_bars(tmp_path / "missing.json", "5m") == []
