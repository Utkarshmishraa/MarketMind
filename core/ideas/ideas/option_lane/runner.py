"""The lane at one 1-minute close: watch -> fire -> contract + one quote read -> check -> record.

``run_bar_close(at, deps)`` holds the logic; the ideas service builds ``LaneDeps`` (types.py) from what it already reads
(the catalogue, its bar cache, the quote read, the My strategies rows) and runs this as one task per close
(IdeasService.worker, one at a time; a failure is logged and the next close carries on). Writes only through
``deps.recorder`` (record.StoreRecorder: the alert service, IdeaStore.record_lane_idea, the lane log): never the old
save path.

Timing (owner 8 Nov 2026): the alert is due ``option_lane.target_delay_s`` after the candle close, at most
``hard_delay_s``; every decision records its delay (candle close -> written) and this close's own work seconds, and a
delay above the hard limit is a warning line.

T-3291 (owner 10 Nov 2026: "only qualified alerts reach the desk", a short list): a trigger is scored by
``qualify.judge`` before its quote is read; one that does not qualify is REFUSED with check ``qualification`` and its
per-component reasons. The qualified ones of a close are recorded best score first. Optional count limits (absent from
config = none; owner 10 Nov 2026: the list is short because only the strongest pass, not by a count):
``max_alerts_per_close`` and ``max_alerts_per_session``; past them the rest are REFUSED ``daily_list_full``. Only this
lane's own alerts count
(option_lane_log): the alerts on the owner's own positions (trades service) never pass through here.

T-3291 regime router (owner 10 Nov 2026): with ``option_lane.qualification.by_regime`` NIFTY's regime is classified
once a close (qualify.regime_of on exactly the last ``regime_bars`` closed NIFTY 5-minute bars, asked for by count:
``nifty_regime_bars``) and picks each trigger's rule; a regime set ``off``
(downtrend) or an unknown regime is REFUSED with check ``regime``. Every qualification row of the lane log carries the
regime, the classifier's inputs, the rule's name and version, the result and the refusal reason.

MM-MVP-001..019 (owner 11 Nov 2026): the baseline above is unchanged and frozen (option_lane.scenarios.baseline: its
strategy id and the qualification hash); each of its decisions carries an audit (audit.baseline: B1 = the uptrend rule,
R = the sideways rule); switching B1 or R off in the registry refuses that regime's triggers (check ``scenario_off``).
The entry is the ask plus option_lane.execution slippage (execution.py). After the baseline, the switched-on scenarios
run (scenarios/lane.py); an invalid scenario block or a failing scenario never stops the baseline's decisions.
Owner 12 Nov 2026: ``option_lane.exit_plan`` close holds a baseline alert to the F&O close; while
``max_open_alerts`` of today's lane alerts are open (open_cap.py) a qualified alert is REFUSED ``open_cap`` (log only).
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
from ideas.ideas.option_lane import audit, check, contract as pick_contract, execution, fire, fire_context, open_cap, \
    expansion_read, paper as lane_paper, qualify, qualify_read, record, shock_read, watch
from ideas.ideas.option_lane.scenarios import lane as scenario_lane, registry
from ideas.ideas.option_lane.types import LaneDeps, LaneResult
from ideas.ideas.simulate import contract_payload

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
FINAL = (record.ALERTED, record.REFUSED, record.PAPER)   # decisions whose delay is the lane's (a missed trigger was seen late)
# T-3658 (live 16 Nov 2026: 23 of 33 decisions written 60-190 s after their candle were price reads retried on the next
# one-minute close: "no quote came back" for a contract picked this close, a quote 15-43 s old): a contract whose price
# could not be read is read once more this many seconds later, inside the same close. An engineering margin (a new
# contract's first ticks / a fresh quote), not a market value; the four checks judge the second read exactly as the first
QUOTE_REREAD_S = 10.0


def _strategies(deps: LaneDeps):
    return deps.mine if deps.mine is not None else my_strategies.load()


def _mine_windows(settings, params: dict, day: date, graded: dict | None) -> tuple[dict, dict]:
    windows, grades = {}, {}
    for s in settings.live():   # T-3588: the grade word is LaneDeps.grades' (the priority list's), else Not graded
        windows[s.family] = my_strategies.entry_window(settings, params, day, s)
        grades[s.family] = ((graded or {}).get(s.family) or {}).get("word") or my_strategies.NOT_GRADED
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


def _book(params: dict):
    """The scenario registry (scenarios.registry.load), None when absent or invalid: an invalid block never stops the
    baseline lane (MM-MVP-015); it is logged and the baseline runs alone."""
    try:
        return registry.load(params)
    except registry.ScenarioConfigError as exc:
        _log.warning("option_lane_scenarios_invalid error=%s", exc)
        return None


async def run_bar_close(at: datetime, deps: LaneDeps) -> list[LaneResult]:
    """Decide every trigger of the candles closed by ``at``: one LaneResult per decision written this close. The
    baseline lane first (unchanged decisions), then the switched-on scenarios (MM-MVP-014)."""
    began = deps.monotonic()
    cfg = check.settings(deps.params)
    xcfg = execution.settings(deps.params)
    day = shared.session.session_of(at, deps.schedule) if deps.schedule is not None else shared.session.session_of(at)
    if day is None or day != at.astimezone(IST).date():
        return []
    win = fire.window(day, cfg, deps.schedule)
    if win is None or at < win.start:
        return []
    book = _book(deps.params)
    results = await _baseline_pass(at, deps, day, win, cfg, xcfg, book, began)
    if book is not None and (book.rules() or book.unavailable()):
        try:
            results += await scenario_lane.run(at, deps, day, win, cfg, xcfg, book, began)
        except Exception as exc:   # the scenarios never stop the baseline's results (MM-MVP-015); logged with the error
            _log.error("option_lane_scenarios_failed error=%s detail=%s", type(exc).__name__, exc)
    log_close(at, results, cfg["hard_delay_s"])   # T-4018: the close's one counted line
    return results


async def _baseline_pass(at: datetime, deps: LaneDeps, day: date, win, cfg: dict, xcfg: dict, book,
                         began: float) -> list[LaneResult]:
    """The live lane as before (T-3266, T-3291): watch rows and My strategies, the regime router, the four checks."""
    # off the event loop (live 11 Nov 16:36Z: a lane store read froze the ideas loop 2 s): the evening-list file, the
    # stored day candles and every recorder read / write below run on a worker thread, awaited at once (same order)
    listed_rows = await asyncio.to_thread(deps.watchlist, day)
    prev = await asyncio.to_thread(deps.prev_levels, day, cfg["index_roots"])
    if deps.bar_levels:
        prev = {**prev, **await _bar_levels(deps, day, [r for r in cfg["index_roots"] if r not in prev])}
    rows = watch.build(listed_rows, day.isoformat(), deps.tokens, deps.index_tokens, prev, cfg["index_roots"])
    if cfg["scanner_feed"] and deps.scanner is not None:   # owner 12 Nov 2026, experimental: off = the baseline as before
        rows = watch.with_scanner(rows, deps.scanner(day))
    bars_of = await _bars_of(deps, sorted({r.token for r in rows}), win.opened) if rows else {}
    settings = _strategies(deps)
    windows, grades = await asyncio.to_thread(_mine_windows, settings, deps.params, day, deps.grades)   # schedule reads
    done = await asyncio.to_thread(deps.recorder.decided, day)
    # owner 16 Nov 2026: a refused index (T-3703: or evening-list) level is tried again on a later close
    # (fire.RETRIED_AFTER); never while a trigger of that level still waits on its price read
    waiting = {(t.root, t.side, t.source) for t in deps.pending.values() if t.source in fire.RETRIED_SOURCES}
    triggers = [t for t in fire.row_triggers(rows, bars_of, at, win, int(cfg["pick_candle_minutes"]), day, done)
                if t.source not in fire.RETRIED_SOURCES or t.trigger_id in deps.pending
                or (t.root, t.side, t.source) not in waiting]
    scfg = shock_read.settings(deps.params)   # T-3704: a breakout / breakdown in any F&O stock (option_lane.shock)
    if scfg is not None and deps.shock is not None:
        triggers += [t for t in await shock_read.lane_triggers(deps, scfg, rows, day, at, win, done, _bars_of)
                     if t.trigger_id in deps.pending or (t.root, t.side, t.source) not in waiting]
    ecfg = expansion_read.settings(deps.params)   # owner 16 Nov 2026: index breakout / breakdown on its own trend
    triggers += await expansion_read.lane_triggers(deps, ecfg, cfg["index_roots"], day, at, win, done, triggers, waiting)
    listed = fire.listed_roots(deps.contracts, day)   # a My strategy signal on an underlying with no contract: nothing
    signals = [s for s in (await deps.signals(at) if settings.live() else []) if str(s.get("symbol")) in listed]
    triggers += fire.strategy_triggers(signals, grades, windows, done, at, int(cfg["max_retry_closes"]))
    if deps.follow is not None:   # T-3291 capture: the contract each watched row would pick at its level, taped all session
        deps.follow(await asyncio.to_thread(watched_contracts, rows, deps.contracts, day, deps.params, at))
    fresh: dict = {}
    for t in [*deps.pending.values(), *triggers]:   # a retried trigger keeps its own candle: the first one seen wins
        if t.trigger_id not in done:
            fresh.setdefault(t.trigger_id, t)
    if not fresh:
        return []   # nothing for the baseline this close (the scenarios still run: run_bar_close)
    # a trigger already being retried keeps its FIRST candle, also across a restart (the stored RETRY rows)
    firsts = await asyncio.to_thread(deps.recorder.retrying, day)
    for tid, first in firsts.items():
        if tid in fresh and fresh[tid].bar_close_at != first:
            fresh[tid] = replace(fresh[tid], bar_close_at=first)
    retried = set(deps.pending) | set(firsts)
    # the contract choice counts sessions to expiry on the calendar file (options.sessions_to_expiry): off the loop
    rules = {watch.SHOCK: (scfg or {}).get("contract"), watch.INDEX_EXPANSION: (ecfg or {}).get("contract")}
    chosen, choices = await asyncio.to_thread(_choose_all, list(fresh.values()), settings, deps.contracts, day,
                                              deps.params, rules)
    seen_at = deps.clock()
    limit = cfg["max_retry_closes"]
    late = {tid for tid, t in fresh.items() if _closes_old(t, seen_at) > limit}
    missed = late - retried            # first seen too late: shown, never a late alert
    expired = late & retried           # its retries ran out (a restart in between): ended, no read
    qcfg = qualify.settings(deps.params)
    asked = [t for tid, t in fresh.items() if tid not in late and chosen[tid][0] is not None]
    graded = await qualify_read.qualify_triggers(deps, asked, day, qcfg, book) if qcfg is not None else {}
    wanted = [contract_payload(c) for tid, (c, _) in chosen.items()
              if c is not None and tid not in late and (qcfg is None or graded[tid].passed)]
    if deps.follow is not None:   # every contract the lane picked this close: its quotes are taped for the session
        deps.follow([contract_payload(c) for c, _ in chosen.values() if c is not None])
    answers = await deps.quote_reader(wanted) if wanted else {}
    answers, read_at = await _read_again(deps, wanted, answers, win.close, cfg)
    decisions = []
    for trigger in fresh.values():
        contract, strategy = chosen[trigger.trigger_id]
        detail = my_strategies.detail_of(strategy, settings.line, (deps.grades or {}).get(strategy.family)) if strategy else None
        now = deps.clock()
        q = graded.get(trigger.trigger_id)
        if q is not None and not q.passed:
            refused = check.Verdict(False, q.failed, True, q.words, {qualify.QUALIFICATION: q.facts})
            decision = record.Decision(trigger, record.REFUSED, q.words, now, 0.0, contract=contract, verdict=refused,
                                       strategy=strategy)
        elif trigger.trigger_id in missed:   # first seen too long after its candle: shown, never a late alert
            decision = record.Decision(trigger, record.MISSED, _missed_words(trigger, now), now, 0.0, contract=contract,
                                       strategy=strategy)
        elif trigger.trigger_id in expired:
            ended = check.Verdict(False, check.PRICE, True, check.READ_ENDED.format(int(limit)), {})
            decision = record.Decision(trigger, record.REFUSED, ended.words, now, 0.0, contract=contract, verdict=ended,
                                       strategy=strategy)
        elif contract is None:
            decision = record.Decision(trigger, record.NO_CONTRACT, "Not alerted: no listed contract", now, 0.0,
                                       strategy=strategy)
        else:
            symbol = contract.tradingsymbol.upper()   # review A F-4: judged at its own read time (_read_again)
            verdict = check.retry_over(check.judge(answers.get(symbol), contract_payload(contract),
                                                   read_at.get(symbol, now), win.close, cfg),
                                       trigger.bar_close_at, now, cfg)
            if q is not None:
                verdict = replace(verdict, facts={**verdict.facts, qualify.QUALIFICATION: q.facts})
            # the premium levels count time to expiry on the schedule file: priced on a worker thread
            decision = await asyncio.to_thread(_decision, trigger, contract, verdict, now, deps.params, strategy, detail,
                                               xcfg)
        if decision.state == record.RETRY:
            deps.pending[trigger.trigger_id] = trigger
        else:
            deps.pending.pop(trigger.trigger_id, None)
        decisions.append((decision, q.score if q is not None else 0.0))
    regimes = {tid: (q.facts or {}).get("regime") for tid, q in graded.items()}   # T-3362: the fire-time checks
    decisions = await fire_context.check_scored(decisions, deps, day, at, regimes)
    decisions = lane_paper.mark(decisions, scfg, ecfg)   # 17 Nov 2026: paper mode, no list room, cap or budget below
    # the short list: this close's alerts best score first, none past the session's limit
    decisions.sort(key=lambda pair: (pair[0].state != record.ALERTED, -pair[1]))
    per_day = (qcfg or {}).get("max_alerts_per_session")
    per_close = (qcfg or {}).get("max_alerts_per_close")
    room = None if per_day is None else per_day - await asyncio.to_thread(deps.recorder.alerted, day)
    close_room = per_close
    # owner 12 Nov 2026: at most option_lane.max_open_alerts lane alerts open at once; each held to its exit plan
    cap, hold = cfg["max_open_alerts"], cfg["exit_plan"] == check.EXIT_CLOSE
    exit_at = open_cap.lane_exit_at(day, win, deps.params, hold)
    indexes = frozenset(cfg["index_roots"])   # owner 16 Nov 2026: index alerts are outside the stock alerts' cap
    open_now = await open_cap.open_alerts(deps, day, at, exit_at, indexes) \
        if cap is not None and any(d.state == record.ALERTED for d, _ in decisions) else None
    slots_now: set = set()   # T-3362: this close's alerts on one side (CE / PE) take one slot of the cap
    results = []
    for decision, _score in decisions:
        full = (room is not None and room <= 0) or (close_room is not None and close_room <= 0)
        if decision.state == record.ALERTED and full:
            words = (f"Not alerted: today's list is full ({per_day} alerts)" if room is not None and room <= 0
                     else f"Not alerted: {per_close} better-scored alert(s) on this close")
            full = check.Verdict(False, qualify.LIST_FULL, True, words, dict(decision.verdict.facts))
            decision = replace(decision, state=record.REFUSED, words=words, verdict=full, entry=None, stop=None,
                               targets=())
        elif decision.state == record.ALERTED and open_cap.full(open_now, cap, slots_now, decision.trigger.side,
                                                                decision.trigger.root in indexes):
            words = open_cap.words(open_now, cap)
            capped = check.Verdict(False, check.OPEN_CAP, True, words,
                                   {**decision.verdict.facts, check.OPEN_CAP: {"open": open_now, "max": cap}})
            decision = replace(decision, state=record.REFUSED, words=words, verdict=capped, entry=None, stop=None,
                               targets=())
        decision = replace(decision, fired_at=deps.clock(), work_s=deps.monotonic() - began, window_end=win.end,
                           hold_to_close=hold)
        decision = replace(decision, audit=audit.baseline(decision, book, qcfg, choices.get(decision.trigger.trigger_id),
                                                          xcfg, win, exit_at))
        written = await asyncio.to_thread(deps.recorder.record, decision)
        if written.get("state") == record.ALERTED:
            room = None if room is None else room - 1
            close_room = None if close_room is None else close_room - 1
            if decision.trigger.root not in indexes:
                open_now = open_cap.taken(open_now, slots_now, decision.trigger.side)
        result = _result(decision, written)
        _log_result(result, cfg["hard_delay_s"])
        results.append(result)
    return results


async def _read_again(deps: LaneDeps, wanted: list[dict], answers: dict, close_at, cfg: dict) -> tuple[dict, dict]:
    """(answers, {symbol: read time}): a contract failing a retryable price check (check.judge) is read once more
    ``QUOTE_REREAD_S`` later (not when ``deps.sleep`` is None: a replay, a test). Review A F-4: only a re-read contract
    takes the later read time. A read still failing is RETRY as before: the price gate is unchanged."""
    now = deps.clock()
    read_at = {str(p["tradingsymbol"]).upper(): now for p in wanted}
    again = [] if deps.sleep is None else [p for p in wanted if (v := check.judge(
        answers.get(str(p["tradingsymbol"]).upper()), p, now, close_at, cfg)).failed == check.PRICE and not v.final]
    if not again:
        return answers, read_at
    await deps.sleep(QUOTE_REREAD_S)
    fresh, at = await deps.quote_reader(again), deps.clock()
    return {**answers, **fresh}, {**read_at, **{str(p["tradingsymbol"]).upper(): at for p in again}}


_BAR_LEVELS: dict = {}   # (session, root) -> (high, low) read from the previous session's 1-minute bars


async def _bar_levels(deps: LaneDeps, day: date, roots: list[str]) -> dict[str, tuple[float, float]]:
    """T-3658 (FINNIFTY index triggers never decided, lane_check 9, 11 and 12 Nov 2026): the previous session's (high,
    low) of an index root with no stored day candle (an index the daily refresh did not store yet: FINNIFTY,
    MIDCPNIFTY and the others had none before 13 Nov evening), from that session's 1-minute bars on the lane's own bar
    path; the lane check's expected table reads the same fallback (lane_expected.previous_high_low). Fails closed:
    only a session whose every minute is held gives levels, else the root keeps no index row (levels missing)."""
    wanted = [r for r in roots if r in deps.index_tokens]
    if not wanted:
        return {}
    schedule = deps.schedule
    prev = shared.session.previous_session(day, schedule=schedule)
    opened = shared.session.session_open_at(prev, schedule=schedule)
    sched = schedule or shared.session.load()
    closes = sched.at(prev, sched.close_time(prev, "CM_CAS"))
    if opened is None or closes is None:
        return {}
    minutes = int((closes - opened).total_seconds() // 60)
    out = {}
    for root in wanted:
        if (prev, root) in _BAR_LEVELS:   # read once a session: a level, or None (a gap: no level today)
            if _BAR_LEVELS[(prev, root)] is not None:
                out[root] = _BAR_LEVELS[(prev, root)]
            continue
        try:
            bars = await deps.bars(int(deps.index_tokens[root]), "1m", shared.session.fetch_start(prev, schedule=schedule))
        except Exception as exc:  # noqa: BLE001 - unreadable bars: no levels (fail closed), read again next close
            _log.warning("option_lane_prev_bars_unreadable root=%s error=%s", root, type(exc).__name__)
            continue
        held = [b for b in bars or [] if opened <= b.ts < closes]
        if len(_BAR_LEVELS) > 1000:
            _BAR_LEVELS.clear()
        if len({b.ts for b in held}) < minutes:   # a gap: never a level from a part of the session
            _BAR_LEVELS[(prev, root)] = None
            continue
        out[root] = _BAR_LEVELS[(prev, root)] = (max(float(b.high) for b in held), min(float(b.low) for b in held))
    return out


def _choose_all(triggers: list, settings, contracts: dict, day: date, params: dict,
                rules: dict | None = None) -> tuple[dict, dict]:
    """({trigger id: (contract | None, My strategy | None)}, {trigger id: the record of the choice}). ``rules``: {source:
    its own contract rule} (T-3704 shock, owner 16 Nov 2026 index expansion); any other source the baseline rule."""
    chosen, choices = {}, {}
    for trigger in triggers:
        strategy = settings.by_family(trigger.family) if trigger.source == fire.MY_STRATEGY else None
        rule = (rules or {}).get(trigger.source)
        picked, choices[trigger.trigger_id] = pick_contract.choose_detailed(
            trigger, contracts.get(trigger.root) or [], day, params, strategy, rule)
        chosen[trigger.trigger_id] = (picked, strategy)
    return chosen, choices


def watched_contracts(rows: list, contracts: dict, day: date, params: dict, at: datetime) -> list[dict]:
    """The contract payload each watched list / index row would pick if it fired at its level now (the lane's own
    chooser, pick_contract.choose on a trigger at the level): what the capture follows before anything fires."""
    out = {}
    for row in rows:
        probe = fire.Trigger("watch", row.root, row.side, row.family, row.source, row.level, at,
                             float(row.level), float(row.level), row.grade)
        chosen = pick_contract.choose(probe, contracts.get(row.root) or [], day, params)
        if chosen is not None:
            out.setdefault(chosen.tradingsymbol, contract_payload(chosen))
    return list(out.values())


def _closes_old(trigger, now: datetime) -> int:
    """How many one-minute closes have passed since the trigger candle closed (0 at its own close + settle)."""
    return math.floor((now - trigger.bar_close_at).total_seconds() / 60)


def _missed_words(trigger, now: datetime) -> str:
    """'Missed: seen 25 min after the 10:00 candle' (the candle named by its close, IST)."""
    return (f"Missed: seen {_closes_old(trigger, now)} min after the "
            f"{trigger.bar_close_at.astimezone(IST):%H:%M} candle")


def _decision(trigger, contract, verdict: check.Verdict, now: datetime, params: dict, strategy, detail, xcfg: dict,
              targets_r: list | None = None):
    common = dict(contract=contract, verdict=verdict, strategy=strategy, strategy_detail=detail)
    if not verdict.passed:
        state = record.RETRY if not verdict.final else record.REFUSED
        return record.Decision(trigger, state, verdict.words, now, 0.0, **common)
    # MM-MVP-018: the entry is the ASK plus the configured slippage (never the last price or the middle)
    entry = execution.entry_price(verdict.facts["ask"], contract.tick_size, xcfg)
    priced = pick_contract.levels(trigger, contract, entry, now, params, strategy, targets_r)
    if priced is None:
        return record.Decision(trigger, record.NO_LEVELS, "Not alerted: premium levels could not be priced", now, 0.0,
                               **common)
    levels, targets = priced
    return record.Decision(trigger, record.ALERTED, verdict.words, now, 0.0, entry=levels.entry, stop=levels.stop,
                           targets=tuple(targets), stop_note=levels.stop_note, **common)


def _result(d: record.Decision, written: dict) -> LaneResult:
    t, v = d.trigger, d.verdict
    return LaneResult(symbol=t.root, side=t.side, family=t.family, source=t.source, level=t.level,
                      bar_close_at=t.bar_close_at, contract=getattr(d.contract, "tradingsymbol", None),
                      quote=dict(v.facts) if v else {},
                      check={"passed": d.state in (record.ALERTED, record.PAPER), "failed_check": v.failed if v else None,
                             "words": d.words},
                      state=written.get("state") or d.state, fired_at=d.fired_at, delay_s=d.delay_s,
                      work_s=round(d.work_s, 3), entry=d.entry, stop=d.stop, targets=tuple(d.targets),
                      idea_id=written.get("idea_id"), event_id=written.get("event_id"))


def _log_result(r: LaneResult, hard_s: float) -> None:
    """T-4018 (Logs page 17 Nov 2026: about 90 lines "Option lane decision · ZYDUSLIFE" at WARN in 45 minutes, no
    reason shown): each decision's detail is a DEBUG line (the lane log holds every decision); the routine outcomes are
    the one counted line per close (log_close). A WARN, its reason in the message itself, only for what the owner
    should look at: an alert (sent, or paper) decided later than ``hard_s`` after its candle, with how late and why."""
    _log.debug("option_lane_decision symbol=%s side=%s family=%s state=%s delay_s=%.1f work_s=%.2f words=%s",
               r.symbol, r.side, r.family, r.state, r.delay_s, r.work_s, r.check["words"])
    if r.state in SENT and r.delay_s > hard_s:
        _log.warning("Option lane alert %s %s came late: decided %.0f s after its %s candle (target %g s); %s",
                     r.symbol, r.side, r.delay_s, f"{r.bar_close_at.astimezone(IST):%H:%M}", hard_s, _late_why(r, hard_s))


SENT = (record.ALERTED, record.PAPER)   # the decisions the owner hears (or would, paper): a late one is a WARN
# T-4018: the counted line's words for why a decision was not sent (the lane log's failed_check, else its state)
NOT_SENT_WORDS = {check.PRICE: "quote too old or missing", check.SPREAD: "spread", check.OI: "OI",
                  check.VOLUME: "volume", check.DEPTH: "depth", check.TIME: "too near the close",
                  check.QUALITY: "quality filter", check.DATA: "bars unreadable", check.OPEN_CAP: "open alerts cap",
                  qualify.QUALIFICATION: "not qualified", qualify.REGIME: "market regime",
                  qualify.LIST_FULL: "list full", record.SAME_SIDE_CHECK: "same side already alerted",
                  fire_context.FO_BAN: "F&O ban", fire.PAPER: "paper", "scenario": "scenario rule",
                  "scenario_data": "scenario data", "scenario_budget": "scenario budget",
                  "scenario_priority": "scenario priority", "scenario_off": "scenario off",
                  record.MISSED: "seen too late", record.NO_CONTRACT: "no contract",
                  record.NO_LEVELS: "levels not priced", record.SAME_SIDE: "same side already alerted"}


def _late_why(r: LaneResult, hard_s: float) -> str:
    """Why a decision came late, in words: decided on a later close, or this close's own work took the time."""
    if r.delay_s - r.work_s >= 60:
        return f"first decided on a later close ({_closes_old_s(r.delay_s)} after its candle: a read was retried)"
    if r.work_s > hard_s / 2:
        return f"this close's reads and checks took {r.work_s:.0f} s"
    return f"this close's work began {max(0.0, r.delay_s - r.work_s):.0f} s after the candle"


def _closes_old_s(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes} min" if minutes else f"{seconds:.0f} s"


def log_close(at: datetime, results: list[LaneResult], hard_s: float | None = None) -> None:
    """T-4018: ONE counted INFO line per close that decided anything, e.g. "Option lane 12:15 close: 18 decided, 3 sent,
    15 not sent (9 spread, 4 OI, 2 quote too old or missing)", stored for the Logs page (event ``option_lane``); late
    refusals are counted in it (a late alert is its own WARN, _log_result). ``hard_s``: option_lane.hard_delay_s."""
    if not results:
        return
    sent, paper, waiting, refused = 0, 0, 0, 0
    reasons: dict[str, int] = {}
    for r in results:
        if r.state == record.ALERTED:
            sent += 1
        elif r.state == record.PAPER:
            paper += 1
        elif r.state == record.RETRY:
            waiting += 1
        else:
            refused += 1
            code = (r.check or {}).get("failed_check") or r.state
            word = NOT_SENT_WORDS.get(code) or str(code).replace("_", " ").lower()
            reasons[word] = reasons.get(word, 0) + 1
    parts = [f"{sent + paper + refused} decided", f"{sent} sent"]
    if paper:
        parts.append(f"{paper} paper")
    if refused:
        why = ", ".join(f"{n} {w}" for w, n in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0])))
        parts.append(f"{refused} not sent ({why})")
    if waiting:
        parts.append(f"{waiting} waiting on a price read")
    late = [r for r in results if r.state in FINAL and hard_s is not None and r.delay_s > hard_s]
    tail = f"; {len(late)} decided late (slowest {max(r.delay_s for r in late):.0f} s)" if late else ""
    _log.info("option_lane %s close: %s%s", f"{at.astimezone(IST):%H:%M}", ", ".join(parts), tail,
              extra={"log_event": "option_lane"})


def summary(at: datetime, results: list[LaneResult]) -> dict:
    """This close's counts for the service state (and a replay's pass line)."""
    out = {"at": at.isoformat(), "decisions": len(results)}
    for r in results:
        out[r.state.lower()] = out.get(r.state.lower(), 0) + 1
    delays = [r.delay_s for r in results if r.state in FINAL]
    if delays:
        out["max_delay_s"] = max(delays)
    return out
