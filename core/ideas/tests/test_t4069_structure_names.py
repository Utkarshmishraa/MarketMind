"""T-4069 (owner 17 Nov 2026): one name for every standard option structure, read from the legs taken together
(shared.contracts.structure_names), and the payoff figures of the new limited-risk structures against hand-worked cases.
Fixed numbers, no clock, no network. Information only: no order."""
from __future__ import annotations

import pytest

from shared.contracts import strategy_math as sm
from shared.contracts import structure_names as sn
from datetime import date

NEAR, FAR = "2026-11-26", "2026-12-31"
LOT = 75


def L(side, right, strike, lots=1, expiry=NEAR, kind="OPTION", qty=None):
    return {"instrument_type": kind, "transaction_side": side, "option_right": right, "strike": strike,
            "quantity": qty if qty is not None else lots * LOT, "lot_size": LOT, "expiry": expiry}


def base(side, qty=LOT, kind="FUTURE"):
    return {"instrument_type": kind, "transaction_side": side, "quantity": qty, "lot_size": LOT, "expiry": NEAR}


B, S = "BUY", "SELL"
CASES = [   # structure id, the legs
    ("LONG_CALL", [L(B, "CE", 25000)]), ("SHORT_CALL", [L(S, "CE", 25000)]),
    ("LONG_PUT", [L(B, "PE", 25000)]), ("SHORT_PUT", [L(S, "PE", 25000)]),
    ("BULL_CALL_SPREAD", [L(B, "CE", 25000), L(S, "CE", 25200)]),
    ("BEAR_CALL_SPREAD", [L(S, "CE", 25000), L(B, "CE", 25200)]),
    ("BEAR_PUT_SPREAD", [L(B, "PE", 25000), L(S, "PE", 24800)]),
    ("BULL_PUT_SPREAD", [L(S, "PE", 25000), L(B, "PE", 24800)]),
    ("LONG_STRADDLE", [L(B, "CE", 25000), L(B, "PE", 25000)]),
    ("SHORT_STRADDLE", [L(S, "CE", 25000), L(S, "PE", 25000)]),
    ("LONG_STRANGLE", [L(B, "CE", 25200), L(B, "PE", 24800)]),
    ("SHORT_STRANGLE", [L(S, "CE", 25200), L(S, "PE", 24800)]),
    ("LONG_CALL_BUTTERFLY", [L(B, "CE", 24800), L(S, "CE", 24900, 2), L(B, "CE", 25000)]),
    ("SHORT_CALL_BUTTERFLY", [L(S, "CE", 24800), L(B, "CE", 24900, 2), L(S, "CE", 25000)]),
    ("LONG_PUT_BUTTERFLY", [L(B, "PE", 24800), L(S, "PE", 24900, 2), L(B, "PE", 25000)]),
    ("SHORT_PUT_BUTTERFLY", [L(S, "PE", 24800), L(B, "PE", 24900, 2), L(S, "PE", 25000)]),
    ("BROKEN_WING_BUTTERFLY", [L(B, "CE", 24800), L(S, "CE", 24900, 2), L(B, "CE", 25100)]),
    ("LONG_CALL_CONDOR", [L(B, "CE", 24700), L(S, "CE", 24800), L(S, "CE", 24900), L(B, "CE", 25000)]),
    ("SHORT_CALL_CONDOR", [L(S, "CE", 24700), L(B, "CE", 24800), L(B, "CE", 24900), L(S, "CE", 25000)]),
    ("LONG_PUT_CONDOR", [L(B, "PE", 24700), L(S, "PE", 24800), L(S, "PE", 24900), L(B, "PE", 25000)]),
    ("SHORT_PUT_CONDOR", [L(S, "PE", 24700), L(B, "PE", 24800), L(B, "PE", 24900), L(S, "PE", 25000)]),
    ("IRON_CONDOR", [L(B, "PE", 24700), L(S, "PE", 24800), L(S, "CE", 25200), L(B, "CE", 25300)]),
    ("REVERSE_IRON_CONDOR", [L(S, "PE", 24700), L(B, "PE", 24800), L(B, "CE", 25200), L(S, "CE", 25300)]),
    ("IRON_BUTTERFLY", [L(B, "PE", 24800), L(S, "PE", 25000), L(S, "CE", 25000), L(B, "CE", 25200)]),
    ("REVERSE_IRON_BUTTERFLY", [L(S, "PE", 24800), L(B, "PE", 25000), L(B, "CE", 25000), L(S, "CE", 25200)]),
    ("CALL_BACK_SPREAD", [L(S, "CE", 25000), L(B, "CE", 25200, 2)]),
    ("CALL_RATIO_SPREAD", [L(B, "CE", 25000), L(S, "CE", 25200, 2)]),
    ("PUT_BACK_SPREAD", [L(S, "PE", 25000), L(B, "PE", 24800, 2)]),
    ("PUT_RATIO_SPREAD", [L(B, "PE", 25000), L(S, "PE", 24800, 2)]),
    ("STRIP", [L(B, "CE", 25000), L(B, "PE", 25000, 2)]),
    ("STRAP", [L(B, "CE", 25000, 2), L(B, "PE", 25000)]),
    ("SYNTHETIC_LONG_FUTURE", [L(B, "CE", 25000), L(S, "PE", 25000)]),
    ("SYNTHETIC_SHORT_FUTURE", [L(S, "CE", 25000), L(B, "PE", 25000)]),
    ("LONG_COMBO", [L(S, "PE", 24800), L(B, "CE", 25200)]),
    ("SHORT_COMBO", [L(B, "PE", 24800), L(S, "CE", 25200)]),
    ("LONG_CALENDAR", [L(S, "CE", 25000), L(B, "CE", 25000, expiry=FAR)]),
    ("SHORT_CALENDAR", [L(B, "CE", 25000), L(S, "CE", 25000, expiry=FAR)]),
    ("LONG_DIAGONAL", [L(S, "CE", 25200), L(B, "CE", 25000, expiry=FAR)]),
    ("SHORT_DIAGONAL", [L(B, "CE", 25200), L(S, "CE", 25000, expiry=FAR)]),
    ("COVERED_CALL", [base(B), L(S, "CE", 25200)]),
    ("COVERED_PUT", [base(S), L(S, "PE", 24800)]),
    ("PROTECTIVE_PUT", [base(B), L(B, "PE", 24800)]),
    ("PROTECTIVE_CALL", [base(S), L(B, "CE", 25200)]),
    ("COLLAR", [base(B), L(B, "PE", 24800), L(S, "CE", 25200)]),
    ("COVERED_CALL", [base(B, 75, "EQUITY"), L(S, "CE", 25200)]),
]


@pytest.mark.parametrize("structure, legs", CASES, ids=[f"{i}-{c[0]}" for i, c in enumerate(CASES)])
def test_each_standard_structure_is_named_from_its_legs_taken_together(structure, legs):
    got = sn.classify(legs)
    assert got["id"] == structure, got
    assert got["name"] == sn.STRUCTURES[structure][0] and got["loss"] in (sn.CAPPED, sn.NOT_CAPPED)
    assert sn.classify(list(reversed(legs)))["id"] == structure     # the order the legs arrive in never matters


def test_every_catalogue_structure_is_covered_by_a_case():
    assert {c[0] for c in CASES} == set(sn.STRUCTURES)


def test_partly_matched_or_odd_legs_get_no_name_and_say_why():
    """Never a near guess: the legs stay apart (as trades.hedges leaves a partly covered hedge)."""
    over = sn.classify([base(B, 75), L(B, "PE", 24800, 2)])
    assert over["id"] == "PROTECTIVE_PUT"                                                      # over-cover is protection
    short = sn.classify([base(B, 150), L(B, "PE", 24800)])                                      # half covered
    assert short["id"] is None and "part" in short["why"]
    under = sn.classify([base(B, 150), L(S, "CE", 25200)])                                      # half a covered call
    assert under["id"] is None and "base" in under["why"]
    assert sn.classify([L(B, "CE", 25000), L(B, "CE", 25200)])["id"] is None                   # two bought calls
    assert sn.classify([L(B, "CE", 25000), L(S, "PE", 24800, 2)])["id"] is None               # unequal call and put
    assert sn.classify([L(B, "CE", 25000), L(S, "CE", 25000)])["id"] is None                   # cancels out: no open leg
    assert sn.classify([L(B, "PE", 25200), L(B, "CE", 24800)])["id"] is None                  # a bought put above the call
    assert sn.classify([base(B)])["id"] is None
    assert sn.classify([{"instrument_type": "OPTION", "transaction_side": "BUY", "quantity": 75}])["id"] is None


def test_a_bought_and_a_sold_lot_of_one_contract_cancel_before_naming():
    legs = [L(B, "CE", 25000, 2), L(S, "CE", 25000, 1), L(S, "CE", 25200)]
    assert sn.classify(legs)["id"] == "BULL_CALL_SPREAD"


def test_a_researched_template_carries_its_structure_id():
    assert sn.structure_of_template("BULL_CALL_DEBIT") == "BULL_CALL_SPREAD"
    assert sn.structure_of_template("IRON_CONDOR") == "IRON_CONDOR" and sn.name_of("IRON_BUTTERFLY") == "iron butterfly"
    assert sn.name_of(None) == "multi-leg setup"


def test_the_plain_sentence_says_what_it_earns_and_loses_on():
    s = sn.earns_loses("IRON_CONDOR", underlying="NIFTY", expiry="2026-11-25", breakevens=[25100, 25700])
    assert s == "Earns if NIFTY stays between 25,100 and 25,700 until 25 Nov; loses outside them."
    s = sn.earns_loses("LONG_STRANGLE", underlying="NIFTY", expiry="2026-11-25", breakevens=[24685, 25315])
    assert "below 24,685 or above 25,315" in s and "not capped" not in s
    s = sn.earns_loses("SHORT_STRANGLE", underlying="NIFTY", expiry="2026-11-25", breakevens=[24000, 26000])
    assert s.endswith("The loss is not capped.")                           # unlimited loss said in words
    assert "rises above 25,410" in sn.earns_loses("CALL_BACK_SPREAD", underlying="NIFTY", expiry="2026-11-25", breakevens=[25410])
    assert "stand-in" not in sn.earns_loses("COLLAR", underlying="NIFTY", expiry="2026-11-25", breakevens=[])


# ── payoff figures of the limited-risk structures against hand-worked cases ────────────────────────────────────────
EXP = date(2026, 11, 26)


def leg(side, kind, strike, price, lots=1):
    return sm.Leg(kind, side, price, LOT, lots, float(strike), EXP)


def test_long_strangle_figures():
    pay = sm.payoff([leg(B, "CE", 25200, 55), leg(B, "PE", 24800, 60)])        # debit 115 a unit
    assert pay["net"] == "DEBIT" and pay["max_loss"] == 115 * LOT and pay["max_profit"] == sm.UNLIMITED
    assert pay["breakevens"] == [24685.0, 25315.0]


def test_iron_butterfly_figures():
    pay = sm.payoff([leg(S, "CE", 25000, 120), leg(S, "PE", 25000, 110), leg(B, "CE", 25200, 30), leg(B, "PE", 24800, 25)])
    assert pay["net"] == "CREDIT" and pay["max_profit"] == 175 * LOT and pay["max_loss"] == 25 * LOT
    assert pay["breakevens"] == [24825.0, 25175.0]


def test_long_call_butterfly_figures():
    pay = sm.payoff([leg(B, "CE", 24800, 350), leg(S, "CE", 24900, 280, 2), leg(B, "CE", 25000, 220)])   # debit 10 a unit
    assert pay["max_loss"] == 10 * LOT and pay["max_profit"] == 90 * LOT and pay["breakevens"] == [24810.0, 24990.0]


def test_reverse_iron_condor_figures():
    pay = sm.payoff([leg(B, "PE", 24900, 70), leg(S, "PE", 24700, 25), leg(B, "CE", 25100, 65), leg(S, "CE", 25300, 22)])
    assert pay["net"] == "DEBIT" and pay["max_loss"] == 88 * LOT and pay["max_profit"] == 112 * LOT
    assert pay["breakevens"] == [24812.0, 25188.0]


def test_call_back_spread_figures():
    pay = sm.payoff([leg(S, "CE", 25000, 150), leg(B, "CE", 25200, 80, 2)])
    assert pay["max_loss"] == 15750.0 and pay["max_profit"] == sm.UNLIMITED and pay["breakevens"] == [25410.0]


def test_strip_and_strap_figures():
    strip = sm.payoff([leg(B, "CE", 25000, 120), leg(B, "PE", 25000, 110, 2)])
    assert strip["max_loss"] == 25500.0 and strip["breakevens"] == [24830.0, 25340.0] and strip["max_profit"] == sm.UNLIMITED
    strap = sm.payoff([leg(B, "CE", 25000, 120, 2), leg(B, "PE", 25000, 110)])
    assert strap["max_loss"] == 26250.0 and strap["breakevens"] == [24650.0, 25175.0]
