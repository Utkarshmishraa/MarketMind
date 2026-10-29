"""T-1340: intraday option exits detected late (live 22 Oct MAXHEALTH NOV 800 PE STOP_HIT on the 12:50 bar seen at
13:47:17, 8 min after a decisions restart; BHARTIARTL 63 min, INDHOTEL 53 min; every exit of 21 Oct the next morning).

Root cause: IdeasService._simulate_option_symbol read a contract's 5-minute premium bars from the in-memory cache
and fetched them only while the series was missing (OPTION_HISTORY_MISSING), so a cached series never grew and an exit
was seen only after a restart emptied the cache (regression since 757c1735, 5 Oct). The stop watch covered staged
families only and its degraded log line named no idea.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from orchestrator.ideas import service as service_module
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.pacing import PassTuning
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc
STOP_BAR = at_ist(SESSION, "11:00")   # the premium falls through the stop on this bar


def _fake_options(symbol, daily, five, sessions, contracts, option_bars, params, notes):
    """Stands in for simulate_options: S000 opens one INTRADAY_BREAKOUT idea on the 10:20 bar (NEW_IDEA at its 10:25
    close) and is stopped out on the first cached premium bar from 11:00 on. A contract without bars asks for them."""
    if symbol != "S000":
        return []
    contract = next(c for c in contracts if c.option_type == "CE" and c.strike == 100.0)
    bars = option_bars.get(contract.instrument_token)
    if not bars:
        notes.append(SimpleNamespace(code="OPTION_HISTORY_MISSING", detail=contract.tradingsymbol))
        return []
    entry_close = at_ist(SESSION, "10:25")
    idea = Idea("t1340-maxhealth", "OPTION", symbol, "BUY", "INTRADAY_BREAKOUT", "OPTION", 4.2, entry_close, 3.4,
                [4.8, 5.4], ["T-1340 test"], SESSION,
                contract={"tradingsymbol": contract.tradingsymbol, "instrument_token": contract.instrument_token,
                          "label": f"{symbol} 100 CE", "option_type": "CE", "expiry_display": "27 Oct",
                          "strike_display": "100", "lot_size": 100})
    idea.emit("NEW_IDEA", entry_close, 4.2, stop=3.4, targets=[4.8, 5.4], horizon="OPTION", reasons=["T-1340"],
              underlying_invalidation=99.0)
    hit = next((b for b in bars if b.ts >= STOP_BAR), None)
    if hit is not None:
        idea.status = "CLOSED"
        idea.emit("STOP_HIT", hit.ts + timedelta(minutes=5), 3.4, return_pct=-19.0, targets_hit=0)
    return [idea]


def test_t1340_stop_watch_cached_contract_series_is_topped_up_and_the_stop_is_seen(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=2, watch=1, scale=100.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(slow_budget_s=30.0, fast_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=False)
    service.ban_list = None
    monkeypatch.setattr(service_module, "simulate_options", _fake_options)
    contract_token = 100_000 + 1 * 100 + 100 // 5           # FakeWatchMarket: S000 26OCT 100 CE
    clock = {"now": at_ist(SESSION, "10:31").astimezone(UTC)}
    service.clock = lambda: clock["now"]

    async def two_passes():                                 # one event loop: the limiter's lock belongs to it
        await service.slow_pass(clock["now"])                # the contract series is cached up to the 10:25 bar
        assert service.store.idea("t1340-maxhealth")["status"] == "ACTIVE"
        kite.requests.clear()
        clock["now"] = at_ist(SESSION, "11:11").astimezone(UTC)
        await service.slow_pass(clock["now"])                # no restart, no cache clear
    asyncio.run(two_passes())
    record = service.store.idea("t1340-maxhealth")
    assert record["status"] == "CLOSED" and record["events"][-1]["type"] == "STOP_HIT"   # old code: still ACTIVE
    topped = [r for r in kite.requests if r[0] == contract_token and r[1] == "5m"]
    assert topped and all(r[2] >= at_ist(SESSION, "10:30") for r in topped)   # only the bars after the cached ones


def _quote(price: float, at: datetime, symbol: str) -> dict:
    return {"source": "KITE_WS_LIVE", "timestamp": at.isoformat(), "symbol": symbol, "leg": {"lastPrice": price}}


def test_t1340_stop_watch_covers_intraday_option_ideas_and_names_degraded_ones(caplog):
    service = service_module.IdeasService.__new__(service_module.IdeasService)
    service.tuning, service.state, service._stop_crossed = PassTuning(), {}, {}
    service._stop_watch_incidents = service_module.stop_watch_incidents()   # T-1834: made in __init__, which __new__ skips
    service._stop_watch_clean_since = None   # T-1990: made in __init__ too
    now = datetime(2026, 10, 22, 7, 20, tzinfo=UTC)
    crossed = {"idea_id": "INTRA1", "symbol": "MAXHEALTH", "status": "ACTIVE", "family": "INTRADAY_BREAKDOWN",
               "stop": 10.0, "contract": {"tradingsymbol": "MAXHEALTH26NOV800PE"}}
    missing = {"idea_id": "STAGED9", "symbol": "AAA", "status": "ACTIVE", "family": "STAGED_BREAKOUT", "stop": 5.0,
               "contract": {"tradingsymbol": "AAA26NOV100CE"}}

    async def quotes(contracts):
        return {"MAXHEALTH26NOV800PE": (_quote(9.5, now - timedelta(seconds=3), "MAXHEALTH26NOV800PE"), None)}
    service._option_quotes = quotes
    with caplog.at_level(logging.WARNING, logger=service_module._log.name):
        fast_lane = asyncio.run(service._stop_watch([crossed, missing], now))
    assert fast_lane == frozenset()                     # the fast (staged) lane is not asked to simulate it
    assert "INTRA1" in service._stop_crossed            # old code: intraday ideas were never watched
    assert any("unavailable_ids=STAGED9" in r.getMessage() for r in caplog.records)


def test_t1340_stop_watch_crossed_intraday_underlying_leads_the_option_lane(tmp_path, monkeypatch):
    service, _, names = build_service(tmp_path, symbols=4, watch=1, scale=100.0, monkeypatch=monkeypatch)
    service.ban_list = None
    tokens, contracts = asyncio.run(service.catalogue())
    active = {names[1], names[3]}
    order = asyncio.run(service._option_candidates(SESSION, tokens, contracts, active, {names[3]}))
    assert [s for s, _ in order][:2] == [names[3], names[1]]
