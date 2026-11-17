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
- A final day that is held, or that Kite answered with NOTHING when asked after the day SETTLED, is never planned again
  (``still_missing``). An empty answer counts only from ``shared.session.day_close_settled_at(day)`` on (the next
  morning, T-3186): Kite answered the 4 Nov day candle with nothing at 01:37 on 5 Nov (a transient), and the evening
  jobs run right after the close. So an empty answer from the same evening or the night is asked once more on a later
  run, then final: at most two asks of a closed day that has no bars. That second ask waits for the settle instant
  (``waiting_empty``, owner 17 Nov 2026): a second run of the same evening or night would get the same unsettled answer
  and settle nothing, so it is not asked again before ``day_close_settled_at``.
- ``window`` / ``windows``: THE request window of whole days (midnight to 23:59:59 IST). A window ending on a bar open
  (16:00, or ``fetch_end`` 15:40) is an exact window at market-data, asked of Kite every time.
- ``covered_sessions``: an answer says something only about the sessions its request window wholly covered (from the
  session's ``fetch_start`` to its ``fetch_end``, shared.session): a 00:00-16:00 window says nothing about a special
  session that trades in the evening (Muhurat).
- ``note_answers`` makes the durable record of one answer: per final day ``{"state": BARS | KITE_EMPTY, "asked_at"}``
  (the instant asked, ISO, IST). Each store keeps these records next to its bars and reads them back after a restart:
  market-data, the ``history_asked`` table of history_days.sqlite3; the option archive, ``options_minute/_asked/
  <contract>.json``; the replay universe and the minute archive, the ``asked`` map in each file; the VIX job,
  ``vix/india_vix_asked.json``; the minute backfill ledger, each session's ``why`` / ``asked_at``.
- RESET (an empty record found wrong): delete the record and the next run asks again. market-data: ``DELETE FROM
  history_asked WHERE token = ?`` on history_days.sqlite3 with the service stopped, or the token's re-adjust drop
  (``HistoryDays.drop_token``); the option archive: delete ``options_minute/_asked/<contract>.json``; a universe or
  minute archive file: remove its ``asked`` key; the VIX job: delete ``vix/india_vix_asked.json`` (its sessions are
  asked again and a final one replaces the stored bars once); a backfill ledger row: delete it from
  ``minute_history/backfill_ledger.json``.
- A day that is not final (today, still forming) is always returned as missing: the caller's freshness rule decides
  how often it is read.

Pure functions: no network, no Kite call, no service imports (shared.session only).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import shared.session

BARS = "BARS"
KITE_EMPTY = "KITE_EMPTY"
ONE_S = timedelta(seconds=1)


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
    """True when ``record`` says Kite answered nothing for ``day`` when asked after the day was final AND settled
    (``shared.session.day_close_settled_at``: from the next morning on)."""
    if not record or record.get("state") != KITE_EMPTY or not record.get("asked_at"):
        return False
    try:
        asked = _ist(datetime.fromisoformat(str(record["asked_at"])))
    except ValueError:
        return False
    return day_final(interval, day, asked) and asked >= shared.session.day_close_settled_at(day)


def still_missing(interval: str, days, held, asked: dict, now: datetime) -> list[date]:
    """The days of ``days`` (in order) still to ask Kite at ``now``: every day that is not final, and every final day
    that is neither ``held`` (a set of dates with bars stored) nor a settled empty answer in ``asked`` (date or ISO day
    -> record) nor an unsettled empty answer waiting for its settle instant (``waiting_empty``). Never a final day
    already answered."""
    out = []
    for d in days:
        record = asked.get(d) or asked.get(d.isoformat())
        if day_final(interval, d, now) and (d in held or settled_empty(interval, d, record)
                                            or waiting_empty(interval, d, record, now)):
            continue
        out.append(d)
    return out


def waiting_empty(interval: str, day: date, record: dict | None, now: datetime) -> bool:
    """True when ``record`` is an empty answer for the final ``day`` asked before it settled and ``now`` is still before
    that settle instant (``shared.session.day_close_settled_at``): the second ask waits for the settle, since another
    read in the same unsettled spell gets the same answer and records nothing final. Not a final answer: the day is
    asked once more from the settle instant on (``settled_empty`` then holds)."""
    if not record or record.get("state") != KITE_EMPTY or not record.get("asked_at"):
        return False
    try:
        asked = _ist(datetime.fromisoformat(str(record["asked_at"])))
    except ValueError:
        return False
    settle = shared.session.day_close_settled_at(day)
    return day_final(interval, day, asked) and asked < settle and _ist(now) < settle


def covered_sessions(days, start: datetime, end: datetime) -> list[date]:
    """The days of ``days`` whose whole trading window (``shared.session.fetch_start`` to ``fetch_end``) lies inside
    the request window [start, end]: only for those does the answer say anything. ``fetch_end`` is the end of the
    trading window, so no bar opens there: a window ending one second before it (``window``) still covers the day."""
    start, end = _ist(start), _ist(end)
    return [d for d in days if start <= shared.session.fetch_start(d) and shared.session.fetch_end(d) - ONE_S <= end]



def window(first: date, last: date) -> tuple[datetime, datetime]:
    """THE request window of the whole days ``first`` to ``last`` (IST), any interval: ``first``'s midnight to
    ``last``'s 23:59:59. Audit 17 Nov 2026: windows ending at 16:00 or at ``fetch_end`` (15:40) END ON A BAR OPEN, so
    market-data cannot split them into its held day pieces (history_days.edges_are_clear) and asks Kite every time,
    also for closed days it already holds. Midnight lies before every session and 23:59:59 inside a bar, so Kite
    answers exactly the bars of those days (an evening special session included), market-data serves the days it holds
    without a Kite call, and an empty answer covers each whole day (``covered_sessions``, history_days.whole_days)."""
    return (datetime.combine(first, time.min, shared.session.IST),
            datetime.combine(last, time(23, 59, 59), shared.session.IST))


def windows(first: date, last: date, chunk_days: int) -> list[tuple[datetime, datetime]]:
    """``window`` of [first, last] cut into whole-day windows of at most ``chunk_days`` calendar days each (a Kite
    per-request cap), oldest first."""
    out, day, step = [], first, max(1, int(chunk_days))
    while day <= last:
        upto = min(day + timedelta(days=step - 1), last)
        out.append(window(day, upto))
        day = upto + timedelta(days=1)
    return out


def note_answers(interval: str, days, got, now: datetime) -> dict[str, dict]:
    """The durable records of one Kite answer covering whole ``days``: ISO day -> {"state", "asked_at"} for each day
    final at ``now`` (``got``: the dates the answer had bars for). Days not final get no record: a forming day is
    never remembered as answered."""
    now = _ist(now)
    return {d.isoformat(): {"state": BARS if d in got else KITE_EMPTY, "asked_at": now.isoformat(timespec="seconds")}
            for d in days if day_final(interval, d, now)}
