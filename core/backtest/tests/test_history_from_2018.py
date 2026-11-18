"""Owner 13 Nov 2026 ("to cut short our time we should backtest only from 2018-2026"): one setting, backtest.yaml
``history_from`` (settings registry backtest.history_from), is the first session every backtest and research run
tests. A 2017 session is in no research set and opens no backtest trade; its bars still warm up the indicators. The
setting is part of the backtest version, so changing it rebuilds the stored results. Synthetic data, no Kite."""
from __future__ import annotations

import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import yaml

import shared.session
from backtest.core import engine, history_from
from backtest.tools import index_study_common as common
from shared.contracts.session_date import IST

CORE = Path(__file__).resolve().parents[2]
FIRST = "2018-01-01"


def sessions(start: str, end: str) -> list[str]:
    day, last, out = date.fromisoformat(start), date.fromisoformat(end), []
    while day <= last:
        if shared.session.may_be_session(day):
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def test_one_setting_in_config_and_registry():
    assert history_from() == date(2018, 1, 1) and common.research_history_from() == FIRST
    registry = yaml.safe_load((CORE / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    row = next(r for r in registry["settings"] if r.get("id") == "backtest.history_from")
    assert row["source"] == {"kind": "yaml", "file": "core/config/backtest.yaml", "path": "history_from"}
    assert str(row["default"]) == FIRST and row["decided_by"] == "USER" and "13 Nov 2026" in row["note"]


def test_a_missing_value_refuses():
    try:
        history_from({"research_split": {"holdout_from": "2024-04-30"}})
    except ValueError:
        return
    raise AssertionError("a missing history_from must refuse")


def test_a_2017_session_is_in_no_research_set_and_development_starts_at_history_from():
    split = common.research_split(sessions("2016-01-01", "2026-11-12"))
    assert split["history_from"] == FIRST and split["before_history"] > 400
    assert split["development"][0] >= FIRST and "2017-06-15" not in split["development"]
    assert "2017-06-15" not in split["embargo"] + split["holdout"]
    assert split["holdout"][0] == "2024-04-30" and split["development"][-1] == "2024-04-25"   # holdout unchanged
    windows = common.development_windows(sessions("2016-06-01", "2026-11-12"))
    assert min(windows["selection"]) >= FIRST and max(windows["selection"]) == "2021-12-31"
    assert min(windows["oos"]) == "2022-01-03" and windows["range"][0] >= FIRST   # confirmation window unchanged


def test_setup_search_years_start_at_history_from():
    from backtest.tools import setup_search as ss
    assert ss.YEARS[0] == 2018 and ss.YEARS[-1] == 2024
    assert ss.SPLITS[0] == ((2018, 2019), (2020,)) and ss.SPLITS[-1][1] == (2023, 2024)
    assert all(min(train) == 2018 for train, _ in ss.SPLITS)


def test_the_pullback_bench_tests_no_row_before_history_from():
    import numpy as np
    from backtest.tools import pullback_model_bench as b
    assert b.TEST_YEARS[0] == 2020 and b.FIRST_YEAR == 2017   # 2017 is read as warm-up only
    days = [date(2017, 6, 15), date(2018, 6, 15), date(2019, 6, 15), date(2020, 6, 15)]
    meta = np.zeros((len(days), len(b.META)), dtype=np.int32)
    meta[:, b.M["ord"]] = [d.toordinal() for d in days]
    meta[:, b.M["year"]] = [d.year for d in days]
    fit, cal, test = b.fold_masks(meta, 2020, np.ones(len(days), dtype=bool))
    assert fit.tolist() == [False, True, False, False] and cal.tolist() == [False, False, True, False]
    assert test.tolist() == [False, False, False, True]


def test_history_from_is_in_the_backtest_version(tmp_path):
    from backtest.core import gate_store
    config = tmp_path / "config"
    shutil.copytree(CORE / "config", config)
    before = gate_store.gate_config_version(config)
    path = config / "backtest.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(f'history_from: "{FIRST}"', 'history_from: "2019-01-01"'),
                    encoding="utf-8")
    assert '"2019-01-01"' in path.read_text(encoding="utf-8")
    assert gate_store.gate_config_version(config) != before


# ── the nightly engine: no scored session before history_from, earlier bars still read ───────────────────────

def _bars(day: date) -> list:
    t0 = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)
    return [engine.Bar(t0 + timedelta(minutes=5 * i), 100, 101, 99, 100, 10) for i in range(3)]


def test_modelled_layer_tests_no_2017_session_but_reads_2017_bars_for_warm_up(monkeypatch):
    days = [date(2017, 12, 27), date(2017, 12, 28), date(2017, 12, 29), date(2018, 1, 1), date(2018, 1, 2)]
    bars = [b for d in days for b in _bars(d)]
    daily = [engine.Bar(datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST), 100, 101, 99, 100, 0)
             for d in [date(2017, 11, 1) + timedelta(days=k) for k in range(60)]]
    seen: list = []

    class Cache:
        def bars(self, interval, symbol):
            return bars if interval == "5minute" else []

        def daily(self, symbol):
            return daily

        def contracts(self, as_of=None):   # T-4125: the snapshot at the open gives the tick
            return {"NIFTY": [engine.Contract("NIFTY18JAN10000CE", 7, "NIFTY", date(2018, 1, 25), 10000, "CE", 75)]}

    def signals(symbol, raw, minutes):
        seen.append(min(b.ts.date() for b in raw))   # the whole stored series warms the 44 EMA up
        return {}

    monkeypatch.setattr(engine, "daily_contexts", lambda symbol, rows: [SimpleNamespace(session=b.session, atr=100) for b in rows])
    monkeypatch.setattr(engine, "previous_held", lambda a, b: True)
    monkeypatch.setattr(engine, "fo_member", lambda ctx, u, s: (True, "test"))
    monkeypatch.setattr(engine, "modelled_iv", lambda *a: (0.2, "test"))
    monkeypatch.setattr(engine, "iv_inputs", lambda ctx, s: ([], []))
    monkeypatch.setattr(engine, "strike_step", lambda *a: (50.0, "test"))
    monkeypatch.setattr(engine, "trial_day_ideas", lambda *a: [])
    monkeypatch.setattr(engine, "modelled_contracts", lambda *a: [])
    monkeypatch.setattr(engine.ema44, "signals_by_session", signals)
    marks: list = []
    ctx = SimpleNamespace(cache=Cache(), model={}, config={}, families={engine.ema44.FAMILY}, horizon=1, costs={},
                          labelling={}, lots=1, rate=0.065, params={}, history_from=date(2018, 1, 1))
    sink: list = []
    engine.modelled_trades(ctx, "NIFTY", "5minute", lambda _: None, marks=marks, not_evaluated=sink)
    assert [m[0] for m in marks] == ["2018-01-01", "2018-01-02"]   # 2017 sessions never computed
    assert seen == [date(2017, 12, 27)]
    assert all(row[2] >= FIRST for row in sink)


def test_equity_layer_opens_no_idea_before_history_from_and_keeps_the_daily_warm_up(monkeypatch):
    days = [date(2017, 12, 28), date(2017, 12, 29), date(2018, 1, 1), date(2018, 1, 2)]
    bars = [SimpleNamespace(session=d, at=d, open=1, high=1, low=1, close=1, volume=1) for d in days]
    daily = [SimpleNamespace(session=date(2017, 9, 1) + timedelta(days=k)) for k in range(100)]
    got: dict = {}

    class Cache:
        root = None

        def daily(self, symbol):
            return daily

    def simulate(symbol, daily_bars, intraday, minutes, run_sessions, params, eligible_sessions, allow_sell):
        got.update(daily=daily_bars, sessions=list(run_sessions))
        return []

    monkeypatch.setattr(engine, "intraday_bars", lambda cache, source, symbol, coarse=None: (bars, {}))
    monkeypatch.setattr(engine, "INTERVAL_MINUTES", {"15minute": 1})
    monkeypatch.setattr(engine, "resample", lambda b, m: b)
    monkeypatch.setattr(engine, "by_session", lambda b: {x.session: [x] for x in b})
    monkeypatch.setattr(engine, "previous_held", lambda a, b: True)
    monkeypatch.setattr(engine, "simulate_equity", simulate)
    ctx = SimpleNamespace(cache=Cache(), config={}, params={}, families={"BREAKOUT"}, members_memo={}, costs={},
                          labelling={}, history_from=date(2018, 1, 1),
                          equity={"source_interval": "15minute", "bar_minutes": 1, "universe": "none",
                                  "notional_rupees": 100000, "min_daily_sessions": 10})
    assert engine.equity_trades(ctx, "STOCK", lambda s: None, [], {}) == []
    assert got["sessions"] == [date(2018, 1, 1), date(2018, 1, 2)]
    assert got["daily"][0].session == date(2017, 9, 1)   # the daily contexts warm up on the 2017 bars


def test_the_engine_context_reads_the_setting():
    ctx = engine.Context(engine.load_config(), cache=None)
    assert ctx.history_from == date(2018, 1, 1)
