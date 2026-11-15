"""T-3454: a research row on day candles charged as futures is priced on the dated front-month futures day bars of the NSE F&O store
(FUTURES_DAILY_BARS): entry and exit at the same point of the contract's own bar, rolled at expiry, each leg one futures round trip
through tariff_round_trip on the legs' own prices; contract bars only on development sessions, never at or past the holdout start.
Old code: the trade's gross was the cash move and its cost fee_pct of the day (no futures price, no basis label on the figure).
An intraday row stays the labelled cash proxy. Synthetic store in a temp folder, synthetic bars, no data root, no Kite.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

import shared.session
from backtest import research_rules as rr
from backtest.research import futures_bars, futures_proxy
from backtest.tools.fo_bhavcopy import FUTURE_TYPE, Store
from option_charges import load_costs, schedule_for, tariff_round_trip

SCHEDULE = shared.session.load()
D = [date(2019, 1, 24), date(2019, 1, 25), date(2019, 1, 28), date(2019, 1, 29), date(2019, 1, 30), date(2019, 1, 31), date(2019, 2, 1)]
JAN, FEB = "2019-01-31", "2019-02-28"
HOLDOUT = "2019-02-01"


def _bar(d, o, h, lo, c):
    return SimpleNamespace(session=d, open=o, high=h, low=lo, close=c, volume=1.0)


CASH = [_bar(d, 100.0 + k, 102.0 + k, 99.0 + k, 101.0 + k) for k, d in enumerate(D)]


def _fut(k: int, basis: float):
    return (100.0 + k + basis, 103.0 + k + basis, 99.5 + k + basis, 101.5 + k + basis)


def _store(root: Path, rows) -> None:
    store = Store(root / rr.FO_EOD_STORE)
    with store.connect() as conn:
        for d, expiry, (o, h, lo, c), n in rows:
            conn.execute("INSERT INTO fo_eod VALUES (?, 'X', 'FUTSTK', ?, 0, ?, ?, ?, ?, ?, ?, ?, 1, 0, 100, 50, 'TEST')",
                         (d.isoformat(), expiry, FUTURE_TYPE, o, h, lo, c, c, n))


def _setup(tmp_path: Path) -> None:
    rows = [(d, JAN, _fut(k, 0.5), 10) for k, d in enumerate(D) if d.isoformat() <= JAN]
    rows += [(d, FEB, _fut(k, 1.5), 10) for k, d in enumerate(D)]           # 2019-02-01 is the holdout: never read
    rows.append((D[1], "2019-03-28", _fut(1, 9.0), 0))                    # nothing traded: no bar
    _store(tmp_path, rows)


TRADES = {   # (signal, entry, exit, entry price, exit price): the detector fills on the cash bars
    "plain": (D[0], D[1], D[2], CASH[1].open, CASH[2].close),
    "stop": (D[1], D[2], D[3], CASH[2].open, 100.0 + 3 + 1.5),          # a stop inside the D[3] bar (low 102, high 105)
    "to_expiry": (D[3], D[4], D[5], CASH[4].open, CASH[5].close),      # held to the expiry day: no roll
}


def two_trades(inp: rr.RuleInput) -> list[dict]:
    out = []
    for line, (sig, d0, d1, p0, p1) in TRADES.items():
        out.append(rr.event(line, rr.PRIMARY, 1, sig, d0, p0, None, None, (p1 / p0 - 1) * 100, "TIME", p0, p1, exit_day=d1))
    return out


two_trades.tries = [(line, rr.PRIMARY) for line in TRADES]


class _Data(rr.Data):
    def __init__(self, root: Path, development: set[str], holdout_from: str):
        super().__init__(None, {"development": development, "holdout_from": holdout_from}, SCHEDULE, root)

    def daily(self, symbol):
        return CASH

    def symbols(self, universe):
        return ["X"]


ROW = {"name": "T", "timeframe": "day", "params": {}, "detector": f"{__name__}:two_trades", "costs": "futures", "universe": ["FNO_STOCKS"]}


def _dev() -> set[str]:
    return {d.isoformat() for d in D if d.isoformat() < HOLDOUT}


def _leg_cost(costs, d0, entry, exit_price):
    rates = schedule_for(dict(costs), d0)[0]["futures"]
    from backtest.tools.tomorrow_watchlist_stretch_study import NOTIONAL_RUPEES
    return tariff_round_trip(entry, exit_price, NOTIONAL_RUPEES / entry, "BUY", rates, "futures")["total"] / NOTIONAL_RUPEES * 100


@pytest.fixture(autouse=True)
def _short_span(monkeypatch):
    monkeypatch.setattr(rr, "MIN_DEV_BARS", 1)   # the synthetic span is a week


def test_day_futures_row_is_priced_on_the_dated_contract_bars(tmp_path):
    _setup(tmp_path)
    costs = load_costs()
    dev = rr.development_block(ROW, _Data(tmp_path, _dev(), HOLDOUT), costs, {})
    basis = dev["futures_basis"]
    assert basis["basis"] == futures_bars.FUTURES_DAILY == "FUTURES_DAILY_BARS"
    assert basis["priced"] == 3 and basis["excluded_by_reason"] == {}
    plain = dev["lines"]["plain"][rr.PRIMARY]["all"]
    entry, exit_price = _fut(1, 0.5)[0], _fut(2, 0.5)[3]                    # January contract: D[1] open, D[2] close
    gross = (exit_price / entry - 1) * 100
    assert gross != pytest.approx((CASH[2].close / CASH[1].open - 1) * 100)   # not the cash move
    assert plain["mean"] == pytest.approx(round(gross - _leg_cost(costs, D[1], entry, exit_price), 3), abs=1e-3)


def test_a_level_inside_the_bar_sits_at_the_same_point_of_the_contract_bar():
    cash, fut = _bar(D[0], 100, 110, 90, 105), _bar(D[0], 101, 113, 93, 107)
    assert futures_bars.same_point(cash, fut, 100) == 101 and futures_bars.same_point(cash, fut, 110) == 113
    assert futures_bars.same_point(cash, fut, 95) == pytest.approx(93 + 0.25 * 20)
    assert futures_bars.same_point(None, fut, 95) is None


def test_a_hold_past_expiry_rolls_and_the_holdout_is_never_read(tmp_path):
    _setup(tmp_path)
    costs = load_costs()
    data = _Data(tmp_path, _dev(), HOLDOUT)
    roll = rr.event("roll", rr.PRIMARY, 1, D[4], D[5], CASH[5].open, None, None, 1.0, "TIME", CASH[5].open, CASH[5].close, exit_day=D[5])
    over = rr.event("over", rr.PRIMARY, 1, D[4], D[5], CASH[5].open, None, None, 1.0, "TIME", CASH[5].open, CASH[6].close, exit_day=D[6])
    got, counts = futures_bars.reprice([roll, over], data, "X", "X", costs)
    assert got[0]["legs"][0]["contract_expiry"] == JAN and got[0]["rolls"] == 0
    assert got[1]["excluded"] == "ROLL_GAP" and got[1]["gross_pct"] is None     # 1 Feb is the holdout: no bar of it is read
    assert counts["excluded"] == {"ROLL_GAP": 1}
    assert max(d for bars in data._fo_store().future_bars("X", HOLDOUT).values() for d in bars) < date(2019, 2, 1)
    wider = {d.isoformat() for d in D}                                     # a span reaching 1 Feb: the hold rolls into February
    got, _ = futures_bars.reprice([over], _Data(tmp_path, wider, "2019-03-01"), "X", "X", costs)
    assert got[0]["rolls"] == 1 and [leg["contract_expiry"] for leg in got[0]["legs"]] == [JAN, FEB]
    assert got[0]["legs"][1]["entry"] == _fut(6, 1.5)[0]                    # next contract at the next session's open
    assert got[0]["futures_cost_pct"] == pytest.approx(_leg_cost(costs, D[5], _fut(5, 0.5)[0], _fut(5, 0.5)[3])
                                                       + _leg_cost(costs, D[6], _fut(6, 1.5)[0], _fut(6, 1.5)[3]))


def test_intraday_futures_rows_stay_the_cash_proxy_and_no_store_keeps_the_label(tmp_path):
    assert rr.futures_daily(ROW) and not rr.futures_daily({**ROW, "timeframe": "5minute"}) and not rr.futures_daily({**ROW, "costs": "option"})
    dev = rr.development_block(ROW, _Data(tmp_path, _dev(), HOLDOUT), load_costs(), {})          # no store in this root
    assert dev["futures_basis"]["basis"] == futures_proxy.FUTURES_PROXY and "missing" in dev["futures_basis"]["why"]
    assert dev["lines"]["plain"][rr.PRIMARY]["all"]["n"] == 1                                    # scored as the labelled proxy
