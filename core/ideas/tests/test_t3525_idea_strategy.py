"""T-3525 (owner 14 Nov 2026, multi-leg strategy platform, Phase 0): a single-leg idea is its one-leg strategy, derived
on read (never stored), segment-generic: an option buy, an option sell, a stock. Fails on the old code: the idea's case
had no strategy and no shared strategy contract existed. SIMULATED inbox items; no clock, no network, no orders."""
from __future__ import annotations

from ideas import idea_detail


def _item(category, kind, side, contract=None, symbol="NIFTY"):
    return {"event_id": "ev1", "category": category,
            "payload": {"idea_id": "idea-1", "kind": kind, "side": side, "symbol": symbol, "family": "fam",
                        "contract": contract}}


CE = {"tradingsymbol": "NIFTY26JAN25000CE", "instrument_token": 123, "underlying": "NIFTY", "expiry": "2026-01-27",
      "strike": 25000.0, "option_type": "CE", "lot_size": 75, "exchange": "NFO"}


def test_an_option_buy_idea_is_a_one_leg_long_call():
    out = idea_detail.strategy_subject(_item("OPTION_IDEA", "OPTION", "BUY", CE))
    s = out["strategy"]
    assert out["reason"] is None and s["origin"] == "IMPLICIT" and s["source"] == "IDEA" and s["source_ref"] == "idea-1"
    [leg] = s["legs"]
    assert leg["leg_key"] == "IDEA:idea-1" and leg["instrument_token"] == "123" and leg["lot_size"] == 75
    assert s["structure"] == "LONG_CALL" and s["direction"] == "BULLISH" and s["underlying"] == "NIFTY"


def test_an_option_sell_idea_is_a_short_put_never_a_long_put():
    pe = {**CE, "tradingsymbol": "NIFTY26JAN24500PE", "option_type": "PE", "strike": 24500.0}
    s = idea_detail.strategy_subject(_item("OPTION_SELL_IDEA", "OPTION_SELL", "SELL", pe))["strategy"]
    assert s["structure"] == "SHORT_PUT" and s["legs"][0]["transaction_side"] == "SELL" and s["direction"] == "BULLISH"


def test_a_stock_short_idea_and_an_idea_with_no_side():
    s = idea_detail.strategy_subject(_item("STOCK_IDEA", "EQUITY", "SELL", symbol="INFY"))["strategy"]
    assert s["structure"] == "SHORT_EQUITY" and s["direction"] == "BEARISH" and s["legs"][0]["option_right"] is None
    out = idea_detail.strategy_subject(_item("STOCK_IDEA", "EQUITY", None, symbol="INFY"))
    assert out["strategy"] is None and "side" in out["reason"]                 # unknown stays unknown, never a guess
    built = idea_detail.build(_item("OPTION_IDEA", "OPTION", "BUY", CE), "watch")
    assert built["idea"]["strategy"]["strategy"]["structure"] == "LONG_CALL"
