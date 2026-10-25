"""T-1887 (live 25 Oct: carried intraday option ideas were followed only 1-2 sessions, then ended TRACKING_ENDED with no
exit seen): the slow option lane reads a carried idea's underlying and held contract from the idea's OWN opening window
(the 7-day series its opening pass derived it from) and re-simulates every session since, in a second run whose only
output is that idea. The standard run (its own 7-day series) is unchanged, so no other idea or signal moves."""
from __future__ import annotations

import asyncio
from datetime import date, timezone
from types import SimpleNamespace

from orchestrator.ideas import service as service_module
from orchestrator.tests.fake_kite import SESSION, at_ist
from orchestrator.tests.test_t1429_warm_restart import _service

UTC = timezone.utc
OPENED = date(2026, 9, 29)   # a Tuesday 5 sessions before SESSION (Tue 6 Oct; 2 Oct an NSE holiday)


def test_t1887_carry_starts_names_only_old_tracked_intraday_option_ideas():
    standard = service_module.five_minute_start(SESSION)
    rows = [{"idea_id": "old", "symbol": "S000", "family": "INTRADAY_BREAKOUT", "opened_session": OPENED.isoformat()},
            {"idea_id": "fresh", "symbol": "S001", "family": "INTRADAY_BREAKOUT", "opened_session": SESSION.isoformat()},
            {"idea_id": "equity", "symbol": "S002", "family": "BREAKOUT", "opened_session": OPENED.isoformat()},
            {"idea_id": "too-old", "symbol": "S003", "family": "INTRADAY_BREAKDOWN", "opened_session": "2026-08-03"}]
    carry = service_module.carry_starts(rows, SESSION, service_module.market_schedule.load(), standard)
    assert carry == {"S000": (service_module.five_minute_start(OPENED), OPENED, frozenset({"old"}))}


def test_t1887_the_lane_reads_a_carried_symbol_from_its_opening_window_and_keeps_only_that_idea(tmp_path, monkeypatch):
    service, kite, names = _service(tmp_path, monkeypatch)
    standard = service_module.five_minute_start(SESSION)
    early = service_module.five_minute_start(OPENED)
    symbol = names[0]
    calls: list[tuple] = []
    phase = {"lane": True}

    def fake(sym, daily, five, sessions, contracts, option_bars, params, notes):
        calls.append((min(b.ts for b in five), list(sessions)))
        mk = lambda i, d: SimpleNamespace(idea_id=i, opened_session=d)   # noqa: E731
        if phase["lane"]:
            return []             # the lane part checks the requests only (nothing to save)
        if len(calls) % 2 == 1:   # the standard run
            return [mk("today", SESSION)]
        return [mk("carried", OPENED), mk("other-old", OPENED), mk("today", SESSION)]
    monkeypatch.setattr(service_module, "simulate_options", fake)
    carry = {symbol: (early, OPENED, frozenset({"carried"}))}

    async def run():
        tokens, contracts = await service.catalogue()
        now = at_ist(SESSION, "11:00").astimezone(UTC)
        _, done, _ = await service._option_lane([(symbol, [])], tokens, contracts, standard, now, 1e12, {}, {}, None,
                                                carry)
        phase["lane"] = False
        ideas = await service._simulate_option_symbol(symbol, [], tokens, contracts, standard, now, 1e12, {}, None,
                                                      carry[symbol])
        return tokens, done, ideas
    tokens, done, ideas = asyncio.run(run())
    assert done == [True]
    asked = [(token, start) for token, interval, start, _ in kite.requests if interval == "5m"]
    # old code: the underlying was asked from the standard start only, so the opening session was never re-derived
    assert (tokens[symbol], early) in asked
    extra = [r for r in asked if r[1] < standard]
    assert len(extra) == 1   # one extra history read for the carried symbol (later passes extend it incrementally)
    standard_run, carried_run = calls[-2], calls[-1]
    assert standard_run[0] >= standard                       # the standard run sees exactly its own window
    assert carried_run[0] < standard and carried_run[1][0] >= OPENED and carried_run[1][-1] == SESSION
    assert [i.idea_id for i in ideas] == ["today", "carried"]   # nothing new from the old sessions


def test_t1887_no_carried_idea_means_one_run_as_before(tmp_path, monkeypatch):
    service, kite, names = _service(tmp_path, monkeypatch)
    runs = []
    monkeypatch.setattr(service_module, "simulate_options", lambda *a: runs.append(a) or [])

    async def run():
        tokens, contracts = await service.catalogue()
        now = at_ist(SESSION, "11:00").astimezone(UTC)
        await service._option_lane([(names[0], [])], tokens, contracts, service_module.five_minute_start(SESSION),
                                   now, 1e12, {}, {})
    asyncio.run(run())
    assert len(runs) == 1
    assert all(start >= service_module.five_minute_start(SESSION) for _, _, start, _ in kite.requests)
