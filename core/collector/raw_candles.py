"""MVP-009 / 010 / 011 (owner 11 Nov 2026): candles, session indicators and quote checks rebuilt from the STORED raw data.

* Candles: 1-minute bars from the raw rows of a day through the engine's own builder (collector.bars.BarBuilder: the
  exchange time base, the cumulative-volume delta, the pre-open and closing-auction rules), then 5 and 15 minutes
  through the one resampler (collector.bars.aggregate -> shared.contracts.engine_bars.resample). The rows are first put
  in one order (exchange time, then receive time, then the spool sequence), so the same raw day always gives the same
  bars whatever order the rows were read in. A minute with no valid packet has no bar: missing stays missing (Kite's
  minute history omits such minutes too); nothing is filled or carried forward.
* Session indicators: VWAP anchored to each IST session (shared.contracts.indicators.session_vwap: it resets when the
  session date changes) and the opening range of each session from that day's schedule open (collector.scanner.orb_end).
* Quote checks: one recorded row's validity with explicit reasons. The age limit is the stream's own LIVE bound
  (stream_quote.LIVE_MAX_AGE_S, the one freshness rule of a stream price); off-market a row is the last good data,
  labelled, never stale. A research sample that is too small is a research verdict, never a data-quality failure.
Pure: no I/O, no Kite call.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Sequence

from shared.contracts.indicators import session_vwap
from stream_quote import LIVE_MAX_AGE_S

from .bars import IST, SEGMENT, BarBuilder, aggregate, in_session, session_window, to_ist
from .types import Bar, Tick

UTC = timezone.utc
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
CLOCK_AHEAD_S = 5.0          # an exchange time this far after the check time is a clock problem, not a fresh quote


def _dt(v) -> Optional[datetime]:
    """A stored timestamp (epoch microseconds from the spool, or a tz-aware datetime from Parquet) as UTC."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.astimezone(UTC) if v.tzinfo else v.replace(tzinfo=UTC)
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return _EPOCH + timedelta(microseconds=int(v))
    return None


def _exchange_dt(v) -> Optional[datetime]:
    """The exchange time of a raw row, or None when the packet carried none. BSE derivative quote packets arrive with an exchange
    time of 1970-01-01 (epoch zero, no stamp): that is no exchange time, so the bar builder uses the receive time, as for a
    packet with no exchange time at all (T-4324: a contract whose only ticks were such packets read as 1970, found no session
    and no bar, and failed the day's raw retention)."""
    at = _dt(v)
    return None if at is not None and at.year < 2000 else at


DERIVATIVE_SEGMENT = "FO"      # config/session_schedule.yaml segment of equity derivatives (collector.leases.FO)


def row_segment(row: dict) -> str:
    """The session segment the live collector builds this row's bars on: a future or option on the derivatives session
    (T-1552: a leased contract builds on FO, whose continuous session runs to 15:40 from 3 Aug 2026), everything else on
    the engine's default. The offline rebuild uses the same rule, so a contract's 15:15-15:40 minutes are not lost
    (T-4245: they were, and its only ticks of the day lay in them)."""
    return DERIVATIVE_SEGMENT if row.get("kind") in ("FUT", "OPT") else SEGMENT


def _ticks_and_segments(rows: Iterable[dict]) -> tuple:
    out: Dict[str, List[tuple]] = {}
    segments: Dict[str, str] = {}
    for r in rows:
        if r.get("reject_reason") or r.get("token") is None or not r.get("ltp"):
            continue
        recv = _dt(r.get("recv_ts"))
        if recv is None:
            continue
        exch = _exchange_dt(r.get("exchange_ts"))
        key = r.get("instrument_id") or f"token:{int(r['token'])}"
        tick = Tick(token=int(r["token"]), symbol=key, ts_exchange=exch, ts_recv=recv, ltp=float(r["ltp"]),
                    volume_cum=r.get("volume"), ltq=r.get("ltq"), prev_close=r.get("close"),
                    last_trade_time=_dt(r.get("last_trade_ts")))
        out.setdefault(key, []).append(((exch or recv), recv, int(r.get("seq") or 0), tick))
        segments.setdefault(key, row_segment(r))
    return {k: [t for *_o, t in sorted(v, key=lambda x: x[:3])] for k, v in sorted(out.items())}, segments


def ticks_from_raw(rows: Iterable[dict]) -> Dict[str, List[Tick]]:
    """{instrument: [Tick]} of the VALID raw rows (no reject reason), in one reproducible order. The instrument key is the
    canonical identity when the row has it, else ``token:<n>`` (never a guessed name)."""
    return _ticks_and_segments(rows)[0]


def can_form_bar(tick: Tick, segment: str) -> bool:
    """Whether the bar builder can build a bar from ``tick``: its time (exchange time, else receive time) lies in the
    continuous session of ``segment`` (BarBuilder.on_tick's own test, collector.bars.in_session), or the day has no
    session schedule at all (the builder then fails closed, so nothing is excused here either). The first such tick of an
    instrument always opens a bar, so an instrument with one and no bar is a real failure."""
    at = to_ist(tick.ts_exchange if tick.ts_exchange is not None else tick.ts_recv)
    return session_window(at.date(), segment) is None or in_session(at, segment)


def instruments_that_can_form_a_bar(rows: Iterable[dict]) -> set:
    """The instrument keys of ``rows`` with at least one valid tick the bar builder can build a bar from. A key with valid
    rows that is not here has none by the builder's own rule (ticks only before the open, in an auction or after the
    close, or an exchange time that is no session time): no bar by design."""
    ticks, segments = _ticks_and_segments(rows)
    return {k for k, ts in ticks.items() if any(can_form_bar(t, segments[k]) for t in ts)}


def candles_from_raw(rows: Iterable[dict], tfs: Sequence[str] = ("1m", "5m", "15m")) -> Dict[str, Dict[str, List[Bar]]]:
    """{instrument: {tf: [Bar]}} of one raw day. Every 1-minute bar is closed (the day is over); 5m / 15m bars are
    aggregated from closed 1m bars only. A bucket with no 1m bar does not exist; a bucket missing some minutes is kept
    from the minutes that exist and says so (``complete=False``): nothing is filled."""
    out: Dict[str, Dict[str, List[Bar]]] = {}
    ticks_by_key, segments = _ticks_and_segments(rows)
    for key, ticks in ticks_by_key.items():
        builder = BarBuilder(key, segment=segments[key])
        bars: List[Bar] = []
        for t in ticks:
            bars.extend(builder.on_tick(t))
        last = ticks[-1].ts_exchange or ticks[-1].ts_recv
        bars.extend(builder.flush(last + timedelta(days=1)))
        series = {"1m": [b for b in bars if b.tf == "1m"]}
        for tf in tfs:
            if tf != "1m":
                series[tf] = aggregate(series["1m"], tf, include_partial=True)
        out[key] = {tf: series[tf] for tf in tfs}
    return out


def missing_minutes(bars_1m: Sequence[Bar], start: datetime, end: datetime) -> List[datetime]:
    """The minute opens in [start, end) that have no 1-minute bar (they stay missing; this only names them)."""
    have = {to_ist(b.ts_open) for b in bars_1m}
    out, t = [], to_ist(start).replace(second=0, microsecond=0)
    while t < to_ist(end):
        if t not in have:
            out.append(t)
        t += timedelta(minutes=1)
    return out


def session_levels(bars_1m: Sequence[Bar], orb_minutes: int) -> Dict[str, dict]:
    """Per IST session: the session-anchored VWAP after the last bar, and the opening range (high / low of the bars that
    open before the schedule's open + ``orb_minutes``). Each session starts afresh: nothing carries over a day."""
    from .scanner import orb_end
    bars = sorted(bars_1m, key=lambda b: b.ts_open)
    days = [to_ist(b.ts_open).date().isoformat() for b in bars]
    vw = session_vwap([b.h for b in bars], [b.l for b in bars], [b.c for b in bars], [float(b.v or 0) for b in bars],
                      days)
    out: Dict[str, dict] = {}
    for b, day, v in zip(bars, days, vw):
        row = out.setdefault(day, {"vwap": None, "orb_high": None, "orb_low": None, "orb_end": None, "bars": 0})
        row["vwap"] = v
        row["bars"] += 1
        end = orb_end(date.fromisoformat(day), orb_minutes)
        row["orb_end"] = end.isoformat() if end else None
        if end is not None and to_ist(b.ts_open) < end:
            row["orb_high"] = b.h if row["orb_high"] is None else max(row["orb_high"], b.h)
            row["orb_low"] = b.l if row["orb_low"] is None else min(row["orb_low"], b.l)
    return out


# --- quote checks (MVP-011) ---------------------------------------------------------------------------------------------
REASON_WORDS = {
    "NO_PRICE": "no last price above zero",
    "NO_EXCHANGE_TIME": "the packet carries no exchange time",
    "STALE": "the exchange time is older than the live limit",
    "CLOCK_AHEAD": "the exchange time is ahead of the clock",
    "CROSSED_BOOK": "the best bid is above the best offer",
    "ONE_SIDED_BOOK": "the book has no bid or no offer",
    "REJECTED_PACKET": "the engine rejected the packet",
}


def quote_check(row: dict, now: datetime, *, in_session: bool, max_age_s: float = LIVE_MAX_AGE_S,
                need_book: bool = False) -> dict:
    """One recorded raw row: ``state`` FRESH / STALE / LAST_GOOD (off-market) / INVALID, ``valid``, and every reason
    (codes plus words). ``in_session`` comes from the one session owner (shared.session via collector.market_open)."""
    reasons: List[str] = []
    ltp = row.get("ltp")
    if row.get("reject_reason"):
        reasons.append("REJECTED_PACKET")
    if not isinstance(ltp, (int, float)) or ltp <= 0:
        reasons.append("NO_PRICE")
    exch = _dt(row.get("exchange_ts"))
    age = None if exch is None else (now - exch).total_seconds()
    if exch is None:
        reasons.append("NO_EXCHANGE_TIME")
    elif age < -CLOCK_AHEAD_S:
        reasons.append("CLOCK_AHEAD")
    bid, ask = row.get("bid_px_1"), row.get("ask_px_1")
    has_bid = isinstance(bid, (int, float)) and bid > 0 and (row.get("bid_qty_1") or 0) > 0
    has_ask = isinstance(ask, (int, float)) and ask > 0 and (row.get("ask_qty_1") or 0) > 0
    if has_bid and has_ask and bid > ask:
        reasons.append("CROSSED_BOOK")
    elif need_book and not (has_bid and has_ask):
        reasons.append("ONE_SIDED_BOOK")
    invalid = [r for r in reasons if r != "NO_EXCHANGE_TIME"]   # no exchange time: cannot vouch (STALE), not broken
    if invalid:
        state = "INVALID"
    elif not in_session:
        state = "LAST_GOOD"                          # off-market: the last good data, labelled, never "stale"
    elif age is None or age > max_age_s:
        state = "STALE"
        reasons.append("STALE")
    else:
        state = "FRESH"
    return {"state": state, "valid": state in ("FRESH", "LAST_GOOD"), "age_s": None if age is None else round(age, 3),
            "reasons": reasons, "words": [REASON_WORDS[r] for r in reasons], "data_quality": True}


def research_sample(n: int, minimum: int) -> dict:
    """A research sample's size verdict. Too few trades / days is INSUFFICIENT_SAMPLE in the research category: it is
    never a data-quality failure and never marks the data bad (MVP-011)."""
    enough = int(n) >= int(minimum)
    return {"category": "research", "sufficient": enough, "n": int(n), "minimum": int(minimum),
            "reason": None if enough else "INSUFFICIENT_SAMPLE", "data_quality": False,
            "words": None if enough else f"only {int(n)} of the {int(minimum)} needed: not enough to judge yet"}
