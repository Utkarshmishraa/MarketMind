"""T-3584 (owner 14 Nov 2026: Kite's own numbers instead of our sums): the Today's M2M tile (T-3582) prefers Kite's own
m2m, the sum of the account's ``net`` rows from the last Kite positions read, labelled from Kite; the fills-worked
figure is the labelled fallback; a gap of more than a rupee is passed for the tile's help; unknown is None with a reason,
never 0. Kite Connect v3 portfolio (https://kite.trade/docs/connect/v3/portfolio/, retrieved 2026-11-14): m2m = "Mark
to market returns (computed based on the last close and the last traded price)".

Fails on the old code: totals() took no Kite read and ``m2m_source`` / ``kite_m2m`` did not exist. Pure; no Kite."""
from __future__ import annotations

import pytest

from shared.contracts import kite_session
from trades import view_parts

ROLES = (kite_session.KiteAccount("primary", "Owner", "book"), kite_session.KiteAccount("second", "Mother", "tracked"))


@pytest.fixture(autouse=True)
def roles(monkeypatch):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)


def _body(ours: float | None) -> dict:
    return {"day": {"date": "2026-11-13", "view": {"session": "2026-11-13", "words": "Today", "is_today": True},
                    "day_net": {"value": 100.0, "charges": 5.0, "m2m": {"gross": ours},
                                "tracked": [{"account": "second", "value": 1.0, "m2m": {"gross": 7.0}}]}},
            "items": []}


def _read(net: list[dict], **body) -> dict:
    return {"body": {"net": net, "as_of": "2026-11-13T05:00:00+00:00", "book_current": True,
                     "book_session": "2026-11-13", "accounts_read": ["primary", "second"], **body},
            "at": "2026-11-13T05:00:01+00:00", "error": None}


NET = [{"tradingsymbol": "SIMA", "m2m": 400.25}, {"tradingsymbol": "SIMB", "quantity": 0, "m2m": -50.0},
       {"tradingsymbol": "SIMC", "m2m": 12.0, "account_id": "second"}]


def test_kite_m2m_is_preferred_and_labelled_from_kite():
    today = view_parts.totals(_body(350.25), [], "primary", _read(NET))["today"]
    assert today["m2m"] == 350.25 and today["m2m_source"] == "kite"          # 400.25 - 50: the book's rows only
    assert today["m2m_difference"] is None                                     # equal: no gap said
    other = view_parts.totals(_body(350.25), [], "second", _read(NET))["today"]
    assert other["m2m"] == 12.0 and other["m2m_source"] == "kite"             # the tracked account's own row


def test_a_gap_above_a_rupee_is_passed_for_the_help():
    today = view_parts.totals(_body(300.0), [], "primary", _read(NET))["today"]
    assert today["m2m"] == 350.25 and today["m2m_worked_out"] == 300.0 and today["m2m_difference"] == 50.25
    near = view_parts.totals(_body(349.5), [], "primary", _read(NET))["today"]
    assert near["m2m_difference"] is None                                      # rupee rounding only


@pytest.mark.parametrize("read", [
    None,
    _read([{"tradingsymbol": "SIMA"}]),                                         # a row without m2m
    _read(NET, book_current=False),                                             # Kite's book of an earlier session
    _read(NET, book_session="2026-11-12"),
    _read(NET, accounts_read=["second"]),                                       # this account not read
    {**_read(NET), "error": "timeout"},                                         # the latest read failed
])
def test_unknown_kite_m2m_falls_back_to_ours_labelled(read):
    today = view_parts.totals(_body(320.0), [], "primary", read)["today"]
    assert today["m2m"] == 320.0 and today["m2m_source"] == "fills" and today["m2m_kite_reason"]


def test_neither_known_is_none_with_a_reason_never_zero():
    today = view_parts.totals(_body(None), [], "primary", _read([{"tradingsymbol": "SIMA"}]))["today"]
    assert today["m2m"] is None and today["m2m_source"] is None and today["m2m_reason"]


def test_a_flat_kite_row_is_a_real_zero():
    today = view_parts.totals(_body(None), [], "primary", _read([{"tradingsymbol": "SIMA", "m2m": 0.0}]))["today"]
    assert today["m2m"] == 0.0 and today["m2m_source"] == "kite"
