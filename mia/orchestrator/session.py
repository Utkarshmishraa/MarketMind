from __future__ import annotations

from datetime import date, datetime, time, timedelta
import sys
if sys.version_info >= (3, 11):
    from enum import StrEnum
else:
    from enum import Enum
    class StrEnum(str, Enum):
        pass
from zoneinfo import ZoneInfo
import json
from pathlib import Path

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


class MarketSession(StrEnum):
    PRE_MARKET = "PRE_MARKET"      # 09:00–09:14
    OPENING = "OPENING"            # 09:15–09:29
    ACTIVE = "ACTIVE"              # 09:30–14:59
    LATE_SESSION = "LATE_SESSION"  # 15:00–15:19
    CLOSING = "CLOSING"            # 15:20–15:29
    POST_MARKET = "POST_MARKET"    # 15:30+
    CLOSED = "CLOSED"              # outside market hours / weekend
    HOLIDAY = "HOLIDAY"            # exchange holiday (stub — detect from config later)
    UNKNOWN = "UNKNOWN"


_SESSION_BOUNDARIES: tuple[tuple[time, MarketSession], ...] = (
    (time(9, 0),  MarketSession.PRE_MARKET),
    (time(9, 15), MarketSession.OPENING),
    (time(9, 30), MarketSession.ACTIVE),
    (time(15, 0), MarketSession.LATE_SESSION),
    (time(15, 20), MarketSession.CLOSING),
    (time(15, 30), MarketSession.POST_MARKET),
)

# 105 minutes from session open = 09:15 + 1h45m = 11:00
_EXPIRY_CAUTION_END = time(11, 0)


class MarketSessionEngine:
    def __init__(self, calendar_path: Path | None = None):
        path = calendar_path or Path(__file__).resolve().parents[1] / 'config' / 'market_calendar.json'
        try:
            self.calendar = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.calendar = {}

    def calendar_verified(self, day: date) -> bool:
        return self.calendar.get('year') == day.year and bool(self.calendar.get('sources'))

    def _to_ist(self, dt: datetime) -> datetime:
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError('Market timestamps require a timezone')
        return dt.astimezone(IST)

    def _now_ist(self, now: datetime | None = None) -> datetime:
        if now is None:
            now = datetime.now(tz=UTC)
        return self._to_ist(now)

    def current_session(self, now: datetime | None = None) -> MarketSession:
        dt_ist = self._now_ist(now)

        if not self.calendar_verified(dt_ist.date()) or dt_ist.date().isoformat() in self.calendar.get('special_sessions_pending_times', []):
            return MarketSession.UNKNOWN
        if dt_ist.date().isoformat() in self.calendar.get('holidays', []):
            return MarketSession.HOLIDAY

        if not self.is_market_open_today(dt_ist.date()):
            return MarketSession.CLOSED

        t = dt_ist.time()

        if t < _SESSION_BOUNDARIES[0][0]:
            return MarketSession.CLOSED

        result = MarketSession.CLOSED
        for boundary_time, session in _SESSION_BOUNDARIES:
            if t >= boundary_time:
                result = session

        return result

    def is_trading_active(self, now: datetime | None = None) -> bool:
        return self.current_session(now) in (
            MarketSession.OPENING,
            MarketSession.ACTIVE,
            MarketSession.LATE_SESSION,
            MarketSession.CLOSING,
        )

    def is_market_open_today(self, date: date | None = None) -> bool:
        d = date if date is not None else self._now_ist().date()
        return (self.calendar_verified(d) and d.weekday() < 5
            and d.isoformat() not in self.calendar.get('holidays', [])
            and d.isoformat() not in self.calendar.get('special_sessions_pending_times', []))

    def session_open_time(self, date: date | None = None) -> datetime:
        d = date if date is not None else self._now_ist().date()
        return datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST).astimezone(UTC)

    def session_close_time(self, date: date | None = None) -> datetime:
        d = date if date is not None else self._now_ist().date()
        return datetime(d.year, d.month, d.day, 15, 30, tzinfo=IST).astimezone(UTC)

    def minutes_to_close(self, now: datetime | None = None) -> float | None:
        dt_ist = self._now_ist(now)
        session = self.current_session(dt_ist)
        if session in (
            MarketSession.CLOSED,
            MarketSession.HOLIDAY,
            MarketSession.UNKNOWN,
            MarketSession.PRE_MARKET,
            MarketSession.POST_MARKET,
        ):
            return None
        close_utc = self.session_close_time(dt_ist.date())
        delta = close_utc - dt_ist.astimezone(UTC)
        return max(0.0, delta.total_seconds() / 60.0)

    def is_opening_period(self, now: datetime | None = None) -> bool:
        return self.current_session(now) is MarketSession.OPENING

    def is_expiry_caution_period(self, now: datetime | None = None, expiry_date: date | None = None) -> bool:
        """Use the selected contract's expiry; never infer a weekday schedule."""
        dt_ist = self._now_ist(now)
        if expiry_date is None or dt_ist.date() != expiry_date:
            return False
        t = dt_ist.time()
        return time(9, 15) <= t < _EXPIRY_CAUTION_END
