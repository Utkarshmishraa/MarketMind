"""The scenarios at one 1-minute close (MM-MVP-012..019), after the baseline lane (runner.run_bar_close).

1. the environment: NIFTY's regime state (regime_state.environment on the same closed 5-minute bars the router reads);
   unknown refuses every switched-on scenario with the reason (once a session);
2. each switched-on scenario the state allows (Book.allowed: its regimes; a transition only through an enabled T1) on
   each of its instruments and sides, one at a time (evaluate.judge: one that fails never stops another);
3. the setups, best priority first: one alert per underlying and side a close, each scenario within its session risk
   budget; the contract by the scenario's own rule (with the rejected alternatives), ONE quote read, the four checks
   plus the scenario's liquidity limits (check.judge), the levels from the ask plus slippage with the scenario's
   targets (runner._decision);
4. every decision written with its audit (record.Decision.audit). Refusals of data, qualification, budget and priority
   are the lane log's alone; a priced refusal is shown on the Desk like the baseline's.

Trigger ids are per scenario version, underlying, side and judged candle, so a candle is decided once; data refusals
once a session. Decision support only: nothing here places an order.
"""
from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import replace
from datetime import date, datetime, timedelta

import shared.session
from ideas.ideas import my_strategies
from ideas.ideas.lifecycle import stable_id
from ideas.ideas.option_lane import audit, check, contract as pick_contract, fire, fire_context, lane_log, paper as lane_paper, \
    qualify, qualify_read, record
from ideas.ideas.option_lane.scenarios import evaluate, regime_state
from ideas.ideas.option_lane.scenarios.view import View
from ideas.ideas.simulate import contract_payload

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
# the lane log's failed_check of a scenario refusal (= record.LOG_ONLY_CHECKS: the log's alone, no Desk row)
NOT_QUALIFIED, DATA, BUDGET, PRIORITY = "scenario", "scenario_data", "scenario_budget", "scenario_priority"


def trigger_of(o: evaluate.Outcome, day: date, key: str, close_at: datetime, spot: float = 0.0,
               invalidation: float = 0.0) -> fire.Trigger:
    s = o.scenario
    return fire.Trigger(stable_id("option_lane", day.isoformat(), record.SCENARIO, s.scenario_id, s.version, o.root,
                                  o.side, key),
                        o.root, o.side, f"SCENARIO_{s.scenario_id}", record.SCENARIO, None, close_at, float(spot),
                        float(invalidation), f"{s.scenario_id} {s.name}",
                        signal={"scenario": s.scenario_id, "variant": o.variant})


def audit_of(d: record.Decision, book, o: evaluate.Outcome, env, choice, xcfg: dict, win, policy) -> dict:
    s = o.scenario
    exits = s.settings.get("exits") or {}
    time_exit = None
    if o.candle_close is not None and exits.get("time_exit_minutes"):
        at = min(o.candle_close + timedelta(minutes=int(exits["time_exit_minutes"])), win.close)
        time_exit = {"rule": f"{int(exits['time_exit_minutes'])} min after the candle, at most the F&O close",
                     "at": at.isoformat()}
    scenario = {**s.facts(o.variant), "label": s.label, "trigger": s.settings.get("trigger"),
                "priority": s.settings.get("priority"), "risk": s.settings.get("risk"),
                "exits_plan": {k: exits.get(k) for k in ("targets_r", "trail_after_r", "trail_lock_r")},
                "trail_note": "the trail is the scenario's plan; the idea's own exits follow config exits.trailing"}
    if policy is not None:
        scenario["policy"] = policy.facts()
        if policy.label and not s.label:
            scenario["label"] = policy.label
    return audit.build(d, strategy_id=book.strategy_id, config_hash=s.config_hash, scenario=scenario,
                       regime=env.facts() if env is not None else {"state": None},
                       inputs={"conditions": o.conditions, "reason": o.reason}, choice=choice, xcfg=xcfg,
                       time_exit=time_exit, warnings=list(o.warnings))


async def views(deps, roots: list[str], day: date, at: datetime, win, qcfg: dict | None) -> dict:
    """{root: View | the reason it could not be built}: today's 1-minute and the warm 15-minute bars, read once."""
    tokens = {r: deps.index_tokens.get(r) or deps.tokens.get(r) for r in roots}
    nifty = deps.index_tokens.get("NIFTY")
    wanted = sorted({t for t in [*tokens.values(), nifty] if t is not None})
    warm_from = shared.session.fetch_start(day - timedelta(days=int(qcfg["warm_days"]) if qcfg is not None else 0),
                                           schedule=deps.schedule)
    today = shared.session.fetch_start(day, schedule=deps.schedule)
    got = await asyncio.gather(*(deps.bars(t, "15m", warm_from) for t in wanted),
                               *(deps.bars(t, "1m", today) for t in wanted), return_exceptions=True)
    series, minutes = {}, {}
    for i, tok in enumerate(wanted):
        warm, mins = got[i], got[len(wanted) + i]
        if isinstance(warm, BaseException) or isinstance(mins, BaseException):
            _log.warning("option_lane_scenario_bars_unreadable token=%s", tok)
            continue
        series[tok] = my_strategies.series_of(warm or [], mins or [], day, deps.schedule)
        minutes[tok] = [b for b in (mins or []) if b.session == day]
    out = {}
    for root, tok in tokens.items():
        if tok is None:
            out[root] = f"no instrument token for {root}"
        elif tok not in series:
            out[root] = f"{root} bars could not be read"
        elif not minutes[tok]:
            out[root] = f"no {root} 1-minute bars today"
        else:
            fb = getattr(deps, "first_bar", None)
            out[root] = View(root, at, day, win.opened, minutes[tok], series[tok],
                             series.get(nifty) if nifty is not None else None, qcfg,
                             first_bar=fb(tok, day) if fb is not None else None)
    return out


async def run(at: datetime, deps, day: date, win, cfg: dict, xcfg: dict, book, began: float) -> list:
    """The scenario decisions of this close (runner.LaneResult each), written through ``deps.recorder``."""
    from ideas.ideas.option_lane import runner
    done = await asyncio.to_thread(deps.recorder.decided, day)   # store reads and writes off the event loop
    qcfg = qualify.settings(deps.params)
    now = deps.clock()
    minute = at.replace(second=0, microsecond=0)
    pending: list[tuple] = []   # (Decision, Outcome, env, choice, policy)
    env = None

    def refuse(o: evaluate.Outcome, key: str, check_name: str, words: str, close_at=None, policy=None) -> None:
        trigger = trigger_of(o, day, key, close_at or minute, o.spot or 0.0, o.invalidation or 0.0)
        if trigger.trigger_id in done or any(p[0].trigger.trigger_id == trigger.trigger_id for p in pending):
            return
        verdict = check.Verdict(False, check_name, True, words, {})
        pending.append((record.Decision(trigger, record.REFUSED, words, now, 0.0, verdict=verdict), o, env, None,
                        policy))

    for s in book.unavailable():   # an invalid entry switched on: refused once a session; the others run
        refuse(evaluate.Outcome(s, s.scenario_id, "-", evaluate.UNAVAILABLE, s.problem), "unavailable", DATA,
               f"Not alerted: scenario unavailable: {s.problem}")
    active = book.rules()
    if active and qcfg is None:
        for s in active:
            refuse(evaluate.Outcome(s, "-", "-", evaluate.DATA, ""), "no_qualification", DATA,
                   f"Not alerted: {s.scenario_id}: the lane's qualification block is off (no regime or trend reading)")
        active = []
    if active:
        nifty = deps.index_tokens.get("NIFTY")
        needed = int(qcfg["regime_bars"]) + int(book.regime_states["lookback_bars"])
        try:
            five = await qualify_read.nifty_regime_bars(deps, nifty, day, at, needed) if nifty is not None else []
        except Exception as exc:   # an unreadable series is an unknown regime: every scenario refuses with the reason
            _log.warning("option_lane_scenario_regime_bars_unreadable error=%s", type(exc).__name__)
            five = []
        env = regime_state.environment(five, at, int(qcfg["regime_bars"]), book.regime_states)
        if env.state == regime_state.UNKNOWN:
            for s in active:
                refuse(evaluate.Outcome(s, "-", "-", evaluate.DATA, env.change_reason), "regime_unknown", DATA,
                       f"Not alerted: {s.scenario_id}: {env.change_reason}")
            active = []
    runnable = []
    for s in active:
        ok, _why, policy = book.allowed(s, env.state)
        if ok:
            runnable.append((s, policy))
    # owner 16 Nov 2026 (every index root): a root the lane has no instrument for today (no token: an index without a
    # listed chain) is not watched, as the baseline's index rows; one with a token whose bars fail still refuses
    known = set(deps.index_tokens) | set(deps.tokens)
    roots = sorted({r for s, _ in runnable for r in s.settings["instruments"] if r in known})
    seen = await views(deps, roots, day, at, win, qcfg) if roots else {}
    setups: list[tuple] = []
    limit = cfg["max_retry_closes"]
    for s, policy in runnable:
        for root in (r for r in s.settings["instruments"] if r in known):
            view = seen.get(root)
            for side in s.settings["sides"]:
                if not isinstance(view, View):
                    refuse(evaluate.Outcome(s, root, side, evaluate.DATA, str(view)), "no_view", DATA,
                           f"Not alerted: {s.scenario_id} {root}: {view}", policy=policy)
                    continue
                o = evaluate.judge(s, view, side)
                if o.kind == evaluate.NONE:
                    continue
                if o.kind in (evaluate.DATA, evaluate.UNAVAILABLE):
                    refuse(o, f"data:{o.kind}", DATA, f"Not alerted: {o.reason}", policy=policy)
                    continue
                if math.floor((now - o.candle_close).total_seconds() / 60) > limit:
                    continue   # its own close decided it (or a restart missed it): never a late scenario alert
                if o.kind == evaluate.NOT_QUALIFIED:
                    refuse(o, f"candle:{o.candle_close.isoformat()}", NOT_QUALIFIED, o.reason, o.candle_close, policy)
                    continue
                setups.append((o, policy))
    # T-4333 (owner 21 Nov 2026: paper-only scenarios): a family that is paper only (family_standing) never takes an underlying and side from a live
    # scenario: it is judged after every live one, then by priority. Without this a paper-only R3 (priority 45) would take the close from the live S2A (60).
    standing = frozenset(await asyncio.to_thread(deps.paper_families)) if deps.paper_families is not None else frozenset()
    setups.sort(key=lambda pair: (f"SCENARIO_{pair[0].scenario.scenario_id}" in standing, pair[0].scenario.settings["priority"],
                                  pair[0].scenario.scenario_id))
    taken: set = set()
    spent: dict = {}
    priced: list[tuple] = []
    for o, policy in setups:
        s = o.scenario
        key = f"candle:{o.candle_close.isoformat()}"
        trigger = trigger_of(o, day, key, o.candle_close, o.spot, o.invalidation)
        if trigger.trigger_id in done:
            continue
        if (o.root, o.side) in taken:
            refuse(o, key, PRIORITY, f"Not alerted: {s.scenario_id}: a higher-priority scenario took {o.root} {o.side}"
                                     " on this close", o.candle_close, policy)
            continue
        # T-3693: the budget is per underlying and side (16 Nov: MIDCPNIFTY PE used S3's 2, so 4 other puts were refused)
        held = (trigger.family, o.root, o.side)
        if held not in spent:
            spent[held] = await asyncio.to_thread(deps.recorder.alerted_family, day, trigger.family, o.root, o.side)
        used = spent[held]
        budget = s.settings["risk"]["max_alerts_per_session"]
        if used >= budget:
            refuse(o, key, BUDGET, f"Not alerted: {s.scenario_id}: its {budget} alert(s) for today on {o.root} "
                                   f"{o.side} are used", o.candle_close, policy)
            continue
        taken.add((o.root, o.side))
        spent[held] = used + 1   # reserved before pricing: one close never overspends the budget
        contract, choice = await asyncio.to_thread(   # sessions to expiry read the calendar file: off the loop
            pick_contract.choose_detailed, trigger, deps.contracts.get(o.root) or [], day, deps.params, None,
            s.settings["contract"])
        priced.append((o, policy, trigger, contract, choice))
    wanted = {c.tradingsymbol: contract_payload(c) for _, _, _, c, _ in priced if c is not None}
    answers = await deps.quote_reader(list(wanted.values())) if wanted else {}
    for o, policy, trigger, contract, choice in priced:
        s = o.scenario
        now = deps.clock()
        if contract is None:
            words = f"Not alerted: no contract for the rule ({choice.get('why')})"
            pending.append((record.Decision(trigger, record.NO_CONTRACT, words, now, 0.0), o, env, choice, policy))
            continue
        verdict = check.retry_over(check.judge(answers.get(contract.tradingsymbol.upper()), contract_payload(contract),
                                               now, win.close, {**cfg, **s.settings["liquidity"]}),
                                   trigger.bar_close_at, now, cfg)
        decision = await asyncio.to_thread(runner._decision, trigger, contract, verdict, now, deps.params, None, None,
                                           xcfg, s.settings["exits"]["targets_r"])   # priced off the event loop
        pending.append((decision, o, env, choice, policy))
    # T-3362: the same fire-time checks as the baseline (ban list fails closed; results, risk and decay said)
    checked = await fire_context.check_all([p[0] for p in pending], deps, day, at,
                                           {p[0].trigger.trigger_id: getattr(p[2], "current", None) for p in pending})
    pending = [(d, *rest) for d, (_, *rest) in zip(checked, pending)]
    # T-4333: an alert of a paper only family is recorded and scored but silent (the baseline's lane_paper.mark): never an alert, never an inbox row
    standing = standing | lane_paper.without_edge((p[0] for p in pending), deps.edge_gate)   # owner 9 Dec 2026: live needs an edge
    pending = [(replace(d, state=lane_paper.PAPER) if d.state == record.ALERTED
                and (d.trigger.family in standing or (d.trigger.family, d.trigger.root) in standing
                or lane_paper.counter_trend(d)) else d, *rest) for d, *rest in pending]
    results = []
    for decision, o, env_, choice, policy in pending:
        decision = replace(decision, fired_at=deps.clock(), work_s=deps.monotonic() - began, window_end=win.end)
        decision = replace(decision, audit=audit_of(decision, book, o, env_, choice, xcfg, win, policy))
        written = await asyncio.to_thread(deps.recorder.record, decision)
        result = runner._result(decision, written)
        lane_log.log_result(result, cfg["hard_delay_s"])
        results.append(result)
    return results
