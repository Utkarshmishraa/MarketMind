"""T-3183: the stretch study's rules on small fixed rows: a gap through the level fills at the open, DROP and DOWNRANK, the placebo,
the pre-registered bar, the dated fees and the holdout left unread. No market data, no Kite."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace as NS

from backtest import trial_ledger
from backtest.tools import tomorrow_watchlist_stretch_study as st
from option_charges import load_costs


def _row(symbol, way="down", ema=-1.0, net=-1.0, fee=0.0):
    return {"symbol": symbol, "way": way, "stretch": {"pct_from_ema20": ema}, "fee": fee, "gross": {"1": net, "3": net}}


def test_entry_is_the_level_or_the_open_past_it_and_no_touch_is_no_trade():
    bar = NS(open=100.0, high=103.0, low=97.0)
    assert st.trade_gross("up", 102.0, bar, 102.0) == 0.0
    assert st.trade_gross("up", 99.0, bar, 101.0) == 1.0                 # opened past 99: filled at the open
    assert st.trade_gross("up", 104.0, bar, 102.0) is None
    assert st.trade_gross("down", 98.0, bar, 98.0) == 0.0
    assert st.trade_gross("down", 101.0, bar, 99.0) == 1.0
    assert st.trade_gross("down", 96.0, bar, 99.0) is None


def test_drop_shortens_the_list_and_downrank_lets_the_next_name_in():
    rows = [_row("A", ema=-12.0), _row("B"), _row("C")]
    rule = "EMA20_10PCT"
    assert [r["symbol"] for r in st.apply_mode(rows, 2, rule, "DROP", "BOTH")] == ["B"]
    assert [r["symbol"] for r in st.apply_mode(rows, 2, rule, "DOWNRANK", "BOTH")] == ["B", "C"]
    assert [r["symbol"] for r in st.apply_mode(rows, 2, rule, "DROP", "UP")] == ["A", "B"]      # the rule's scope: upward picks only


def test_an_empty_slot_earns_nothing_and_an_unfired_pick_costs_nothing():
    rows = [_row("A", net=2.0, fee=0.5), {**_row("B"), "gross": {"1": None, "3": None}}]
    assert st.slot_net(rows, 4, 1) == 1.5 / 4
    assert st.slot_net(rows, 4, 1, extra_pct=0.5) == 1.0 / 4


def test_removing_a_pick_no_worse_than_the_rest_earns_nothing_over_the_placebo():
    same = [_row("A", ema=-12.0, net=-1.0), _row("B", net=-1.0)]
    assert st.placebo_diff(same, 2, "EMA20_10PCT", "BOTH", 1) == 0.0
    worse = [_row("A", ema=-12.0, net=-3.0), _row("B", net=-1.0)]
    assert st.placebo_diff(worse, 2, "EMA20_10PCT", "BOTH", 1) > 0.0


def _series(values):
    return {f"20{17 + (i % 4)}-01-{1 + i % 28:02d}-{i:04d}": v for i, v in enumerate(values)}


def test_the_bar_needs_every_part():
    up = _series([0.1 + 0.01 * (i % 3) for i in range(200)])
    assert st.verdict(up, up, up)["passes"]
    assert not st.verdict(up, {k: -1.0 for k in up}, up)["passes"]                      # gone under the stress cost
    assert not st.verdict(up, up, {k: 0.0 for k in up})["passes"]                       # no better than removing at random
    half = {k: (v if i < 100 else -v) for i, (k, v) in enumerate(up.items())}
    assert not st.verdict(half, up, up)["passes"]                                       # one half pays for the other
    noisy = _series([(1.0 if i % 2 else -1.0) + 0.001 for i in range(200)])
    assert not st.verdict(noisy, up, up)["passes"]                                      # under the t bar


def test_fees_follow_the_entry_date():
    costs = load_costs()
    assert st.fee_pct(costs, date(2026, 11, 6)) > st.fee_pct(costs, date(2023, 6, 1))   # futures STT rose from 0.0125 % to 0.05 %
    assert 0.05 < st.fee_pct(costs, date(2026, 11, 6)) < 0.07


def test_the_development_window_never_reaches_the_holdout():
    sessions = [f"{2016 + i // 250}-{1 + (i % 250) // 21:02d}-{1 + (i % 250) % 21:02d}" for i in range(2500)]
    dev = st.development(sessions)
    assert dev and dev[-1] < "2024-04-26"   # T-3317: before the embargo of the pinned 2024-04-30 holdout start


def test_every_try_is_in_the_research_record():
    assert len(st.VARIANTS) - 1 == 30
    rows = [r for r in trial_ledger.read_rows(trial_ledger.STUDY_REGISTER) if r.get("ticket") == st.TICKET]
    assert {r["variant"] for r in rows} == set(st.VARIANTS[1:])
    assert {r["config_version"] for r in rows} == {st.config_version()} and {r["family"] for r in rows} == {st.FAMILY}
