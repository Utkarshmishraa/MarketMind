"""The lane at one 1-minute close: watch -> fire -> contract + one quote read -> check -> record.

``run_bar_close(at, deps)`` holds the logic; the ideas service builds ``LaneDeps`` (types.py) from what it already reads
(the catalogue, its bar cache, the quote read, the My strategies rows) and runs this as one task per close
(IdeasService.worker, one at a time; a failure is logged and the next close carries on). Writes only through
``deps.recorder`` (record.StoreRecorder: the alert service, IdeaStore.record_lane_idea, the lane log): never the old
save path.

Timing (owner 8 Nov 2026): the alert is due ``option_lane.target_delay_s`` after the candle close, at most
``hard_delay_s``; every decision records its delay (candle close -> written) and this close's own work seconds, and a
delay above the hard limit is a warning line.
"""
from __future__ import annotations

import asyncio
import math
import logging
from dataclasses import replace
from datetime import date, datetime

import shared.session
from ideas.clock import IST
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import check, contract as pick_contract, fire, record, watch
from ideas.ideas.option_lane.types import LaneDeps, LaneResult
from ideas.ideas.simulate import contract_payload

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
FINAL = (record.ALERTED, record.REFUSED)   # decisions whose delay is the lane's (a missed trigger was seen late)


def _strategies(deps: LaneDeps):
    return deps.mine if deps.mine is not None else my_strategies.load()


def _mine_windows(settings, params: dict, day: date) -> tuple[dict, dict]:
    windows, grades = {}, {}
    for s in settings.live():
        windows[s.family] = my_strategies.entry_window(settings, params, day, s)
        grades[s.family] = my_strategies.GRADES.get(s.grade) or "Not graded"
    return windows, grades


async def _bars_of(deps: LaneDeps, tokens: list[int], since: datetime) -> dict[int, list]:
    got = await asyncio.gather(*(deps.bars(t, "1m", since) for t in tokens), return_exceptions=True)
    out = {}
    for token, bars in zip(tokens, got):
        if isinstance(bars, BaseException):   # one series that could not be read: that row waits for a later close
            _log.warning("option_lane_bars_unreadable token=%s error=%s", token, type(bars).__name__)
            continue
        out[token] = bars
    return out


async def run_bar_close(at: datetime, deps: LaneDeps) -> list[LaneResult]:
    """Decide every trigger of the candles closed by ``at``: one LaneResult per decision written this close."""
    began = deps.monotonic()
    cfg = check.settings(deps.params)
    day = shared.session.session_of(at, deps.schedule) if deps.schedule is not None else shared.session.session_of(at)
    if day is None or day != at.astimezone(IST).date():
        return []
    win = fire.window(day, cfg, deps.schedule)
    if win is None or at < win.start:
        return []
    rows = watch.build(deps.watchlist(day), day.isoformat(), deps.tokens, deps.index_tokens,
                       deps.prev_levels(day, cfg["index_roots"]), cfg["index_roots"])
    bars_of = await _bars_of(deps, sorted({r.token for r in rows}), win.opened) if rows else {}
    settings = _strategies(deps)
    windows, grades = _mine_windows(settings, deps.params, day)
    triggers = fire.row_triggers(rows, bars_of, at, win, int(cfg["pick_candle_minutes"]), day)
    listed = fire.listed_roots(deps.contracts, day)   # a My strategy signal on an underlying with no contract: nothing
    signals = [s for s in (await deps.signals(at) if settings.live() else []) if str(s.get("symbol")) in listed]
    triggers += fire.strategy_triggers(signals, grades, windows)
    done = deps.recorder.decided(day)
    fresh: dict = {}
    for t in [*deps.pending.values(), *triggers]:   # a retried trigger keeps its own candle: the first one seen wins
        if t.trigger_id not in done:
            fresh.setdefault(t.trigger_id, t)
    if not fresh:
        return []
    # a trigger already being retried keeps its FIRST candle, also across a restart (the stored RETRY rows)
    firsts = deps.recorder.retrying(day)
    for tid, first in firsts.items():
        if tid in fresh and fresh[tid].bar_close_at != first:
            fresh[tid] = replace(fresh[tid], bar_close_at=first)
    retried = set(deps.pending) | set(firsts)
    chosen = {}
    for trigger in fresh.values():
        strategy = settings.by_family(trigger.family) if trigger.source == fire.MY_STRATEGY else None
        chosen[trigger.trigger_id] = (pick_contract.choose(trigger, deps.contracts.get(trigger.root) or [], day,
                                                           deps.params, strategy), strategy)
    seen_at = deps.clock()
    limit = cfg["max_retry_closes"]
    late = {tid for tid, t in fresh.items() if _closes_old(t, seen_at) > limit}
    missed = late - retried            # first seen too late: shown, never a late alert
    expired = late & retried           # its retries ran out (a restart in between): ended, no read
    wanted = [contract_payload(c) for tid, (c, _) in chosen.items() if c is not None and tid not in late]
    answers = await deps.quote_reader(wanted) if wanted else {}
    results = []
    for trigger in fresh.values():
        contract, strategy = chosen[trigger.trigger_id]
        detail = my_strategies.detail_of(strategy, settings.line) if strategy is not None else None
        now = deps.clock()
        if trigger.trigger_id in missed:   # first seen too long after its candle: shown, never a late alert
            decision = record.Decision(trigger, record.MISSED, _missed_words(trigger, now), now, 0.0, contract=contract,
                                       strategy=strategy)
        elif trigger.trigger_id in expired:
            ended = check.Verdict(False, check.PRICE, True, f"Not alerted: price could not be read for {int(limit)} min",
                                  {})
            decision = record.Decision(trigger, record.REFUSED, ended.words, now, 0.0, contract=contract, verdict=ended,
                                       strategy=strategy)
        elif contract is None:
            decision = record.Decision(trigger, record.NO_CONTRACT, "Not alerted: no listed contract", now, 0.0,
                                       strategy=strategy)
        else:
            verdict = check.retry_over(check.judge(answers.get(contract.tradingsymbol.upper()),
                                                   contract_payload(contract), now, win.close, cfg),
                                       trigger.bar_close_at, now, cfg)
            decision = _decision(trigger, contract, verdict, now, deps.params, strategy, detail)
        if decision.state == record.RETRY:
            deps.pending[trigger.trigger_id] = trigger
        else:
            deps.pending.pop(trigger.trigger_id, None)
        decision = replace(decision, fired_at=deps.clock(), work_s=deps.monotonic() - began, window_end=win.end)
        written = deps.recorder.record(decision)
        result = _result(decision, written)
        _log_result(result, cfg["hard_delay_s"])
        results.append(result)
    return results


def _closes_old(trigger, now: datetime) -> int:
    """How many one-minute closes have passed since the trigger candle closed (0 at its own close + settle)."""
    return math.floor((now - trigger.bar_close_at).total_seconds() / 60)


def _missed_words(trigger, now: datetime) -> str:
    """'Missed: seen 25 min after the 10:00 candle' (the candle named by its close, IST)."""
    return (f"Missed: seen {_closes_old(trigger, now)} min after the "
            f"{trigger.bar_close_at.astimezone(IST):%H:%M} candle")


def _decision(trigger, contract, verdict: check.Verdict, now: datetime, params: dict, strategy, detail):
    common = dict(contract=contract, verdict=verdict, strategy=strategy, strategy_detail=detail)
    if not verdict.passed:
        state = record.RETRY if not verdict.final else record.REFUSED
        return record.Decision(trigger, state, verdict.words, now, 0.0, **common)
    priced = pick_contract.levels(trigger, contract, verdict.facts["ask"], now, params, strategy)
    if priced is None:
        return record.Decision(trigger, record.NO_LEVELS, "Not alerted: premium levels could not be priced", now, 0.0,
                               **common)
    levels, targets = priced
    return record.Decision(trigger, record.ALERTED, verdict.words, now, 0.0, entry=levels.entry, stop=levels.stop,
                           targets=tuple(targets), **common)


def _result(d: record.Decision, written: dict) -> LaneResult:
    t, v = d.trigger, d.verdict
    return LaneResult(symbol=t.root, side=t.side, family=t.family, source=t.source, level=t.level,
                      bar_close_at=t.bar_close_at, contract=getattr(d.contract, "tradingsymbol", None),
                      quote=dict(v.facts) if v else {},
                      check={"passed": d.state == record.ALERTED, "failed_check": v.failed if v else None,
                             "words": d.words},
                      state=written.get("state") or d.state, fired_at=d.fired_at, delay_s=d.delay_s,
                      work_s=round(d.work_s, 3), entry=d.entry, stop=d.stop, targets=tuple(d.targets),
                      idea_id=written.get("idea_id"), event_id=written.get("event_id"))


def _log_result(r: LaneResult, hard_s: float) -> None:
    late = r.state in FINAL and r.delay_s > hard_s
    (_log.warning if late else _log.info)(
        "option_lane_decision symbol=%s side=%s family=%s state=%s delay_s=%.1f work_s=%.2f words=%s",
        r.symbol, r.side, r.family, r.state, r.delay_s, r.work_s, r.check["words"])


def summary(at: datetime, results: list[LaneResult]) -> dict:
    """This close's counts for the service state (and a replay's pass line)."""
    out = {"at": at.isoformat(), "decisions": len(results)}
    for r in results:
        out[r.state.lower()] = out.get(r.state.lower(), 0) + 1
    delays = [r.delay_s for r in results if r.state in FINAL]
    if delays:
        out["max_delay_s"] = max(delays)
    return out
