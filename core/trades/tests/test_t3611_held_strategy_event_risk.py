"""T-3611 step 6: each held multi-leg strategy of the workbench read carries its event risk (shared.contracts.event_risk)
from ONE ideas event read (GET /api/ideas/event-risk) for all stored strategies: their underlyings, the last leg expiry
and the earliest entry. A failed read says the event context unavailable, never "no event"; nothing is blocked.

Fails on the old code: the Workbench took no event reader and no strategy had ``event_risk``. Every value is SIMULATED;
fixed clock, no network (market-data is a MockTransport, the event read a fake), no orders."""
from __future__ import annotations

from datetime import date, datetime

import httpx

from shared.contracts import event_risk as er
from trades import strategy_workbench as wb
from trades.tests.test_t3527_strategy_workbench import NOW, _bull_call, _margin_transport, book  # noqa: F401

NIFTY_INPUTS = {"state": "OK", "unread": [], "history": {"IN_RBI_MPC": {"n": 0}}, "happened": [],
                "news": {"state": "OK", "events": [
                    {"title": "RBI press release on liquidity", "official": True,
                     "first_seen_at": "2026-11-13T04:30:00+00:00"}]},
                "scheduled": [{"date": "2026-11-20", "time": None, "kind": "RBI_POLICY", "release": "IN_RBI_MPC",
                               "key": "IN_RBI_MPC", "label": "RBI MPC policy decision (SIMULATED)"}]}


def test_each_held_strategy_carries_its_event_risk(book):  # noqa: F811
    made = _bull_call(book)
    asked = []

    def events(symbols, until, since, now):
        asked.append((symbols, until, since, now))
        return {"contract": er.CONTRACT, "symbols": {"NIFTY": NIFTY_INPUTS}}
    body = wb.Workbench(book, wb.KiteReads(transport=_margin_transport([])), events=events).read(NOW)
    assert asked == [(["NIFTY"], date(2026, 11, 24), datetime.fromisoformat("2026-11-13T04:00:00+00:00"), NOW)]
    [spread] = body["strategies"]
    assert spread["strategy_id"] == made["strategy_id"]
    risk = spread["math"]["event_risk"]
    assert risk["state"] == "ok" and risk["information_only"] is True
    [rbi] = risk["scheduled"]
    assert rbi["scenario"]["up"] is not None and rbi["scenario"]["down"] is not None
    assert rbi["line"].startswith("RBI MPC policy decision 20 Nov: a 1.5% gap = ") and rbi["line"].endswith("(house size)")
    assert [b["line"] for b in risk["breaking"]] == ["Official: RBI press release on liquidity (seen 13 Nov 10:00)"]
    assert all("event_risk" not in s["math"] for s in body["single_legs"])   # one-leg rows: not a multi-leg strategy


def test_a_failed_event_read_is_said_unavailable(book):  # noqa: F811
    _bull_call(book)

    def down(symbols, until, since, now):
        return {"contract": er.CONTRACT, "symbols": {}, "reason": "the event read could not be reached (ConnectError)"}
    [spread] = wb.Workbench(book, wb.KiteReads(transport=_margin_transport([])), events=down).read(NOW)["strategies"]
    risk = spread["math"]["event_risk"]
    assert risk["state"] == "unavailable" and risk["lines"] == [] and "could not be reached" in risk["reason"]
    assert spread["math"]["payoff"]["state"] == "ok"                      # the rest of the strategy is unchanged


def test_the_ideas_event_read_failure_is_never_reused(monkeypatch):
    calls = []

    def get(url, params, timeout):
        calls.append(params)
        raise httpx.ConnectError("down")
    monkeypatch.setattr(wb.httpx, "get", get)
    wb._EVENT_CACHE.clear()
    for _ in range(2):
        body = wb.ideas_event_risk(["NIFTY"], date(2026, 11, 24), NOW, NOW)
        assert body["symbols"] == {} and "ConnectError" in body["reason"]
    assert len(calls) == 2 and calls[0]["since"] == NOW.isoformat()
