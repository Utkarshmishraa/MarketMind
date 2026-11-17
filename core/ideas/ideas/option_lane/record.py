"""Stage 5: the lane's one write, a single transaction on the ideas store's connection (WAL, busy timeout):

* an alert: the OPTION idea and its NEW_IDEA event (IdeaStore.record_lane_idea: no screen, no hold, no filter), its
  approval-queue row (Inbox.accept_in, which hands it to the one alert service, alerts.service.report_in: the Desk inbox
  and the phone) and one option_lane_log row;
* a refusal by one of the four checks: one option_lane_log row and one information row on the Desk ("Not alerted",
  with the quote), never a sound;
* a price that could not be read: one option_lane_log row (RETRY); the next close tries again.

Duplicates collapse three times: a trigger decided once (alerted or refused) is never decided again (``decided``), the
inbox and the alert service key on the event id, and (T-3286) a My strategy signal on a stock and side already alerted
by a My strategy this session joins that alert (``alerted_side``), and (T-4054) a signal of any rule on a contract whose
lane alert is still running joins that alert (``alerted_contract``). Every text is a label and its numbers.

MM-MVP-019 (owner 11 Nov 2026): every alert and every refusal carries its audit (``Decision.audit``, built by the
runner: regime, scenario, strategy id, config hash, inputs, contract choice, quote and liquidity facts, execution
prices, entry / stop / targets / time exit, maturity, warnings, reason). It is stored in the lane log's quote_json
under ``audit`` (the time exit also in levels_json) and rides on the Desk payload. Every alert and Desk row says it is
decision support only; an alert of a scenario that is not approved is titled with its maturity (EXPERIMENTAL).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import datetime

from ideas.clock import IST
from ideas.inbox import ALERT_ONLY
from ideas.ideas.lifecycle import HOLD_TO_CLOSE, HOLD_TO_NEXT_OPEN, HOLD_UNTIL, holds_overnight, open_idea, stable_id
from ideas.ideas.messages import IDEA_LINES_KEY, NOT_OFFERED_EVENT, exit_plan_line
from ideas.ideas.option_lane import paper as lane_paper
from ideas.ideas.option_lane.check import Verdict, lots
from ideas.ideas.option_lane.fire import MY_STRATEGY, Trigger
from ideas.ideas.simulate import contract_payload

ALERTED, REFUSED, RETRY, MISSED = "ALERTED", "REFUSED", "RETRY", "MISSED"
NO_CONTRACT, NO_LEVELS = "NO_CONTRACT", "NO_LEVELS"
PAPER = lane_paper.PAPER   # 17 Nov 2026: a source in paper mode, written as an alert but silent (option_lane/paper.py)
# T-3286 (owner 9 Nov 2026: My strategies fired on 150 stocks, up to 6 times a stock): a My strategy signal on a stock and
# side that already has its My strategy alert this session joins it: one lane log row naming that idea (stored REFUSED with
# failed_check same_side, so the log's state list is unchanged), no new idea or alert; the runner reports it as SAME_SIDE
SAME_SIDE, SAME_SIDE_CHECK = "SAME_SIDE", "same_side"
FINAL_STATES = (ALERTED, REFUSED, MISSED, NO_CONTRACT, NO_LEVELS)
LOG_ONLY_CHECKS = ("qualification", "daily_list_full", "regime",   # = qualify.QUALIFICATION, LIST_FULL, REGIME (T-3291)
                   "data",      # = check.DATA (review A F-2: our own bars read failed; tried again on a later close)
                   "quality",   # = check.QUALITY (owner 12 Nov 2026: the optional quality filters, never a Desk row)
                   "open_cap",  # = check.OPEN_CAP (owner 12 Nov 2026: max_open_alerts lane alerts still open)
                   # MM-MVP-015: a scenario not qualified, its runtime data unusable, its budget or close taken by a
                   # higher priority, or a baseline scenario switched off (runner.SCENARIO_CHECKS)
                   "scenario", "scenario_data", "scenario_budget", "scenario_priority", "scenario_off")
DECISION_SUPPORT = "Decision support only: MarketMind places no order."
SCENARIO = "scenario"   # the source of a scenario trigger (option_lane.scenarios)
PAYLOAD_KEY = "option_lane"
SOURCE_WORDS = {"watchlist": "Watchlist", "index": "Index", MY_STRATEGY: "My strategy", "scenario": "Scenario",
                "scanner": "Scanner (experimental)", "shock": "F&O breakout/breakdown",   # T-3704: shock
                "index_expansion": "Index breakout/breakdown"}   # owner 16 Nov 2026: option_lane/expansion.py


@dataclass(frozen=True)
class Decision:
    trigger: Trigger
    state: str
    words: str
    fired_at: datetime
    work_s: float
    contract: object = None          # shared.contracts.option_contract.Contract
    verdict: Verdict | None = None
    entry: float | None = None
    stop: float | None = None
    targets: tuple = ()
    strategy: object = None          # my_strategies.Strategy of a My strategy trigger
    strategy_detail: dict | None = None
    window_end: datetime | None = None   # the last moment the alert is takeable (the time check's limit)
    audit: dict | None = None            # MM-MVP-019: the decision's audit (runner._audit)
    hold_to_close: bool = False          # owner 12 Nov 2026 (option_lane.exit_plan close): the idea is held to the close
    context: dict | None = None          # T-3362: fire-time facts (fire_context: risk, IV, decay, results, market)
    stop_note: str | None = None         # review 17 Nov P0: the plan stop is capped (options.OptionLevels.stop_note)

    @property
    def maturity_words(self) -> str:
        """'EXPERIMENTAL' / 'SHADOW-VALIDATED' for a scenario not approved; '' otherwise."""
        return str(((self.audit or {}).get("scenario") or {}).get("label") or "")

    @property
    def delay_s(self) -> float:
        return round((self.fired_at - self.trigger.bar_close_at).total_seconds(), 1)


def _price(value) -> str:
    return "?" if value is None else f"{value:g}"


def label(decision: Decision) -> str:
    """'NIFTY 25100 CE · entry 182 · stop 150 · T1 230 · OI 4.2k lots · spread 0.6% · 5 s'."""
    t, c, facts = decision.trigger, decision.contract, (decision.verdict.facts if decision.verdict else {})
    name = f"{c.underlying} {c.strike:g} {c.option_type}" if c is not None else f"{t.root} {t.side}"
    parts = [decision.maturity_words, name] if decision.maturity_words else [name]
    if decision.entry is not None:
        parts += [f"entry {_price(decision.entry)}", f"stop {_price(decision.stop)}"]
        if decision.targets:
            parts.append(f"T1 {_price(decision.targets[0])}")
    elif facts.get("ask") is not None:
        parts.append(f"ask {_price(facts['ask'])}")
    if facts.get("oi_lots") is not None:
        parts.append(f"OI {lots(facts['oi_lots'])} lots")
    if facts.get("half_spread_pct") is not None:
        parts.append(f"spread {facts['half_spread_pct']:g}%")
    cost = ((decision.audit or {}).get("execution") or {}).get("est_cost_words")
    if cost and decision.entry is not None:
        parts.append(cost)
    parts.append(f"{decision.delay_s:.0f} s")
    return " · ".join(parts)


# Review A F-1 (P0, 17 Nov 2026; live 16 Nov: all 13 lane alerts of the session were held, never sent, and still ended
# their level for the day): an ALERTED decision on the live store is HELD for the confirmation step (alerts/service.
# _hold_for_confirmation: a CONFIRMING track). It counts against the once-a-day rules, the budgets and the caps while it
# is sent or still confirming; once its track ends NOT_CONFIRMED with nothing sent (sent_at empty) it never counted:
# its level, its same-side slot, its scenario budget and its cap slot are free again. decided_ids names it NOT_SENT
# (fire.RETRIED_AFTER: tried again on a later close, as a price-read failure). The lifecycle is the one record of
# "sent"; the lane log keeps the decision as it was taken.
NOT_SENT = "NOT_SENT"
_NOT_SENT_SQL = ("SELECT COUNT(*) > 0 FROM alert_lifecycle a WHERE a.session=l.session AND a.idea_id=l.idea_id AND"
                 " a.state='NOT_CONFIRMED' AND a.sent_at IS NULL")


def _unsent(conn) -> str:
    """The SQL test of a lane log row ``l`` whose held alert ended never sent ('0' on a store with no lifecycle)."""
    has = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alert_lifecycle'").fetchone()
    return f"({_NOT_SENT_SQL})" if has is not None else "0"


def decided(conn, mode: str, session: str, trigger_id: str) -> bool:
    """The trigger already has a final decision (alerted or refused) in this store."""
    marks = ",".join("?" * len(FINAL_STATES))
    return conn.execute(f"SELECT 1 FROM option_lane_log WHERE mode=? AND session=? AND trigger_id=? AND state IN ({marks})"
                        " LIMIT 1", (mode, session, trigger_id, *FINAL_STATES)).fetchone() is not None


def alerted_side(conn, mode: str, session: str, root: str, side: str) -> str | None:
    """The idea id of the session's first My strategy alert on this stock and side that was sent or is still
    confirming, or None (one held and never sent is no alert to join: review A F-1)."""
    row = conn.execute(f"SELECT idea_id FROM option_lane_log l WHERE mode=? AND session=? AND source=? AND symbol=?"
                       f" AND side=? AND state=? AND NOT {_unsent(conn)} ORDER BY fired_at LIMIT 1",
                       (mode, session, MY_STRATEGY, root, side, ALERTED)).fetchone()
    return None if row is None else row[0]


# T-4054 (owner 17 Nov 2026: "Buy SAGILITY NOV 45 CE- multiple such alerts"): one contract = one card and one alert. A
# signal of ANY source on a contract and side that already has a lane alert running this session (sent or still
# confirming, and not yet at its own exit: owner 16 Nov "Keep until exit") joins that alert like a same-side My strategy
# signal: one lane log row naming its idea, no new idea, card or alert. After that alert's own exit (CLOSED / EXPIRED) a
# new setup on the contract is a new trade and alerts again.
_ENDED_SQL = ("SELECT COUNT(*) > 0 FROM alert_lifecycle a WHERE a.session=l.session AND a.idea_id=l.idea_id AND"
              " a.state IN ('CLOSED','EXPIRED')")


def alerted_contract(conn, mode: str, session: str, tradingsymbol: str | None) -> str | None:
    """The idea id of the session's first lane alert on this contract (a lane alert is always a buy) that was sent or is
    still confirming and has not reached its own exit, or None."""
    if not tradingsymbol:
        return None
    ended = f"({_ENDED_SQL})" if _unsent(conn) != "0" else "0"
    # the idea itself closed (stop, target, time exit): the store's own record, also where no Desk pass runs (a replay)
    ended += " OR (SELECT COUNT(*) > 0 FROM ideas i WHERE i.idea_id=l.idea_id AND i.status='CLOSED')"
    row = conn.execute(f"SELECT idea_id FROM option_lane_log l WHERE mode=? AND session=? AND tradingsymbol=? AND state=?"
                       f" AND idea_id IS NOT NULL AND NOT {_unsent(conn)} AND NOT ({ended}) ORDER BY fired_at LIMIT 1",
                       (mode, session, tradingsymbol, ALERTED)).fetchone()
    return None if row is None else row[0]


def rule_name(source: str | None, family: str | None, strategies=None) -> str:
    """T-4054: a rule's plain name for the card's "rules that agree" line: a My strategy setup by its own name, any other
    rule by its source's words and its family in lower-case words ("Index · staged breakout"). Never a code."""
    if source == MY_STRATEGY:
        found = strategies.by_family(family) if strategies is not None else None
        return found.name if found is not None else SOURCE_WORDS[MY_STRATEGY]
    words = SOURCE_WORDS.get(str(source or ""), "")
    fam = str(family or "").lower().replace("_", " ").strip()
    return " · ".join(x for x in (words, fam) if x) or "Rule"


_NAMES: dict = {}


def strategy_names():
    """The setups file as my_strategies.parse_file reads it, for the rules' names only (every Desk build asks: read again
    only when the file changed); None when it cannot be read (a My strategy is then named by its source)."""
    try:
        import os
        from pathlib import Path
        from ideas.ideas import my_strategies
        path = Path(os.environ.get(my_strategies.CONFIG_ENV) or my_strategies.DEFAULT_CONFIG)
        stamp = (str(path), path.stat().st_mtime_ns)
        if _NAMES.get("stamp") != stamp:
            _NAMES.update(stamp=stamp, settings=my_strategies.parse_file(path))
        return _NAMES["settings"]
    except Exception:  # noqa: BLE001 - names only
        return None


def agreeing(store, session: str) -> dict[str, list[str]]:
    """T-4054: {idea id: the plain names of the rules that agree on its alert, first first}: the rule that alerted and
    every later signal that joined it (same contract, or a same-side My strategy). One name per rule (a rule firing again
    on a later close is the same rule)."""
    strategies = strategy_names()
    with store.connect() as conn:
        rows = conn.execute("SELECT idea_id, source, family FROM option_lane_log WHERE mode=? AND session=? AND idea_id IS"
                            " NOT NULL AND (state=? OR (state=? AND failed_check=?)) ORDER BY fired_at, id",
                            (store.mode, session, ALERTED, REFUSED, SAME_SIDE_CHECK)).fetchall()
    out: dict[str, list[str]] = {}
    for idea_id, source, family in rows:
        names = out.setdefault(str(idea_id), [])
        name = rule_name(source, family, strategies)
        if name not in names:
            names.append(name)
    return out


def decided_ids(store, session: str) -> dict[str, str]:
    """{trigger id: its failed check when REFUSED, NOT_SENT when ALERTED but its held alert ended never sent, else its
    state} of every trigger of ``session`` with a final decision (one read per close; owner 16 Nov 2026: the check says
    whether a refused index level is tried again, fire.py)."""
    marks = ",".join("?" * len(FINAL_STATES))
    with store.connect() as conn:
        rows = conn.execute(f"SELECT trigger_id, state, failed_check, {_unsent(conn)} FROM option_lane_log l WHERE"
                            f" mode=? AND session=? AND state IN ({marks}) ORDER BY id",
                            (store.mode, session, *FINAL_STATES)).fetchall()
    return {r[0]: (r[2] if r[1] == REFUSED and r[2] else NOT_SENT if r[1] == ALERTED and r[3] else r[1]) for r in rows}


def retrying(store, session: str) -> dict[str, datetime]:
    """The triggers of ``session`` still being retried (a RETRY row, no final decision), with their FIRST candle close:
    a restart reads them back, so a retried trigger keeps its first candle and its retry limit counts from it."""
    marks = ",".join("?" * len(FINAL_STATES))
    with store.connect() as conn:
        rows = conn.execute(f"SELECT trigger_id, MIN(bar_close_at) FROM option_lane_log WHERE mode=? AND session=? AND"
                            f" state=? AND trigger_id NOT IN (SELECT trigger_id FROM option_lane_log WHERE mode=? AND"
                            f" session=? AND state IN ({marks})) GROUP BY trigger_id",
                            (store.mode, session, RETRY, store.mode, session, *FINAL_STATES)).fetchall()
    return {r[0]: datetime.fromisoformat(r[1]) for r in rows}


def _log(conn, mode: str, d: Decision, idea_id: str | None = None, event_id: str | None = None) -> None:
    t = d.trigger
    facts = dict(d.verdict.facts) if d.verdict else {}
    levels = {"entry": d.entry, "stop": d.stop, "targets": list(d.targets)}
    if d.audit is not None:
        facts["audit"] = d.audit
        levels["time_exit"] = (d.audit.get("levels") or {}).get("time_exit")
    if d.context:
        facts["context"] = d.context
    conn.execute("INSERT INTO option_lane_log (mode, session, trigger_id, state, failed_check, words, source, family,"
                 " symbol, side, level, bar_close_at, fired_at, delay_s, work_s, tradingsymbol, quote_json, levels_json,"
                 " idea_id, event_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (mode, t.bar_close_at.astimezone(IST).date().isoformat(), t.trigger_id, d.state,
                  d.verdict.failed if d.verdict else None, d.words, t.source, t.family, t.root, t.side, t.level,
                  t.bar_close_at.isoformat(), d.fired_at.isoformat(), d.delay_s, round(d.work_s, 3),
                  getattr(d.contract, "tradingsymbol", None), json.dumps(facts, sort_keys=True, default=str),
                  json.dumps(levels, default=str), idea_id, event_id))


def _lane_facts(d: Decision, row_label: str) -> dict:
    t = d.trigger
    return {"source": t.source, "source_words": SOURCE_WORDS.get(t.source, t.source), "grade": t.grade,
            "level": t.level, "bar_close_at": t.bar_close_at.isoformat(), "fired_at": d.fired_at.isoformat(),
            "delay_s": d.delay_s, "check": "passed" if d.state in (ALERTED, PAPER) else "failed", "state": d.state,
            "failed_check": d.verdict.failed if d.verdict else None, "words": d.words, "label": row_label,
            "quote": dict(d.verdict.facts) if d.verdict else {},
            "window_end": d.window_end.isoformat() if d.window_end else None,
            "maturity": d.maturity_words or None, "decision_support": DECISION_SUPPORT, "audit": d.audit,
            "context": d.context}


def record(store, d: Decision) -> dict:
    """Write one decision; returns {state, idea_id, event_id, inbox} (``inbox``: the new Desk row or None)."""
    t = d.trigger
    session = t.bar_close_at.astimezone(IST).date()
    row_label = label(d)
    with store.connect() as conn:
        if d.state != RETRY and decided(conn, store.mode, session.isoformat(), t.trigger_id):
            return {"state": "DUPLICATE", "idea_id": None, "event_id": None, "inbox": None}
        if d.state == RETRY:
            _log(conn, store.mode, d)
            return {"state": RETRY, "idea_id": None, "event_id": None, "inbox": None}
        if d.state == ALERTED:
            first = alerted_side(conn, store.mode, session.isoformat(), t.root, t.side) if t.source == MY_STRATEGY else None
            words = f"Joins today's {t.root} {t.side} My strategy alert"
            if first is None:   # T-4054: one contract = one alert, whichever rule fired first
                first = alerted_contract(conn, store.mode, session.isoformat(), getattr(d.contract, "tradingsymbol", None))
                words = f"Another rule agrees: joins today's {getattr(d.contract, 'tradingsymbol', '')} alert"
            if first is not None:
                joined = replace(d, state=REFUSED, words=words,
                                 verdict=Verdict(False, SAME_SIDE_CHECK, True, words, dict(d.verdict.facts) if d.verdict else {}))
                _log(conn, store.mode, joined, idea_id=first)
                return {"state": SAME_SIDE, "idea_id": first, "event_id": None, "inbox": None}
        if d.state != ALERTED and d.verdict is not None and d.verdict.failed in LOG_ONLY_CHECKS:
            # T-3291: a trigger that did not qualify, or past the session's short list, is the lane log's alone: the
            # Desk keeps the short list (no "Not alerted" row for each of them), the log keeps every reason
            _log(conn, store.mode, d)
            return {"state": d.state, "idea_id": None, "event_id": None, "inbox": None}
        contract = contract_payload(d.contract) if d.contract is not None else None
        facts = _lane_facts(d, row_label)
        paper = d.state == PAPER
        if d.state not in (ALERTED, PAPER):
            event_id = stable_id("option_lane", t.trigger_id, "not_alerted")
            item = store.inbox.accept_in(
                conn, event_id=event_id, source="IDEAS", category="OPTION_IDEA", title=f"{row_label} · {d.words}",
                message="\n".join([row_label, d.words, DECISION_SUPPORT]),
                payload={"event_type": NOT_OFFERED_EVENT, "mode": "ALERT", "kind": "OPTION", "symbol": t.root,
                         "side": "BUY", "contract": contract, "price": d.entry, PAYLOAD_KEY: facts,
                         "detail": {"reason": "option_lane", "why": d.words, "bar_time": t.bar_close_at.isoformat()}},
                symbol=t.root, event_at=t.bar_close_at.isoformat(), status=ALERT_ONLY)
            _log(conn, store.mode, d, event_id=event_id)
            return {"state": d.state, "idea_id": None, "event_id": event_id, "inbox": item}
        idea = open_idea(
            idea_id=stable_id("option_lane", "idea", t.trigger_id), kind="OPTION", symbol=t.root, side="BUY",
            family=t.family, horizon="OPTION", entry=d.entry, entry_at=t.bar_close_at, stop=d.stop,
            targets=list(d.targets), reasons=[f"{SOURCE_WORDS.get(t.source, t.source)} · {t.grade}"],
            opened_session=session, contract=contract, underlying_invalidation=t.invalidation)
        first = idea.events[0]
        first.detail.update({PAYLOAD_KEY: facts, "words": row_label})
        lines = [f"{SOURCE_WORDS.get(t.source, t.source)} · {t.grade}"]
        words = lane_paper.silence(idea, facts, lines) if paper else d.words   # no alert fact, no later inbox event
        if d.strategy is not None:
            if d.strategy.holds_to_next_open:
                idea.exit_state[HOLD_TO_NEXT_OPEN] = True
            elif d.strategy.hold_sessions:
                idea.exit_state[HOLD_UNTIL] = d.strategy.exit_session(session).isoformat()
            if d.strategy_detail:
                from ideas.ideas import my_strategies
                first.detail[my_strategies.DETAIL_KEY] = d.strategy_detail
                lines = [f"{SOURCE_WORDS[MY_STRATEGY]} · {d.strategy.name} · {t.grade}"]
        if d.hold_to_close and not holds_overnight(idea.exit_state):   # owner 12 Nov 2026: option_lane.exit_plan close
            idea.exit_state[HOLD_TO_CLOSE] = True
            lines.append(exit_plan_line(list(d.targets), float(d.stop), at_close=True))
        if d.stop_note:
            lines.append(d.stop_note)
            facts["stop_note"] = d.stop_note
        if d.context:   # T-3362: risk in rupees, IV and decay, results before expiry, a trade against the market
            from ideas.ideas.option_lane.fire_context import lines as context_lines
            lines += context_lines(d.context)
        store.record_lane_idea(conn, idea, d.fired_at)
        if not paper and getattr(store, "mode", "LIVE") == "LIVE" and getattr(store, "desk_confirms", True):
            # T-3549 (owner 14 Nov 2026): on the live store the alert waits for the Desk's confirmation step (two passing
            # re-checks on a fresh quote, alerts.yaml lifecycle) before it sounds; the replay sandbox has no Desk pass,
            # so its alert is decided here as before (backtest/sandbox/lifecycle_replay.py replays the step itself).
            # T-3558: the sandbox runs the LIVE store on a copy, so mode alone never told them apart: run_day sets
            # desk_confirms False on its store (an unmarked store still holds: the live default fails closed)
            from ideas.alerts import lifecycle
            facts["confirm_first"] = bool(lifecycle.load()["confirm_lane"])
        payload = {"idea_id": idea.idea_id, "event_type": first.type, "price": first.price, "detail": first.detail,
                   "mode": "ALERT", "kind": "OPTION", "symbol": t.root, "side": "BUY", "contract": contract,
                   PAYLOAD_KEY: facts, IDEA_LINES_KEY: lines}
        # T-3358: a My strategy alert names its evidence grade in its title (the alert box and the browser notification)
        graded = f"{SOURCE_WORDS[MY_STRATEGY]} · {t.grade} · " if t.source == MY_STRATEGY else ""
        item = store.inbox.accept_in(conn, event_id=first.event_id, source="IDEAS", category="OPTION_IDEA",
                                     title=f"{graded}{row_label} · {words}",
                                     message="\n".join([row_label, *lines, words, DECISION_SUPPORT]),
                                     payload=payload, symbol=t.root, event_at=t.bar_close_at.isoformat())
        _log(conn, store.mode, lane_paper.logged(d, REFUSED) if paper else d, idea_id=idea.idea_id, event_id=first.event_id)
        return {"state": d.state, "idea_id": idea.idea_id, "event_id": first.event_id, "inbox": item}


def alerted_count(store, session: str) -> int:
    """The session's lane alerts (ALERTED rows of option_lane_log, sent or still confirming): the short list's count
    (T-3291)."""
    with store.connect() as conn:
        return int(conn.execute(f"SELECT COUNT(DISTINCT trigger_id) FROM option_lane_log l WHERE mode=? AND session=?"
                                f" AND state=? AND NOT {_unsent(conn)}", (store.mode, session, ALERTED)).fetchone()[0])


def alerts_of(store, session: str) -> list[dict]:
    """Owner 12 Nov 2026 (option_lane.max_open_alerts): the session's lane alerts from the lane's own log, oldest first:
    {trigger_id, symbol (the option root), side, tradingsymbol, fired_at, entry, stop, t1}. Alerts on the owner's own
    positions never pass through the lane, so they are never here; nor is one held and never sent (review A F-1)."""
    with store.connect() as conn:
        rows = conn.execute(f"SELECT trigger_id, symbol, side, tradingsymbol, MIN(fired_at) AS fired_at, levels_json FROM"
                            f" option_lane_log l WHERE mode=? AND session=? AND state=? AND NOT {_unsent(conn)}"
                            f" GROUP BY trigger_id ORDER BY fired_at, trigger_id", (store.mode, session, ALERTED)).fetchall()
    out = []
    for r in rows:
        levels = json.loads(r["levels_json"] or "{}")
        targets = levels.get("targets") or []
        out.append({"trigger_id": r["trigger_id"], "symbol": r["symbol"], "side": r["side"],
                    "tradingsymbol": r["tradingsymbol"],
                    "fired_at": datetime.fromisoformat(r["fired_at"]), "entry": levels.get("entry"),
                    "stop": levels.get("stop"), "t1": targets[0] if targets else None})
    return out


def session_setups(store, session: str) -> list[dict]:
    """T-3405: the session's lane triggers the Desk counts as setups, one per trigger (its final decision):
    {trigger_id, state, failed_check, symbol, event_id, bar_close_at, words, family, source, side, tradingsymbol, fired_at,
    idea_id}. An
    alert, or one not alerted for a trading check; a trigger that did not qualify (LOG_ONLY_CHECKS) or joined a same-side
    alert is the lane log's alone. Review A F-1: an alert also carries ``sent`` (its alert went out, or no confirmation
    step held it), ``held`` (its track's state: CONFIRMING / NOT_CONFIRMED / ..., None when it has none) and
    ``held_reason`` (the last failing re-check), so the Desk never says "Alert sent" for one that was not."""
    marks = ",".join("?" * len(FINAL_STATES))
    with store.connect() as conn:
        has = _unsent(conn) != "0"
        track = ("a.state AS held, a.sent_at AS held_sent_at, a.reason AS held_reason" if has
                 else "NULL AS held, NULL AS held_sent_at, NULL AS held_reason")
        join = " LEFT JOIN alert_lifecycle a ON a.session=l.session AND a.idea_id=l.idea_id" if has else ""
        rows = conn.execute(f"SELECT l.trigger_id, l.state, l.failed_check, l.symbol, l.event_id, l.bar_close_at, l.words,"
                            f" l.family, l.source, l.side, l.tradingsymbol, l.fired_at, l.idea_id, {track} FROM option_lane_log l"
                            f"{join} WHERE l.mode=? AND l.session=? AND l.state IN ({marks}) ORDER BY l.id",
                            (store.mode, session, *FINAL_STATES)).fetchall()
    last = {}
    for r in rows:
        row = dict(r)
        sent_at = row.pop("held_sent_at")
        row["sent"] = row["state"] == ALERTED and (row["held"] is None or bool(sent_at))
        last[row["trigger_id"]] = row
    skip = (*LOG_ONLY_CHECKS, SAME_SIDE_CHECK)
    return [r for r in last.values() if r["state"] == ALERTED or r["failed_check"] not in skip]


def alerted_family_count(store, session: str, family: str, root: str, side: str) -> int:
    """The session's lane alerts of one family on one underlying and side (a scenario's risk budget, MM-MVP-014;
    T-3693: per underlying and side, was the family's across every root). One held and never sent frees its budget."""
    with store.connect() as conn:
        return int(conn.execute(f"SELECT COUNT(DISTINCT trigger_id) FROM option_lane_log l WHERE mode=? AND session=?"
                                f" AND state=? AND family=? AND symbol=? AND side=? AND NOT {_unsent(conn)}",
                                (store.mode, session, ALERTED, family, root, side)).fetchone()[0])


def alert_counts(store, session: str) -> dict:
    """Review A F-1: the session's lane alerts decided vs sent (for the System page): {decided, sent, confirming,
    not_sent}. ``decided``: ALERTED decisions; ``sent``: their alert went out (or no confirmation step held it);
    ``confirming``: held, still on the confirmation step; ``not_sent``: held and ended never sent."""
    out = {"decided": 0, "sent": 0, "confirming": 0, "not_sent": 0}
    for r in session_setups(store, session):
        if r["state"] != ALERTED:
            continue
        out["decided"] += 1
        key = "sent" if r["sent"] else "not_sent" if r["held"] == "NOT_CONFIRMED" else "confirming"
        out[key] += 1
    return out


class StoreRecorder:
    """types.Recorder on an ideas store (IdeaStore: the live store, or a replay's sandbox copy)."""

    def __init__(self, store) -> None:
        self.store = store

    def decided(self, session) -> dict[str, str]:
        return decided_ids(self.store, session.isoformat())

    def retrying(self, session) -> dict[str, datetime]:
        return retrying(self.store, session.isoformat())

    def record(self, decision: Decision) -> dict:
        return record(self.store, decision)

    def alerted(self, session) -> int:
        return alerted_count(self.store, session.isoformat())

    def alerted_family(self, session, family: str, root: str, side: str) -> int:
        return alerted_family_count(self.store, session.isoformat(), family, root, side)

    def alerts(self, session) -> list[dict]:
        return alerts_of(self.store, session.isoformat())

    def signal_rows(self, session) -> list[dict]:   # T-3842: the sent alerts whose own signal is re-checked
        from ideas.ideas.option_lane import signal_hold
        return signal_hold.sent_rows(self.store, session.isoformat())

    def counts(self, session) -> dict:
        return alert_counts(self.store, session.isoformat())
