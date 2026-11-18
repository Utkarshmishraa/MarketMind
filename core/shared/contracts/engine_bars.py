"""The collector's GET /bars/{token} body (T-1176 contract, ideas/bar_source.py module docstring) and the plain rules every
reader of those bars shares (T-3051: moved here from ideas.bar_source, because the server's chart reads them too and a
service may import only its own packages + shared), and the ONE 1m -> N-minute resampler of every service, the
collector included (T-2988: ``resample`` / ``bucket_open`` with an explicit grid anchor; the collector's bars since T-3248, on
its regular grid ``collector.bars.bucket_grid`` (shared.session.bar_grid_anchor, T-4121), clipped at the close by the collector itself).

No network, no Kite call, no service imports (shared.session only).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta, timezone
from typing import NamedTuple

import shared.session

UTC = timezone.utc
ONE_MINUTE = timedelta(minutes=1)
ENGINE_MAX_LAG = timedelta(seconds=30)   # UNCALIBRATED: engine flush grace (2 s) plus loop jitter, with margin


class MinuteRow(NamedTuple):
    """One closed 1-minute bar of a /bars body."""
    open_time: datetime   # UTC
    open: float
    high: float
    low: float
    close: float
    volume: int


def _ts(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(UTC) if parsed.tzinfo else None   # a naive stamp is ambiguous: not an answer


def parse_bars_body(payload) -> tuple[list[MinuteRow], datetime | None, datetime] | None:
    """(closed 1m rows, covers_from, complete_through) from a /bars body; None when anything is malformed."""
    if not isinstance(payload, dict) or payload.get("tf") != "1m" or not isinstance(payload.get("bars"), list):
        return None
    through = _ts(payload.get("complete_through"))
    covers = _ts(payload.get("covers_from")) if payload.get("covers_from") is not None else None
    if through is None:
        return None
    out: list[MinuteRow] = []
    for row in payload["bars"]:
        if not isinstance(row, dict):
            return None
        opened = _ts(row.get("ts_open"))
        try:
            o, h, l, c, v = (float(row["o"]), float(row["h"]), float(row["l"]), float(row["c"]), int(float(row["v"])))
        except (KeyError, TypeError, ValueError):
            return None
        if opened is None or not (l <= min(o, c) and h >= max(o, c)) or l <= 0 or v < 0:
            return None
        if opened + ONE_MINUTE > through:
            continue                                  # not final yet by the engine's own watermark
        out.append(MinuteRow(opened, o, h, l, c, v))
    return out, covers, through


# T-3593 / T-3594: a stock's first 1-minute bar of today on the /bars body (``first_bar``, collector/first_bar.py
# read_view): Kite's settled candle (state SETTLED) or the tick-built one until it is read (PROVISIONAL / GAVE_UP). The
# words every reader shows beside an opening-range level while it rests on the tick-built bar.
FIRST_BAR_PROVISIONAL = "provisional (live ticks)"
FIRST_BAR_SETTLED = "SETTLED"


def first_bar_block(payload) -> dict | None:
    """The /bars body's ``first_bar`` block ({basis, state, note[, at, moved]}), None when absent or malformed. ``moved``:
    {"high" | "low": (tick-built value, Kite's settled value)} of the levels the settled candle changed."""
    block = payload.get("first_bar") if isinstance(payload, dict) else None
    if not isinstance(block, dict) or not isinstance(block.get("state"), str):
        return None
    out = {"basis": block.get("basis"), "state": block["state"], "note": block.get("note")}
    at = _ts(block.get("at"))
    moved = block.get("moved")
    if block["state"] == FIRST_BAR_SETTLED and at is not None and isinstance(moved, dict):
        levels = {}
        for name in ("high", "low"):
            pair = moved.get(name)
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                try:
                    levels[name] = (float(pair[0]), float(pair[1]))
                except (TypeError, ValueError):
                    return None
        out.update(at=at, moved=levels)
    return out


def first_bar_provisional(block: dict | None) -> bool:
    """True when a first_bar block says the first bar is not Kite's settled candle yet (no block: nothing to say)."""
    return block is not None and block.get("state") != FIRST_BAR_SETTLED


# ----------------------------------------------------------------------------- the one 1m -> N-minute resampler (T-2988)
# The anchor of the bucket grid, named by every caller. Each former copy had its own (6 Nov service audit F4); each is
# kept as it was, so no bar moves: golden tests per former copy (ideas/backtest/broker tests test_t2988_*).
SESSION_GRID = "session_grid"     # shared.session.grid_open: the day's continuous open (a date no era covers: the
                                  # nearest era's open; no schedule at all: ValueError)
KNOWN_SESSION = "known_session"   # shared.contracts.kite_history.known_grid_open: as SESSION_GRID, but a pending special
                                  # session or a date no era covers has no bucket (None: fails closed, T-3149)
FETCH_START = "fetch_start"       # shared.session.fetch_start: the era's open, 00:00 IST on a date no era covers
CLOCK = "clock"                   # the IST clock: buckets counted from midnight (minute // N when N divides 60)
ANCHORS = (SESSION_GRID, KNOWN_SESSION, FETCH_START, CLOCK)   # or an explicit datetime: buckets counted from it


class Bucket(NamedTuple):
    """One N-minute bar folded from its rows. ``at``: the bucket's open, in the time zone of the rows' open times."""
    at: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float          # the sum of the rows' volumes (a missing volume counts 0)
    rows: tuple            # the rows it was built from, in the order given


def _grid_start(day: date, anchor, schedule) -> datetime | None:
    """The aware IST instant ``day``'s bucket grid counts from; None when ``anchor`` gives that day no grid."""
    if anchor == CLOCK:
        return datetime.combine(day, time(0, 0), shared.session.IST)
    if anchor == FETCH_START:
        return shared.session.fetch_start(day, schedule=schedule).astimezone(shared.session.IST)
    if anchor == SESSION_GRID:
        opened = shared.session.grid_open(day, schedule=schedule)
    elif anchor == KNOWN_SESSION:
        from shared.contracts.kite_history import known_grid_open   # lazy: kite_history imports this module
        opened = known_grid_open(day, schedule)
        if opened is None:
            return None
    else:
        raise ValueError(f"unknown bucket anchor {anchor!r}; one of {ANCHORS} or a datetime")
    return datetime.combine(day, opened, shared.session.IST)


def _floor(at: datetime, step: timedelta, start: datetime) -> datetime:
    """The open of the ``step`` bucket holding ``at`` on the grid from ``start``, in ``at``'s time zone (naive in, naive
    out: a naive value is IST wall time)."""
    if at.tzinfo is None:
        start = start.replace(tzinfo=None) if start.tzinfo is None else start.astimezone(shared.session.IST).replace(tzinfo=None)
        return start + step * ((at - start) // step)
    opened = start + step * ((at - start) // step)
    return opened.astimezone(at.tzinfo)


def bucket_open(at: datetime, minutes: int, anchor, schedule=None) -> datetime | None:
    """The open of the ``minutes`` bucket holding ``at``, on the grid of ``anchor`` (one of ANCHORS, or a datetime the
    grid counts from), in ``at``'s time zone. None only for KNOWN_SESSION on a day whose times are not known."""
    if minutes <= 0:
        raise ValueError(f"a bucket needs a positive length, got {minutes!r}")
    step = timedelta(minutes=minutes)
    if isinstance(anchor, datetime):
        return _floor(at, step, anchor)
    day = (at.astimezone(shared.session.IST) if at.tzinfo else at).date()
    start = _grid_start(day, anchor, schedule)
    return None if start is None else _floor(at, step, start)


def _open_time(row) -> datetime:
    return row.open_time


def resample(rows: Iterable, minutes: int, anchor, *, open_of: Callable[[object], datetime] = _open_time,
             through: datetime | None = None, row_step: timedelta | None = None, schedule=None) -> list[Bucket]:
    """THE 1m -> N-minute resampler (T-2988): rows with open/high/low/close/volume -> ``minutes`` buckets on the grid of
    ``anchor`` (see bucket_open), oldest first.

    * Like Kite, a bucket is built from the rows that traded: a missing minute leaves no gap bar, and rows of one bucket
      join wherever they sit in the input; inside a bucket they keep the order given (sort first for open / close).
    * A row whose day has no grid (KNOWN_SESSION on an unknown day) is in no bucket.
    * ``through``: a bucket whose end (open + minutes) is after it is still forming and is left out; None keeps all.
    * ``row_step``: a bucket needs every row of its length, one per ``row_step`` from its open (a whole bucket); None
      allows partial buckets.
    No clipping at the session close: a caller whose grid is clipped says so itself."""
    step = timedelta(minutes=minutes)
    if minutes <= 0:
        raise ValueError(f"a bucket needs a positive length, got {minutes!r}")
    fixed = anchor if isinstance(anchor, datetime) else None
    starts: dict[date, datetime | None] = {}
    groups: dict[datetime, list] = {}
    for row in rows:
        ts = open_of(row)
        if fixed is not None:
            start = fixed
        else:
            day = (ts.astimezone(shared.session.IST) if ts.tzinfo else ts).date()
            if day not in starts:
                starts[day] = _grid_start(day, anchor, schedule)
            start = starts[day]
            if start is None:
                continue
        groups.setdefault(_floor(ts, step, start), []).append(row)
    out: list[Bucket] = []
    for opened in sorted(groups):
        group = groups[opened]
        if through is not None and opened + step > through:
            continue
        if row_step is not None and (len(group) * row_step != step
                                     or any(open_of(r) != opened + i * row_step for i, r in enumerate(group))):
            continue
        out.append(Bucket(opened, group[0].open, max(r.high for r in group), min(r.low for r in group), group[-1].close,
                          sum(r.volume or 0 for r in group), tuple(group)))
    return out


def closed_days_end(day: date) -> datetime | None:
    """T-3024: the end (UTC) of the last bar of the session before ``day``: strictly inside that bar, so market-data can
    serve a read up to here from its day pieces, and today's empty pre-open stays out of the read (T-2189). None when the
    calendar cannot say (fail closed)."""
    previous_close = shared.session.quiet_since(datetime.combine(day, time.min, shared.session.IST))
    return None if previous_close is None else previous_close.astimezone(UTC) - timedelta(seconds=1)
