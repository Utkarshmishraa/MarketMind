"""T-3458 (live 13 Nov 2026: 6 of the 7 decision moments of the 09:xx hour were older than the 60 s limit). All six
were the Desk's QUOTE_STALE check at 09:15:12 IST on the owner's open legs (NIFTY 25300 / 25500 CE, the JAN 25000 PE
and futures), data 543 s old: the 09:06 sync quote, i.e. the previous session's price, judged 12 s after the F&O
continuous open as if the market had been open for 9 minutes. Fixed clock, simulated rows; no Kite."""
from __future__ import annotations

from datetime import datetime, timedelta

from ideas.alerts import facts
from ideas.ideas import monitor_positions
from shared.session import IST

CFG = {"quote_stale_seconds": 60}
APPROACH = {"approach": {"stop_fraction": 0.25, "target_fraction": 0.15, "min_denominator_pct": 0.03,
                         "clear_margin": 0.0}}
OPEN = datetime(2026, 11, 13, 9, 15, tzinfo=IST)


def _state(at: datetime, age: float) -> dict:
    return monitor_positions._quote_state({"kind": "OPTION"}, age, CFG, at, {})


def test_a_pre_open_quote_in_the_opens_first_minute_is_awaiting_the_open_not_stale(monkeypatch):
    monkeypatch.setattr(monitor_positions, "_market_open", lambda n, k: True)
    first = _state(OPEN + timedelta(seconds=12), 543.1)       # old code: STALE -> QUOTE_STALE alert at 09:15:12
    assert first == {"quote_stale": True, "quote_state": monitor_positions.AWAITING_OPEN}   # never trusted, not alarmed
    # still no newer quote once the session has been open past the limit: STALE as before
    assert _state(OPEN + timedelta(seconds=75), 606.0) == {"quote_stale": True, "quote_state": "STALE"}
    # a quote taken after the open that is already too old cannot happen inside the first minute; a fresh one is FRESH
    assert _state(OPEN + timedelta(seconds=12), 3.0) == {"quote_stale": False, "quote_state": "FRESH"}


def test_the_desk_check_raises_no_stale_alarm_while_awaiting_the_open():
    row = {"position_id": "p1", "tradingsymbol": "NIFTY26N1725300CE", "quote_stale": True, "quote_age_seconds": 543.1,
           "ltp": 80.0, "avg_price": 100.0, "side": "BUY", "kind": "OPTION"}
    at = OPEN + timedelta(seconds=12)
    assert [f.kind for f in facts.derived([{**row, "quote_state": monitor_positions.AWAITING_OPEN}], at, APPROACH)] == []
    assert [f.kind for f in facts.derived([{**row, "quote_state": "STALE"}], at, APPROACH)] == ["QUOTE_STALE"]
