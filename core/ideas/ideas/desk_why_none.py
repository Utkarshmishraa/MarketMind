"""Why no idea is ready (split from ideas.ideas.desk_action, T-4133): the counts of the Desk's "why none" read by asset
lane and reason, and the options-lane setups it lists with their plain state words. Logic role: pure functions of the
rows the caller passes; no I/O; the time is the caller's ``now``."""
from __future__ import annotations

from datetime import datetime
from shared.session import IST
from ideas.ideas.desk_row_kinds import ASSET_LANES, ASSET_LANE_WORDS, _hhmm, asset_lane


LANE_GROUP = {"price": "no_price", "spread": "liquidity", "oi": "liquidity", "time": "too_late",
              "paper": "paper"}   # 17 Nov 2026: a lane source in paper mode (option_lane fire.PAPER, paper_only.LANE_GROUP)


# T-2431 (owner 30 Oct 2026): why no card is Ready to take, counted by the step of the one rule above that stopped each
# of today's setups. The ONE place these groups are put in words (T-1474: plain words, no codes); equal counts are
# listed in this order.
NOT_READY_WORDS = {
    "backtest": "held by the backtest", "paper_only": "paper only (options are being rebuilt)",
    "paper": "on paper (the rule is measured before it alerts)",
    "near_exit": "too close to the plan exit", "approved": "already approved", "not_open": "no longer open",
    "too_late": "too late to enter", "market_closed": "market closed", "expiry": "contract expiring",
    "liquidity": "failed liquidity", "risk": "failed a risk check", "no_price": "no live price",
    "stopped": "already through the stop", "waiting": "entry not reached yet",
    "against_market": "against the market now", "missed": "missed (arrived late)", "chased": "premium already ran",
    "target_hit": "target already hit",
    "unreadable": "readiness rules unreadable",
    "against_trend": "contradicted by direction now", "against_day": "not with the NIFTY day",
    "ended": "alerted and already ended", "no_contract": "no contract or levels",
    "not_sent": "decided but not sent (did not hold on the re-check)",
    "signal_failed": "its own signal no longer holds", "signal_unchecked": "its own signal not re-checked",   # T-3842
}


# T-3405: a lane trigger with no row in the queue now, by its logged decision (an alert's row lapses when its idea ends)
LANE_STATE_GROUP = {"ALERTED": "ended", "MISSED": "missed", "NO_CONTRACT": "no_contract", "NO_LEVELS": "no_contract"}


NOT_SENT_GROUP = "not_sent"   # review A F-1: an ALERTED decision held for confirmation that ended never sent


def _held_unsent(t: dict) -> bool:
    """A lane trigger decided ALERTED whose held alert ended never sent (record.session_setups: sent / held)."""
    return t.get("state") == "ALERTED" and t.get("sent") is False and t.get("held") == "NOT_CONFIRMED"


def lane_setups(triggers: list | None, seen: list) -> list:
    """T-3405 (live 12 Nov: 'No setups today yet' while 6 My strategy signals had fired): the options lane's triggers of
    the session (record.session_setups: My strategy, index and watchlist alerts, and those not alerted for a trading
    check) that have no row among ``seen``, as (row, why group) pairs for why_none. The queue holds only rows still
    open, so an alert whose idea ended and a not-alerted row were never counted."""
    shown = {item.get("event_id") for item, _group in seen if isinstance(item, dict)}
    out = []
    for t in triggers or []:
        if t.get("event_id") and t["event_id"] in shown:
            continue
        group = (NOT_SENT_GROUP if _held_unsent(t) else LANE_STATE_GROUP.get(str(t.get("state")))
                 or LANE_GROUP.get(str(t.get("failed_check")), "liquidity"))
        out.append(({"category": "OPTION_IDEA", "symbol": t.get("symbol"), "event_at": t.get("bar_close_at"),
                     "event_id": t.get("event_id"), LANE_ROW_KEY: _lane_row(t)}, group))
    return out


LANE_ROW_KEY = "lane_row"


LANE_STATE_WORD = {"ALERTED": "Ended", "MISSED": "Missed", "REFUSED": "Not alerted", "NO_CONTRACT": "Not alerted",
                   "NO_LEVELS": "Not alerted"}


def _lane_row(t: dict) -> dict:
    """T-3472 (owner 13 Nov 2026: "index and stock options shows 0 since long time"): the facts the Desk shows for a lane
    trigger that has no queue row (an alert whose idea ended, a missed or refused one): what, when, and its own words."""
    state = str(t.get("state") or "")
    words = str(t.get("words") or "")
    status = LANE_STATE_WORD.get(state, "Not alerted")
    if state == "ALERTED" and t.get("sent") is False:
        # review A F-1 (P0): decided at the close, held for the confirmation step, never sent: never "Alert sent"
        decided_at = _hhmm(t.get("fired_at") or t.get("bar_close_at")) or "the close"
        if t.get("held") == "NOT_CONFIRMED":
            why = str(t.get("held_reason") or "").strip().rstrip(".") or "it did not hold on the re-check"
            status, words = "Not alerted", f"Decided at {decided_at}, not sent: {why}"
        else:
            status, words = "Confirming", f"Decided at {decided_at}, not sent yet: confirming on a fresh quote"
    elif state == "ALERTED":
        words = f"Alerted; the idea has ended. {words}".strip()
    elif t.get("failed_check") == "paper":   # 17 Nov 2026: a lane source in paper mode: recorded, never alerted
        status = "Paper"
    from ideas.ideas.option_lane.agree import MY_STRATEGY, rule_name, strategy_names
    mine = t.get("source") == MY_STRATEGY
    return {"trigger_id": t.get("trigger_id"), "symbol": t.get("symbol"), "tradingsymbol": t.get("tradingsymbol"),
            "side": t.get("side"), "status": status, "words": words,
            "at": t.get("bar_close_at"), "idea_id": t.get("idea_id"),
            # T-4054: the rule's plain name: one card per contract names the rules that fired on it
            "rule": rule_name(t.get("source"), t.get("family"), strategy_names() if mine else None)}


def _row_day(item: dict):
    """The IST date of a row's event (event_at, else received_at); None when it has neither."""
    for key in ("event_at", "received_at"):
        try:
            return datetime.fromisoformat(str(item.get(key)).replace("Z", "+00:00")).astimezone(IST).date()
        except (TypeError, ValueError):
            continue
    return None


def why_none(seen: list, now: datetime, lane: list | None = None) -> dict:
    """{setups, ready, counts [{reason, count}], text}: today's setups (the IST session date of ``now``, from
    ideas.clock) of every segment, counted by why group from ``seen`` (stamp). A row with no group (test data,
    an index plan) is no setup; one card per idea is already the queue's rule. ``text`` is the one plain line ("12
    setups today: 9 held by the backtest, 2 too late to enter, 1 failed liquidity"; "No setups today yet." when there
    were none). The Desk shows it only while nothing is Ready to take. ``lane`` (T-3405): the session's options lane
    triggers (record.session_setups); those with no queue row are counted too (lane_setups)."""
    today = now.astimezone(IST).date()
    todays = [(item, group) for item, group in [*seen, *lane_setups(lane, seen)]
              if group is not None and _row_day(item) == today]
    out = _why_none_of(todays)
    # T-2951: the same count per asset lane (index options first), so the index ideas' reasons are never buried
    lanes = {}
    for lane in ASSET_LANES:
        rows = [(item, group) for item, group in todays if (item.get("asset_lane") or asset_lane(item)) == lane]
        if rows:
            lanes[lane] = {**_why_none_of(rows), "label": ASSET_LANE_WORDS[lane]}
    out["by_lane"] = lanes
    # T-3472: today's lane setups with no queue row, for the Desk's info rows under the option buttons
    rows = [item[LANE_ROW_KEY] for item, _group in todays if isinstance(item.get(LANE_ROW_KEY), dict)]
    if rows:
        out["lane_rows"] = sorted(rows, key=lambda r: str(r.get("at") or ""), reverse=True)   # newest first; a session has a few dozen
    return out


def _why_none_of(rows: list) -> dict:
    """``why_none``'s count of (row, group) pairs already cut to today's setups."""
    tally: dict[str, int] = {}
    ready = 0
    for _item, group in rows:
        if group == "take":
            ready += 1
        else:
            tally[group] = tally.get(group, 0) + 1
    setups = ready + sum(tally.values())
    if not setups:
        return {"setups": 0, "ready": 0, "counts": [], "text": "No setups today yet."}
    order = list(NOT_READY_WORDS)
    counts = [{"reason": NOT_READY_WORDS[g], "count": n}
              for g, n in sorted(tally.items(), key=lambda kv: (-kv[1], order.index(kv[0])))]
    parts = ([f"{ready} ready to take"] if ready else []) + [f"{c['count']} {c['reason']}" for c in counts]
    return {"setups": setups, "ready": ready, "counts": counts,
            "text": f"{setups} setup{'' if setups == 1 else 's'} today: {', '.join(parts)}"}
