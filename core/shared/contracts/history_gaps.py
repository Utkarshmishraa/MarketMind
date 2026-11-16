"""THE "what is still missing" rule of Kite history (owner 16 Nov 2026: "verify we have already fetched all the historical
data from kite and make sure we are not doing the fetching again and again but append what has changed").

Audit 17 Nov 2026 (local-data/reviews/2026-11-17-db-backend-audit.md section 4): every history fetcher kept its own skip
rule, and none stored an EMPTY answer, so 56 % of the near-ATM band reads (a contract that did not trade that session)
were asked of Kite again on every later run. This module is the one rule every fetcher plans with:

- A day is FINAL once its bars can no longer change (``day_final``; shared.session is the only clock and calendar):
  intraday bars of a past session, or of today's session once the market is quiet and the bars have settled
  (``shared.session.settled_since``); a day candle once it is no longer provisional (``shared.session
  .day_close_provisional``: Kite's same-evening day candle may still hold the pre-auction close, T-3186). An unverified
  day (the calendar cannot say) is never final: it is asked again (fail closed).
- A final day that is held, or that Kite answered with NOTHING when it was asked after the day was final, is never
  planned again (``still_missing``). An empty answer asked BEFORE the day was final (in session, or the same evening
  for a day candle) proves nothing and is asked once more after it is.
- ``note_answers`` makes the durable record of one answer: per final day ``{"state": BARS | KITE_EMPTY, "asked_at"}``
  (the instant asked, ISO, IST). Each store keeps these records next to its bars (market-data: the ``history_asked``
  table of history_days.sqlite3; the option archive: the contract file's ``asked`` map), so a restart or a later run
  reads them back.
- A day that is not final (today, still forming) is always returned as missing: the caller's freshness rule decides
  how often it is read.

Pure functions: no network, no Kite call, no service imports (shared.session only).
"""
from __future__ import annotations

from datetime import date, datetime

import shared.session

BARS = "BARS"
KITE_EMPTY = "KITE_EMPTY"


def _ist(at: datetime) -> datetime:
    return at.astimezone(shared.session.IST) if at.tzinfo else at.replace(tzinfo=shared.session.IST)


def day_final(interval: str, day: date, now: datetime) -> bool:
    """True when the ``interval`` bars of ``day`` can no longer change at ``now`` (see the module text). A non-trading
    day before the current session is final (it never has bars)."""
    now = _ist(now)
    session = shared.session.session_of(now)
    if session is None or day > session:
        return False
    if interval == "day":
        return not shared.session.day_close_provisional(day, now)
    if day < session:
        return True
    settled = shared.session.settled_since(now)
    return settled is not None and settled.date() == day


def settled_empty(interval: str, day: date, record: dict | None) -> bool:
    """True when ``record`` says Kite answered nothing for ``day`` when asked after the day was final."""
    if not record or record.get("state") != KITE_EMPTY or not record.get("asked_at"):
        return False
    try:
        asked = datetime.fromisoformat(str(record["asked_at"]))
    except ValueError:
        return False
    return day_final(interval, day, asked)


def still_missing(interval: str, days, held, asked: dict, now: datetime) -> list[date]:
    """The days of ``days`` (in order) still to ask Kite at ``now``: every day that is not final, and every final day
    that is neither ``held`` (a set of dates with bars stored) nor a settled empty answer in ``asked`` (date or ISO day
    -> record). Never a final day already answered."""
    out = []
    for d in days:
        if day_final(interval, d, now) and (d in held or settled_empty(interval, d, asked.get(d) or asked.get(d.isoformat()))):
            continue
        out.append(d)
    return out


def note_answers(interval: str, days, got, now: datetime) -> dict[str, dict]:
    """The durable records of one Kite answer covering whole ``days``: ISO day -> {"state", "asked_at"} for each day
    final at ``now`` (``got``: the dates the answer had bars for). Days not final get no record: a forming day is
    never remembered as answered."""
    now = _ist(now)
    return {d.isoformat(): {"state": BARS if d in got else KITE_EMPTY, "asked_at": now.isoformat(timespec="seconds")}
            for d in days if day_final(interval, d, now)}
