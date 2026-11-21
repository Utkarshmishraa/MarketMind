"""Zerodha Kite display names (user 5 Oct: show 'NIFTY 6th Oct'-style names; copy the Kite tradingsymbol)."""
from datetime import date

from shared.contracts.kite_names import (format_strike, kite_display_name, kite_expiry_label, ordinal,
                                         parse_tradingsymbol)
from shared.contracts.option_contract import Contract
from ideas.ideas.simulate import contract_payload

# the (underlying, expiry, strike, option_type, tradingsymbol, monthly) -> display cases live in ONE list shared with the web's
# Vitest (web/tests/fixtures/kite-name-cases.json, run by test_t4309_kite_name_parity.py): no copy here.


def test_a_date_object_is_an_expiry_as_an_iso_string_is():
    assert kite_display_name("NIFTY", date(2026, 10, 6), 22400, "CE", None, None) == "NIFTY 6th w OCT 22400 CE"
    assert kite_display_name("NIFTY", date(2026, 10, 27), 22400, "CE", "NIFTY26OCT22400CE", False) == "NIFTY OCT 22400 CE"


def test_ordinals():
    got = [ordinal(d) for d in (1, 2, 3, 4, 10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31)]
    assert got == ["1st", "2nd", "3rd", "4th", "10th", "11th", "12th", "13th", "14th", "20th", "21st", "22nd",
                   "23rd", "24th", "30th", "31st"]


def test_the_one_ordinal_reads_the_same_as_the_copies_it_replaced():
    """T-4120: the idea exposure line, the trades entry-count line and the past-the-stop line each had their own ordinal
    ('th' for 10..20, else by the last digit); every count up to 400 reads the same from the one function."""
    def old(n):
        return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"
    assert all(ordinal(n) == old(n) for n in range(0, 401))


def test_strike_format_and_expiry_label():
    assert [format_strike(s) for s in (22400.0, 22400, 22.5, 1067.50, 0.05)] == ["22400", "22400", "22.5",
                                                                               "1067.5", "0.05"]
    assert kite_expiry_label("2026-10-06") == "6th Oct" and kite_expiry_label(date(2026, 10, 22)) == "22nd Oct"
    assert kite_expiry_label(None) is None


def test_parse_tradingsymbol():
    assert parse_tradingsymbol("NFO:NIFTY26O0622400CE") == {
        "style": "WEEKLY", "underlying": "NIFTY", "year": 2026, "month": 10, "day": 6, "strike": 22400.0,
        "option_type": "CE"}
    assert parse_tradingsymbol("NIFTY26OCT22400CE")["style"] == "MONTHLY"
    assert parse_tradingsymbol("NIFTY26OCTFUT")["style"] == "FUTURE"
    assert parse_tradingsymbol("RELIANCE") is None and parse_tradingsymbol("NIFTY26XYZ22400CE") is None


def test_contract_label_and_payload_use_kite_names():
    weekly = Contract("NIFTY26O0622400CE", 1, "NIFTY", date(2026, 10, 6), 22400.0, "CE", 75)
    monthly = Contract("NIFTY26OCT22400PE", 2, "NIFTY", date(2026, 10, 27), 22400.0, "PE", 75)
    assert weekly.label == "NIFTY 6th w OCT 22400 CE" and monthly.label == "NIFTY OCT 22400 PE"
    payload = contract_payload(weekly)
    assert payload["display_name"] == payload["label"] == "NIFTY 6th w OCT 22400 CE"
    assert payload["tradingsymbol"] == "NIFTY26O0622400CE" and payload["exchange"] == "NFO"
