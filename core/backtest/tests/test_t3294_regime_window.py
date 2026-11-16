"""T-3294 (owner review 10 Nov 2026, regime router hardening). Fixed bars, fixed instants, no clock, SIMULATED prices.

1. One source for the regime window: the lane, its replay and its matrix all read option_lane.qualification.regime_bars
   (regime_report.lane_regime_bars); the standalone report's own default is named apart (STANDALONE_REGIME_BARS) and
   regime_at has no default. Fails on the code before: regime_report.REGIME_BARS = 260 was regime_at's default, and the
   matrix resolved the count with its own copy of the lookup.
2. Edge cases of the one preparation (regime_report.prepare + classifier_window): 259 closed bars unknown, 260 classified,
   duplicates that leave fewer than 260 unknown, gaps never filled, a forming 261st bar never read.
3. The after-close live-vs-replay check (backtest.sandbox.regime_live_check, job regime_live_check): a trigger whose
   logged regime differs from the replay's is one System warning naming it. Fails before: no such check.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from backtest.core import regime_report as rr
from ideas.ideas import regime_window as rw
from backtest.core.data import resample
from backtest.sandbox import lane_matrix, regime_live_check as rlc
from ideas.ideas.option_lane import qualify, qualify_read
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore

CORE = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 11, 2, 9, 15, tzinfo=IST)


# ------------------------------------------------------------------------------------------------ 1. one source

def _params(bars: int) -> dict:
    params = load_params()
    q = dict(params["option_lane"]["qualification"], regime_bars=bars)
    return {**params, "option_lane": {**params["option_lane"], "qualification": q}}


def test_the_lane_and_the_matrix_resolve_one_regime_window(monkeypatch):
    configured = int(qualify.settings(load_params())["regime_bars"])
    assert rr.lane_regime_bars() == lane_matrix.regime_bars() == configured
    # a changed config moves both: the matrix has no copy of its own
    monkeypatch.setattr("shared.contracts.ideas_params.load_params", lambda *a, **k: _params(300))
    assert lane_matrix.regime_bars() == rr.lane_regime_bars() == 300
    # the live lane classifies on what its settings say (qualify_read.qualify_triggers, qcfg = qualify.settings(params))
    seen: list[int] = []

    def regime_of(five, at, bars):
        seen.append(bars)
        return "unknown", {"why": "test"}
    monkeypatch.setattr(qualify, "regime_of", regime_of)

    async def bars(token, interval, since):
        return []
    # the LaneDeps fields _qualify reads (schedule None: shared.session loads the calendar, as LaneDeps defaults)
    deps = SimpleNamespace(index_tokens={"NIFTY": 1}, tokens={"INFY": 2}, bars=bars, schedule=None)
    trigger = SimpleNamespace(signal={}, root="INFY", trigger_id="t1",
                              bar_close_at=datetime(2026, 11, 6, 11, 0, tzinfo=IST))
    asyncio.run(qualify_read.qualify_triggers(deps, [trigger], date(2026, 11, 6), qualify.settings(_params(300))))
    assert seen == [lane_matrix.regime_bars()]


def test_the_standalone_default_is_named_apart_and_the_lane_path_has_none():
    assert rr.STANDALONE_REGIME_BARS == 260 and not hasattr(rr, "REGIME_BARS")
    assert inspect.signature(rw.regime_at).parameters["warmup"].default is inspect.Parameter.empty
    assert "lane_regime_bars" in inspect.getsource(lane_matrix.regime_bars)


# ------------------------------------------------------------------------------------------------ 2. edges

def _bars(n: int, start: datetime = T0, skip: frozenset = frozenset()) -> list[Bar]:
    """``n`` 5-minute NIFTY bars from ``start`` (open times), a slow rising walk; ``skip``: slot numbers left out (gaps)."""
    out, price, k = [], 24000.0, 0
    while len(out) < n:
        if k not in skip:
            o, price = price, price + (3.0 if k % 7 else -5.0)
            out.append(Bar(start + timedelta(minutes=5 * k), o, max(o, price) + 2, min(o, price) - 2, price, 1000))
        k += 1
    return out


def _close(bar: Bar) -> datetime:
    return bar.ts + timedelta(minutes=5)


def test_259_closed_bars_are_unknown():
    bars = _bars(259)
    label, why = rw.regime_at(bars, _close(bars[-1]), 260)
    assert label == "unknown"
    assert why == {"why": "fewer than 260 closed NIFTY 5-minute bars", "closed_bars": 259, "needed": 260}


def test_260_closed_bars_are_classified_on_exactly_them():
    bars = _bars(260)
    label, inputs = rw.regime_at(bars, _close(bars[-1]), 260)
    assert label in ("TREND_UP", "RANGE", "TREND_DOWN", "unknown") and "classifier" in inputs
    assert inputs["candles"] == 260
    assert inputs["bar_close"] == _close(bars[-1]).astimezone(IST).isoformat()


def test_duplicates_that_leave_fewer_than_260_unique_bars_are_unknown():
    unique = _bars(255)
    again = [Bar(b.ts, b.open, b.high, b.low, b.close + 1.0, b.volume) for b in unique[-5:]]   # 5 opens read twice
    records = unique + again
    assert len(records) == 260
    prepared = rw.prepare(records)
    assert len(prepared) == 255
    assert prepared[-1].close == again[-1].close   # a repeated open keeps the last read
    label, why = rw.regime_at(records, _close(unique[-1]), 260)
    assert label == "unknown" and why["closed_bars"] == 255


def test_gaps_are_not_filled():
    bars = _bars(260, skip=frozenset({100, 101, 102}))
    prepared = rw.prepare(bars)
    assert len(prepared) == 260
    opens = [c.open_time for c in prepared]
    missing = [T0 + timedelta(minutes=5 * k) for k in (100, 101, 102)]
    assert not any(m.astimezone(timezone.utc) in opens for m in missing)
    assert opens[100] - opens[99] == timedelta(minutes=20)
    window, _ = rw.classifier_window(prepared, _close(bars[-1]), 260)
    assert len(window) == 260 and window[0].open_time == T0.astimezone(timezone.utc)   # reaches back, nothing invented


def test_a_forming_261st_bar_is_excluded():
    bars = _bars(261)
    at = _close(bars[-2]) + timedelta(minutes=2)   # bar 261 opened and is still forming
    window, _ = rw.classifier_window(rw.prepare(bars), at, 260)
    assert len(window) == 260
    assert window[-1].close_time == _close(bars[-2]).astimezone(timezone.utc)
    assert window[0].open_time == bars[0].ts.astimezone(timezone.utc)
    label, inputs = rw.regime_at(bars, at, 260)
    assert inputs["bar_close"] == _close(bars[-2]).astimezone(IST).isoformat()
    assert inputs["close"] == round(bars[-2].close, 2)


# ------------------------------------------------------------------------------------------------ 3. live vs replay

SESSION = date(2026, 11, 6)
AT = datetime.combine(SESSION, time(11, 0, 2), IST)


def _five() -> list[Bar]:
    from ideas.tests.test_t3291_regime_parity import _minutes
    return resample(_minutes(date(2026, 10, 19), SESSION, seed=13), 5)


def _log_db(tmp_path: Path, rows: list[tuple[str, dict]]) -> Path:
    db = tmp_path / "orchestrator.sqlite3"
    store = IdeaStore(db, "LIVE")
    store.initialize()
    with store.connect() as conn:
        for trigger, facts in rows:
            for state in ("RETRY", "REFUSED"):   # the first decision carries the regime of the trigger's candle
                conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source,"
                             " family, symbol, side, level, bar_close_at, fired_at, delay_s, tradingsymbol, quote_json)"
                             " VALUES ('LIVE',?,?,?,'qualification','w','watchlist','F','INFY','CE',1500,?,?,1.0,NULL,?)",
                             (SESSION.isoformat(), trigger, state, AT.isoformat(), AT.isoformat(),
                              json.dumps(facts if state == "RETRY" else {**facts, "regime": "ignored later"})))
    return db


def test_a_regime_logged_live_that_the_replay_does_not_give_is_one_system_warning_naming_the_trigger(
        tmp_path, monkeypatch, caplog):
    five = _five()
    words, inputs = qualify.regime_of(five, AT, 260)   # what the live lane logged for the agreeing trigger
    db = _log_db(tmp_path, [("t-same", {"regime": words, "classifier_inputs": inputs}),
                            ("t-other", {"regime": "downtrend" if words != "downtrend" else "uptrend",
                                         "classifier_inputs": {**inputs, "ema_200": inputs["ema_200"] + 5}})])
    monkeypatch.setattr(rlc, "stored_five_minute", lambda data_dir=None: five)
    monkeypatch.setattr(rr, "lane_regime_bars", lambda params=None: 260)
    with caplog.at_level(logging.WARNING, logger=rlc.__name__):
        code = rlc.run(["--session", SESSION.isoformat(), "--ideas-db", str(db)])
    assert code == 1
    warned = [r.getMessage() for r in caplog.records if "option_lane_regime_mismatch" in r.getMessage()]
    assert len(warned) == 1 and "trigger=t-other" in warned[0]
    assert "label live=" in warned[0] and "ema_200 live=" in warned[0]
    rows = rlc.judged(IdeaStore(db, "LIVE"), SESSION.isoformat())
    assert [r["regime"] for r in rows] == [words, rows[1]["regime"]] and "ignored later" not in [r["regime"] for r in rows]


def test_agreeing_triggers_pass_and_a_session_without_stored_bars_is_not_called_agreement(tmp_path, monkeypatch):
    five = _five()
    words, inputs = qualify.regime_of(five, AT, 260)
    db = _log_db(tmp_path, [("t-same", {"regime": words, "classifier_inputs": inputs})])
    monkeypatch.setattr(rr, "lane_regime_bars", lambda params=None: 260)
    monkeypatch.setattr(rlc, "stored_five_minute", lambda data_dir=None: five)
    assert rlc.run(["--session", SESSION.isoformat(), "--ideas-db", str(db)]) == 0
    monkeypatch.setattr(rlc, "stored_five_minute", lambda data_dir=None: [b for b in five if b.ts.astimezone(IST).date() < SESSION])
    assert rlc.run(["--session", SESSION.isoformat(), "--ideas-db", str(db)]) == 1


def test_the_check_runs_in_the_after_close_chain_after_the_bars_are_stored():
    from jobs.jobs import load_settings
    jobs = {j.name: j for j in load_settings(CORE / "config" / "batches.yaml").jobs}
    names = list(jobs)
    assert names.index("backtest_fetch") < names.index("regime_live_check") < names.index("chain_summary")
    assert jobs["regime_live_check"].module == "backtest.sandbox.regime_live_check"
