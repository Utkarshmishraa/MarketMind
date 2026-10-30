"""T-252 / WS-C timeliness: the live idea passes on a fake Kite (orchestrator/tests/fake_kite.py).

Baseline measured with this harness on the pre-change code (235 symbols, 40 watchlist, 0.7 s Kite round trip, 2/s
limiter): ONE pass = 511 sequential history requests (15m 40, 5m 235, 1m 236), about 568 s of Kite time, then a 300 s
sleep (production adds the option series, so ~14 minutes). These tests pin the new behaviour.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta, timezone

import pytest

from orchestrator import clock as clk
from orchestrator.ideas.pacing import PassTuning
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service, lifecycle_only

UTC = timezone.utc


def tuned(service, **overrides):
    values = dict(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    values.update(overrides)
    service.tuning = PassTuning(**values)


def test_a_fast_pass_fetches_only_what_can_have_triggered(tmp_path, monkeypatch):
    service, kite, names = build_service(tmp_path, symbols=235, watch=40, scale=100.0, monkeypatch=monkeypatch)
    kite.breakout, kite.prices = {1, 2, 3}, {"S000": 101.5, "S001": 101.5, "S002": 101.5}
    tuned(service)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    one_minute = [r for r in kite.requests if r[1] == "1m"]
    state = service.state["timeliness"]
    # NIFTY + the 3 hot symbols (+ their option contracts); the other 232 are screened out by ONE batch quote
    assert kite.quote_requests == 1
    assert state["fast_universe"] == 236 and state["fast_hot"] == 4 and state["fast_checked"] == 4
    assert len([r for r in one_minute if r[0] < 100_000 or r[0] == 256265]) == 4
    assert kite.count < 20   # was 236 one-minute requests (+ 235 five-minute, 40 fifteen-minute) every pass


def test_a_second_pass_in_the_same_minute_asks_kite_for_nothing(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=30, watch=5, scale=100.0, monkeypatch=monkeypatch)
    kite.breakout, kite.prices = {1}, {"S000": 101.5}
    tuned(service)
    now = at_ist(SESSION, "11:00").astimezone(UTC)
    asyncio.run(service.fast_pass(now))
    before = kite.count
    asyncio.run(service.fast_pass(now + timedelta(seconds=15)))   # no new bar can have closed yet
    assert kite.count == before


def test_the_next_pass_asks_only_for_bars_after_the_last_cached_one(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=30, watch=5, scale=100.0, monkeypatch=monkeypatch)
    kite.breakout, kite.prices = {1}, {"S000": 101.5}
    tuned(service)

    async def two():
        await service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC))
        mark = kite.count
        await service.fast_pass(at_ist(SESSION, "11:03").astimezone(UTC))
        return mark
    mark = asyncio.run(two())
    later = kite.requests[mark:]
    assert later and all(r[2] >= at_ist(SESSION, "10:58") for r in later)   # not from 09:15 again


class SteppingClock(clk.ManualClock):
    """T-1541: a fixed clock that moves only by the waits the code under test asks for (a limiter sleep advances it by
    exactly that much), so grant spacing is decided by the limiter alone and never by gate load."""

    async def sleep(self, seconds: float) -> None:
        self.advance(max(0.0, seconds))
        await asyncio.sleep(0)


def test_the_limiter_stays_authoritative_under_concurrency(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=60, watch=10, scale=100.0, monkeypatch=monkeypatch)
    tuned(service, concurrency=6, quote_screen=False)
    grants = record_grants(service.limiter)
    pass_at = at_ist(SESSION, "11:00").astimezone(UTC)
    with clk.use(SteppingClock(pass_at)):
        asyncio.run(service.fast_pass(pass_at))
    assert kite.count > 20 and kite.peak_in_flight > 1          # round trips really overlap
    assert kite.peak_in_flight <= 6                              # bounded
    assert len(grants) >= kite.count                             # every Kite request went through the limiter
    # T-994: spacing is measured where the limiter grants, not where the fake Kite stamps the request: under gate
    # load one granted task can resume late, shrinking the stamp gap to the next (0.4475 / 0.4307 seen) although the
    # limiter released them a full interval apart. T-1541: the grants are read on the injected clock (above), not the
    # wall clock, so a paused process can no longer move them.
    gaps = [(b - a) * kite.scale for a, b in zip(grants, grants[1:])]
    assert min(gaps) >= 0.5 - 1e-6                               # never faster than 2 requests / second


def record_grants(limiter):
    """The grant time the limiter itself decided for each request (its ``now`` at the grant = next_at - interval).
    T-994 RECURRING (18 Oct, 0.307 s seen): reading the clock again after the grant, even in the same task step, lets
    the operating system pause the process between the limiter's decision and the read (a few ms under gate load,
    which this 100x-scaled test turns into tenths of a second); the decision itself is what Kite sees."""
    grants, original = [], limiter.wait

    async def wait(*args, **kwargs):
        await original(*args, **kwargs)
        grants.append(limiter.next_at - limiter.interval)
    limiter.wait = wait
    return grants


def test_grant_spacing_holds_even_when_a_granted_request_resumes_late():
    # the old measure (stamp gaps at Kite) failed this although the limiter was right
    from orchestrator.ideas.pacing import RateLimiter
    limiter = RateLimiter(200.0)                                 # 5 ms interval
    grants = record_grants(limiter)
    kite_stamps = []
    clock = SteppingClock(at_ist(SESSION, "11:00"))

    async def run():
        second_sent = asyncio.Event()

        async def request(i):
            await limiter.wait()
            if i == 0:
                await second_sent.wait()                         # the first granted task resumes late: after the next
            kite_stamps.append(clock.monotonic())
            if i == 1:
                second_sent.set()
        await asyncio.gather(*(request(i) for i in range(4)))
    with clk.use(clock):
        asyncio.run(run())
    stamps = sorted(kite_stamps)
    assert min(b - a for a, b in zip(stamps, stamps[1:])) < 0.005 / 2   # a stamp gap shrinks...
    assert min(b - a for a, b in zip(grants, grants[1:])) >= 0.005 - 1e-6   # ...the grants never do


def test_a_pass_stops_starting_symbols_at_its_budget_and_armed_ideas_go_first(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=120, watch=10, scale=100.0, monkeypatch=monkeypatch)
    tuned(service, fast_budget_s=0.8, concurrency=2, quote_screen=False)    # 80 production seconds
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    state = service.state["timeliness"]
    assert state["fast_skipped"] > 0 and state["fast_checked"] < 121
    first = [r for r in kite.requests if r[1] == "1m"][:1]
    assert first and first[0][0] == 256265            # NIFTY 50 is always first


def test_one_failing_symbol_never_stops_the_pass_but_a_rejected_token_does(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=20, watch=5, scale=100.0, monkeypatch=monkeypatch)
    tuned(service, quote_screen=False)
    kite.fail_tokens = {5}
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert service.state["timeliness"]["fast_checked"] == 20     # 21 targets, one failed

    other, kite2, _ = build_service(tmp_path / "b", symbols=5, watch=2, scale=100.0, monkeypatch=monkeypatch)
    tuned(other, quote_screen=False)

    async def rejected(**kwargs):
        raise PermissionError("Kite access token rejected (HTTP 403)")
    monkeypatch.setattr("orchestrator.candles.fetch_zerodha_candles", rejected)
    with pytest.raises(PermissionError):
        asyncio.run(other.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))


def test_an_entry_trigger_is_recorded_within_the_latency_target(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=40, watch=8, scale=200.0, monkeypatch=monkeypatch)
    lifecycle_only(monkeypatch)   # entry timing alone: the T-1006 loss filters have their own test
    kite.breakout, kite.prices = {1}, {"S000": 101.5}
    tuned(service, latency_target_s=90.0)
    clock = {"now": at_ist(SESSION, "10:50")}
    service.clock = lambda: clock["now"].astimezone(UTC)

    async def day():
        moment = at_ist(SESSION, "10:50")
        while moment < at_ist(SESSION, "11:45"):
            clock["now"] = moment + timedelta(seconds=15)      # a pass 15 s after each minute boundary
            await service.fast_pass(clock["now"])
            moment += timedelta(minutes=1)
    asyncio.run(day())
    view = service.state["timeliness"]
    assert view["events"] >= 2, view                            # IDEA and ACTIVATED of the breakout symbol
    assert view["max_seconds"] <= 90 and view["within_target_pct"] == 100.0
    events = service.store.ideas(events="full")
    stamped = [e for i in events for e in i["events"] if e["type"] in ("IDEA", "ACTIVATED")]
    assert stamped and all(e["bar_time"] and e["detected_at"] for e in stamped)
    for e in stamped:                                           # both timestamps recorded, so latency is measurable
        lag = (__import__("datetime").datetime.fromisoformat(e["detected_at"])
               - __import__("datetime").datetime.fromisoformat(e["bar_time"])).total_seconds()
        assert 0 <= lag <= 90


def test_the_slow_families_run_in_their_own_pass_and_share_the_limiter(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=30, watch=10, scale=100.0, monkeypatch=monkeypatch)
    tuned(service)
    asyncio.run(service.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert {r[1] for r in kite.requests} <= {"15m", "5m"}        # no 1-minute staged series in the slow pass
    assert service.limiter.granted == kite.count


def test_a_cold_symbol_becomes_hot_when_the_quote_screen_sees_it_near_the_level(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=30, watch=5, scale=100.0, monkeypatch=monkeypatch)
    tuned(service)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    assert service.state["timeliness"]["fast_hot"] == 1             # only NIFTY: every price is mid-range
    kite.prices = {"S007": 100.9}                                    # within 0.25 ATR of the previous-day high (101)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:02").astimezone(UTC)))
    assert service.state["timeliness"]["fast_hot"] == 2
    assert any(r[0] == 8 and r[1] == "1m" for r in kite.requests)    # S007 has token 8


def test_an_unavailable_quote_makes_every_symbol_hot_within_the_budget(tmp_path, monkeypatch):
    service, kite, _ = build_service(tmp_path, symbols=30, watch=5, scale=100.0, monkeypatch=monkeypatch)
    tuned(service)

    async def broken(*args, **kwargs):
        return []
    monkeypatch.setattr("orchestrator.ideas.service.fetch_zerodha_batch_quotes", broken)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    state = service.state["timeliness"]
    assert state["fast_screened"] is False and state["fast_hot"] == 31 and state["fast_checked"] == 31


def test_a_partial_pass_cannot_hand_out_a_notification_slot_twice(tmp_path, monkeypatch):
    """The budget is decided over the whole day: ideas stored by earlier passes count even when this pass only
    re-simulated one symbol."""
    from orchestrator.ideas.lifecycle import Idea
    from orchestrator.tests.test_idea_lifecycle_t252 import CONTRACT, IDEA, WATCH, at
    from orchestrator.tests.test_monitor_links import simulated_eligible_evidence
    simulated_eligible_evidence(monkeypatch)
    service, _, _ = build_service(tmp_path, symbols=3, watch=1, monkeypatch=monkeypatch)

    def staged(idea_id, symbol, hm):
        idea = Idea(idea_id=idea_id, kind="OPTION", symbol=symbol, side="BUY", family="STAGED_BREAKOUT",
                    horizon="OPTION", entry=5.1, entry_at=at(hm), stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["t"],
                    opened_session=SESSION, contract=dict(CONTRACT, underlying=symbol), status="PENDING")
        idea.emit("IDEA", at(hm), 5.1, stop=4.2, targets=[6.0, 6.5, 7.2], reasons=["t"], condition="above")
        return idea
    params = service.params()
    params["notifications"]["staged_ideas_per_session"] = 1
    params["notifications"]["fno_count_limits"] = True   # the old count limits (user 8 Oct: off in config)
    now = at("11:00").astimezone(UTC)
    first, second = staged("a1", "AAA", "10:06"), staged("b1", "BBB", "10:36")
    asyncio.run(service._commit([], [first], now, params, {}, None))
    asyncio.run(service._commit([], [second], now, params, {}, None))     # this pass only knows BBB
    stored = {i["idea_id"]: i for i in service.store.ideas(events="full")}
    assert stored["a1"]["silent_events"] == [] and len(stored["b1"]["silent_events"]) == 1
    with service.store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM notification_inbox WHERE category='OPTION_IDEA'").fetchone()[0] == 1


def test_t2007_each_fast_pass_logs_its_stage_timings_and_the_screen_lane_wait(tmp_path, monkeypatch, caplog):
    """T-2007 (29 Oct): every late staged entry was a FIRST sight (screen lane), never an armed one, and the
    in-memory timeliness block was gone after the restart. Each fast pass now logs one line with the armed / screen
    lane sizes, the screen lane's longest wait and the no-liquid-strike count. The old code logged nothing."""
    import logging
    service, kite, names = build_service(tmp_path, symbols=30, watch=5, scale=100.0, monkeypatch=monkeypatch)
    kite.breakout = {1}
    kite.prices = {"S000": 101.5, **{n: 100.6 for n in names[10:20]}}     # S000 beyond; ten near the level
    tuned(service)
    with caplog.at_level(logging.INFO, logger="orchestrator.ideas.service"):
        asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
        # the screen symbols were last checked two minutes ago (a lane that did not reach them for two passes)
        service._staged_seen = {symbol: seen - 120.0 for symbol, seen in service._staged_seen.items()}
        asyncio.run(service.fast_pass(at_ist(SESSION, "11:01").astimezone(UTC)))
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("idea_fast_pass ")]
    assert len(lines) == 2, lines
    view = service.state["timeliness"]
    assert view["fast_screen"] == 10 and f"screen_skipped={view['fast_screen_skipped']} " in lines[-1]
    assert view["screen_oldest_wait_s"] >= 120.0
    assert f"screen={view['fast_screen']} " in lines[-1] and "screen_oldest_wait_s=" in lines[-1]
    assert f"armed={view['fast_armed']} " in lines[-1] and "no_liquid_strike=" in lines[-1]


def test_t2402_the_pass_reports_its_option_bar_demand_against_the_history_budget(tmp_path, monkeypatch):
    """T-2402 (live 30 Oct: 63 s passes on a 60 s cycle, 85 of 157 hot symbols skipped): the overrun is arithmetic,
    option series needed per pass vs the Kite history reads one cycle allows (the limiter's rate). The old code showed
    neither, so a slow pass could not be told from a budget-bound one."""
    service, kite, names = build_service(tmp_path, symbols=30, watch=5, scale=100.0, monkeypatch=monkeypatch)
    kite.breakout = {1}
    kite.prices = {"S000": 101.5, **{n: 100.6 for n in names[10:20]}}
    tuned(service)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    view = service.state["timeliness"]
    assert view["history_reads_per_cycle"] == round(60.0 / service.limiter.interval)
    assert isinstance(view["fast_option_series"], int) and view["fast_option_series"] >= 1
