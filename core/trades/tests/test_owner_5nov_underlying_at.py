"""Owner 5 Nov 2026 (03:15): "the value of NIFTY at which each target will be hit in the same Targets & stop table".
Each open option leg gains `underlying_at`: its own underlying's level at which the premium reaches each level of the
table, by inverting the Black-Scholes price in the spot (shared.contracts.option_facts) at the expected-open inputs
(live or last underlying price, entry IV). Fixed clock; fails on the old code (no spot_for_price, no underlying_at)."""
from __future__ import annotations

from datetime import datetime

import pytest

from shared.contracts import option_facts
from trades import at_open
from trades.personal_trades import IST

NOW = datetime(2026, 11, 5, 3, 30, tzinfo=IST)
RATE = option_facts.load_config()["model"]["risk_free_rate"]


def leg(**kw):
    base = {"id": "n1", "status": "OPEN", "kind": "OPTION", "side": "BUY", "quantity": 65, "underlying": "NIFTY",
            "strike": 23450.0, "option_type": "CE", "expiry": "2026-11-23", "avg_price": 519.6, "ltp": 621.75,
            "underlying_ltp": None,
            "levels": {"stop": 436.1, "targets": [576.65, 627.9, 681.15], "current_stop": 594.3, "trailing_stop": 594.3},
            "level_sources": {"in_force": {"stop": 594.3, "source": "MIA_RULE"}}}
    return {**base, **kw}


def test_spot_for_price_inverts_bs_price_for_calls_and_puts():
    years = option_facts.years_between(NOW, datetime(2026, 11, 23).date(), index=True)
    for side in ("CE", "PE"):
        price = option_facts.bs_price(23700.0, 23450.0, years, 0.1442, RATE, side)
        assert option_facts.spot_for_price(price, 23450.0, years, 0.1442, RATE, side) == pytest.approx(23700.0, abs=0.01)
    assert option_facts.spot_for_price(0.0, 23450.0, years, 0.1442, RATE, "CE") is None
    assert option_facts.spot_for_price(100.0, 23450.0, 0.0, 0.1442, RATE, "CE") is None


def test_each_level_of_the_table_gets_its_underlying_level():
    item = leg()
    spots = {"NIFTY": {"price": 23960.6, "source": "NIFTY last-session close 2026-11-04 (market-data)"}}
    at_open.attach_underlying_at([item], NOW, {"n1": 0.1442}, spots)
    out = item["underlying_at"]
    assert out["name"] == "NIFTY" and out["label"] == "model estimate"
    assert out["inputs"]["spot"] == 23960.6
    by = {r["premium"]: r["underlying"] for r in out["levels"]}
    assert set(by) == {436.1, 519.6, 576.65, 594.3, 621.75, 627.9, 681.15}
    # owner 5 Nov 03:40 (live: Now read 23,888 against the 23,960.60 close): the ladder is anchored on the leg's own
    # last price, so the Now row is the underlying now; the IV is the one implied there, not the entry IV
    assert by[621.75] == pytest.approx(23960.6, abs=0.5)
    iv = out["inputs"]["iv"]
    assert iv != 0.1442 and out["inputs"]["iv_source"] == "IV from last option price"
    levels = [by[p] for p in sorted(by)]
    assert levels == sorted(levels)                              # a call: a higher premium needs a higher NIFTY
    years = option_facts.years_between(NOW, datetime(2026, 11, 23).date(), index=True)
    for premium, spot in by.items():
        # within 10 paise: the spot is rounded to 2 decimals and the solver stops at its bisection tolerance
        assert option_facts.bs_price(spot, 23450.0, years, iv, RATE, "CE") == pytest.approx(premium, abs=0.1)


def test_a_bank_index_or_stock_leg_uses_its_own_underlying_and_unknowns_say_why():
    bank = leg(id="b1", underlying="BANKNIFTY", strike=55700.0, ltp=900.0, avg_price=850.0, underlying_ltp=55600.0,
               levels={"stop": 700.0, "targets": [1000.0]}, level_sources={})
    none = leg(id="x1")
    at_open.attach_underlying_at([bank, none], NOW, {"b1": 0.14}, {"NIFTY": {"reason": "previous session is loading"}})
    assert bank["underlying_at"]["name"] == "BANKNIFTY" and len(bank["underlying_at"]["levels"]) == 4
    assert none["underlying_at"] == {"name": "NIFTY", "label": "model estimate",
                                     "unavailable": "previous session is loading"}
