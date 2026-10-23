"""T-568 (parent T-523): equity idea entries within 90 s of the 15-minute trigger bar's CLOSE.

Live 9 Oct 2026 (orchestrator.sqlite3, read only): 12 equity NEW_IDEA, p50 459 s / p90 1,055 s from the close; every
entry was stamped ~150 s after its slow pass started (the pass budget), because
1. the slow pass committed equity ideas only after the WHOLE equity sweep (432 watchlist symbols, one 15m request
   each at the 2/s history limiter, yielding to the fast lane: more than the 150 s budget), so even a symbol
   fetched first was saved at the budget end, and a symbol not reached waited 5+ minutes for the next pass;
2. every watchlist symbol was fetched ahead of the option sweep, including the ones that cannot enter on the bar
   that just closed (price far from every trigger, or every setup already opened today);
3. a slow pass that overran a bar close skipped that close for a whole interval.
Kite limits (https://kite.trade/docs/connect/v3/exceptions/, read 10 Oct 2026): historical 3 req/s, quote 1 req/s;
/quote takes up to 500 instruments (https://kite.trade/docs/connect/v3/market-quotes/, read 10 Oct 2026). Nothing
here changes a rate: the history limiter (2/s) and the shared kite_limiter bucket (T-413) are untouched.

The end-to-end test runs the real worker (fast + slow loop) on the discrete-event clock of the T-267 tests: Kite
round trips (0.7 s), the 2/s limiter, the publish delay and every pause cost production seconds; CPU and SQLite none.
"""
from __future__ import annotations

import asyncio
import statistics
from dataclasses import replace
from datetime import timedelta, timezone

from orchestrator import clock as clk
from orchestrator.ideas import service as service_module
from orchestrator.ideas.equity import EquitySetup
from orchestrator.ideas.service import PassTuning, equity_shortfall, equity_triggered
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service
from orchestrator.tests.test_ideas_latency_t267 import VirtualLoop

UTC = timezone.utc


# ── the work order: what can enter now goes first, what cannot goes last ────────────────────────────────────────

def test_a_setup_already_opened_today_no_longer_counts_as_triggered():
    levels = {"A": [("BUY", 100.0, 2.0, "BREAKOUT")], "B": [("BUY", 100.0, 2.0, "BREAKOUT"), ("SELL", 90.0, 2.0, "PULLBACK")],
              "C": [("BUY", 100.0, 2.0)]}
    prices = {"A": 101.0, "B": 101.0, "C": 101.0}
    opened = {"A": {("BUY", "BREAKOUT")}, "B": {("BUY", "BREAKOUT")}, "C": {("BUY", "BREAKOUT")}}
    assert equity_triggered(levels, prices, 0.25) == {"A", "B", "C"}
    # A: its only setup is opened; B: the SELL trigger is 5.5 ATR away; C: no family known, never skipped
    assert equity_triggered(levels, prices, 0.25, opened) == {"C"}
    assert equity_shortfall(levels, prices, opened) == {"B": 5.5, "C": -0.5}


def _screen_service(tmp_path, monkeypatch, levels, prices, quote_ok=True):
    service, kite, names = build_service(tmp_path, symbols=8, watch=8, scale=100.0, monkeypatch=monkeypatch)
    service._equity_triggers = dict(levels)

    async def quotes(client, api_base, key, access, symbols):
        if not quote_ok:
            raise RuntimeError("quote down")
        return [{"symbol": s.split(":", 1)[1], "last_price": prices[s.split(":", 1)[1]]}
                for s in symbols if s.split(":", 1)[1] in prices]
    monkeypatch.setattr(service_module, "fetch_zerodha_batch_quotes", quotes)
    return service


def test_quiet_means_provably_no_entry_now_and_unknown_is_never_quiet(tmp_path, monkeypatch):
    levels = {"NEAR": [("BUY", 100.4, 2.0, "BREAKOUT")], "FAR": [("BUY", 103.0, 2.0, "BREAKOUT")],
              "NONE": [], "NOQUOTE": [("BUY", 100.0, 2.0, "BREAKOUT")], "UNSURE": None}
    prices = {"NEAR": 100.0, "FAR": 100.0, "NONE": 100.0, "UNSURE": 100.0}
    service = _screen_service(tmp_path, monkeypatch, levels, prices)
    triggered, quiet = asyncio.run(service._equity_triggered(SESSION, sorted(levels), {}))
    assert list(triggered) == ["NEAR"] and abs(triggered["NEAR"] - 0.2) < 1e-9
    assert quiet == {"FAR", "NONE"}          # NOQUOTE (no price) and UNSURE (setups undecided) stay in the urgent lane
    service = _screen_service(tmp_path / "down", monkeypatch, levels, prices, quote_ok=False)
    assert asyncio.run(service._equity_triggered(SESSION, sorted(levels), {})) == ({}, set())   # old order exactly


def test_an_undecidable_setup_list_is_unknown_not_empty(tmp_path, monkeypatch):
    service, _, names = build_service(tmp_path, symbols=4, watch=4, scale=100.0, monkeypatch=monkeypatch)
    monkeypatch.setattr(service.store, "daily_bars", lambda symbol: (_ for _ in ()).throw(OSError("busy")))
    assert service._equity_setup_levels(names[0], SESSION) is None


# ── the slow loop never skips a close it overran ────────────────────────────────────────────────────────────────

def test_a_slow_pass_that_overran_a_bar_close_starts_again_at_once(tmp_path, monkeypatch):
    service, _, _ = build_service(tmp_path, symbols=4, watch=4, scale=1.0, monkeypatch=monkeypatch)
    loop = VirtualLoop()
    t0 = at_ist(SESSION, "10:14").astimezone(UTC)
    service.clock = lambda: t0 + timedelta(seconds=loop.time())
    service.tuning = PassTuning()
    starts = []

    async def slow_pass(now=None):
        starts.append(service.clock())
        await asyncio.sleep(80.0 if len(starts) == 1 else 30.0)   # the first pass runs past the 10:15 close
    monkeypatch.setattr(service, "slow_pass", slow_pass)

    async def main():
        task = asyncio.ensure_future(service._slow_loop())
        await asyncio.sleep(400)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(main())
    finally:
        asyncio.set_event_loop(None)
        loop.close()
    ist = [s.astimezone(at_ist(SESSION, "10:00").tzinfo).strftime("%H:%M:%S") for s in starts]
    # old: 10:14:00, then 10:20:05 (the 10:15 bar's pass skipped for five minutes)
    assert ist[:3] == ["10:14:00", "10:15:20", "10:20:05"], ist


# ── end to end: the real worker on the discrete-event clock ──────────────────────────────────────────────────────

WATCH, FNO, TRIGGERS = 432, 246, 30      # live 9 Oct: 432 watchlist symbols + 246 option candidates = 678


def _bar_close_value(index: int) -> float:
    return 100.0 + 0.18 * index           # fake_kite: a breakout token's 15m bar ``index`` closes here (0.012 / minute)


def run_session(tmp_path, monkeypatch, start: str, minutes: float):
    service, kite, names = build_service(tmp_path, symbols=WATCH, watch=WATCH, scale=1.0, latency_s=0.7,
                                         monkeypatch=monkeypatch)
    fno = set(names[:FNO])
    service.watch_market.rows = [r for r in service.watch_market.rows
                                 if r["exchange"] == "NSE" or r["underlying"] in fno]
    loop = VirtualLoop()
    t0 = at_ist(SESSION, start).astimezone(UTC)
    clock = lambda: t0 + timedelta(seconds=loop.time())  # noqa: E731
    service.clock = clock
    service.limiter = service_module.RateLimiter(2.0)           # IDEAS_KITE_HISTORY_RPS default, unscaled
    service.quote_limiter = service_module.RateLimiter(1.0)
    service.tuning = PassTuning()                               # production defaults
    service.last_completed_session = lambda now=None: SESSION - timedelta(days=1)
    monkeypatch.setattr(clk, "monotonic", loop.time)   # T-1388: the engine reads time only through the clock seam

    async def inline(func, /, *args, **kwargs):
        return func(*args, **kwargs)
    monkeypatch.setattr(asyncio, "to_thread", inline)
    kite.clock, kite.publish_delay_s, kite.stamp_clock = clock, 3.0, loop.time

    # equity setups: TRIGGERS non-F&O symbols cross their trigger on bars 1..6 (five per bar, closes 09:45-11:00); 60 sit 0.2 ATR under
    # a trigger all session (always "triggered", never enter); every other watchlist symbol is 1.5 ATR away
    crossers = {names[300 + k]: 1 + k // 5 for k in range(TRIGGERS)}
    near = set(names[100:160])
    trigger_of = {s: round((_bar_close_value(j) - 0.05) / 1.001, 2) for s, j in crossers.items()}
    trigger_of.update({s: 100.4 for s in near})
    tokens = {r["symbol"]: r["instrument_token"] for r in service.watch_market.rows if r["exchange"] == "NSE"}
    kite.breakout = {tokens[s] for s in crossers} | set(range(1, 21))   # + 20 armed staged underlyings (fast lane)
    kite.prices = {n: 100.8 for n in names[20:120]}                      # 100 hot screen symbols (fast lane)

    def fake_setups(ctx, params):
        trigger = trigger_of.get(ctx.symbol, 103.0)
        return [EquitySetup(ctx.symbol, "BUY", "PULLBACK", ctx.session, trigger, 0.5, 50.0, ("T-568 test",),
                            replace(ctx, avg_volume20=None))]
    monkeypatch.setattr(service_module, "find_setups", fake_setups)
    monkeypatch.setattr("orchestrator.ideas.simulate.find_setups", fake_setups)

    async def quotes(client, api_base, key, access, symbols):        # live price on the virtual clock
        kite.quote_requests += 1
        await asyncio.sleep(kite.latency)
        minute = (clock() - at_ist(SESSION, "09:15").astimezone(UTC)).total_seconds() / 60
        rows = []
        for item in symbols:
            name = item.split(":", 1)[-1]
            price = kite.price_at(tokens[name], max(0.0, minute), True) if name in crossers \
                else kite.prices.get(name, 100.0)
            rows.append({"symbol": name, "last_price": price, "status": "VALID"})
        return rows
    monkeypatch.setattr(service_module, "fetch_zerodha_batch_quotes", quotes)

    async def main():
        task = asyncio.ensure_future(service.worker())
        await asyncio.sleep(minutes * 60)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(main())
    finally:
        asyncio.set_event_loop(None)
        loop.close()
    equity = [x for x in service._latencies if x.get("kind") == "EQUITY" and x["type"] == "NEW_IDEA"]
    return service, kite, crossers, equity


def test_equity_entries_are_recorded_within_90_s_of_the_15m_close_end_to_end(tmp_path, monkeypatch):
    """432 watchlist symbols + 246 option candidates (live 9 Oct), the fast lane busy with 20 armed and 100 hot
    underlyings. Measured on this harness: before T-568 every equity entry ~150 s+ after its close (p50 ~189 s);
    after: p50 / p90 well inside 90 s."""
    service, kite, crossers, equity = run_session(tmp_path, monkeypatch, "09:14", 111)
    assert {x["symbol"] for x in equity} == set(crossers), sorted(set(crossers) - {x["symbol"] for x in equity})
    seconds = sorted(x["seconds"] for x in equity)
    print("T-568 equity latencies", seconds, "history requests", kite.count, "quotes", kite.quote_requests)
    p50, p90 = statistics.median(seconds), seconds[int(0.9 * (len(seconds) - 1))]
    assert p50 <= 90.0 and p90 <= 90.0, (p50, p90, seconds)
    assert seconds[0] >= 3.0                                     # never before Kite could have published the bar
    kinds = service.state["timeliness"]["by_kind"]
    assert kinds["EQUITY"]["events"] >= len(crossers) and kinds["EQUITY"]["p90_seconds"] <= 90.0
    assert service.state["timeliness"]["slow_equity_quiet"] > 0  # the quiet lane is really used
    stamps = sorted(kite.stamps)                                 # the history limiter is never exceeded: any three
    assert min(b - a for a, b in zip(stamps, stamps[2:])) >= 1.0 - 1e-6   # requests span a full second at 2/s
    assert kite.peak_in_flight <= 2 * service.tuning.concurrency          # overlap of round trips only
