"""T-3370 (board review 12 Nov 2026, risk-costs F4 + F5), on paper cost base paper_costs/4 (sessions from 16 Nov 2026,
owner approved, no session priced on it yet):

(b) written options and cash stocks get an after-cost result through the one formulas (option_charges.trade_net with the
    sale first; option_charges.tariff_round_trip for cash). Old code: every row that was not a BOUGHT option was
    NOT_MODELLED (live 11 Nov: 28 of 100 rows were EQUITY with no net). Earlier sessions keep their stored basis.
(c) an index option still open when its contract expired closes at its cash settlement: intrinsic value at the final
    settlement price (the index close of the expiry day, INDEX_CLOSE basis), and a bought option exercised in the money
    pays the exercise STT (0.15 % of intrinsic x quantity from 1 Apr 2026, NSE/FATAX/73524 4(b), payable by the
    purchaser; value = settlement price minus strike, NSE/FATAX/41919). Old code: the row stayed OPEN for ever.

SIMULATED fixtures on the committed config; nothing reaches Kite."""
from __future__ import annotations

from datetime import date

import pytest

import option_charges as oc
from ideas import paper_ledger as pl
from ideas import session_outcomes as so
from ideas.ideas.simulate import session_close_at   # the index close is known then (shared.session)

COSTS = oc.load_costs()
NEW, OLD = "2026-11-16", "2026-11-13"
EXPIRY = date(2026, 11, 17)


def option(session: str, side: str = "BUY", **over) -> dict:
    """A closed option idea, FALLBACK entry, CANDLE target exit (both sides unquoted)."""
    sign = 1 if side == "BUY" else -1
    return {"idea_id": f"O-{session}-{side}", "side": side, "kind": "OPTION", "symbol": "NIFTY",
            "tradingsymbol": "NIFTY26N1725000CE", "entry": 100.0, "stop": 100.0 - sign * 20.0,
            "targets": [100.0 + sign * 30.0], "levels_valid": True, "lot_size": 75.0,
            "entry_at": f"{session}T10:00:00+05:30", "exit_at": f"{session}T11:00:00+05:30",
            "exit_type": "TARGET_HIT", "outcome": "T1_BEFORE_STOP",
            "exit_fill": {"price": 100.0 + sign * 30.0, "basis": "CANDLE", "label": None}, **over}


def stock(session: str) -> dict:
    return {"idea_id": f"S-{session}", "side": "BUY", "kind": "EQUITY", "symbol": "SIMSTOCK", "tradingsymbol": None,
            "horizon": "FLASH", "entry": 1000.0, "stop": 960.0, "targets": [1050.0], "levels_valid": True,
            "lot_size": None, "entry_at": f"{session}T10:00:00+05:30", "exit_at": f"{session}T13:00:00+05:30",
            "exit_type": "TARGET_HIT", "outcome": "T1_BEFORE_STOP",
            "exit_fill": {"price": 1050.0, "basis": "CANDLE", "label": None}}


def held(side: str = "BUY", **over) -> dict:
    """An index option entered 16 Nov and still OPEN (no exit) when its 17 Nov contract expired."""
    base = option(NEW, side, exit_type=None, outcome="OPEN", exit_fill=None, exit_at=None)
    return {**base, "idea_id": f"H-{side}", "expiry": EXPIRY.isoformat(), "strike": 25000.0, "option_type": "CE", **over}


def closes(value):
    return lambda symbol, day: value if (symbol, day) == ("NIFTY", EXPIRY) else None


# ── (b) written options and cash stocks ──
def test_a_written_option_is_priced_with_the_sale_first_on_the_new_base():
    row = pl.paper_row(option(NEW, "SELL"), NEW, COSTS, None)
    assert row["gross_rupees_1_lot"] == 2250.0, "sold at 100, bought back at 70, 75 units"
    cfg = oc.costs_on_base(COSTS, pl.cost_base(NEW))
    want = oc.trade_net(100.0, 70.0, 75, cfg, risk=20.0, symbol="NIFTY26N1725000CE", side="SELL",
                        at_entry=f"{NEW}T10:00:00+05:30", at_exit=f"{NEW}T11:00:00+05:30")
    assert row["costs_rupees_1_lot"] == want["costs_rupees"] and row["net_rupees_1_lot"] == want["net_rupees"]
    assert row["cost_basis"].startswith("costs.yaml fallback slippage; short") and "paper_costs/4" in row["cost_basis"]
    assert pl.paper_row(option(OLD, "SELL"), OLD, COSTS, None)["cost_basis"] == "NOT_MODELLED", "old sessions unchanged"
    # the session outcomes read prices the same trade the same way
    money = so._rupees("OPTION", 100.0, 70.0, "SELL", 75, COSTS, "NIFTY26N1725000CE", pl.cost_base(NEW), False, False,
                       f"{NEW}T10:00:00+05:30", f"{NEW}T11:00:00+05:30")
    assert money["net_rupees_1_lot"] == row["net_rupees_1_lot"]


def test_the_sale_pays_stt_and_the_purchase_stamp_duty_whichever_comes_first():
    long_trip = oc.costs_for(70.0, 100.0, 75, 1, COSTS, 0.0, symbol="NIFTY26N1725000CE")
    short_trip = oc.costs_for(100.0, 70.0, 75, 1, COSTS, 0.0, symbol="NIFTY26N1725000CE", side="SELL")
    assert short_trip["stt"] == long_trip["stt"] == round(7500.0 * COSTS["stt"]["sell_side_pct_of_premium"] / 100, 2)
    assert short_trip["stamp_duty"] == long_trip["stamp_duty"]
    wrong = oc.costs_for(100.0, 70.0, 75, 1, COSTS, 0.0, symbol="NIFTY26N1725000CE")   # the old long-only arithmetic
    assert short_trip["stt"] > wrong["stt"]


def test_a_cash_stock_row_is_priced_through_the_one_cash_round_trip():
    row = pl.paper_row(stock(NEW), NEW, COSTS, None)
    qty = pl.equity_quantity(1000.0, pl.equity_notional())
    trip = oc.tariff_round_trip(1000.0, 1050.0, qty, "BUY", COSTS["equity_intraday"], "equity_intraday", exchange="NSE")
    assert row["gross_rupees_1_lot"] == 50.0 * qty and row["costs_rupees_1_lot"] == trip["total"] > 0
    assert row["net_rupees_1_lot"] == round(50.0 * qty - trip["total"], 2)
    assert row["cost_basis"].startswith(f"costs.yaml MIS cash tariff; {qty} shares")
    assert pl.paper_row(stock(OLD), OLD, COSTS, None)["cost_basis"] == "NOT_MODELLED"


# ── (c) settlement of an index option held into expiry ──
def test_a_bought_index_option_in_the_money_settles_at_intrinsic_and_pays_exercise_stt():
    row = pl.paper_row(held(), NEW, COSTS, None, day_close=closes(25120.0), run_day=EXPIRY)
    assert row["status"] == "CLOSED" and row["outcome"] == "EXPIRED" and row["exit_type"] == pl.SETTLED_EXIT
    assert row["exit_fill"] == 120.0 and row["exit_fill_basis"] == pl.SETTLED_BASIS
    assert row["gross_rupees_1_lot"] == 1500.0
    stt = round(120.0 * 75 * 0.15 / 100, 2)   # NSE/FATAX/73524 4(b): 0.15 % of intrinsic x quantity, the purchaser
    no_stt = oc.settlement_net(100.0, 120.0, 75, oc.costs_on_base(COSTS, pl.cost_base(NEW)), exercise_stt=0.0,
                               symbol="NIFTY26N1725000CE", at_entry=f"{NEW}T10:00:00+05:30")
    assert stt == 13.5 and row["costs_rupees_1_lot"] == pytest.approx(no_stt["costs_rupees"] + stt, abs=0.01)
    sold_at_120 = oc.trade_net(100.0, 120.0, 75, oc.costs_on_base(COSTS, pl.cost_base(NEW)), symbol="NIFTY26N1725000CE")
    assert row["costs_rupees_1_lot"] < sold_at_120["costs_rupees"], "a settlement is no order: no exit charges"
    assert "exercise STT" in row["cost_basis"] and row["exit_at"] == session_close_at(EXPIRY).isoformat()


def test_out_of_the_money_it_expires_worthless_and_a_written_option_pays_no_exercise_stt():
    otm = pl.paper_row(held(), NEW, COSTS, None, day_close=closes(24900.0), run_day=EXPIRY)
    assert otm["exit_fill"] == 0.0 and otm["gross_rupees_1_lot"] == -7500.0 and "exercise" not in otm["cost_basis"]
    short = pl.paper_row(held("SELL"), NEW, COSTS, None, day_close=closes(25120.0), run_day=EXPIRY)
    assert short["exit_fill"] == 120.0 and short["gross_rupees_1_lot"] == -1500.0
    entry_only = oc.settlement_net(100.0, 120.0, 75, oc.costs_on_base(COSTS, pl.cost_base(NEW)), side="SELL",
                                   symbol="NIFTY26N1725000CE", at_entry=f"{NEW}T10:00:00+05:30")
    assert short["costs_rupees_1_lot"] == entry_only["costs_rupees"]


def test_nothing_is_settled_on_a_guess():
    for row in (pl.paper_row(held(), NEW, COSTS, None, day_close=closes(None), run_day=EXPIRY),   # close not stored
                pl.paper_row(held(), NEW, COSTS, None, day_close=closes(25120.0), run_day=date(2026, 11, 16)),
                pl.paper_row(held(symbol="RELIANCE", tradingsymbol="RELIANCE26NOV1500CE"), NEW, COSTS, None,
                             day_close=lambda s, d: 1600.0, run_day=EXPIRY),                    # stock: delivery
                pl.paper_row(held(), NEW, COSTS, None)):                                         # no run day
        assert row["status"] == "OPEN" and row["exit_fill"] is None
    late = pl.paper_row(held(expiry="2026-12-08"), NEW, COSTS, None, day_close=lambda s, d: 25120.0,
                        run_day=date(2026, 12, 8))
    assert late["status"] == "OPEN", "from 7 Dec 2026 the settlement basis is the constituent VWAP, not the stored close"


def test_t3467_a_sensex_option_settles_at_the_bse_index_close_before_7_dec_2026():
    """T-3467 (old code: no BSE row before 7 Dec 2026, so a SENSEX option held into its 3 Dec 2026 expiry stayed OPEN).
    SEBI master circular 30 Dec 2024 ch. 5 cl. 1.1.9 / 2.1.9: the closing price of the underlying index on expiry."""
    bse = date(2026, 12, 3)
    sensex = held(symbol="SENSEX", tradingsymbol="SENSEX26D0380000CE", expiry=bse.isoformat(), strike=80000.0,
                  lot_size=20.0)
    close = lambda symbol, day: 80150.0 if (symbol, day) == ("SENSEX", bse) else None
    row = pl.paper_row(sensex, NEW, COSTS, None, day_close=close, run_day=bse)
    assert row["status"] == "CLOSED" and row["exit_type"] == pl.SETTLED_EXIT and row["exit_fill"] == 150.0
    assert row["gross_rupees_1_lot"] == 1000.0                                   # (150 - 100) x 20
    late = pl.paper_row({**sensex, "expiry": "2026-12-10"}, NEW, COSTS, None, day_close=lambda s, d: 80150.0,
                        run_day=date(2026, 12, 10))
    assert late["status"] == "OPEN", "from 7 Dec 2026 BSE too settles on the constituent VWAP, not the stored close"


def test_the_base_carries_the_new_switches_only_from_paper_costs_4():
    new, old = pl.cost_base(NEW), pl.cost_base(OLD)
    assert new["option_sell"] and new["equity"] and new["expiry_settlement"]
    assert not (old["option_sell"] or old["equity"] or old["expiry_settlement"])
    assert pl.paper_row(held(), OLD, COSTS, None, day_close=closes(25120.0), run_day=EXPIRY)["status"] == "OPEN"
