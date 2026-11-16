"""GET /bars/{token}: the engine's CLOSED 1-minute bars for the Orchestrator (T-1176, "one engine one role").

The contract is the one in ``ideas/bar_source.py`` (its module docstring and ``parse_engine_bars``):

    200 {"token": int, "tf": "1m", "covers_from": ISO | null, "complete_through": ISO,
         "bars": [{"ts_open": ISO, "o": float, "h": float, "l": float, "c": float, "v": int}, ...]}
    404 {"error": "UNKNOWN_TOKEN"}

* ``bars`` come from the in-memory 1m series (``TimeframeStack.series("1m")``: prior sessions from the warm-up history
  plus today's closed minutes). The forming minute is never in that series, and every returned bar opens before
  ``complete_through``. The Parquet store is NOT read: the Orchestrator does not splice engine and history bars, so the
  earliest bar held is reported through ``covers_from`` and bar_source asks market_data for any longer window.
* ``complete_through``: the open of the forming minute (or of the oldest index minute still waiting for its FUT
  volume); with no forming minute, the end of the last closed one, moved on to "now minus grace" only while the
  WebSocket is connected and ticking, the symbol has no open gap and the session is running (a minute without ticks has
  no bar, as in Kite's history). While warming up nothing is final beyond the last held bar.
* ``covers_from``: null while a gap is open for the symbol (outage or queue overflow not yet refilled); otherwise the
  earliest held bar, moved past (a) a missing prior trading session, (b) every unrepaired hole: a minute range a gap
  touched that no successful REST refill has made whole (``mark_hole`` / ``heal_holes``, called from service.py).
  Truncation to ``BARS_READ_MAX`` moves it to the first returned bar.

* ``volume_source`` (T-3002): ``TRADED``, or ``INDEX_FUTURE`` on an index: an index trades no volume, so ``v`` there is
  its nearest future's (store.py).

Read-only: no Kite call, no store write. Runs on the event-loop thread (it reads deques the loop mutates).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import first_bar
from .bars import ONE_MIN, SEGMENT, minute_floor, session_window, to_ist
from .store import INDEX_FUTURE_VOLUME, TRADED_VOLUME

UTC = timezone.utc
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)       # "nothing is known final" (bar_source needs a timestamp, never null)
BARS_READ_MAX = 400            # rows per response: more than one 375-minute session, bounded body
IDLE_FINAL_MARGIN_S = 5.0      # UNCALIBRATED: queue/loop lag on top of the close grace before an idle minute is final
IDLE_MAX_TICK_AGE_S = 5.0      # UNCALIBRATED: the socket counts as ticking only when some instrument ticked this recently
HOLES_KEPT = 64                # unrepaired gap ranges remembered per symbol (newest kept)


# --- holes: minute ranges a gap touched that are not known whole -------------------------------------------------
def mark_hole(rt, start: datetime, end: datetime) -> None:
    """[start, end) IST minutes of ``rt``'s series may be missing or partial (a gap touched them)."""
    holes = list(getattr(rt, "bar_holes", None) or [])
    holes.append((to_ist(start), to_ist(end)))
    holes.sort(key=lambda h: h[1])
    rt.bar_holes = holes[-HOLES_KEPT:]


def heal_holes(rt, start: datetime, end: datetime) -> None:
    """A REST refill of [start, end) succeeded and agreed with the live bars: the holes inside it are whole again."""
    s, e = to_ist(start), to_ist(end)
    rt.bar_holes = [h for h in (getattr(rt, "bar_holes", None) or []) if not (h[0] >= s and h[1] <= e)]


# --- request helpers ----------------------------------------------------------------------------------------------
def parse_since(value: str) -> datetime | None:
    """ISO-8601 with an offset (a naive stamp is ambiguous: refused). A raw '+' decoded to a space is restored."""
    text = (value or "").strip().replace(" ", "+").replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def find_runtime(engine, token: int, leased: bool = False):
    """The symbol runtime whose bar series is built from ``token`` (FUT volume and watch tokens are not bar series).
    T-1552: a leased option contract (``leases.ContractRuntime``) is found only when the reader asks for it
    (``leased``): decisions read contract bars from the stream only behind ideas.option_bars_source = stream."""
    for rt in engine.runtimes.values():
        if rt.token == token:
            return rt
    stock = (getattr(engine, "stream_stocks", None) or {}).get(int(token))   # T-3050: on the stream for bars only
    if stock is not None:
        return stock
    if leased:
        return (getattr(engine, "contracts", None) or {}).get(int(token))
    return None


# --- the view -----------------------------------------------------------------------------------------------------
def _gap_open(engine, rt) -> bool:
    c = engine.collector
    return bool(rt.gap_pending or (c is not None and rt.symbol in c.gap_open_symbols))


def _ready(engine, rt) -> bool:
    return bool(rt.warm and getattr(rt, "builder", None) is not None and engine.warmup.get("state") == "done"
                and not engine.recovering)


def _socket_ticking(engine) -> bool:
    c = engine.collector
    if c is None or not hasattr(c, "watch_state"):
        return False
    ws = c.watch_state()
    age = ws.get("last_tick_age_s")
    return bool(ws.get("connected")) and age is not None and age <= IDLE_MAX_TICK_AGE_S


def complete_through(engine, rt, series: list, now: datetime) -> datetime:
    last = to_ist(series[-1].ts_open) + ONE_MIN if series else None
    if not _ready(engine, rt):
        return last or EPOCH
    forming = [to_ist(m) for m in (rt.builder.open_minute, *rt.pending_idx.keys()) if m is not None]
    if forming:
        return min(forming)
    through = last or EPOCH
    from .service import closer_active      # late import: service imports this module
    # T-1317: "a minute without ticks has no bar" holds only for a symbol that is itself still ticking; NIFTY 50 stopped
    # at 05:51Z (evicted) while the socket ticked for others and /bars claimed complete_through up to now.
    if (_socket_ticking(engine) and engine.collector.symbol_live(rt.symbol)
            and not _gap_open(engine, rt) and closer_active(now, engine.calendar)):
        local = to_ist(now)
        idle = minute_floor(local - timedelta(seconds=engine.cfg.sessions.close_grace_seconds + IDLE_FINAL_MARGIN_S))
        window = session_window(local.date(), getattr(rt, "segment", SEGMENT))
        if window is not None:
            idle = min(idle, local.replace(hour=window[1].hour, minute=window[1].minute, second=0, microsecond=0))
        through = max(through, idle)
    return through


def covers_from(engine, rt, series: list) -> datetime | None:
    if not series or not rt.warm or _gap_open(engine, rt):
        return None
    covers = to_ist(series[0].ts_open)
    known = getattr(rt, "known_from", None)     # T-1552: a back-filled contract is complete from its back-fill start
    if known is not None:
        covers = min(covers, to_ist(known))
    first_of: dict = {}
    for b in series:
        first_of.setdefault(to_ist(b.ts_open).date(), to_ist(b.ts_open))
    days = sorted(first_of)
    for prev, nxt in zip(days, days[1:]):
        if engine._prev_trading_day(nxt) != prev:          # a whole trading session is missing from the series
            covers = max(covers, first_of[nxt])
    for _start, end in getattr(rt, "bar_holes", None) or []:
        covers = max(covers, end)
    return covers


def _iso(ts: datetime) -> str:
    return to_ist(ts).astimezone(UTC).isoformat()


def bars_view(engine, rt, since: datetime | None, now: datetime) -> dict:
    stack = getattr(rt, "stack", None)
    series = stack.series("1m") if stack is not None and rt.warm else []
    through = complete_through(engine, rt, series, now)
    covers = covers_from(engine, rt, series)
    rows = [b for b in series if to_ist(b.ts_open) + ONE_MIN <= through
            and (since is None or to_ist(b.ts_open) >= to_ist(since))]
    truncated = len(rows) > BARS_READ_MAX
    if truncated:
        rows = rows[-BARS_READ_MAX:]
        covers = max(covers, to_ist(rows[0].ts_open)) if covers is not None else None
    return {"token": int(rt.token), "tf": "1m", "symbol": rt.symbol, "kind": getattr(rt, "kind", None),
            "volume_source": getattr(rt, "volume_source", None)
            or (INDEX_FUTURE_VOLUME if getattr(rt, "kind", None) == "INDEX" else TRADED_VOLUME),
            "covers_from": _iso(covers) if covers is not None else None,
            "complete_through": _iso(through), "gap_open": _gap_open(engine, rt), "truncated": truncated,
            # T-3593: a stock's first bar of today: Kite's settled candle, or provisional (live ticks) until it is read
            **({"first_bar": first_bar.read_view(engine.first_bar_record(rt.symbol))}
               if getattr(rt, "kind", None) == "STOCK" and hasattr(engine, "first_bar_record") else {}),
            "bars": [{"ts_open": _iso(b.ts_open), "o": float(b.o), "h": float(b.h), "l": float(b.l), "c": float(b.c),
                      "v": int(b.v)} for b in rows]}
