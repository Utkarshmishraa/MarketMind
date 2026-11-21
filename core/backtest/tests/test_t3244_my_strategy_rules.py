"""T-3244 (owner 8 Nov 2026: "the backtest must cover every live-alert strategy"): every live My strategy row of config/my_strategies.yaml is a
row of the nightly research rule library, and its detector is the live pass itself scored on the row's own plan.

Fails on the old code: the registry held no My strategy row and backtest/tools/my_strategy_rules.py did not exist.
Mocked 5-minute and day bars on real sessions of the session owner; no Kite, no data root, no clock read.
"""
from __future__ import annotations

import math
import sys
import types
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml

import shared.session
from backtest import research_rules as rr
from backtest.tools import my_strategy_rules as msr
from ideas.ideas import my_strategies as my
from ideas.ideas.lifecycle import plan_exit_time
from shared.session import IST
from shared.contracts.bar import Bar

DETECTOR = "backtest.tools.my_strategy_rules:research_rule"
DETECTORS = (DETECTOR, "backtest.tools.my_late_day_rule:research_rule")   # T-4333: the late-day row carries its pre-registered neighbours
NEIGHBOURS = "backtest.tools.my_strategy_neighbours:"   # T-4333: seven more rows carry theirs (one detector function each)


def _registry_rows() -> list[dict]:
    return [r for r in rr.load_registry()["rules"] if r["detector"] in DETECTORS or r["detector"].startswith(NEIGHBOURS)]


def test_every_live_my_strategy_is_one_registry_row():
    """The guard: the two files stay one list (a new live row without its backtest row fails here)."""
    live = {s.id: s for s in my.load().live()}
    assert live, "my_strategies.yaml has live rows"
    rows = _registry_rows()
    by_id = {r["params"]["my_strategy"]: r for r in rows}
    assert len(by_id) == len(rows), "one registry row per My strategy"
    assert sorted(by_id) == sorted(live), "every live My strategy has exactly one research row, and no row is left for a retired one"
    for key, row in by_id.items():
        s = live[key]
        assert row["name"] == s.family, "the row is named by the live family"
        assert row["title"].startswith("My strategy (live): ") and s.name in row["title"]
        assert row["ticket"] == "T-3244" and row["timeframe"] == "5minute" and row["costs"] == "futures"
        assert row["sides"] == ("long" if s.direction > 0 else "short")
        assert bool(row["params"].get("nifty_bars")) == bool(s.config["extras"]["nifty_day"]["enabled"] or s.config["extras"]["strength"]["enabled"])
        if row.get("unavailable"):
            continue
        assert row["universe"], "a row that runs reads a universe"
        if s.watchlist is not None:
            assert s.watchlist, "an empty watchlist fires nothing: such a row is listed UNAVAILABLE"
        for name in ("premium", "spread", "days_to_expiry"):
            assert not s.config["extras"][name]["enabled"], f"{key}: an option-only check cannot run on stored bars: list it UNAVAILABLE"


def _stored_indexes() -> set[str]:
    """The index roots the backtest fetches and stores bars for (backtest.yaml fetch.index_symbols)."""
    cfg = yaml.safe_load((Path(rr.__file__).resolve().parents[1] / "config" / "backtest.yaml").read_text(encoding="utf-8"))
    return set(cfg["fetch"]["index_symbols"])


def test_every_watched_index_with_stored_bars_is_scored():
    """16 Nov 2026 root cause: the live watchlists name FINNIFTY, MIDCPNIFTY and NIFTYNXT50 (owner 13 Nov), the backtest stores their
    5-minute bars since 2016-2022, but the Other indexes row was UNAVAILABLE ("no bars") and Late-day calls / Strong running trend read NIFTY and
    BANKNIFTY only, so those live alerts had no nightly figure. Fails on the old registry."""
    stored = _stored_indexes()
    live = {s.id: s for s in my.load().live()}
    for row in _registry_rows():
        s = live[row["params"]["my_strategy"]]
        if s.watchlist is None:
            continue
        watched = {w for w in s.watchlist if w in stored}
        if row.get("unavailable"):
            assert not watched, f"{row['name']}: UNAVAILABLE although the backtest stores bars for {sorted(watched)}"
            continue
        if rr.FNO_STOCKS not in row["universe"]:
            assert watched <= set(row["universe"]), f"{row['name']}: watched {sorted(watched - set(row['universe']))} not scored"


def test_an_unavailable_row_is_listed_with_its_reason_and_never_run(tmp_path):
    row = {**_registry_rows()[0], "unavailable": "needs a data source the library does not hold"}
    registry = {"night": {}, "rules": [row]}

    class NoData:
        development = {"2024-01-01"}
        holdout_from = None

        def fo_basis(self):   # T-3448: the report names its F&O list basis; that is a label, not a data read
            return None

        def __getattr__(self, name):
            raise AssertionError("an UNAVAILABLE row reads no data")

    body = rr.night(date(2026, 11, 9), NoData(), registry=registry, costs={}, out=tmp_path, ledger=tmp_path / "ledger.jsonl")
    got = body["rules"][0]
    assert got["state"] == "UNAVAILABLE" and got["reason"] == row["unavailable"] and got["fired_today"] == 0
    shown = my.nightly_of(row["name"], rr._view_of(body))   # the My strategies API row says why it has no nightly figure
    assert shown["state"] == "UNAVAILABLE" and shown["reason"] == row["unavailable"]


def test_rule_version_follows_the_live_row():
    """A tuned value in my_strategies.yaml is a new rule version (its development figure is re-run, new tries)."""
    row = next(r for r in _registry_rows() if r["params"]["my_strategy"] == "late-day-index-calls")
    text = msr.version_of(row)
    assert '"timeframe_minutes": 45' in text and "watchlist" in text


# ------------------------------------------------------------------------------------------------- the detector on mocked bars

def _sessions(first: date, count: int) -> list[date]:
    out, day = [], first
    while len(out) < count:
        if shared.session.session_open_at(day, "CM_CAS") is not None:
            out.append(day)
        day += timedelta(days=1)
    return out


def _market(sessions: list[date], drift: float) -> tuple[dict, list]:
    """5-minute bars from each session's real open (75 a session), a steady drift with a two-session wave so the averages cross now and then;
    and the day bars of the same sessions."""
    intraday, daily, price, k = {}, [], 20000.0, 0
    for day in sessions:
        opened = shared.session.fetch_start(day).astimezone(IST)
        rows = []
        for i in range(75):
            wave = 0.004 * math.sin(2 * math.pi * k / 150)
            o = price
            c = price * (1 + drift + wave / 75)
            rows.append(Bar(opened + timedelta(minutes=5 * i), o, max(o, c) * 1.0004, min(o, c) * 0.9996, c, 1000.0))
            price, k = c, k + 1
        intraday[day] = rows
        daily.append(Bar(opened, rows[0].open, max(b.high for b in rows), min(b.low for b in rows), rows[-1].close, 75000.0))
    return intraday, daily


def _input(symbol: str, sessions: list[date], drift: float, scored_from: int) -> rr.RuleInput:
    intraday, daily = _market(sessions, drift)
    return rr.RuleInput(symbol, daily, intraday, 5, sessions[scored_from], rr.PRIMARY, {}, None)


def _with(inp: rr.RuleInput, key: str) -> rr.RuleInput:
    return rr.RuleInput(inp.symbol, inp.daily, inp.intraday, inp.bar_minutes, inp.first_signal, inp.readings, {"my_strategy": key}, None)


SESSIONS = _sessions(date(2024, 2, 1), 190)
UP = _input("NIFTY 50", SESSIONS, 0.00012, 160)
DOWN = _input("NIFTY 50", SESSIONS, -0.00012, 160)


def _window_closes(strategy, window) -> list[int]:
    """Minutes after the open of the row's candle closes inside its time window."""
    tf = strategy.minutes
    return [m for m in range(tf, 400, tf) if window["from_minutes_after_open"] <= m <= window["to_minutes_after_open"]]


def _entry_at(inp: rr.RuleInput, day: date, minutes: int) -> float:
    """The close of the candle closing ``minutes`` after the session's open: its last 5-minute bar's close."""
    end = shared.session.fetch_start(day).astimezone(IST) + timedelta(minutes=minutes)
    return next(b for b in inp.intraday[day] if b.ts + timedelta(minutes=5) == end).close


def test_late_day_calls_fire_in_the_late_window_and_exit_at_the_next_open():
    _, strategy = msr.strategy_of("late-day-index-calls")
    inp = _with(UP, "late-day-index-calls")
    events = msr.research_rule(inp)
    assert events, "a rising market with a running trend gives late-day calls"
    window = strategy.config["extras"]["time_window"]
    for ev in events:
        day = date.fromisoformat(ev["signal_day"])
        assert day >= inp.first_signal, "no event before the first scored session"
        assert ev["side"] == 1 and ev["line"] == "signal" and ev["reading"] == rr.PRIMARY
        # the entry is the close of a 45-minute candle closing inside the row's own window (the alert filter reads the candle's close time)
        assert ev["entry_price"] in [pytest.approx(_entry_at(inp, day, m), abs=1e-3) for m in _window_closes(strategy, window)]
        nxt = SESSIONS[SESSIONS.index(day) + 1] if day != SESSIONS[-1] else None
        if nxt is None:
            assert ev["outcome"] == "OPEN" and ev["gross_pct"] is None
            continue
        assert ev["outcome"] == "HORIZON", "next open: no stop and no target of its own"
        assert ev["exit_price"] == pytest.approx(inp.intraday[nxt][0].open, abs=1e-3)
        assert ev["gross_pct"] == pytest.approx((inp.intraday[nxt][0].open / ev["entry_price"] - 1) * 100, abs=1e-6)
    days = [ev["signal_day"] for ev in events]
    assert len(days) == len(set(days)), "a plan held overnight takes no new signal while it holds (one a session here)"


def test_late_day_calls_never_fire_in_a_falling_market():
    down = _with(DOWN, "late-day-index-calls")
    assert msr.research_rule(down) == []


def test_day_and_week_trend_calls_hold_two_sessions_to_the_plan_exit():
    key = "nifty-trend-calls-2-sessions"
    _, strategy = msr.strategy_of(key)
    assert strategy.hold_sessions == 2 and strategy.contract == my.MONTHLY
    inp = _with(UP, key)
    events = msr.research_rule(inp)
    assert events, "closed day and week trends both up give the row's calls"
    params = msr._route_params()
    held_to = None
    for ev in events:
        day = date.fromisoformat(ev["signal_day"])
        assert ev["side"] == 1
        if held_to is not None:
            assert day > held_to, "one position at a time: no signal before the last plan's exit session"
        i = SESSIONS.index(day)
        if i + 3 > len(SESSIONS):   # the exit session or the session after it (which says the plan ended) is not held yet
            assert ev["outcome"] == "OPEN"
            continue
        exit_day = SESSIONS[i + 2]
        cut = plan_exit_time(params, exit_day)
        last = [b for b in inp.intraday[exit_day] if (b.ts + timedelta(minutes=5)).astimezone(IST).time() <= cut]
        assert ev["outcome"] == "HORIZON"
        assert ev["exit_price"] == pytest.approx(last[-1].close, abs=1e-3), "out at the plan exit of the second session after the entry"
        (minutes,) = _window_closes(strategy, strategy.config["extras"]["time_window"])
        assert ev["entry_price"] == pytest.approx(_entry_at(inp, day, minutes), abs=1e-3), "entry: the 15-minute candle closing in the window"
        held_to = exit_day


def test_day_and_week_trend_puts_need_both_trends_down():
    assert msr.research_rule(_with(UP, "nifty-trend-puts-2-sessions")) == []
    down = _with(DOWN, "nifty-trend-puts-2-sessions")
    events = msr.research_rule(down)
    assert events and all(ev["side"] == -1 for ev in events)


def test_watchlist_and_group_are_the_live_ones():
    """A NIFTY-only row reads no BANKNIFTY bars; a stock row reads no index."""
    row = next(r for r in _registry_rows() if r["params"]["my_strategy"] == "nifty-trend-calls-2-sessions")
    assert msr.wants_symbol(row, "NIFTY 50") and not msr.wants_symbol(row, "NIFTY BANK")
    bank = rr.RuleInput("NIFTY BANK", UP.daily, UP.intraday, 5, UP.first_signal, rr.PRIMARY, {"my_strategy": "nifty-trend-calls-2-sessions"}, None)
    assert msr.research_rule(bank) == []
    stock = rr.RuleInput("NIFTY 50", UP.daily, UP.intraday, 5, UP.first_signal, rr.PRIMARY, {"my_strategy": "stock-ema-9-20-45-hold-2-sessions"}, None)
    assert msr.research_rule(stock) == []


def _toy(inp):
    d = inp.daily[-1]
    return [rr.event("up", rr.PRIMARY, 1, d.session, None, d.close, None, None, None, "OPEN")]   # open: no cost read in this test


_toy.tries = [("up", rr.PRIMARY)]
_TOY = types.ModuleType("t3244_toy")
_TOY.__file__ = __file__
_TOY.toy = _toy
sys.modules["t3244_toy"] = _TOY


class _Data:
    """Three symbols' day bars on development sessions; counts the symbols whose bars were read."""
    holdout_from, schedule = None, None

    def __init__(self) -> None:
        self.development = {d.isoformat() for d in SESSIONS[:80]}
        self.read: list[str] = []

    def symbols(self, universe):
        return ["AAA", "BBB", "CCC"]

    def daily(self, symbol):
        self.read.append(symbol)
        return [b for b in UP.daily if b.session.isoformat() in self.development]


def test_a_heavy_rule_finishes_its_development_over_several_nights(tmp_path):
    """The budget stops a development run between symbols (the job's timeout is never overrun); the symbols done are kept, so the next night
    reads them back and runs only the rest."""
    row = {"name": "TOY", "detector": "t3244_toy:toy", "universe": ["FNO_STOCKS"], "timeframe": "day", "params": {}}
    data, parts = _Data(), tmp_path / "TOY"
    with pytest.raises(rr.DevelopmentUnfinished, match="0/3"):
        rr.development_block(row, data, {}, {}, parts, "k1", deadline=0.0)
    whole = rr.development_block(row, data, {}, {}, parts, "k1")
    assert sorted(p.name for p in parts.glob("*.json")) == ["AAA.json", "BBB.json", "CCC.json"] and whole["signals"] == 3
    data.read.clear()
    again = rr.development_block(row, data, {}, {}, parts, "k1", deadline=0.0)   # every symbol kept: no bar read, no budget needed
    assert data.read == [] and again["signals"] == 3
    rr.development_block(row, data, {}, {}, parts, "k2")   # a new rule version reads every symbol again
    assert data.read == ["AAA", "BBB", "CCC"]


def test_a_row_that_is_not_live_fails_loudly():
    with pytest.raises(ValueError):
        msr.strategy_of("no-such-row")


def test_live_alert_rows_run_before_never_run_research_rows():
    """Live 9-12 Nov: least recently run first put the never-run research rows (ran_at "") ahead of a live row that had run once, so a live
    card's figure waited behind weeks of research development. The night's schedule (T-3634, backtest.research.night_work) places the
    live-alert My strategy rows first: with room for one rule tonight, the live row runs tonight and the heavier research row later.
    Fails on the old code: the never-run OSC row takes the night's only slot."""
    from backtest.research import night_work
    live = {"name": "MY_LIVE", "detector": DETECTOR}
    research = {"name": "OSC_NEVER_RUN", "detector": "backtest.tools.oscillator_rules:research_rule"}
    sched = night_work.schedule_nights([(research["name"], 90.0, rr.live_alert_row(research)), (live["name"], 60.0, rr.live_alert_row(live))],
                                       [100.0, 100.0])
    assert sched["first"] == {"MY_LIVE": 0, "OSC_NEVER_RUN": 1} and sched["whole"][0] == ["MY_LIVE"]
    assert rr.live_alert_row(live) and not rr.live_alert_row(research)
    assert all(rr.live_alert_row(r) == r["name"].startswith("MY_") for r in rr.load_registry()["rules"]), "every MY_ row is a live-alert row"
