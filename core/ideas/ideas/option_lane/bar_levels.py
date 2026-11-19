"""T-3658 (FINNIFTY index triggers never decided, lane_check 9, 11 and 12 Nov 2026): the previous session's high / low of
an index root with no stored day candle, from that session's complete 1-minute bars (moved out of runner.py, T-4012, to
keep the runner inside the lane's 400-line module size)."""
from __future__ import annotations

import logging
from datetime import date

import shared.session
from ideas.ideas.option_lane.types import LaneDeps

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability


BAR_LEVELS: dict = {}   # (session, root) -> (high, low) read from the previous session's 1-minute bars


async def bar_levels(deps: LaneDeps, day: date, roots: list[str]) -> dict[str, tuple[float, float]]:
    """The previous session's (high, low) of an index root with no stored day candle (an index the daily refresh did not store yet: FINNIFTY,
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
        if (prev, root) in BAR_LEVELS:   # read once a session: a level, or None (a gap: no level today)
            if BAR_LEVELS[(prev, root)] is not None:
                out[root] = BAR_LEVELS[(prev, root)]
            continue
        try:
            bars = await deps.bars(int(deps.index_tokens[root]), "1m", shared.session.fetch_start(prev, schedule=schedule))
        except Exception as exc:  # noqa: BLE001 - unreadable bars: no levels (fail closed), read again next close
            _log.warning("option_lane_prev_bars_unreadable root=%s error=%s", root, type(exc).__name__)
            continue
        held = [b for b in bars or [] if opened <= b.ts < closes]
        if len(BAR_LEVELS) > 1000:
            BAR_LEVELS.clear()
        if len({b.ts for b in held}) < minutes:   # a gap: never a level from a part of the session
            BAR_LEVELS[(prev, root)] = None
            continue
        out[root] = BAR_LEVELS[(prev, root)] = (max(float(b.high) for b in held), min(float(b.low) for b in held))
    return out
