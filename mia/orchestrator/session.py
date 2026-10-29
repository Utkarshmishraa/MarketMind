from __future__ import annotations

from datetime import date, datetime, time, timedelta
import sys
from orchestrator import clock as clk
if sys.version_info >= (3, 11):
    from enum import StrEnum
else:
    from enum import Enum
    class StrEnum(str, Enum):
        pass
from zoneinfo import ZoneInfo
import json
from pathlib import Path

import market_schedule

from orchestrator.clock import IST
UTC = ZoneInfo("UTC")


class MarketSession(StrEnum):
    # Boundaries come from config/session_schedule.yaml for the day's era (T-360). "close" below is the
    # continuous close of the published index (NIFTY decisions): 15:30 before 3 Aug 2026, 15:15 from then on.
    PRE_MARKET = "PRE_MARKET"      # pre-open start .. open
    ACTIVE = "ACTIVE"              # open .. close-30 (T-2122: no OPENING phase; it was a house 15-minute block)
    LATE_SESSION = "LATE_SESSION"  # close-30 .. close-10
    CLOSING = "CLOSING"            # close-10 .. close
    CLOSING_AUCTION = "CLOSING_AUCTION"  # close .. F&O close (CAS era 15:15-15:40: index frozen, derivatives trade;
                                         # in no decision LIVE set, so no NEW decisions)
    POST_MARKET = "POST_MARKET"    # F&O close onwards
    CLOSED = "CLOSED"              # outside market hours / weekend
    HOLIDAY = "HOLIDAY"            # exchange holiday (stub — detect from config later)
    UNKNOWN = "UNKNOWN"


# Offsets (policy, not exchange facts) applied to the scheduled times of the day's era. Before 3 Aug 2026 they give
# exactly the old fixed table 09:00 / 09:15 / 09:30 / 15:00 / 15:20 / 15:30.
_LATE_BEFORE_CLOSE = 30
_CLOSING_BEFORE_CLOSE = 10
_DECISION_SEGMENT = "INDEX"


def _shift(day: date, t: time, minutes: int) -> time:
    return (datetime.combine(day, t) + timedelta(minutes=minutes)).time()


def session_boundaries(schedule: "market_schedule.Schedule", day: date) -> tuple[tuple[time, MarketSession], ...] | None:
    """Phase boundaries for ``day`` from the schedule; None when no era covers the day (fail closed: UNKNOWN)."""
    window = schedule.window(day, _DECISION_SEGMENT)
    fo_close = schedule.close_time(day, "FO")
    if window is None or fo_close is None:
        return None
    open_, close = window
    pre = schedule.window(day, "CM_CAS", "preopen")
    out = [(pre[0] if pre else open_, MarketSession.PRE_MARKET), (open_, MarketSession.ACTIVE),
           (_shift(day, close, -_LATE_BEFORE_CLOSE), MarketSession.LATE_SESSION),
           (_shift(day, close, -_CLOSING_BEFORE_CLOSE), MarketSession.CLOSING)]
    if fo_close > close:
        out.append((close, MarketSession.CLOSING_AUCTION))
    out.append((fo_close, MarketSession.POST_MARKET))
    return tuple(out)

# 105 minutes from session open = 09:15 + 1h45m = 11:00
_EXPIRY_CAUTION_END = time(11, 0)


class MarketSessionEngine:
    def __init__(self, calendar_path: Path | None = None, schedule_path: Path | None = None):
        path = calendar_path or Path(__file__).resolve().parents[1] / 'config' / 'market_calendar.json'
        try:   # raw calendar facts for display / legacy readers only; no rule is applied to them here (T-956)
            self.calendar = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.calendar = {}
        # T-360: session timings from the shared effective-dated schedule (the same file every service reads).
        # T-956: the trading-day / holiday answer is market_schedule's too (no calendar rule of this engine's own).
        # T-1568: the default calendar is passed as None, so this and every plain market_schedule.load() share one
        # cache entry (an explicit path was another key: the two evicted each other and the schedule YAML was parsed
        # again on the event loop at every engine construction, 'session.py:107 __init__' in the 23 Oct stalls).
        self.schedule = market_schedule.load(schedule_path, calendar_path=calendar_path)

    def calendar_verified(self, day: date) -> bool:
        """Holiday year verified AND a verified schedule era covers the day AND no special session is pending
        (market_schedule status; otherwise UNVERIFIED: no new alerts)."""
        return self.schedule.status(day).verified

    def trading_day(self, day: date) -> bool | None:
        """market_schedule's one answer (T-956): True / False, None when UNKNOWN (fail closed)."""
        return self.schedule.is_trading_day(day)

    def schedule_status(self, now: datetime | None = None) -> dict:
        """Health/status block: today's schedule state, era, sources and whether new alerts may be created."""
        return self.schedule.health(self._now_ist(now))

    def _to_ist(self, dt: datetime) -> datetime:
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError('Market timestamps require a timezone')
        return dt.astimezone(IST)

    def _now_ist(self, now: datetime | None = None) -> datetime:
        if now is None:
            now = clk.now(UTC)
        return self._to_ist(now)

    def current_session(self, now: datetime | None = None) -> MarketSession:
        dt_ist = self._now_ist(now)

        state = self.schedule.day_state(dt_ist.date())     # T-956: market_schedule's one answer
        if state == market_schedule.UNKNOWN:
            return MarketSession.UNKNOWN
        if state == market_schedule.HOLIDAY:
            return MarketSession.HOLIDAY

        if not self.is_market_open_today(dt_ist.date()):
            return MarketSession.CLOSED

        t = dt_ist.time()
        boundaries = session_boundaries(self.schedule, dt_ist.date())
        if boundaries is None:
            return MarketSession.UNKNOWN

        if t < boundaries[0][0]:
            return MarketSession.CLOSED

        result = MarketSession.CLOSED
        for boundary_time, session in boundaries:
            if t >= boundary_time:
                result = session

        return result

    def is_trading_active(self, now: datetime | None = None) -> bool:
        """Some instrument MIA follows is trading (derivatives trade through the closing auction). New decisions
        use their own LIVE sets, which exclude CLOSING_AUCTION."""
        return self.current_session(now) in (
            MarketSession.ACTIVE,
            MarketSession.LATE_SESSION,
            MarketSession.CLOSING,
            MarketSession.CLOSING_AUCTION,
        )

    def is_market_open_today(self, date: date | None = None) -> bool:
        """F2 (24 Oct 2026): True only on a VERIFIED trading day (``trading_day(d) is True``), for "do the session's
        work" questions (scan the close, refill today's bars). UNKNOWN and SPECIAL_PENDING are False here, so this is
        never the answer for a HOLD or GUARD (a heavy job, the Kite blackout): those read the tri-state
        ``trading_day`` / ``market_schedule.Schedule.is_trading_day`` and hold unless it is False (fail closed)."""
        d = date if date is not None else self._now_ist().date()
        return self.trading_day(d) is True     # T-956: UNKNOWN and SPECIAL_PENDING are not open

    def _scheduled(self, d: date, t: time | None) -> datetime:
        if t is None:
            raise ValueError(f'no session on {d.isoformat()} (not a verified trading day or no schedule row)')
        return datetime.combine(d, t, IST).astimezone(UTC)

    def session_open_time(self, date: date | None = None, *, any_day: bool = False) -> datetime:
        """Continuous open of the published index on ``date``; ValueError when the day has no session (F1).
        ``any_day``: the era's open of the date whether or not it trades (market_schedule ``era_of``)."""
        d = date if date is not None else self._now_ist().date()
        return self._scheduled(d, self.schedule.open_time(d, _DECISION_SEGMENT, any_day=any_day))

    def session_close_time(self, date: date | None = None, segment: str = _DECISION_SEGMENT) -> datetime:
        """Continuous close of ``segment`` (default: the published index the decisions use) from the schedule;
        ValueError when the day has no session (F1)."""
        d = date if date is not None else self._now_ist().date()
        return self._scheduled(d, self.schedule.close_time(d, segment))

    def derivatives_close_time(self, date: date | None = None) -> datetime:
        d = date if date is not None else self._now_ist().date()
        return self._scheduled(d, self.schedule.close_time(d, "FO"))

    def minutes_to_close(self, now: datetime | None = None) -> float | None:
        dt_ist = self._now_ist(now)
        session = self.current_session(dt_ist)
        if session in (
            MarketSession.CLOSED,
            MarketSession.HOLIDAY,
            MarketSession.UNKNOWN,
            MarketSession.PRE_MARKET,
            MarketSession.CLOSING_AUCTION,
            MarketSession.POST_MARKET,
        ):
            return None
        close_utc = self.session_close_time(dt_ist.date())
        delta = close_utc - dt_ist.astimezone(UTC)
        return max(0.0, delta.total_seconds() / 60.0)

    def is_expiry_caution_period(self, now: datetime | None = None, expiry_date: date | None = None) -> bool:
        """Use the selected contract's expiry; never infer a weekday schedule."""
        dt_ist = self._now_ist(now)
        if expiry_date is None or dt_ist.date() != expiry_date:
            return False
        t = dt_ist.time()
        open_ = self.schedule.open_time(dt_ist.date(), _DECISION_SEGMENT) or time(9, 15)
        return open_ <= t < _EXPIRY_CAUTION_END
