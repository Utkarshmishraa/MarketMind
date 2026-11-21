"""Zerodha Kite display names (user 5 Oct: show 'NIFTY 6th Oct'-style names; copy the Kite tradingsymbol)."""
from datetime import date

import pytest

from shared.contracts.kite_names import (format_strike, kite_display_name, kite_expiry_label, ordinal,
                                         parse_tradingsymbol)
from shared.contracts.option_contract import Contract
from ideas.ideas.simulate import contract_payload

# (underlying, expiry, strike, option_type, tradingsymbol, monthly) -> display. The server's copy is checked against
# these same cases in broker/tests/test_broker_positions.py.
CASES = [
    (("NIFTY", date(2026, 10, 6), 22400.0, "CE", "NIFTY26O0622400CE", None), "NIFTY 6th w OCT 22400 CE"),
    (("NIFTY", date(2026, 10, 27), 22400.0, "PE", "NIFTY26OCT22400PE", None), "NIFTY OCT 22400 PE"),
    (("NIFTY", "2026-10-01", 25000, "CE", "NIFTY26O0125000CE", None), "NIFTY 1st w OCT 25000 CE"),
    (("NIFTY", "2026-01-02", 25000, "CE", "NIFTY2610225000CE", None), "NIFTY 2nd w JAN 25000 CE"),
    (("SENSEX", "2026-09-03", 81000, "PE", "SENSEX2690381000PE", None), "SENSEX 3rd w SEP 81000 PE"),
    (("NIFTY", "2026-11-11", 24000, "CE", "NIFTY26N1124000CE", None), "NIFTY 11th w NOV 24000 CE"),
    (("NIFTY", "2026-11-12", 24000, "CE", "NIFTY26N1224000CE", None), "NIFTY 12th w NOV 24000 CE"),
    (("NIFTY", "2026-11-13", 24000, "CE", "NIFTY26N1324000CE", None), "NIFTY 13th w NOV 24000 CE"),
    (("NIFTY", "2026-12-21", 24000, "PE", "NIFTY26D2124000PE", None), "NIFTY 21st w DEC 24000 PE"),
    (("NIFTY", "2026-12-22", 24000, "PE", "NIFTY26D2224000PE", None), "NIFTY 22nd w DEC 24000 PE"),
    (("NIFTY", "2026-12-23", 24000, "PE", "NIFTY26D2324000PE", None), "NIFTY 23rd w DEC 24000 PE"),
    (("NIFTY", "2026-12-31", 24000, "PE", "NIFTY26D3124000PE", None), "NIFTY 31st w DEC 24000 PE"),
    (("NIFTY", "2026-10-14", 24000, "CE", "NIFTY26O1424000CE", None), "NIFTY 14th w OCT 24000 CE"),
    # strike formats
    (("APLAPOLLO", "2026-10-27", 2140.0, "PE", "APLAPOLLO26OCT2140PE", None), "APLAPOLLO OCT 2140 PE"),
    (("IDEA", "2026-10-27", 7.5, "CE", "IDEA26OCT7.5CE", None), "IDEA OCT 7.5 CE"),
    (("HDFCBANK", "2026-10-27", 1067.50, "CE", None, True), "HDFCBANK OCT 1067.5 CE"),
    (("M&M", "2026-10-27", 3200.0, "CE", "M&M26OCT3200CE", None), "M&M OCT 3200 CE"),
    # weekly/monthly without a tradingsymbol
    (("NIFTY", date(2026, 10, 6), 22400, "CE", None, None), "NIFTY 6th w OCT 22400 CE"),
    (("NIFTY", date(2026, 10, 27), 22400, "CE", None, True), "NIFTY OCT 22400 CE"),
    (("NIFTY", date(2026, 10, 27), 22400, "CE", None, False), "NIFTY 27th w OCT 22400 CE"),
    # the tradingsymbol pattern beats the monthly flag
    (("NIFTY", date(2026, 10, 27), 22400, "CE", "NIFTY26OCT22400CE", False), "NIFTY OCT 22400 CE"),
    # only a tradingsymbol known (unresolved instrument)
    ((None, None, None, None, "NIFTY26O0622400CE", None), "NIFTY 6th w OCT 22400 CE"),
    ((None, None, None, None, "BANKNIFTY26OCT52000PE", None), "BANKNIFTY OCT 52000 PE"),
    # futures and equity
    (("NIFTY", "2026-10-27", None, "FUT", "NIFTY26OCTFUT", None), "NIFTY OCT FUT"),
    ((None, None, None, None, "RELIANCE26NOVFUT", None), "RELIANCE NOV FUT"),
    (("RELIANCE", None, None, None, "RELIANCE", None), "RELIANCE"),
    (("INFY", None, None, "EQ", "INFY", None), "INFY"),
]


@pytest.mark.parametrize("args,expected", CASES)
def test_kite_display_name(args, expected):
    assert kite_display_name(*args) == expected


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
