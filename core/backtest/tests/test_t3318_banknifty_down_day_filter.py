"""T-3318: the BANKNIFTY down-day filter alone (NIFTY 0.3 %+ down since the open, under both Supertrends on 15 minutes, first 225
minutes; no DEMA cross) is one research row of the nightly library, read through the live alert_filter checks and held_exit.

Fails on the old code: backtest/tools/banknifty_down_day_filter.py did not exist and the registry held no BANKNIFTY_DOWN_DAY_FILTER row.
Mocked 5-minute bars on real sessions of the session owner; no Kite, no data root, no clock read.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.tools import banknifty_down_day_filter as dd
from ideas.ideas.lifecycle import plan_exit_time
from backtest.tools import my_strategy_rules as msr
from shared.session import IST
from shared.contracts.bar import Bar

NAME = "BANKNIFTY_DOWN_DAY_FILTER"


def _sessions(first: date, count: int) -> list[date]:
    out, day = [], first
    while len(out) < count:
        if shared.session.session_open_at(day, "CM_CAS") is not None:
            out.append(day)
        day += timedelta(days=1)
    return out


SESSIONS = _sessions(date(2024, 1, 2), 30)


def _bars(drift: float, start: float, flat_until: int = 0) -> dict:
    """75 five-minute bars a session from its real open, each session starting where the last ended; ``drift`` per bar after
    ``flat_until`` bars of the session (0: from the first)."""
    out, price = {}, start
    for day in SESSIONS:
        opened = shared.session.fetch_start(day).astimezone(IST)
        rows = []
        for i in range(75):
            o = price
            c = price * (1 + (drift if i >= flat_until else 0.0))
            rows.append(Bar(opened + timedelta(minutes=5 * i), o, max(o, c) * 1.0002, min(o, c) * 0.9998, c, 1000.0))
            price = c
        out[day] = rows
    return out


def _input(bank: dict, nifty: dict, scored_from: int = 20) -> rr.RuleInput:
    daily = [Bar(r[0].ts, r[0].open, max(b.high for b in r), min(b.low for b in r), r[-1].close, 1.0) for _, r in sorted(bank.items())]
    return rr.RuleInput("NIFTY BANK", daily, bank, 5, SESSIONS[scored_from], rr.PRIMARY, {"nifty_bars": True}, None, nifty)


FALLING_BANK = _bars(-0.0003, 48000.0)
# NIFTY flat for the first 3 bars, then 0.04 % a bar down: 0.3 % under its open first at the bar closing 55 minutes after the open,
# so the first 15-minute candle the filter holds on is the one closing 60 minutes after the open
FALLING_NIFTY = _bars(-0.0004, 21000.0, flat_until=3)


def _registry_row() -> dict:
    return next(r for r in rr.load_registry()["rules"] if r["name"] == NAME)


def test_one_research_row_reads_the_preregistration_and_never_alerts():
    row = _registry_row()
    assert row["detector"] == "backtest.tools.banknifty_down_day_filter:research_rule" and row["ticket"] == "T-3318"
    assert row["universe"] == ["BANKNIFTY"] and row["sides"] == "short" and row["costs"] == "futures" and row["timeframe"] == "5minute"
    assert row["params"].get("nifty_bars") is True and row["registered"] == date(2026, 11, 12) and row["status"] == "NOT CERTIFIED"
    assert not rr.live_alert_row(row), "a research row, never a live alert row"
    pre = json.loads((rr.STUDIES / row["preregistration"]).read_text(encoding="utf-8"))
    assert pre["id"].startswith("T-3318") and pre["owner_approval"].startswith("owner, 12 Nov 2026")   # approved for one holdout read
    assert rr.declared_tries(row) == [(dd.LINE, rr.PRIMARY)] and len(rr.rule_version(row)) == 12
    assert dd.wants_symbol(row, "NIFTY BANK") and not dd.wants_symbol(row, "NIFTY 50")


def test_the_rule_is_the_preregistered_one_without_a_cross():
    cfg = dd.CONFIG
    assert cfg["timeframe_minutes"] == 15
    assert cfg["supertrend"]["settings"] == [[7, 3], [10, 3]] and cfg["supertrend"]["require_green"] and not cfg["supertrend"]["require_flip"]
    assert cfg["extras"]["nifty_day"] == {"enabled": True, "side": "with", "since_open_pct": 0.3, "m60_against_max_pct": 20.0}
    assert cfg["extras"]["time_window"] == {"enabled": True, "from_minutes_after_open": 0, "to_minutes_after_open": 225}
    assert (cfg["hold"]["horizon"], cfg["hold"]["stop_atr"], cfg["hold"]["target_atr"]) == ("same_day", 0.75, 3.0)
    on = [k for k, v in cfg["extras"].items() if isinstance(v, dict) and v.get("enabled")]
    assert sorted(on) == ["nifty_day", "time_window"], "no volume, gap, trend, expiry or other rule"


def test_shorts_at_the_first_candle_where_all_three_hold_and_exits_on_the_live_plan():
    inp = _input(FALLING_BANK, FALLING_NIFTY)
    events = dd.research_rule(inp)
    scored = [d for d in SESSIONS if d >= inp.first_signal]
    assert [ev["signal_day"] for ev in events] == [d.isoformat() for d in scored], "one short every scored session, none before"
    params = msr._route_params()
    for ev in events:
        day = date.fromisoformat(ev["signal_day"])
        opened = shared.session.fetch_start(day).astimezone(IST)
        entry_bar = next(b for b in FALLING_BANK[day] if b.ts + timedelta(minutes=5) == opened + timedelta(minutes=60))
        assert ev["side"] == -1 and ev["line"] == dd.LINE and ev["reading"] == rr.PRIMARY
        assert ev["entry_price"] == pytest.approx(entry_bar.close, abs=1e-3), "the 60-minute candle: NIFTY first 0.3 % down by then"
        assert ev["stop"] > ev["entry_price"] > ev["target"]
        assert ev["outcome"] in ("TARGET", "TARGET_GAP", "HORIZON")
        if ev["outcome"] == "HORIZON":
            cut = plan_exit_time(params, day)
            last = [b for b in FALLING_BANK[day] if (b.ts + timedelta(minutes=5)).astimezone(IST).time() <= cut][-1]
            assert ev["exit_price"] == pytest.approx(last.close, abs=1e-3), "same day: out at the session's plan exit"
        assert ev["gross_pct"] == pytest.approx(-(ev["exit_price"] / ev["entry_price"] - 1) * 100, abs=1e-3)


def test_no_trade_without_the_nifty_day_or_against_the_supertrends():
    flat_nifty = _bars(0.0, 21000.0)
    assert dd.research_rule(_input(FALLING_BANK, flat_nifty)) == [], "NIFTY not 0.3 % down: no trade (no cross can stand in for it)"
    assert dd.research_rule(_input(FALLING_BANK, {})) == [], "no NIFTY bars: the check fails closed"
    rising_bank = _bars(0.0003, 48000.0)
    assert dd.research_rule(_input(rising_bank, FALLING_NIFTY)) == [], "BANKNIFTY over its Supertrends: no short"


def test_late_down_day_after_the_window_is_not_traded():
    # NIFTY first 0.3 % down only 240 minutes after the open: past the 225-minute window
    late = _bars(-0.0004, 21000.0, flat_until=40)
    assert dd.research_rule(_input(FALLING_BANK, late)) == []


# ---- T-3351: the pre-registration's comparison lines and development pass rule (fails on the old code: no ``comparisons``, no
# ``pass_rule``, and the library scored only declared tries).

def _dev_input(bank: dict, nifty: dict) -> rr.RuleInput:
    inp = _input(bank, nifty)
    return rr.RuleInput(inp.symbol, inp.daily, inp.intraday, inp.bar_minutes, inp.first_signal, "all", inp.params, None, inp.nifty)


def test_development_adds_the_comparison_lines_beside_the_rule_and_forward_does_not():
    events = dd.research_rule(_dev_input(FALLING_BANK, FALLING_NIFTY))
    rule = [e for e in events if e["reading"] == rr.PRIMARY]
    fired = {e["signal_day"] for e in rule}

    def by(line):
        return [e for e in events if e["line"] == line]
    assert rule and all(e["line"] == dd.LINE for e in rule)
    same = by(dd.SAME_CLOCK)
    assert {e["signal_day"] for e in same} == fired and all(e["reading"] == dd.COMPARE and e["side"] == -1 for e in same)
    assert [e["entry_price"] for e in same] == [e["entry_price"] for e in rule], "the rule's own clock (60 minutes) on every session"
    assert [e["entry_price"] for e in by(dd.AT_60)] == [e["entry_price"] for e in rule], "the 60-minute candle: the filter holds then"
    assert all(e["signal_day"] in fired and e["reading"] == dd.COMPARE for e in by(dd.DEMA_DAYS)), "the DEMA row only on the filter's days"
    assert dd.research_rule(_input(FALLING_BANK, FALLING_NIFTY)) == rule, "forward (primary only): no comparison line"


def test_every_session_at_the_same_clock_trades_without_the_filter():
    flat_nifty = _bars(0.0, 21000.0)
    assert dd.research_rule(_dev_input(FALLING_BANK, flat_nifty)) == [], "no rule trade: no clock to compare at, and no 60-minute pass"
    events = dd.research_rule(_dev_input(FALLING_BANK, FALLING_NIFTY))
    scored = [d.isoformat() for d in SESSIONS if d >= SESSIONS[20]]
    assert sorted({e["signal_day"] for e in events if e["line"] == dd.SAME_CLOCK}) == scored


def test_comparison_lines_are_never_tries_or_graded():
    row = _registry_row()
    assert rr.comparison_lines(row) == [(dd.SAME_CLOCK, dd.COMPARE), (dd.DEMA_DAYS, dd.COMPARE), (dd.AT_60, dd.COMPARE)]
    assert rr.declared_tries(row) == [(dd.LINE, rr.PRIMARY)]
    block = {"all": {"n": 250, "days": 250, "mean": 0.2, "t": 2.5, "se": 0.08}, "halves": {}}
    result = {"name": NAME, "development": {"lines": {dd.LINE: {rr.PRIMARY: block}, dd.SAME_CLOCK: {dd.COMPARE: block}}}}
    rr.tiers([result], library_tries=10)
    assert list(result["tiers"]) == [dd.LINE], "a comparison line has no primary reading: never graded"
    assert rr.family_trials(result, 10)["basis"].startswith("1 tries"), "and never a trial of the family"


def _dev(rule_years: dict, mean: float, n: int, days: int, t: float, same_mean: float, same_se: float = 0.02) -> dict:
    rule = {"all": {"n": n, "days": days, "mean": mean, "day_mean": mean, "t": t, "t_cluster": t, "se": abs(mean / t)},
            "years": rule_years}
    same = {"all": {"n": 4 * n, "days": days * 2, "mean": same_mean, "day_mean": same_mean, "se": same_se}}
    return {"lines": {dd.LINE: {rr.PRIMARY: rule}, dd.SAME_CLOCK: {dd.COMPARE: same}}}


YEARS = {"2019": {"n": 120, "mean": 0.3}, "2023": {"n": 120, "mean": 0.2}}


def test_the_pass_rule_needs_all_four_development_checks():
    ok = dd.pass_rule(_dev(YEARS, 0.25, 240, 230, 3.0, -0.1))
    assert ok["verdict"] == "PASS" and not ok["failed"] and ok["next"].startswith("the owner-approved holdout read")
    assert ok["halves"] == {"to_2021": {"n": 120, "mean": 0.3}, "from_2022": {"n": 120, "mean": 0.2}}
    assert ok["excess_over_same_clock"]["mean"] == pytest.approx(0.35) and "never a grade" in ok["basis"]
    few = dd.pass_rule(_dev(YEARS, 0.25, 199, 230, 3.0, -0.1))
    assert few["verdict"] == "FAIL" and few["failed"] == ["n>=200 over >=40 sessions"] and few["next"].startswith("no read")
    assert dd.pass_rule(_dev(YEARS, 0.25, 240, 230, 1.9, -0.1))["failed"] == ["mean>0 with day-clustered t>=2"]
    half = dd.pass_rule(_dev({"2019": {"n": 120, "mean": 0.6}, "2023": {"n": 120, "mean": -0.1}}, 0.25, 240, 230, 3.0, -0.1))
    assert half["failed"] == ["both halves>0"]
    clock = dd.pass_rule(_dev(YEARS, 0.25, 240, 230, 3.0, 0.24))
    assert clock["failed"] == ["beats every session at the same clock (excess>0, t>=2)"], "the clock alone earns as much: no pass"
    assert dd.pass_rule({})["verdict"] == "FAIL"
