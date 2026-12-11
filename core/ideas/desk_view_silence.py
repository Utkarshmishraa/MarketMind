"""T-3773 (owner roadmap phase 1, 16 Nov 2026): the silence card. When nothing on the Ideas page can be taken now, the
page says so plainly, with the time it was true, and names what would change it, from what the Desk build already holds:

* price: the Next up scanner's nearest names to their watch level (ideas/ideas/next_up.py: the level, the side it is
  crossed on and the % still to go), nearest first, never one already at its level;
* levels (T-4086): the indices the options lane watches, each with the last session's high and low a candle must close
  past before an option alert can fire (the Watch rows' own numbers);
* checks: the ideas on watch (the Watch band in its served order) and the one check each still waits for (its row's
  own reason, the same words as its card);
* time: when the session closes, or when the next one opens (shared.session, the one session owner).

It never recommends a trade: no trading verbs, no sizes, only levels, checks and times. A Desk whose idea part could not
be read, or one that has a row to take now, has no silence card (it would claim something it does not know). Pure: the
clock is the caller's (``now``), the schedule the session owner's. Decision support only: MarketMind places no order.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from shared.contracts.numeric import finite_number as _num

TITLE = "Nothing qualifies right now"
PRICE_SHOWN = 2    # nearest scanner names named on the card (display count only, no trading value)
IDEAS_SHOWN = 2    # ideas on watch named on the card (display count only, no trading value)
LEVELS_SHOWN = 2   # T-4086 (3): index levels named on the card (display count only, no trading value)
SIDE_WORD = {"CE": "above", "PE": "below"}   # the scanner's side: a call-side level is crossed upward, a put-side down
SEGMENT = "FO"   # the ideas are F&O ideas: their market opens and closes with F&O continuous trading (shared.session)
_SIDE_WORD = re.compile(r"^(?:Buy|Sell)\s+")    # the idea label's side word (desk_view.idea_label)


def market_clock(now: datetime, schedule=None) -> dict | None:
    """When the market next changes state, in words, from the one session owner: in session 'Market closes at 15:30';
    before the open on a trading day 'Market opens at 09:15 today'; otherwise the next session's open with its day.
    None when the day cannot be verified (fail closed: the card then names no time)."""
    import shared.session
    from shared.session import IST
    sched = schedule or shared.session.load()
    ist = now.astimezone(IST)
    day = shared.session.current_or_next_session(ist, sched)
    if day is None:
        return None
    opens, closes = sched.open_time(day, SEGMENT), sched.close_time(day, SEGMENT)
    if opens is None or closes is None:
        return None
    if day == ist.date():
        if ist < sched.at(day, opens):
            return {"state": "before_open", "at": sched.at(day, opens).isoformat(), "text": f"Market opens at {opens:%H:%M} today"}
        if ist < sched.at(day, closes):
            return {"state": "open", "at": sched.at(day, closes).isoformat(), "text": f"Market closes at {closes:%H:%M}"}
        day = shared.session.next_session(day, schedule=sched)
        opens = sched.open_time(day, SEGMENT)
        if opens is None:
            return None
    return {"state": "closed", "at": sched.at(day, opens).isoformat(),
            "text": f"Market opens at {opens:%H:%M} on {day:%a} {day.day} {day:%b}"}


def _price_lines(scanner: Any) -> list[str]:
    if not isinstance(scanner, dict):
        return []
    near = []
    for pick in scanner.get("shortlist") or []:
        if not isinstance(pick, dict):
            continue
        level, distance = _num(pick.get("level")), _num(pick.get("distance_pct"))
        side = SIDE_WORD.get(pick.get("side"))
        if level is None or distance is None or distance <= 0 or side is None or not pick.get("symbol"):
            continue   # at its level already: the scanner's own Next up line says so
        near.append((distance, f"{pick['symbol']} {side} {level:,.2f} reaches its level ({distance:.1f}% away)"))
    return [text for _d, text in sorted(near, key=lambda x: x[0])[:PRICE_SHOWN]]


def _level_words(root: str, high: str, low: str) -> str:
    """What a close past each level really does: an alert only on a side that is not held to paper."""
    from ideas import family_standing
    call, put = family_standing.level_alerts(root, "CE"), family_standing.level_alerts(root, "PE")
    if call and put:
        return f"a candle closing above {high} or below {low} can start an option alert"
    if call:
        return f"a candle closing above {high} can start a call alert unless NIFTY trends down; below {low} is recorded on paper only"
    if put:
        return f"a candle closing below {low} can start a put alert unless NIFTY trends up; above {high} is recorded on paper only"
    return f"a candle closing above {high} or below {low} is recorded on paper only, no alert"


def _level_lines(rows: list[dict]) -> list[str]:
    """T-4086 (3): the indices the options lane watches, each with the two levels a candle must close past before an option
    alert can fire (the Watch rows' own numbers: the last session's high above, its low below), in the rows' order."""
    from shared.contracts.kite_names import INDEX_LABELS
    out = []
    for row in rows:
        if row.get("group") != "index_level" or row.get("band") != "watch":
            continue
        levels = {n.get("name"): n.get("value") for n in row.get("numbers") or [] if isinstance(n, dict)}
        high, low = levels.get("CE above"), levels.get("PE below")
        if not high or not low:
            continue   # no levels stored: the row says so itself; nothing is invented here
        name = INDEX_LABELS.get(str(row.get("label")), str(row.get("label") or ""))
        out.append(f"{name}: {_level_words(str(row.get('label')), high, low)}")
        if len(out) == LEVELS_SHOWN:
            break
    return out


def _idea_lines(rows: list[dict]) -> list[str]:
    out = []
    for row in rows:
        if row.get("band") != "watch" or row.get("kind") != "idea" or not row.get("why") or not row.get("label"):
            continue
        name = _SIDE_WORD.sub("", str(row["label"])) or str(row["label"])   # the contract, never a trading verb
        out.append(f"{name}: {row['why']}")
        if len(out) == IDEAS_SHOWN:
            break
    return out


def silence(rows: list[dict], parts: dict, as_of: Any, scanner: Any = None, clock: dict | None = None,
            plain=lambda s, n=None: s) -> dict | None:
    """The silence card of one Desk build, or None when something can be taken now or the ideas could not be read.
    ``rows``: the ranked rows; ``parts``: the build's part states; ``scanner``: the Next up view; ``clock``:
    market_clock. Every line goes through the Desk's ``plain`` (no codes or ticket numbers on screen)."""
    if (parts.get("ideas") or {}).get("state") != "ok" or not as_of:
        return None
    if any(r.get("band") == "act" and r.get("part") == "take" for r in rows):
        return None
    changes = [{"kind": "price", "text": plain(t)} for t in _price_lines(scanner)]
    changes += [{"kind": "level", "text": plain(t)} for t in _level_lines(rows)]
    changes += [{"kind": "check", "text": plain(t)} for t in _idea_lines(rows)]
    if isinstance(clock, dict) and clock.get("text"):
        changes.append({"kind": "time", "text": plain(clock["text"])})
    return {"title": TITLE, "as_of": as_of, "changes": changes,
            "none_named": None if changes else "No level, check or time is near enough to name yet",
            "basis": "The scanner's nearest levels, the index levels, the checks the ideas on watch still wait for, and the session times. "
                     "Not a recommendation."}
