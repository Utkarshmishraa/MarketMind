"""T-3874 (17 Nov 2026, Trades > Open, Account A): the protective NIFTY JAN 25000 PE (entry 483.60, price 290, P&L
-12,584) showed keep = {word 'locked', stop 501.90, locks +1,189.50, 'kept if it fills'}: a stop ABOVE its own price on a
long put, and a profit it cannot keep. The trailed rule stop 501.90 had been passed days ago.

* a hedge's protection leg shows no stop-keeps line of its own (the pair's stop on the future governs);
* any leg whose price is already through its stop in force (long or short) has no 'locked' line;
* a resting stop past the entry still says 'locked' with what it keeps (long and short).

Fixed SIMULATED rows, no clock. Old code: 'locked' with +1,189.50 for both the hedge leg and the passed stop."""
from __future__ import annotations

from trades import view_lines, view_parts

PUT = {"id": "p1", "tradingsymbol": "NIFTY27JAN25000PE", "side": "BUY", "quantity": 65, "lots": 1, "avg_price": 483.6,
       "ltp": 290.0, "pnl": -12584.0, "price": {"ltp": 290.0, "state": "live", "stale": False, "label": "live"},
       "levels": {"stop": 424.85, "current_stop": 501.9, "trailing_stop": 501.9},
       "risk_now": {"stop": 501.9, "stop_source": "MIA_RULE", "risk_at_stop": -941.11, "gross_at_stop": 1189.5},
       "hedge": {"group": "hedge:NIFTY:LONG", "role": "PROTECTION", "label": "NIFTY protective put"},
       "verdict": {"action": "HOLD", "stop": 24810.0, "reason": "HEDGE_LEG", "headline": "Protection for NIFTY JAN FUT"}}


def test_the_protection_leg_has_no_keep_line():
    row = view_parts.open_row(PUT)
    assert row["word"] == "protection" and row["stop"] == 24810.0 and row["stop_of"] == "pair"
    assert row["keep"] is None                                    # old: locked 501.90, +1,189.50


def test_a_stop_the_price_is_through_keeps_nothing():
    alone = {k: v for k, v in PUT.items() if k != "hedge"}
    assert view_lines.keep(alone) is None                        # old: {'word': 'locked', 'locks': 1189.5, ...}
    short = {**alone, "side": "SELL", "quantity": -65, "avg_price": 300.0, "ltp": 320.0, "risk_now": {"stop": 290.0}}
    assert view_lines.keep(short) is None                        # a short above its stop is through it too


def test_a_resting_stop_past_the_entry_still_locks():
    long_ = {"side": "BUY", "quantity": 65, "avg_price": 100.0, "ltp": 130.0, "risk_now": {"stop": 110.0}}
    assert view_lines.keep(long_) == {"word": "locked", "stop": 110.0, "locks": 650.0,
                                      "help": "The stop in force is past your entry: this is kept if it fills."}
    short = {"side": "SELL", "quantity": -65, "avg_price": 100.0, "ltp": 80.0, "risk_now": {"stop": 90.0}}
    assert view_lines.keep(short)["locks"] == 650.0
