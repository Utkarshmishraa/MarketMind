"""T-3007 (5 Nov 2026 after-close copy, orchestrator idea_events + idea_late_entry log lines): 13 of 50 intraday option
NEW_IDEA entries came 6-61 minutes after their 5-minute bar (PHOENIXLTD bar 13:45 seen 14:45, PIDILITIND 13:50 -> 14:46,
AMBER 14:30 -> 14:46, CAMS 14:35 -> 14:46, DLF 12:35 -> 12:47), while the morning ones came 10-60 s after theirs. The
slow pass grew from 50-100 s in the morning to 160-180 s (budget 150 s) from 11:20 on, so its option lane no longer
reached every candidate in one pass, and seven late entries were saved together in the 14:45 pass.

Root cause: the lane orders its candidates by how near their price is to the prior-day level an intraday option signal
must close beyond (T-1312), and serves the ones AT / beyond it first (T-2029 fix 2). That price came only from the slow
pass's EQUITY quote screen, which quotes the equity watchlist. An F&O underlying outside the watchlist (16 of the 24 late
symbols checked, e.g. PIDILITIND, AMBER, CAMS) had no price, so even after its breakout it waited for the least recently
seen rotation of a budget-bound lane. The fast pass already reads one batch quote of every F&O underlying each minute;
the lane now falls back to that row (at most FAST_QUOTE_MAX_AGE_S old). Order only, no new Kite call; the signal is still
decided on closed bars. Fixture bars (fake_kite), fixed clock, no Kite, no network, no orders. Fails on the old code."""
from __future__ import annotations

import asyncio
from datetime import timezone

from ideas.ideas import service as service_module
from ideas.ideas.pacing import PassTuning
from ideas.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc


def _spy_lane(service) -> list[list[str]]:
    """The candidate order each option lane call of the slow pass received (the 'due' lane first, then the rest)."""
    calls: list[list[str]] = []
    real = service._option_lane

    async def spy(candidates, *args, **kwargs):
        calls.append([symbol for symbol, _ in candidates])
        return await real(candidates, *args, **kwargs)
    service._option_lane = spy
    return calls


def test_a_breakout_outside_the_equity_watchlist_is_served_first_in_the_option_lane(tmp_path, monkeypatch):
    service, kite, names = build_service(tmp_path, symbols=12, watch=2, scale=100.0, monkeypatch=monkeypatch)
    service.ban_list = None
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    breakout = names[9]                      # an F&O underlying NOT in the equity watchlist (names[:2])
    kite.prices = {breakout: 101.5}          # beyond the prior-day high (101.0); every other one at 100.0
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))   # the minute's batch quote
    assert breakout in service._screen_quotes                                     # the fast pass priced it
    calls = _spy_lane(service)
    asyncio.run(service.slow_pass(at_ist(SESSION, "11:01").astimezone(UTC)))
    assert breakout not in service._screen_prices        # the equity screen still quotes the watchlist only
    assert calls and calls[0] == [breakout]               # old: no 'due' lane at all (no price for it)
    view = service.state["timeliness"]["slow_option_lane"]
    assert view["first"] == 1


def test_a_stale_fast_quote_is_not_used_to_order_the_lane(tmp_path, monkeypatch):
    service, kite, names = build_service(tmp_path, symbols=6, watch=1, scale=100.0, monkeypatch=monkeypatch)
    service.ban_list = None
    tokens, contracts = asyncio.run(service.catalogue())
    service._screen_quotes = {names[4]: {"symbol": names[4], "last_price": 101.5}}
    due: set[str] = set()
    service._screen_quotes_at = service_module.clk.monotonic()
    asyncio.run(service._option_candidates(SESSION, tokens, contracts, set(), frozenset(), due))
    assert due == {names[4]}                              # fresh: at / beyond its level, served first
    due.clear()
    service._screen_quotes_at = service_module.clk.monotonic() - service_module.FAST_QUOTE_MAX_AGE_S - 1.0
    asyncio.run(service._option_candidates(SESSION, tokens, contracts, set(), frozenset(), due))
    assert due == set()                                   # too old to order on: the old least-recently-seen order
