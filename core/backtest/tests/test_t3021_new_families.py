"""T-3021 (owner 6 Nov 2026): the 44 EMA pullback and the three forward paper trials are backtest families on their own
rule code through the one engine, so the proof rule can read a row for them.

Old code: engine.families named none of them, no row ever existed, so type_proof said "no backtest of this type" for ever.
Mocked bars, fixed dates; no cache, no network, no Kite, no orders. Nothing here says a strategy is proven."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from backtest import model_bound
from backtest.core import ema44, engine, gate_store
from backtest.core.engine import CURRENT_LOT, _walked_trade, family_horizon, trial_day_ideas
from backtest.outcomes import label_walked_exit
from backtest.splits import load_validation
from collector import replay_walk
from collector.types import Bar as RuleBar
from ideas.backtest_summary import summarize
from ideas.ideas import card_readiness, paper_trials
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.type_lifecycle import backtest_evidence, type_of_backtest_row
from ideas.paper_scores import type_key
from option_charges import backtest_costs, load_costs

STUDIES = Path(__file__).resolve().parents[1] / "studies"
# sha256 of the pre-registrations as committed (LF), recorded when they were committed: a changed file is a new study
PREREGS = {"t3021_44ema_backtest_preregistration.json": "86cf5553254a5a3a6ed545c3324a4200a38adc857ec5aa819093d2929e9c08eb",
           "t3021_paper_trials_backtest_preregistration.json": "fc7cb364a7fe0f391da26ad11469c8ca4ef909d27de72c6d5bf15030ecb035a3"}
NEW = ("INTRADAY_44EMA_PULLBACK", "TRIAL_NIFTY_ORB60", "TRIAL_NIFTY_GAPDOWN_GO", "TRIAL_BANKNIFTY_ST30")


def sessions(n: int, start: date = date(2026, 3, 2)) -> list[date]:
    """n consecutive weekdays (the shipped schedule answers for them)."""
    days, d = [], start
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def five_minute_bars(days: list[date], price) -> list[Bar]:
    """09:15-15:25 five-minute bars, ``price(day index, bar index) -> (o, h, l, c, v)``."""
    out = []
    for i, day in enumerate(days):
        for k in range(75):
            ts = datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k)
            o, h, l, c, v = price(i, k)
            out.append(Bar(ts, o, h, l, c, v))
    return out


def test_every_new_family_is_selected_and_labelled_same_day():
    config = engine.load_config()
    labelling = load_validation()["labelling"]
    for family in NEW:
        assert family in config["engine"]["families"]
        assert family_horizon(family, "CE", labelling, load_params())["label"] == "SAME_DAY_PLAN_EXIT"


def test_the_preregistrations_are_the_committed_files_and_name_the_row_inputs():
    for name, sha in PREREGS.items():
        raw = (STUDIES / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == sha, name
        prereg = json.loads(raw)
        assert prereg["layer"] == "MODELLED|5minute"
        assert {f for f, _ in prereg["families"]} <= set(NEW)
        assert prereg["holdout_policy"] and prereg["success_bar"]


def test_the_rule_and_its_settings_are_fingerprinted():
    for name in ("collector/rules.py", "collector/state.py", "collector/indicators.py", "collector/replay_walk.py",
                 "backtest/core/ema44.py", "config/signal_engine.yaml", "ideas/ideas/paper_trials.py"):
        assert name in gate_store.IMPLEMENTATION_FILES, name
    assert "collector/collector.py" not in gate_store.IMPLEMENTATION_FILES   # capture code is no backtest input


def test_roll_up_makes_only_complete_engine_buckets():
    day = date(2026, 3, 2)
    five = [RuleBar("X", "5m", datetime(2026, 3, 2, 9, 15, tzinfo=IST) + timedelta(minutes=5 * k), 100 + k, 101 + k, 99 + k,
                    100.5 + k, 10, "HIST") for k in range(5)]
    fifteen = replay_walk.roll_up(five, "15m")   # 09:15 complete; 09:30 holds only two of its three bars: no bar
    assert [(b.ts_open.hour, b.ts_open.minute) for b in fifteen] == [(9, 15)]
    bar = fifteen[0]
    assert (bar.o, bar.h, bar.l, bar.c, bar.v, bar.tf, bar.complete) == (100, 103, 99, 102.5, 30, "15m", True)
    assert bar.ts_open.date() == day


def _replayed_signals(monkeypatch, seen):
    real = ema44.step

    def spy(st, ctx, cfg, **kw):
        seen.append(ctx)
        return real(st, ctx, cfg, **kw)
    monkeypatch.setattr(ema44, "step", spy)


def _pullback_path() -> "dict[tuple[int, int], tuple]":
    """A rising series: each day from bar 30 ten falling bars into the 5m EMA44, then one big green bar on nine times the
    volume (bars are continuous, one close to the next open). Every condition of the rule holds there."""
    path, close = {}, 1000.0
    for i in range(60):
        for k in range(75):
            step, volume = (-2.0, 1000) if 30 <= k < 40 else (9.0, 9000) if k == 40 else (1.0 if k < 30 else 0.8, 1000)
            o, close = close, close + step
            path[i, k] = (o, max(o, close) + 1.5, min(o, close) - 1.5, close, volume)
    return path


PATH = _pullback_path()


def _trend_with_pullbacks(i: int, k: int) -> tuple:
    return PATH[i, k]


def _mirrored(i: int, k: int) -> tuple:
    """The same path below 4000: the rule's PE mirror."""
    o, h, l, c, v = PATH[i, k]
    return (4000 - o, 4000 - l, 4000 - h, 4000 - c, v)


def test_signals_come_from_the_live_state_machine_on_the_engine_bars(monkeypatch):
    days = sessions(40)
    bars = five_minute_bars(days, _trend_with_pullbacks)
    seen: list = []
    _replayed_signals(monkeypatch, seen)
    out = ema44.signals_by_session("ABC", bars, 5)
    assert out and {s.side for found in out.values() for s in found} == {"CE"}
    assert seen and seen[-1].symbol == "ABC" and seen[-1].prefilter["enabled"] is True   # the live pre-filter is on
    assert seen[-1].snap15 is not None and seen[-1].snap60 is not None and seen[-1].volume_known is True
    assert seen[-1].pdc == pytest.approx(bars[-76].close)    # the previous session's close, never today's
    cap = int(ema44.rule_config().rules.cooldown.max_signals_per_symbol_day)
    for day, found in out.items():
        assert len(found) <= cap
        for sig in found:
            assert sig.confirmed_at.date() == day and sig.side in ("CE", "PE")
            assert sig.confirmed_at == sig.bar.ts + timedelta(minutes=5)   # known at the bar's close, never earlier
            assert sig.spot == sig.bar.close


def test_the_replay_decides_only_on_closed_bars_so_a_later_bar_changes_no_earlier_signal():
    days = sessions(30)
    bars = five_minute_bars(days, _trend_with_pullbacks)
    whole = ema44.signals_by_session("ABC", bars, 5)
    cut = [b for b in bars if b.session < days[-1]]
    part = ema44.signals_by_session("ABC", cut, 5)
    assert part
    for day, found in part.items():
        assert [s.signal_id for s in whole[day]] == [s.signal_id for s in found]


def test_the_put_side_is_the_rules_own_mirror():
    out = ema44.signals_by_session("ABC", five_minute_bars(sessions(40), _mirrored), 5)
    assert out and {s.side for found in out.values() for s in found} == {"PE"}


def test_one_minute_input_gives_the_same_signals_as_five_minute_input():
    days = sessions(30)
    five = five_minute_bars(days, _trend_with_pullbacks)
    ones = []
    for b in five:     # each 5-minute bar as five 1-minute bars with the same open, high, low, close and volume
        for m in range(5):
            ones.append(Bar(b.ts + timedelta(minutes=m), b.open if m == 0 else b.close, b.high, b.low, b.close,
                            b.volume / 5))
    a = ema44.signals_by_session("ABC", five, 5)
    b = ema44.signals_by_session("ABC", ones, 1)
    assert a and {d: [s.signal_id for s in v] for d, v in a.items()} == {d: [s.signal_id for s in v] for d, v in b.items()}


def test_the_rule_runs_on_the_long_history_before_the_verified_calendar():
    # the development window starts in 2016; a family that only ran on verified-calendar years would have no long-run row
    out = ema44.signals_by_session("ABC", five_minute_bars(sessions(40, date(2019, 6, 3)), _trend_with_pullbacks), 5)
    assert out and all(d.year == 2019 for d in out)


def test_a_trial_runs_on_the_long_history_before_the_verified_calendar():
    day = date(2019, 6, 5)
    bars = five_minute_bars([day], _gap_down_price)
    contract = _contract("PE", day + timedelta(days=6))
    premium = [Bar(b.ts, 200 + 0.5 * n, 201 + 0.5 * n, 199 + 0.5 * n, 200.5 + 0.5 * n, 10) for n, b in enumerate(bars)]
    ctx = SimpleNamespace(families={"TRIAL_NIFTY_GAPDOWN_GO"}, params=load_params(), cache=None)
    found = trial_day_ideas(ctx, "NIFTY", day, bars, {day: bars}, [day], SimpleNamespace(low=22600.0), "5minute",
                            [contract], lambda c: premium, lambda f, w: None)
    assert [i.family for i, _ in found] == ["TRIAL_NIFTY_GAPDOWN_GO"]


def test_the_engine_prices_the_44_ema_on_the_long_history_with_the_real_contract_rule(monkeypatch):
    ctx, _ = _engine_ctx(monkeypatch, {ema44.FAMILY})
    days = sessions(32, date(2019, 6, 3))
    five = five_minute_bars(days, _trend_with_pullbacks)
    expiry = days[-1] + timedelta(days=45)
    chain = [Contract(f"ABC19AUG{s}CE", s, "ABC", expiry, float(s), "CE", 100, 0.05) for s in range(1000, 5000, 50)]
    ctx.cache = _Cache(five, chain[0], [])
    monkeypatch.undo()
    for name, value in (("nse_symbol", lambda u, c: u), ("fo_member", lambda c, u, s: (True, "TEST")),
                        ("iv_inputs", lambda c, s: ([], [])), ("modelled_iv", lambda d, a, b, m: (0.3, "TEST")),
                        ("strike_step", lambda *a, **k: (50.0, "TEST")), ("modelled_contracts", lambda *a: chain),
                        ("dated_lot", lambda u, e, m, lot: (lot, "TEST")), ("previous_held", lambda h, s: True)):
        monkeypatch.setattr(engine, name, value)
    rejected: list = []
    rows = engine.modelled_trades(ctx, "ABC", "5minute", lambda s: "RANGE", rejected)
    assert rows and {r["session"][:4] for r in rows} == {"2019"}, [r["reason_code"] for r in rejected][:3]


def test_an_index_without_volume_never_triggers():
    days = sessions(25)
    bars = [Bar(b.ts, b.open, b.high, b.low, b.close, 0) for b in five_minute_bars(days, _trend_with_pullbacks)]
    assert ema44.signals_by_session("NIFTY 50", bars, 5) == {}


def test_one_minute_bars_go_through_the_engine_aggregation():
    days = sessions(2)
    ones = [Bar(datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST) + timedelta(minutes=k), 100, 101, 99, 100, 5)
            for d in days for k in range(375)]
    # no signal on a flat series, and no error: the path through bars.aggregate holds
    assert ema44.signals_by_session("ABC", ones, 1) == {}


def test_walked_exit_uses_the_exit_price_and_the_one_cost_owner():
    costs = backtest_costs(load_costs())
    at = datetime(2026, 3, 2, 10, 20, tzinfo=IST)
    out = label_walked_exit(100.0, 90.0, 120.0, 95.0, "TRAILING_STOP", at + timedelta(minutes=40), 75, at, costs,
                            {"symbol": "NIFTY26MAR22500CE"})
    assert out["outcome"] == "NEITHER" and out["exit_reason"] == "TRAILING_STOP"
    assert out["gross_rupees"] == -375.0 and out["cost_rupees"] > 0
    assert out["net_rupees"] == pytest.approx(-375.0 - out["cost_rupees"], abs=0.01)
    assert out["net_r_multiple"] == pytest.approx(out["net_rupees"] / (10.0 * 75), abs=0.001)
    target = label_walked_exit(100.0, 90.0, 120.0, 120.0, "TARGET", at + timedelta(minutes=40), 75, at, costs, {})
    stop = label_walked_exit(100.0, 90.0, 120.0, 90.0, "STOP", at + timedelta(minutes=40), 75, at, costs, {})
    assert target["outcome"] == "T1_BEFORE_STOP" and target["time_to_t1_minutes"] == 40.0
    assert stop["outcome"] == "STOP_FIRST"


def _contract(side: str, expiry: date, strike: float = 22500.0) -> Contract:
    return Contract(f"NIFTY{expiry:%y%b}{int(strike)}{side}".upper(), 11, "NIFTY", expiry, strike, side, 75, 0.05)


def _gap_down_price(_i: int, k: int) -> tuple:
    """Opens at 22500, holds a 30-minute range, then closes below it and keeps falling."""
    if k < 6:
        return (22500, 22520, 22480, 22500, 0)
    return (22470 - 5 * (k - 6), 22475 - 5 * (k - 6), 22460 - 5 * (k - 6), 22465 - 5 * (k - 6), 0)


def test_a_trial_row_runs_the_trials_own_rule_and_exit_on_its_family_and_keeps_its_managed_label():
    day = sessions(1, date(2026, 3, 4))[0]
    bars = five_minute_bars([day], _gap_down_price)
    contract = _contract("PE", day + timedelta(days=6))
    premium = [Bar(b.ts, 200 + 0.5 * n, 201 + 0.5 * n, 199 + 0.5 * n, 200.5 + 0.5 * n, 10) for n, b in enumerate(bars)]
    ctx = SimpleNamespace(families={"TRIAL_NIFTY_GAPDOWN_GO"}, params=load_params(), cache=None)
    why: list = []
    found = trial_day_ideas(ctx, "NIFTY", day, bars, {day: bars}, [day], SimpleNamespace(low=22600.0), "5minute",
                            [contract], lambda c: premium, lambda f, w: why.append((f, w)))
    assert why == [] and len(found) == 1
    idea, picked = found[0]
    assert idea.family == "TRIAL_NIFTY_GAPDOWN_GO" and idea.status == "CLOSED" and picked is contract
    costs = backtest_costs(load_costs())
    row = _walked_trade(engine.MODELLED, "5minute", "NIFTY", day, idea, contract, costs,
                        load_validation()["labelling"], 1, {"regime": None})
    assert row["family"] == "TRIAL_NIFTY_GAPDOWN_GO" and row["side"] == "PE" and row["layer"] == engine.MODELLED
    assert row["label_horizon"] == "SAME_DAY_PLAN_EXIT" and row["lot_size_basis"] == CURRENT_LOT
    assert row["entry"] == idea.entry and row["stop"] < row["entry"] < row["t1"]
    assert row["managed_exit"]["net_rupees"] == row["net_rupees"] and row["cost_rupees"] > 0
    assert row["first_touch_at"] == idea.events[-1].at.isoformat()     # the exit the trial's own walk decided


def test_the_gap_down_trial_row_comes_out_of_the_one_engine_on_modelled_prices(monkeypatch):
    day = sessions(1, date(2026, 3, 4))[0]
    earlier = sessions(31, date(2026, 1, 20))
    earlier = [d for d in earlier if d < day]
    five = five_minute_bars(earlier, lambda i, k: (23000, 23010, 22990, 23000, 0)) + five_minute_bars([day], _gap_down_price)
    ctx, _ = _engine_ctx(monkeypatch, {"TRIAL_NIFTY_GAPDOWN_GO"})
    contract = _contract("PE", day + timedelta(days=6))
    ctx.cache = _Cache(five, contract, [])
    ctx.cache.contracts = lambda as_of=None: {"NIFTY": [contract]}
    monkeypatch.setattr(engine, "modelled_contracts", lambda *a: [contract])
    rejected: list = []
    rows = engine.modelled_trades(ctx, "NIFTY", "5minute", lambda s: "RANGE", rejected)
    assert [(r["family"], r["side"], r["session"]) for r in rows] == [("TRIAL_NIFTY_GAPDOWN_GO", "PE", day.isoformat())]
    assert rows[0]["layer"] == engine.MODELLED and "Black-Scholes" in rows[0]["data_basis"]
    assert rows[0]["managed_exit"]["net_rupees"] == rows[0]["net_rupees"] and rejected == []


def test_a_2021_index_trial_row_is_sized_and_labelled_on_the_dated_lot(monkeypatch):
    """18 Nov 2026 review: the MODELLED trial rows said lot CURRENT_CATALOGUE (3,033 rows) though their contracts were
    built on the dated index lot. NSE/FAOP/47854 (backtest.yaml lot_sizes, VALIDATED): NIFTY 75 -> 50 from the
    Jul 2021 monthly, so a Sep 2021 NIFTY trial trade is 50 a lot (today's catalogue lot here is 75), labelled DATED_LOT."""
    from backtest.core import load_config
    real_contracts, real_dated = engine.modelled_contracts, engine.dated_lot
    model = {k: v for k, v in engine.modelled_settings(load_config()).items() if k != "fo_membership"}
    row = engine.dated_row(model["lot_sizes"]["NIFTY"], date(2021, 9, 30), "from_expiry")
    assert (row["lot"], row["status"]) == (50, "VALIDATED") and "FAOP47854" in row["source"]["url"]
    day = sessions(1, date(2021, 9, 8))[0]
    earlier = [d for d in sessions(31, date(2021, 7, 26)) if d < day]
    five = five_minute_bars(earlier, lambda i, k: (17800, 17810, 17790, 17800, 0)) + five_minute_bars(
        [day], lambda i, k: tuple(p - 5200 if n < 4 else p for n, p in enumerate(_gap_down_price(i, k))))
    ctx, _ = _engine_ctx(monkeypatch, {"TRIAL_NIFTY_GAPDOWN_GO"})
    today = _contract("PE", date(2026, 11, 24))   # today's catalogue: 75 a lot
    ctx.cache = _Cache(five, today, [])
    ctx.cache.contracts = lambda as_of=None: {"NIFTY": [today]}
    ctx.model = model
    monkeypatch.setattr(engine, "modelled_contracts", real_contracts)
    monkeypatch.setattr(engine, "dated_lot", real_dated)
    rejected: list = []
    rows = engine.modelled_trades(ctx, "NIFTY", "5minute", lambda s: "RANGE", rejected)
    trial = [r for r in rows if r["family"] == "TRIAL_NIFTY_GAPDOWN_GO"]
    assert trial, [r.get("reason") for r in rejected][:3]
    for r in trial:
        assert r["session"] == day.isoformat() and r["lot_size"] == 50 and r["quantity"] == 50 * ctx.lots
        assert r["lot_size_basis"] == "DATED_LOT"


def test_the_supertrend_trial_reads_the_seven_days_the_live_pass_reads(monkeypatch):
    days = sessions(20, date(2026, 2, 2))
    five = five_minute_bars(days, lambda i, k: (50000, 50010, 49990, 50000, 0))
    by_day = {d: [b for b in five if b.session == d] for d in days}
    seen: dict = {}

    def spy(trial, p, params, day, first_open, contracts, end, nifty=None, prev_low=None, history=None):
        seen["history"] = history
        return None, "spied"
    monkeypatch.setattr(paper_trials, "plan", spy)
    ctx = SimpleNamespace(families={"TRIAL_BANKNIFTY_ST30"}, params=load_params(), cache=None, trial_nifty_memo={"5minute": {}})
    last = days[-1]
    assert trial_day_ideas(ctx, "BANKNIFTY", last, by_day[last], by_day, days, None, "5minute", [], lambda c: [],
                           lambda f, w: None) == []
    got = [h[0].session for h in seen["history"]]
    assert got == [d for d in days if last - timedelta(days=engine.TRIAL_HISTORY_DAYS) <= d < last] and got
    from ideas.ideas.bar_reads import FIVE_MINUTE_WINDOW_DAYS
    assert engine.TRIAL_HISTORY_DAYS == FIVE_MINUTE_WINDOW_DAYS


def test_the_orb_trial_reads_nifty_bars_for_its_day_check(monkeypatch):
    day = sessions(1, date(2026, 3, 4))[0]
    bars = five_minute_bars([day], lambda i, k: (22500, 22510, 22490, 22500, 0))
    seen: dict = {}

    def spy(trial, p, params, d, first_open, contracts, end, nifty=None, prev_low=None, history=None):
        seen["nifty"] = nifty
        return None, "spied"
    monkeypatch.setattr(paper_trials, "plan", spy)
    ctx = SimpleNamespace(families={"TRIAL_NIFTY_ORB60"}, params=load_params(), cache=None)
    assert trial_day_ideas(ctx, "NIFTY", day, bars, {day: bars}, [day], None, "5minute", [], lambda c: [],
                           lambda f, w: None) == []
    assert len(seen["nifty"]) == len(bars)


@pytest.mark.parametrize("name,rule_set", [("t3021_44ema_backtest_preregistration.json", "live_rule"),
                                           ("t3021_paper_trials_backtest_preregistration.json", "own_rule")])
def test_the_study_tool_scores_each_preregistration_and_keeps_the_holdout_closed(tmp_path, name, rule_set):
    from backtest.tools.preregistered_study import score, trial_rows
    prereg = json.loads((STUDIES / name).read_text(encoding="utf-8"))
    rows = []
    day = date(2023, 1, 2)
    for k, (family, side) in enumerate(prereg["families"]):
        for n in range(300):
            rows.append({"layer": "MODELLED", "interval": "5minute", "family": family, "side": side, "session":
                         (day + timedelta(days=n)).isoformat(), "net_rupees": 10.0 + k, "risk_rupees": 100.0,
                         "outcome": "T1_BEFORE_STOP", "managed_exit": {"net_r_multiple": 0.1 + (n % 3) * 0.01}})
        rows.append({"layer": "MODELLED", "interval": "5minute", "family": family, "side": side, "session": "2025-01-02",
                     "net_rupees": 999999.0, "risk_rupees": 100.0, "outcome": "T1_BEFORE_STOP",
                     "managed_exit": {"net_r_multiple": 99.0}})
    trades = tmp_path / "trades.jsonl"
    trades.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    report = score(STUDIES / name, {rule_set: trades}, tmp_path / "out", holdout=False)
    assert report["holdout_scored"] is False and report["holdout_rows_dropped"][rule_set] == len(prereg["families"])
    assert report["trials_counted"] == prereg["prior_trials"] + 1
    ledger = trial_rows(prereg, "abc123abc123abcd", "T-3021", "2026-11-06")
    assert {r["family"] for r in ledger} == {f for f, _ in prereg["families"]} and len(ledger) == len(prereg["families"])


def test_the_study_trials_are_in_the_committed_ledger():
    from backtest.core.holdout_once import digest
    from backtest.trial_ledger import STUDY_REGISTER, read_rows
    mine = [r for r in read_rows(STUDY_REGISTER) if r.get("ticket") == "T-3021"]
    for name in PREREGS:
        key = digest(STUDIES / name)
        assert [r for r in mine if r.get("prereg") == key], name
    assert {r["family"] for r in mine} == set(NEW)


def test_a_trial_for_another_underlying_or_an_unselected_family_gives_nothing():
    day = sessions(1, date(2026, 3, 4))[0]
    bars = five_minute_bars([day], _gap_down_price)
    ctx = SimpleNamespace(families={"TRIAL_NIFTY_GAPDOWN_GO"}, params=load_params(), cache=None)
    assert trial_day_ideas(ctx, "RELIANCE", day, bars, {day: bars}, [day], None, "5minute", [], lambda c: [],
                           lambda f, w: None) == []
    ctx.families = {"STAGED_BREAKOUT"}
    assert trial_day_ideas(ctx, "NIFTY", day, bars, {day: bars}, [day], None, "5minute", [], lambda c: [],
                           lambda f, w: None) == []


def test_a_trial_with_no_option_price_says_why_and_makes_no_row():
    day = sessions(1, date(2026, 3, 4))[0]
    bars = five_minute_bars([day], _gap_down_price)
    ctx = SimpleNamespace(families={"TRIAL_NIFTY_GAPDOWN_GO"}, params=load_params(), cache=None)
    why: list = []
    assert trial_day_ideas(ctx, "NIFTY", day, bars, {day: bars}, [day], SimpleNamespace(low=22600.0), "5minute",
                           [_contract("PE", day + timedelta(days=6))], lambda c: [],
                           lambda f, w: why.append(f)) == []
    assert why == ["TRIAL_NIFTY_GAPDOWN_GO"]


@pytest.mark.parametrize("family,side", [("INTRADAY_44EMA_PULLBACK", "CE"), ("TRIAL_NIFTY_ORB60", "PE")])
def test_the_family_row_reaches_the_proof_rule_with_the_modelled_haircut(family, side):
    cells = [{"scope": "UNIVERSE", "family": family, "side": side, "layer": "MODELLED|5minute", "regime_key": "RANGE|NORMAL_VOL|ALIGNED",
              "n": 500, "expectancy": 300.0, "t1_rate": 0.5, "sessions": 200, "from_session": "2020-01-01",
              "to_session": "2024-01-01"}]
    bench = {"model_gain_rs_per_trade": 180.0, "text": "kinder than recorded"}
    rows = summarize(cells, [], horizon=lambda f, s: {"state": "OK"}, bench=bench)
    assert [r["family"] for r in rows] == [family] and rows[0]["certification"] == "NOT_CERTIFIED"
    key = type_key(family, "BUY", "OPTION")
    assert type_of_backtest_row(rows[0]) == key
    ev = backtest_evidence(key, rows)
    assert ev["trades"] == 500 and ev["haircut_rs_per_trade"] == 180.0 and ev["expectancy_after_haircut_rs"] == 120.0
    # no paper record yet: the rule reads the row and still says not proven
    verdict = card_readiness.type_proof(key, {}, rows, card_readiness.settings(load_params()))
    assert verdict["proven"] is False and verdict["backtest"]["trades"] == 500


# ── through the one engine ────────────────────────────────────────────────────────────────────────────────────────
class _Cache:
    """A cached 5-minute and 1-minute series of one stock with one listed call; no files."""

    def __init__(self, five: list[Bar], contract: Contract, premium: list[Bar]):
        self.five, self.contract, self.premium = five, contract, premium
        self.ones = [Bar(b.ts + timedelta(minutes=m), b.open if m == 0 else b.close, b.high, b.low, b.close, b.volume / 5)
                     for b in five for m in range(5)]
        days = sorted({b.session for b in five})
        self.days = [Bar(datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST), [b for b in five if b.session == d][0].open,
                         max(b.high for b in five if b.session == d), min(b.low for b in five if b.session == d),
                         [b for b in five if b.session == d][-1].close, 1000) for d in days]

    def bars(self, interval, symbol):
        return self.five if interval == "5minute" else self.ones

    def daily(self, symbol):
        return self.days

    def contracts(self, as_of=None):
        return {"ABC": [self.contract]}

    def option_minutes(self, tradingsymbol):
        return self.premium

    def captured_contracts(self):
        return {"ABC": [self.contract]}


def _engine_ctx(monkeypatch, families: set[str]):
    days = sessions(32)
    five = five_minute_bars(days, _trend_with_pullbacks)
    contract = Contract("ABC26JUN2000CE", 5, "ABC", days[-1] + timedelta(days=45), 2000.0, "CE", 100, 0.05)
    premium = [Bar(b.ts + timedelta(minutes=m), 100 + (b.close - 2000) * 0.5, 100 + (b.high - 2000) * 0.5,
                   100 + (b.low - 2000) * 0.5, 100 + (b.close - 2000) * 0.5, 10)
               for b in five for m in range(5)]
    cache = _Cache(five, contract, premium)
    monkeypatch.setattr(engine, "nse_symbol", lambda underlying, config: underlying)
    monkeypatch.setattr(engine, "fo_member", lambda ctx, u, s: (True, "TEST"))
    monkeypatch.setattr(engine, "iv_inputs", lambda ctx, s: ([], []))
    monkeypatch.setattr(engine, "modelled_iv", lambda daily, a, b, model: (0.3, "TEST"))
    monkeypatch.setattr(engine, "strike_step", lambda *a, **k: (50.0, "TEST"))
    monkeypatch.setattr(engine, "modelled_contracts", lambda *a: [contract])
    monkeypatch.setattr(engine, "dated_lot", lambda u, e, m, lot: (lot, "TEST"))
    monkeypatch.setattr(engine, "choose_contract", lambda contracts, spot, side, session, params: contract)
    monkeypatch.setattr(engine, "previous_held", lambda held, session: True)
    monkeypatch.setattr(engine, "_has_file", lambda cache, name: True)
    params = load_params()
    labelling = {**load_validation()["labelling"], "plan_exit_spec": (params.get("plan_exit") or {}).get("spec")}
    return SimpleNamespace(history_from=date(2018, 1, 1), cache=cache, config={}, model={}, params=params, families=families,
                           costs=backtest_costs(load_costs()), labelling=labelling, horizon=2, lots=1, rate=0.06), days


def test_the_engine_makes_44_ema_rows_from_the_live_rule_on_modelled_prices(monkeypatch):
    ctx, days = _engine_ctx(monkeypatch, {ema44.FAMILY})
    rejected: list = []
    rows = engine.modelled_trades(ctx, "ABC", "5minute", lambda s: "RANGE", rejected)
    signals = ema44.signals_by_session("ABC", ctx.cache.five, 5)
    assert signals and rows
    ids = {s.signal_id for found in signals.values() for s in found}
    assert {r["engine_signal_id"] for r in rows} <= ids
    for row in rows:
        assert row["family"] == ema44.FAMILY and row["layer"] == engine.MODELLED and row["side"] == "CE"
        assert row["label_horizon"] == "SAME_DAY_PLAN_EXIT" and row["cost_rupees"] > 0 and "Black-Scholes" in row["data_basis"]
        assert row["entry_at"] >= datetime.fromisoformat(row["session"] + "T09:30:00+05:30").isoformat()
    # every signal is a row or a recorded reason, never silently dropped
    assert len(rows) + len(rejected) == len(ids)


def test_the_44_ema_family_on_recorded_prices_is_labelled_real_option(monkeypatch):
    ctx, _days = _engine_ctx(monkeypatch, {ema44.FAMILY})
    monkeypatch.setattr(engine, "premium_levels",   # the mock premium has no implied volatility to solve
                        lambda e, spot, inval, c, at, params: SimpleNamespace(entry=e, stop=e * 0.8, targets=[e * 1.3]))
    rows = engine.real_option_trades(ctx, "ABC", lambda s: "RANGE", [], {})
    assert rows and {r["layer"] for r in rows} == {engine.REAL_OPTION}
    assert all(r["data_basis"] == "real Kite option 1-minute bars" and r["family"] == ema44.FAMILY for r in rows)


def test_a_session_without_volume_is_recorded_not_silently_empty(monkeypatch):
    ctx, days = _engine_ctx(monkeypatch, {ema44.FAMILY})
    ctx.cache.five = [Bar(b.ts, b.open, b.high, b.low, b.close, 0) for b in ctx.cache.five]
    sink: list = []
    assert engine.modelled_trades(ctx, "ABC", "5minute", lambda s: "RANGE", not_evaluated=sink) == []
    assert sink and {row[3] for row in sink} == {engine.NO_VOLUME_HISTORY}


def test_a_family_outside_the_library_can_never_certify():
    from backtest.core.certify import candidate_cells
    trade = {"layer": "MODELLED", "interval": "5minute", "family": ema44.FAMILY, "side": "CE", "market_regime": "RANGE|NORMAL_VOL",
             "regime_key": "RANGE|NORMAL_VOL|ALIGNED", "alignment": "ALIGNED", "session": "2024-01-02", "net_rupees": 10.0}
    library = gate_store.load_strategies()
    assert ema44.FAMILY not in library["families"]
    gate = {"layers": {"OPTION": "MODELLED|5minute"}}
    cells = candidate_cells([trade], gate, library)
    assert all(rows == [] for key, rows in cells.items() if key[0] == ema44.FAMILY)   # no eligible regime: never certified


def test_no_paper_family_is_certified_by_this_change():
    assert paper_trials.is_trial(ema44.FAMILY)
    assert model_bound.is_modelled("MODELLED|5minute")
