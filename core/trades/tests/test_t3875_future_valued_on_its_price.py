"""T-3875 (live 17 Nov 2026 12:15, GET /api/trades/personal/strategy-workbench?account=both): the single legs NIFTY JAN
FUT and BANKNIFTY JAN FUT read math.mark "no underlying price: nothing can be valued" and recovery the same, while each
future's own price was live (25,770 on Trades). A future held alone carries no option underlying quote, and the
workbench looked only at those. Now, with no underlying quote, a future leg's own live price values the strategy
(underlying kind FUTURE), and only when every option leg expires with it (T-3811's rule, as portfolio_risk.spot_of).

SIMULATED legs, fixed clock in session, the committed session schedule; no Kite, no I/O. Old code: mark MISSING."""
from __future__ import annotations

from datetime import datetime

import shared.session
from shared.contracts import strategy_math as sm
from shared.session import IST
from trades import strategy_workbench as wb

NOW = datetime(2026, 11, 17, 12, 15, tzinfo=IST)   # Tuesday, in session


def fut_leg(ref="f1", symbol="NIFTY27JANFUT", expiry="2027-01-28"):
    return {"leg_key": f"PERSONAL_LEG:{ref}", "ref_kind": wb.PERSONAL, "leg_ref": ref, "transaction_side": "BUY",
            "position_effect": "OPEN", "instrument_type": "FUTURE", "option_right": None, "quantity": 65,
            "lot_size": 65, "expiry": expiry, "strike": None, "exchange": "NFO", "tradingsymbol": symbol,
            "underlying": "NIFTY"}


def fut_pos(ltp=25770.0):
    return {"status": "OPEN", "quantity": 65, "avg_price": 25324.0, "lot_size": 65, "ltp": ltp, "product": "NRML",
            "price_at": "2026-11-17T06:44:58+00:00", "kind": "FUTURE", "underlying": "NIFTY"}


def run(legs, payloads):
    return wb.strategy_math(legs, payloads, NOW, cfg=sm.load_config(), schedule=shared.session.load(), margin=None,
                            underlying="NIFTY")


def test_a_future_alone_is_valued_on_its_own_live_price():
    out = run([fut_leg()], {"f1": fut_pos()})
    assert out["mark"]["state"] == "ok"
    under = out["mark"]["underlying"]
    assert under["price"] == 25770.0 and under["kind"] == "FUTURE" and under["quality"] != "MISSING"   # old: MISSING
    assert "underlying" not in (out["mark"].get("incomplete") or {})
    assert out["underlying_basis"]["source"] == "FUTURE_PRICE"
    assert out["recovery"].get("reason") != "no underlying price: nothing can be valued"


def test_a_future_of_another_expiry_never_prices_an_option():
    weekly = {**fut_leg("o1", "NIFTY26N2425500PE", "2026-11-24"), "instrument_type": "OPTION", "option_right": "PE",
              "strike": 25500}
    opt = {**fut_pos(120.0), "avg_price": 150.0, "kind": "OPTION"}
    mlegs = [wb.math_leg(fut_leg(), fut_pos())[0], wb.math_leg(weekly, opt)[0]]
    assert wb.future_quote(mlegs) is None
    assert wb.future_quote(mlegs[:1]).price == 25770.0
