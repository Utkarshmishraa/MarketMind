"""T-2924: the cash families BREAKOUT / PULLBACK had the same hole as the INTRADAY option families (T-2901). Their
stock sessions count only from the first NIFTY Total Market snapshot (mid-October 2026) until the CM bhavcopy universe
is built, so every trade is a holdout session and the development-only family table has no row; and their layer
EQUITY|15minute was missing from regime_report.LAYERS, so the recent windows dropped every one of their trades and no
RECENT_ONLY row could be made. Now the layer is reported and the deciding layers are risk.yaml backtest_gate.layers
(OPTION and EQUITY). SIMULATED trades on a fixed calendar; no clock, no Kite, no network, no orders."""
from __future__ import annotations

from backtest.core import regime_report
from ideas import backtest_summary as bs
from ideas.ideas import type_lifecycle as L
from ideas.tests.test_t2901_intraday_backtest_rows import MIN, _sessions, _trade

DECIDING = ("MODELLED|5minute", "EQUITY|15minute")


def _book(n_sessions: int) -> tuple[list[dict], list[str]]:
    days = _sessions(n_sessions)
    trades = []
    for d in days:
        for i in range(4):
            net = 900.0 if i < 2 else -500.0   # +200 per trade
            trades.append(_trade(d, net, family="BREAKOUT", side="BUY", layer="EQUITY", interval="15minute"))
            trades.append(_trade(d, net, family="PULLBACK", side="BUY", layer="EQUITY", interval="15minute"))
            trades.append(_trade(d, net))   # an INTRADAY_BREAKDOWN option trade beside them
    return trades, days


def test_the_regime_report_keeps_the_equity_layer():
    trades, days = _book(3)
    report = regime_report.build(trades, [], regime_report.daily_regime, {}, MIN)
    cells = {(c["family"], c["layer"]) for c in report["rule_sets"][regime_report.CURRENT] if c["regime"] == "ALL"}
    assert ("BREAKOUT", "EQUITY|15minute") in cells and ("PULLBACK", "EQUITY|15minute") in cells
    assert report["trades"] == len(trades)


def test_the_cash_families_get_a_recent_only_row_from_the_equity_layer():
    trades, days = _book(14)
    recent = bs.recent_report(trades, [], days, None, {}, MIN, DECIDING)
    rows = {(r["family"], r["side"]): r for r in bs.recent_only_rows([], recent)}
    assert set(rows) == {("BREAKOUT", "BUY"), ("PULLBACK", "BUY"), ("INTRADAY_BREAKDOWN", "PE")}
    breakout = rows[("BREAKOUT", "BUY")]
    assert breakout["layer"] == "EQUITY|15minute" and breakout["basis"] == L.RECENT_ONLY
    assert breakout["trades"] == 56 and breakout["sessions"] == 14 and breakout["expectancy_rs"] == 200.0
    assert breakout["enough"] is False and breakout["certification"] == "NOT_CERTIFIED"
    assert rows[("INTRADAY_BREAKDOWN", "PE")]["layer"] == "MODELLED|5minute"
    # the equity type reads its own side's row through the one evidence reader
    evidence = L.backtest_evidence(("BREAKOUT", "BUY", "EQUITY"), list(rows.values()))
    assert evidence["basis"] == L.RECENT_ONLY and evidence["trades"] == 56


def test_the_deciding_layers_come_from_the_risk_gate():
    assert regime_report.deciding_layers() == DECIDING
