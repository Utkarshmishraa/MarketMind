"""T-4069: Trades names the owner's own legs by the one shared classifier (shared.contracts.structure_names), as the
research and the Strategy ideas do: a confirmed bull call spread and a suggested grouping read "bull call spread", an
iron condor of four legs "iron condor", a protective put "protective put"; partly matched legs stay apart with the
reason. Old behaviour: only a protective put / call was named (in the page's own script); everything else read as
"long call + short call". Fixed clock, mocked market-data, no orders."""
from __future__ import annotations

import httpx
import pytest

from trades import strategy_workbench as wb
from trades.tests.test_t3527_strategy_workbench import NOW, _Clock, _margin_transport, _pos, _store, book  # noqa: F401


def _read(book):
    return wb.Workbench(book, wb.KiteReads(transport=_margin_transport([]))).read(NOW)


def test_a_confirmed_bull_call_spread_and_a_suggested_iron_condor_are_named(book):
    _store(book.repo, _pos("lc", avg=100.0), _pos("sc", side="SELL", strike=25200, avg=40.0,
                                                  opened="2026-11-13T04:05:00+00:00"))
    book.confirm({"legs": [{"position_id": "lc", "role": "LONG_WING"}, {"position_id": "sc", "role": "SHORT_WING"}]}, NOW)
    _store(book.repo,
           _pos("p1", side="BUY", strike=24000, right="PE", opened="2026-11-13T03:00:00+00:00"),
           _pos("p2", side="SELL", strike=24500, right="PE", opened="2026-11-13T03:01:00+00:00"),
           _pos("c1", side="SELL", strike=25800, right="CE", opened="2026-11-13T03:02:00+00:00"),
           _pos("c2", side="BUY", strike=26300, right="CE", opened="2026-11-13T03:03:00+00:00"))
    body = _read(book)
    [spread] = body["strategies"]
    assert spread["recognised"]["id"] == "BULL_CALL_SPREAD" and spread["recognised"]["name"] == "bull call spread"
    assert spread["recognised"]["loss"] == "CAPPED"
    [condor] = [s for s in body["suggestions"] if len(s["legs"]) == 4]
    assert condor["recognised"]["id"] == "IRON_CONDOR" and condor["structure"].count("+") == 3


def test_single_legs_and_partly_matched_groups_stay_apart_with_the_reason(book):
    _store(book.repo, _pos("lone", side="SELL", right="PE", strike=24800, opened="2026-11-13T02:00:00+00:00"),
           _pos("fut", kind="FUTURE", qty=150, opened="2026-11-13T04:00:00+00:00"),
           _pos("put", side="BUY", right="PE", strike=24500, qty=75, opened="2026-11-13T04:02:00+00:00"))
    body = _read(book)
    names = {s["legs"][0]["tradingsymbol"]: s["recognised"] for s in body["single_legs"]}
    assert names["NIFTY26NOV24800PE"]["id"] == "SHORT_PUT" and names["NIFTY26NOV24800PE"]["loss"] == "NOT_CAPPED"
    half = [s for s in body["suggestions"] if len(s["legs"]) == 2]
    assert half and all(s["recognised"]["id"] is None and "part" in s["recognised"]["why"] for s in half)


def test_a_leg_that_cannot_be_read_is_said_never_guessed():
    out = wb.recognise([{"instrument_type": "OPTION", "transaction_side": "BUY", "quantity": 75}])
    assert out["id"] is None and out["why"]
