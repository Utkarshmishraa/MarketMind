"""T-443 (01 F8, D12): the one IST session-date helper. "Today" for any trading record is the exchange's date in
Asia/Kolkata, never the host's local date (a UTC host or a laptop on another timezone would otherwise file the evening
session under the wrong day). Pure, no I/O."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def ist_today(now: datetime | None = None) -> date:
    """The IST calendar date of ``now`` (default: the current instant). A naive ``now`` is taken as UTC."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(IST).date()
