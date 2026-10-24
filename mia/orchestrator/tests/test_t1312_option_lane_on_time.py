"""T-1312: intraday option ideas on time (from the T-1304 live measurement, 22 Oct 2026).

Live 22 Oct: INTRADAY_BREAKOUT / INTRADAY_BREAKDOWN entries were 0 of 12 on time (bar close -> detected_at p50 47 min,
max 92 min). Root cause (mia/orchestrator/ideas/service.py, slow_pass before this change): the option lane started
only after the urgent equity sweep returned (up to 90 s into the pass), it fetched every candidate's 5-minute bars
before simulating any, and it saved the whole lane in ONE commit at its end, so every entry was stamped at the lane's
end; a lane that hit its deadline left most candidates for later passes, and symbols that had already opened their
one idea of the day still took places ahead of the ones that could still enter.

Fix: after the few equity symbols that can enter on this bar (active, at / near a trigger), the option lane runs
beside the rest of the equity sweep (one shared limiter, same request rate and budget), fetches in pipelined chunks,
saves each symbol's ideas as soon as they are simulated, and orders candidates active -> priced at / near the
bias-side prior-day level (the same equity quote, no new call) -> least recently reached (not reached last pass
leads) -> already opened today last.
"""
from __future__ import annotations

import asyncio
from datetime import timezone
from types import SimpleNamespace

from orchestrator.ideas import service as service_module
from orchestrator.ideas import ranking as ranking_module
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.pacing import PassTuning
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service

UTC = timezone.utc


def _service(tmp_path, monkeypatch, symbols: int = 12):
    service, kite, names = build_service(tmp_path, symbols=symbols, watch=symbols, scale=100.0, monkeypatch=monkeypatch)
    service.tuning = PassTuning(slow_budget_s=30.0, fast_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=False)
    service.ban_list = None
    return service, kite, names


def _underlying_5m(kite) -> list[int]:
    return [r[0] for r in kite.requests if r[1] == "5m" and r[0] < 100_000]


def test_t1312_option_lane_runs_from_the_start_of_the_pass_beside_the_equity_sweep(tmp_path, monkeypatch):
    service, kite, names = _service(tmp_path, monkeypatch)
    seen_during_sweep = []

    async def slow_sweep(symbols_, tokens, start, now, deadline, params, sectors):
        if symbols_:                      # the urgent sweep (15-minute close): it takes a while
            await asyncio.sleep(0.5)
            seen_during_sweep.append(set(_underlying_5m(kite)))
        return 0
    monkeypatch.setattr(service, "_equity_sweep", slow_sweep)
    asyncio.run(service.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    # every option underlying was fetched while the equity sweep was still running (old code: none, it waited)
    assert seen_during_sweep and seen_during_sweep[0] == set(range(1, len(names) + 1))
    lane = service.state["timeliness"]["slow_option_lane"]
    assert lane["reached"] == len(names) and lane["skipped"] == 0


def _idea(symbol: str, close) -> Idea:
    idea = Idea(f"t1312-{symbol}", "OPTION", symbol, "BUY", "INTRADAY_BREAKOUT", "OPTION", 4.2, close, 3.4,
                [4.8, 5.4], ["T-1312 test"], close.date(),
                contract={"tradingsymbol": f"{symbol}26OCT100CE", "label": f"{symbol} 100 CE", "option_type": "CE",
                          "expiry_display": "27 Oct", "strike_display": "100", "lot_size": 500})
    idea.emit("NEW_IDEA", close, 4.2, stop=3.4, targets=[4.8, 5.4], horizon="OPTION", reasons=["T-1312 test"],
              underlying_invalidation=99.0)
    return idea


def test_t1312_each_symbols_option_ideas_are_saved_as_soon_as_simulated(tmp_path, monkeypatch):
    service, kite, names = _service(tmp_path, monkeypatch)
    close = at_ist(SESSION, "11:00")
    monkeypatch.setattr(service_module, "simulate_options",
                        lambda symbol, *a, **k: [_idea(symbol, close)] if symbol in (names[0], names[-1]) else [])
    commits = []
    real_commit = service._commit

    async def commit(fresh_slow, fresh_staged, now, params, sectors, bars_for):
        if fresh_slow and fresh_slow[0].kind == "OPTION":
            commits.append(([i.symbol for i in fresh_slow], len(_underlying_5m(kite))))
        return await real_commit(fresh_slow, fresh_staged, now, params, sectors, bars_for)
    monkeypatch.setattr(service, "_commit", commit)
    asyncio.run(service.slow_pass(close.astimezone(UTC)))
    # one save per symbol with ideas (old code: one save of both, after every underlying was fetched)
    assert [symbols for symbols, _ in commits] == [[names[0]], [names[-1]]]
    assert commits[0][1] < len(names)          # the first save came before the lane had fetched everything
    lane = service.state["timeliness"]["slow_option_lane"]
    assert lane["entries"] == 2                # both saves are counted in the pass summary


def test_t1312_already_opened_today_go_last_and_unreached_ones_lead(tmp_path, monkeypatch):
    service, kite, names = _service(tmp_path, monkeypatch, symbols=6)
    real_ideas = service.store.ideas

    def ideas(status=None, *args, **kwargs):
        if status is None:   # today's ideas: names[0] already opened (and closed) its intraday option idea
            return [{"symbol": names[0], "family": "INTRADAY_BREAKOUT", "kind": "OPTION",
                     "opened_session": SESSION.isoformat(), "status": "CLOSED"}]
        return real_ideas(status, *args, **kwargs)
    monkeypatch.setattr(service.store, "ideas", ideas)
    kite.fail_tokens = {4, 5}                  # names[3], names[4]: not reached this pass
    passes = []

    async def two_passes():                    # one event loop: the limiter's lock belongs to it
        await service.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC))
        passes.append(_underlying_5m(kite))
        kite.fail_tokens = set()
        kite.requests.clear()
        await service.slow_pass(at_ist(SESSION, "11:05").astimezone(UTC))
        passes.append(_underlying_5m(kite))
    asyncio.run(two_passes())
    first, second = passes
    assert first[-1] == 1                      # names[0] (token 1) last: it cannot make another entry today
    assert second[:2] == [4, 5]                # the two not reached last pass lead the next one
    assert second[-1] == 1 and sorted(second) == list(range(1, len(names) + 1))


def test_t1312_a_candidate_priced_at_its_bias_level_goes_first(tmp_path, monkeypatch):
    service, kite, names = _service(tmp_path, monkeypatch, symbols=6)
    service.tuning = PassTuning(slow_budget_s=30.0, fast_budget_s=30.0, cycle_sleep_s=1.0, quote_screen=True)
    kite.prices = {names[4]: 101.2, names[2]: 100.95}   # prior-day high 101.0: names[4] beyond, names[2] just under
    asyncio.run(service.slow_pass(at_ist(SESSION, "11:00").astimezone(UTC)))
    order = _underlying_5m(kite)
    assert order[:2] == [5, 3]                 # beyond first, then the nearest; the rest after (old: by name)
    assert sorted(order) == list(range(1, len(names) + 1))


def test_t1312_bias_level_distance_reads_the_side_s_prior_day_level():
    bias_level_distance = ranking_module.bias_level_distance
    prev = SimpleNamespace(high=101.0, low=99.0, atr=2.0)
    assert bias_level_distance("CE", prev, 100.0) == 0.5 and bias_level_distance("CE", prev, 102.0) == 0.0
    assert bias_level_distance("PE", prev, 100.0) == 0.5 and bias_level_distance("PE", prev, 98.0) == 0.0
    assert bias_level_distance(None, prev, 100.0) is None and bias_level_distance("CE", prev, None) is None
    assert bias_level_distance("CE", SimpleNamespace(high=101.0, low=99.0, atr=None), 100.0) is None
