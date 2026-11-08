"""The lane at one 1-minute close: watch -> fire -> contract + one quote read -> check -> record.

``run_bar_close(at, deps)`` holds the logic; the ideas service builds ``Deps`` from what it already reads (the catalogue,
its bar cache, the quote read, the My strategies rows) and runs this as one task per close (IdeasService.worker, one
at a time; a failure is logged and the next close carries on). Writes only through record.record (the alert service,
IdeaStore.record_lane_idea, the lane log): never the old save path.

Timing (owner 8 Nov 2026): the alert is due ``option_lane.target_delay_s`` after the candle close, at most
``hard_delay_s``; every decision records its delay (candle close -> written) and this pass's own work seconds, and a
delay above the hard limit is a warning line.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Awaitable, Callable

import shared.session
from ideas.clock import IST
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import check, contract as pick_contract, fire, record, watch
from ideas.ideas.simulate import contract_payload

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability


@dataclass
class Deps:
    store: object
    params: dict
    tokens: dict                                   # NSE symbol -> instrument token (the catalogue)
    contracts: dict                                # option root -> [options.Contract]
    index_tokens: dict                             # index option root -> its spot token
    watchlist: Callable[[date], dict | None]       # the evening list's body for the session (None: no list)
    prev_levels: Callable[[date, tuple], dict]     # root -> (high, low) of the previous session
    bars: Callable[[list, date], Awaitable[dict]]  # tokens -> {token: today's 1-minute bars}
    quotes: Callable[[list], Awaitable[dict]]      # contract payloads -> {tradingsymbol: (quote, why)}
    signals: Callable[[datetime], Awaitable[list]]  # the My strategies signals of the candles closed by ``at``
    clock: Callable[[], datetime]
    monotonic: Callable[[], float]
    schedule: object = None
    pending: dict = field(default_factory=dict)    # trigger_id -> Trigger whose price read failed (retried)
    mine: object = None                            # my_strategies.Settings (None: load the file)


def _strategies(deps: Deps):
    return deps.mine if deps.mine is not None else my_strategies.load()


def _mine_windows(settings, params: dict, day: date) -> tuple[dict, dict]:
    windows, grades = {}, {}
    for s in settings.live():
        windows[s.family] = my_strategies.entry_window(settings, params, day, s)
        grades[s.family] = my_strategies.GRADES.get(s.grade) or "Not graded"
    return windows, grades


async def run_bar_close(at: datetime, deps: Deps) -> dict:
    """Decide every trigger of the candles closed by ``at``. Returns this close's summary (counts, delays)."""
    began = deps.monotonic()
    summary = {"at": at.isoformat(), "rows": 0, "triggers": 0, "alerted": 0, "refused": 0, "retry": 0, "no_contract": 0,
               "delays": [], "state": "ran"}
    cfg = check.settings(deps.params)
    day = shared.session.session_of(at, deps.schedule) if deps.schedule is not None else shared.session.session_of(at)
    if day is None or day != at.astimezone(IST).date():
        summary["state"] = "no session"
        return summary
    win = fire.window(day, cfg, deps.schedule)
    if win is None or at < win.start:
        summary["state"] = "no session" if win is None else "before the first candle"
        return summary
    rows = watch.build(deps.watchlist(day), day.isoformat(), deps.tokens, deps.index_tokens,
                       deps.prev_levels(day, cfg["index_roots"]), cfg["index_roots"])
    summary["rows"] = len(rows)
    bars_of = await deps.bars(sorted({r.token for r in rows}), day) if rows else {}
    settings = _strategies(deps)
    windows, grades = _mine_windows(settings, deps.params, day)
    triggers = fire.row_triggers(rows, bars_of, at, win, int(cfg["pick_candle_minutes"]), day)
    triggers += fire.strategy_triggers(await deps.signals(at) if settings.live() else [], grades, windows)
    done = record.decided_ids(deps.store, day.isoformat())
    fresh = {t.trigger_id: t for t in [*deps.pending.values(), *triggers] if t.trigger_id not in done}
    summary["triggers"] = len(fresh)
    if not fresh:
        return summary
    chosen = {}
    for trigger in fresh.values():
        strategy = settings.by_family(trigger.family) if trigger.source == fire.MY_STRATEGY else None
        chosen[trigger.trigger_id] = (pick_contract.choose(trigger, deps.contracts.get(trigger.root) or [], day,
                                                           deps.params, strategy), strategy)
    wanted = [contract_payload(c) for c, _ in chosen.values() if c is not None]
    answers = await deps.quotes(wanted) if wanted else {}
    for trigger in fresh.values():
        contract, strategy = chosen[trigger.trigger_id]
        detail = my_strategies.detail_of(strategy, settings.line) if strategy is not None else None
        now = deps.clock()
        if contract is None:
            decision = record.Decision(trigger, record.NO_CONTRACT, "Not alerted: no listed contract", now,
                                       deps.monotonic() - began, strategy=strategy)
        else:
            verdict = check.judge(answers.get(contract.tradingsymbol.upper()), contract_payload(contract), now,
                                  win.close, cfg)
            decision = _decision(trigger, contract, verdict, now, deps, began, strategy, detail)
        if decision.state == record.RETRY:
            deps.pending[trigger.trigger_id] = trigger
        else:
            deps.pending.pop(trigger.trigger_id, None)
        decision = replace(decision, fired_at=deps.clock(), work_s=deps.monotonic() - began, window_end=win.end)
        written = record.record(deps.store, decision)
        _count(summary, written["state"], decision, cfg["hard_delay_s"])
    return summary


def _decision(trigger, contract, verdict: check.Verdict, now: datetime, deps: Deps, began: float, strategy, detail):
    common = dict(contract=contract, verdict=verdict, strategy=strategy, strategy_detail=detail)
    if not verdict.passed:
        state = record.RETRY if not verdict.final else record.REFUSED
        return record.Decision(trigger, state, verdict.words, now, deps.monotonic() - began, **common)
    priced = pick_contract.levels(trigger, contract, verdict.facts["ask"], now, deps.params, strategy)
    if priced is None:
        return record.Decision(trigger, record.NO_LEVELS, "Not alerted: premium levels could not be priced", now,
                               deps.monotonic() - began, **common)
    levels, targets = priced
    return record.Decision(trigger, record.ALERTED, verdict.words, now, deps.monotonic() - began,
                           entry=levels.entry, stop=levels.stop, targets=tuple(targets), **common)


def _count(summary: dict, state: str, decision: record.Decision, hard_s: float) -> None:
    key = {record.ALERTED: "alerted", record.REFUSED: "refused", record.RETRY: "retry",
           record.NO_CONTRACT: "no_contract", record.NO_LEVELS: "no_contract"}.get(state)
    if key:
        summary[key] += 1
    if state in (record.ALERTED, record.REFUSED):
        summary["delays"].append(decision.delay_s)
    log = _log.warning if state in (record.ALERTED, record.REFUSED) and decision.delay_s > hard_s else _log.info
    log("option_lane_decision symbol=%s side=%s family=%s state=%s delay_s=%.1f work_s=%.2f words=%s",
        decision.trigger.root, decision.trigger.side, decision.trigger.family, state, decision.delay_s,
        decision.work_s, decision.words)
