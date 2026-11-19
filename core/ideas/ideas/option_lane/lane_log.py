"""The options alert lane's log lines (T-4018, Logs page 17 Nov 2026: about 90 lines "Option lane decision · ZYDUSLIFE" at
WARN in 45 minutes, no reason shown).

Each decision's detail is a DEBUG line (the lane log holds every decision). The routine outcomes are ONE counted INFO
line per close (``log_close``), its reasons in the message itself. A WARN only for what the owner should look at: an
alert (sent, or paper) decided later than option_lane.hard_delay_s after its candle, with how late and why
(``log_result``). Logging only; nothing here decides anything.
"""
from __future__ import annotations

import logging
from datetime import datetime

from ideas.clock import IST
from ideas.ideas.option_lane import check, fire, fire_context, qualify, record
from ideas.ideas.option_lane.types import LaneResult

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
FINAL = (record.ALERTED, record.REFUSED, record.PAPER)   # decisions whose delay is the lane's (a missed trigger was seen late)
SENT = (record.ALERTED, record.PAPER)   # the decisions the owner hears (or would, paper): a late one is a WARN
# the counted line's words for why a decision was not sent (the lane log's failed_check, else its state)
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


def log_result(r: LaneResult, hard_s: float) -> None:
    """One decision: its detail at DEBUG; a WARN only for an alert decided later than ``hard_s`` after its candle."""
    _log.debug("option_lane_decision symbol=%s side=%s family=%s state=%s delay_s=%.1f work_s=%.2f words=%s",
               r.symbol, r.side, r.family, r.state, r.delay_s, r.work_s, r.check["words"])
    if r.state in SENT and r.delay_s > hard_s:
        _log.warning("Option lane alert %s %s came late: decided %.0f s after its %s candle (target %g s); %s",
                     r.symbol, r.side, r.delay_s, f"{r.bar_close_at.astimezone(IST):%H:%M}", hard_s, _late_why(r, hard_s))


def _late_why(r: LaneResult, hard_s: float) -> str:
    """Why a decision came late, in words: decided on a later close, or this close's own work took the time."""
    if _retried(r):
        return f"first decided on a later close ({_age(r.delay_s)} after its candle: a read was retried)"
    if r.work_s > hard_s / 2:
        return f"this close's reads and checks took {r.work_s:.0f} s"
    return f"this close's work began {max(0.0, r.delay_s - r.work_s):.0f} s after the candle"


def _retried(r: LaneResult) -> bool:
    """T-4012: the decision was first made on a later 1-minute close than its candle's (its price read was retried):
    its delay is the wait for that close, not this close's own work."""
    return r.delay_s - r.work_s >= 60


def _age(seconds: float) -> str:
    minutes = int(seconds // 60)
    return f"{minutes} min" if minutes else f"{seconds:.0f} s"


def log_close(at: datetime, results: list[LaneResult], hard_s: float | None = None) -> None:
    """ONE counted INFO line per close that decided anything, e.g. "Option lane 12:15 close: 18 decided, 3 sent, 15 not
    sent (9 spread, 4 OI, 2 quote too old or missing)", stored for the Logs page (event ``option_lane``); late refusals
    are counted in it (a late alert is its own WARN, log_result). ``hard_s``: option_lane.hard_delay_s."""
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
    # T-4012 (17 Nov 2026: of 119 late decisions about 30 were final decisions after a retried price read, 65-140 s,
    # counted with the closes whose own work ran long, 22-24 s): the two are counted apart
    late = [r for r in results if r.state in FINAL and hard_s is not None and r.delay_s > hard_s]
    counts = [f"{len(rows)} decided {words} (slowest {max(r.delay_s for r in rows):.0f} s)"
              for words, rows in (("late", [r for r in late if not _retried(r)]),
                                  ("after a retried read", [r for r in late if _retried(r)])) if rows]
    tail = "; " + ", ".join(counts) if counts else ""
    _log.info("option_lane %s close: %s%s", f"{at.astimezone(IST):%H:%M}", ", ".join(parts), tail,
              extra={"log_event": "option_lane"})
