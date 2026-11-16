"""MM-MVP-005 (T-3299, owner 11 Nov 2026): the replay query over the raw capture day.

``read(root, instrument, start, end)`` returns every stored Kite packet of ONE instrument inside a time window, from
``<root>/raw/date=<day>/raw-*.parquet`` (collector.raw_capture, the normalised lossless rows), each rebuilt with
``raw_capture.to_packet`` (so a packet reads back exactly as the spool held it: datetimes as UTC epoch microseconds).

* ``instrument``: the canonical identity ``"NFO:NIFTY26NOV24000CE"`` (``instrument_id``) or the Kite token (an int; a
  row whose token the day's instrument list did not resolve is still found by its token).
* Window: ``start <= t < end`` (aware datetimes), ``t`` = the packet's exchange time, or its receive time when the
  packet carried none (an ltp-mode packet). Same rule as collector.raw_retention.minute_summary.
* Order: exchange time (receive time when none), then receive time, then the writer sequence: the same rows always
  read back in the same order, duplicates and out-of-order arrivals kept as they came.
* A day the T-3302 retention policy reduced (its raw files gone after the verified copy) is read from
  ``reduced/kept-ticks.parquet`` (the same schema); the result says which files were read.

pyarrow filters push the instrument and the window down to the row groups. Read-only; no Kite call, no order. This
lives in the backtest, not in the collector: reading never touches the capture path.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Union

from collector import raw_capture as rc
from collector import raw_retention as rr

UTC = timezone.utc
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _aware(name: str, value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(UTC)


def _us(v) -> Optional[int]:
    return None if v is None else (v.astimezone(UTC) - _EPOCH) // timedelta(microseconds=1)


def day_files(root: Path, day: date) -> List[Path]:
    """The day's raw Parquet files, or its reduced kept ticks when retention removed the originals."""
    files = rc.raw_day_files(root, day)
    if files:
        return files
    kept = rc.raw_day_dir(root, day) / rr.REDUCED_DIR / rr.KEPT_FILE
    return [kept] if kept.is_file() else []


def day_note(root: Path, day: date) -> Optional[str]:
    """Storage audit 16 Nov 2026 (P3): the whole raw capture stays only ``capture.keep_raw_sessions`` (3) sessions; after
    that a day holds only its reduced kept set and its originals live on the external drive (the Kite archive), for a
    configured number of sessions there. None when the day's originals are here (or the day was never captured: then
    "not captured" is the true answer); else the plain words a reader shows instead of failing."""
    if rc.raw_day_files(root, day):
        return None
    folder = rc.raw_day_dir(root, day)
    if (folder / rr.REDUCED_DIR / rr.KEPT_FILE).is_file():
        return (f"raw ticks for {day.isoformat()} are archived on the external drive; only the kept set (positions, "
                f"ideas, picks, indices and index options near the money) is still here")
    if folder.is_dir():
        return f"raw ticks for {day.isoformat()} are no longer kept here (archived on the external drive)"
    return None


def _filter(instrument: Union[str, int], start: datetime, end: datetime):
    import pyarrow as pa
    import pyarrow.dataset as ds
    if isinstance(instrument, bool) or not isinstance(instrument, (str, int)):
        raise ValueError("instrument must be an instrument_id string or a Kite token int")
    who = ds.field("token") == int(instrument) if isinstance(instrument, int) else ds.field("instrument_id") == instrument
    lo = pa.scalar(start, type=pa.timestamp("us", tz="UTC"))
    hi = pa.scalar(end, type=pa.timestamp("us", tz="UTC"))
    ex, recv = ds.field("exchange_ts"), ds.field("recv_ts")
    when = ((ex >= lo) & (ex < hi)) | (ex.is_null() & (recv >= lo) & (recv < hi))
    return who & when


def rows(root: Path, instrument: Union[str, int], start: datetime, end: datetime) -> List[dict]:
    """The normalised raw rows (RAW_SCHEMA, times as UTC epoch microseconds) of ``instrument`` in ``[start, end)``,
    in replay order (module docstring)."""
    import pyarrow.dataset as ds
    start, end = _aware("start", start), _aware("end", end)
    if end <= start:
        return []
    expr = _filter(instrument, start, end)
    out: List[dict] = []
    # day folders are IST days of receive time: one day of margin either side covers any exchange time in the window
    day, last = start.date() - timedelta(days=1), end.date() + timedelta(days=1)
    while day <= last:
        for path in day_files(Path(root), day):
            table = ds.dataset(str(path), format="parquet").to_table(filter=expr)
            for r in table.to_pylist():
                out.append({k: (_us(v) if isinstance(v, datetime) else v) for k, v in r.items()})
        day += timedelta(days=1)
    out.sort(key=lambda r: (r["exchange_ts"] if r["exchange_ts"] is not None else r["recv_ts"], r["recv_ts"],
                            r["seq"]))
    return out


def read(root: Path, instrument: Union[str, int], start: datetime, end: datetime) -> List[object]:
    """Every stored packet of ``instrument`` in ``[start, end)``, in replay order, as the spool held it."""
    return [rc.to_packet(r) for r in rows(root, instrument, start, end)]
