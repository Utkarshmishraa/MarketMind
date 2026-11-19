"""T-4069 step A: every researched template builds the structure its name says, from one listed chain (the chooser both the
research and the Strategy ideas call), and is proposed with finite figures. Fixed clock, fixture NIFTY chain, SIMULATED."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from ideas.ideas.strategy_ideas import live, propose as pp
from shared.contracts import strategy_math as sm
from shared.contracts import structure_names as sn
from shared.contracts.option_contract import Contract
from shared.contracts.strike_rules import choose_legs

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 17, 10, 0, tzinfo=IST)
EXPIRY = date(2026, 11, 26)
SPOT, LOT, VOL, RATE = 24000.0, 75, 0.13, 0.065
TEMPLATES = live.load_templates()
CHAIN = [Contract(f"NIFTY26NOV{k}{t}", i, "NIFTY", EXPIRY, float(k), t, LOT, 0.05, "NFO")
         for i, (k, t) in enumerate(((k, t) for k in range(22000, 26001, 50) for t in ("CE", "PE")), 1)]


def _book(c: Contract) -> pp.Book:
    years = (datetime.combine(c.expiry, datetime.min.time(), IST) + timedelta(hours=15, minutes=30) - NOW).total_seconds() / (365 * 86400)
    mid = max(sm.bsm_price(SPOT, c.strike, years, VOL, RATE, 0.0, c.option_type), 1.0)
    return pp.Book(round(mid - 0.5, 2), round(mid + 0.5, 2), NOW - timedelta(seconds=2))


BOOKS = {c.tradingsymbol: _book(c) for c in CHAIN}
NEW = ["LONG_STRANGLE", "IRON_BUTTERFLY", "REVERSE_IRON_CONDOR", "LONG_CALL_BUTTERFLY", "SHORT_CALL_BUTTERFLY",
       "LONG_PUT_BUTTERFLY", "LONG_CALL_CONDOR", "SHORT_CALL_CONDOR", "CALL_BACK_SPREAD", "PUT_BACK_SPREAD", "STRIP", "STRAP"]


def test_the_six_researched_templates_and_the_twelve_new_ones_are_all_configured():
    assert set(TEMPLATES) == {"BULL_CALL_DEBIT", "BEAR_PUT_DEBIT", "BULL_PUT_CREDIT", "BEAR_CALL_CREDIT", "LONG_STRADDLE",
                              "IRON_CONDOR", *NEW}


@pytest.mark.parametrize("name", sorted(TEMPLATES))
def test_each_template_builds_the_structure_it_is_named_for(name):
    template = TEMPLATES[name]
    picked, why = choose_legs(template, CHAIN, "NIFTY", NOW.date(), NOW, SPOT, VOL, RATE, 4)
    assert picked is not None, why
    legs = [{"instrument_type": "OPTION", "transaction_side": spec["side"], "option_right": c.option_type,
             "strike": c.strike, "quantity": spec["lots"] * c.lot_size, "lot_size": c.lot_size, "expiry": c.expiry.isoformat()}
            for spec, c in zip(template["legs"], picked)]
    assert sn.classify(legs)["id"] == sn.structure_of_template(name)
    idea = pp.propose(name, template, underlying="NIFTY", spot=SPOT, contracts=CHAIN, books=BOOKS, now=NOW, rate=RATE,
                      min_days=4, lots=1, stale_after=60.0, iv=VOL, exit_cfg={})
    assert idea["state"] == "PROPOSED", idea
    assert isinstance(idea["max_loss"], (int, float)) and idea["max_loss"] > 0       # every one is a limited-risk loss
    assert sn.STRUCTURES[sn.structure_of_template(name)][2] == sn.CAPPED


def test_an_uncapped_profit_is_said_as_unlimited_and_a_put_back_spread_is_bounded_by_zero():
    got = {}
    for name in ("CALL_BACK_SPREAD", "STRAP", "STRIP", "PUT_BACK_SPREAD"):
        idea = pp.propose(name, TEMPLATES[name], underlying="NIFTY", spot=SPOT, contracts=CHAIN, books=BOOKS, now=NOW,
                          rate=RATE, min_days=4, lots=1, stale_after=60.0, iv=VOL, exit_cfg={})
        got[name] = idea["max_profit"]
    assert [got[n] for n in ("CALL_BACK_SPREAD", "STRAP", "STRIP")] == [sm.UNLIMITED] * 3
    assert isinstance(got["PUT_BACK_SPREAD"], float)      # a fall stops at zero: the profit is large but bounded
