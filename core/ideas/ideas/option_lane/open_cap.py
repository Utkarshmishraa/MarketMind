"""Owner 12 Nov 2026 ("router + premium >= Rs 20, tick <= 0.25 % of premium, hold to close, at most 3 open"): how many
of today's lane alerts are still open at a candle close (config/ideas.yaml ``option_lane.max_open_alerts``).

Counted from the lane's own log only (record.alerts_of: today's ALERTED rows with their entry, stop and first target):
alerts on the owner's own positions never pass through the lane, so they never count and are never refused. Time-aware:
an alert counts as closed at its exit plan's time (``exit_at``: the F&O close from shared.session when the plan holds to
the close, else the plan exit), or once a CLOSED 1-minute bar of its contract, from the minute after the alert, reached
its stop or its first target (stop first on a bar touching both, as the replay judge backtest.sandbox.lane_outcome
walks it). Bars that could not be read, or an alert without its levels, count it OPEN: the cap fails closed (fewer
alerts, never more). ``open_alerts`` reads the log on a worker thread (never on the event loop) and the bars through
the lane's own reader (LaneDeps.bars), so live and replay count alike; ``still_open`` is pure.

Owner 16 Nov 2026 ("index alerts no longer counted in the 3-open cap with stock alerts"): the cap is the stock alerts'
alone. An alert on an index root (``option_lane.index_roots``) never takes a slot and is never refused by the cap.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta

import shared.session
from ideas.clock import IST

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability
ONE_MINUTE = timedelta(minutes=1)


def lane_exit_at(day: date, win, params: dict, hold_to_close: bool) -> datetime:
    """The time a lane alert's exit plan ends on ``day``: the F&O close (``win.close``, shared.session) when it is held
    to the close, else the plan exit (lifecycle.plan_exit_time), the close when the day has none."""
    if hold_to_close:
        return win.close
    from ideas.ideas.lifecycle import plan_exit_time
    cut = plan_exit_time(params, day)
    return datetime.combine(day, cut, IST) if cut is not None else win.close


async def open_alerts(deps, day: date, at: datetime, exit_at: datetime, exempt: frozenset = frozenset()) -> int:
    """How many slots of the cap ``day``'s lane alerts still open at ``at`` take (``still_open``; ``slot_of``); an
    alert on an ``exempt`` root (the index roots) takes none."""
    alerts = [a for a in await asyncio.to_thread(deps.recorder.alerts, day) if a["symbol"] not in exempt]
    if not alerts or at >= exit_at:
        return 0
    since = shared.session.fetch_start(day, schedule=deps.schedule)
    slots = set()
    for alert in alerts:
        token = next((c.instrument_token for c in deps.contracts.get(alert["symbol"]) or []
                      if c.tradingsymbol == alert["tradingsymbol"]), None)
        bars = None
        if token is not None:
            try:
                bars = await deps.bars(int(token), "1m", since)
            except Exception as exc:  # noqa: BLE001 - unread bars count the alert open (the cap fails closed)
                _log.warning("option_lane_open_bars_unreadable contract=%s error=%s", alert["tradingsymbol"],
                             type(exc).__name__)
        if still_open(alert, bars, at, exit_at):
            slots.add(slot_of(alert))
    return len(slots)


def slot_of(alert: dict) -> tuple:
    """T-3362 (board review 12 Nov 2026: three same-direction alerts in one minute are one bet): an open alert's slot of
    the cap, its fired minute and side (CE / PE); alerts sharing one take one slot."""
    return alert["fired_at"].replace(second=0, microsecond=0), alert.get("side")


def start_of(fired_at: datetime) -> datetime:
    """The first 1-minute bar an alert can exit on: the minute after the one it was written in (the replay judge's)."""
    return fired_at.replace(second=0, microsecond=0) + ONE_MINUTE


def still_open(alert: dict, bars: list | None, at: datetime, exit_at: datetime | None) -> bool:
    """True while ``alert`` (record.alerts_of row) is open at ``at``. ``bars``: its contract's 1-minute bars (``ts`` =
    bar open, aware), None when they could not be read (open: fail closed)."""
    if exit_at is not None and at >= exit_at:
        return False
    stop, t1 = alert.get("stop"), alert.get("t1")
    if bars is None or stop is None:
        return True
    start = start_of(alert["fired_at"])
    for b in sorted(bars, key=lambda b: b.ts):
        if b.ts < start or b.ts + ONE_MINUTE > at or (exit_at is not None and b.ts >= exit_at):
            continue
        if b.low <= float(stop) or (t1 is not None and b.high >= float(t1)):
            return False
    return True


def full(open_now: int | None, cap: int | None, slots_now: set, side: str, exempt: bool = False) -> bool:
    """A new alert on ``side`` is refused: ``cap`` slots are taken and no alert of this close on that side holds one
    (T-3362: same-minute, same-side alerts share one slot). ``exempt`` (an index alert): never refused."""
    return not exempt and open_now is not None and cap is not None and open_now >= cap and side not in slots_now


def taken(open_now: int | None, slots_now: set, side: str) -> int | None:
    """The slots taken after an alert on ``side`` was written this close (``slots_now`` gains the side)."""
    new = side not in slots_now
    slots_now.add(side)
    return None if open_now is None else open_now + (1 if new else 0)


def words(open_now: int, cap: int) -> str:
    """The refusal the lane log keeps (never a Desk row)."""
    return f"Not alerted: {open_now} lane alerts still open (at most {cap} at once)"
