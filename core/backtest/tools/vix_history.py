"""T-344: India VIX history (daily + 5-minute bars) for replay tools via the shared Insight service.

Nightly (batch job ``vix_history``): one daily-candle request and one 5-minute request for the session. The Insight
service owns Kite credentials and rate limits.

    python -m backtest.tools.vix_history --from 2026-10-06 --to 2026-10-06
    # First back-fill (NOT run automatically; needs a valid Kite session, run on the live machine after the close):
    python -m backtest.tools.vix_history --days 400

Storage: replay_lab/data/vix/india_vix_day.csv and india_vix_5minute.csv (columns ts_ist,open,high,low,close), and
india_vix_asked.json: what Kite answered per interval and session (shared.contracts.history_gaps.note_answers).
Owner 16 Nov 2026 (fetch once, then append only what changed): a run asks Kite only for the sessions still missing
(history_gaps.still_missing: a final session answered with bars, or with nothing once settled, is never asked again;
a run with nothing missing makes no Kite call), in whole days (history_gaps.window: market-data serves the days it
holds). A FINAL session's stored bars are never overwritten. The evening's day candle is PROVISIONAL (T-3186: VIX
closed 22 Oct at 15.73 in the evening, 15.76 at 01:30): it is stored, not recorded, and the next run that finds it
final (from the next morning, shared.session.day_close_settled_at) reads it again and replaces it once; the stored
sessions of the READJUST_OVERLAP_DAYS before the first asked day without a final record are asked with it. The first
run with this record seeds it from the stored files (``seed_record``): every stored final session counts as answered,
except the newest stored day candle (the one evening read that may be provisional), asked once more. Before,
the evening close was kept for good and both windows ended at 16:00 (a bar open: a Kite call on every run). Bars outside 5 < value < 100 are rejected (counted, never stored). Gaps (NSE sessions missing
inside the stored daily range) are reported by ``find_gaps``; they are flagged, never filled with invented values.
Gap detection only covers years with a verified holiday calendar (config/market_calendar.json); other years are
not judged, so older back-filled holidays are not reported as gaps.

``load_vix`` (read-only) and ``vix_regime`` (a documented option for the variants study; not wired into
signal_variants.yaml) are the consumers' API.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

import httpx

from backtest.kite_session import KiteSessionInvalid, exit_session_invalid
from backtest.tools.fetch_universe import IST
from shared.contracts.market_data_client import historical, instruments

OUT = BACKTEST_DATA_DIR / "vix"
SYMBOL = "INDIA VIX"
VIX_MIN, VIX_MAX = 5.0, 100.0
CHUNK_DAYS = {"day": 1900, "5minute": 95}          # Kite per-request limits
FIELDS = ["ts_ist", "open", "high", "low", "close"]


def plausible(bar: list) -> bool:
    """True when OHLC are numbers, each inside (VIX_MIN, VIX_MAX), and high >= low."""
    try:
        o, h, lo, c = (float(x) for x in bar[1:5])
    except (TypeError, ValueError, IndexError):
        return False
    return all(VIX_MIN < v < VIX_MAX for v in (o, h, lo, c)) and h >= lo


def _ts(value) -> str:
    """Kite timestamp (ISO with offset) -> tz-aware IST ISO string."""
    text = str(value).strip().replace(" ", "T", 1)
    if len(text) > 5 and text[-5] in "+-" and text[-4:].isdigit() and ":" not in text[-5:]:
        text = text[:-2] + ":" + text[-2:]   # Kite sends +0530; Python 3.10 fromisoformat needs +05:30
    stamp = datetime.fromisoformat(text)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=IST)
    return stamp.astimezone(IST).isoformat()


def path_for(interval: str, out: Path | None = None) -> Path:
    return Path(out or OUT) / f"india_vix_{interval}.csv"


def _read(path: Path) -> dict[str, list[str]]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["ts_ist"]: [row[k] for k in FIELDS] for row in csv.DictReader(handle)}


def append_bars(interval: str, candles: list, out: Path | None = None,
                replace: set[str] | frozenset = frozenset()) -> dict:
    """Append new, plausible bars. Stored timestamps are kept untouched, except those of the sessions in ``replace``
    (ISO days not recorded final: a provisional evening day close is replaced by the final one). Atomic write. ->
    counts (``replaced``: stored bars given a new value)."""
    path = path_for(interval, out)
    stored = _read(path)
    added = rejected = replaced = 0
    for bar in candles:
        if not plausible(bar):
            rejected += 1
            continue
        stamp = _ts(bar[0])
        row = [stamp] + [repr(float(x)) for x in bar[1:5]]
        if stamp in stored:
            if stamp[:10] in replace and stored[stamp] != row:
                stored[stamp] = row
                replaced += 1
            continue
        stored[stamp] = row
        added += 1
    if added or replaced:
        path.parent.mkdir(parents=True, exist_ok=True)
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(FIELDS)
        for stamp in sorted(stored):
            writer.writerow(stored[stamp])
        tmp = path.with_suffix(".csv.tmp")
        tmp.write_text(buffer.getvalue(), encoding="utf-8")
        tmp.replace(path)
    return {"added": added, "rejected": rejected, "stored": len(stored), **({"replaced": replaced} if replaced else {})}


def asked_path(out: Path | None = None) -> Path:
    return Path(out or OUT) / "india_vix_asked.json"


def _read_asked(out: Path | None) -> dict:
    try:
        body = json.loads(asked_path(out).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def _write_asked(out: Path | None, asked: dict) -> None:
    path = asked_path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asked, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def seed_record(interval: str, stored_days: set[date], now: datetime) -> dict:
    """T-3781 review S3: the record a store kept before ``india_vix_asked.json`` starts with: every stored session final
    at ``now`` counts as answered with bars (never asked again, never overwritten), except the NEWEST stored day
    candle: the nightly job read it the evening it closed, so it is the one that may still hold the provisional close
    (T-3186); it is asked once more and replaced when final."""
    from shared.contracts import history_gaps
    keep = set(stored_days)
    if interval == "day" and keep:
        keep.discard(max(keep))
    return history_gaps.note_answers(interval, sorted(keep), keep, now)


def due_sessions(interval: str, first: date, last: date, stored_days: set[date], asked: dict,
                 now: datetime) -> list[date]:
    """The sessions to ask Kite for at ``now`` (shared.contracts.history_gaps.still_missing; ``asked``: ISO day ->
    record): every possible session of [first, last] not answered final, and each stored session of the
    READJUST_OVERLAP_DAYS before ``first`` without a final record (the provisional evening day close)."""
    import shared.session
    from shared.contracts import history_gaps
    from shared.contracts.kite_history import READJUST_OVERLAP_DAYS
    held = {date.fromisoformat(k) for k, r in asked.items() if (r or {}).get("state") == history_gaps.BARS}
    lookback = sorted(d for d in stored_days if first - timedelta(days=READJUST_OVERLAP_DAYS) <= d < first)
    days = lookback + [first + timedelta(days=k) for k in range((last - first).days + 1)]
    return history_gaps.still_missing(interval, [d for d in days if shared.session.may_be_session(d)], held, asked, now)


def _sessions(first: date, last: date) -> list[date]:
    """NSE sessions in [first, last], only for the calendar's verified year(s); other years are not judged. T-1641: the
    one schedule reader decides (a served special session such as Muhurat Sun 8 Nov 2026 is a session)."""
    import shared.session
    sched = shared.session.load()
    days, cursor = [], first
    while cursor <= last:
        if sched.is_trading_day(cursor) is True:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def find_gaps(out: Path | None = None, sessions=_sessions) -> list[str]:
    """Session dates inside the stored daily range that have no bar (flagged, never filled)."""
    stored = _read(path_for("day", out))
    if not stored:
        return []
    have = {s[:10] for s in stored}
    lo, hi = date.fromisoformat(min(have)), date.fromisoformat(max(have))
    return [d.isoformat() for d in sessions(lo, hi) if d.isoformat() not in have]


def load_vix(date_from, date_to, interval: str = "day", out: Path | None = None):
    """Read-only. ``[{ts, open, high, low, close}]`` (tz-aware IST datetimes) for dates in [date_from, date_to]
    (date or ISO string); None when the file is missing or nothing falls in range."""
    stored = _read(path_for(interval, out))
    if not stored:
        return None
    lo, hi = date.fromisoformat(str(date_from)[:10]), date.fromisoformat(str(date_to)[:10])
    rows = [{"ts": datetime.fromisoformat(s), "open": float(v[1]), "high": float(v[2]), "low": float(v[3]),
             "close": float(v[4])} for s, v in sorted(stored.items()) if lo <= date.fromisoformat(s[:10]) <= hi]
    return rows or None


def vix_regime(close: float, low: float = 14.0, high: float = 20.0) -> str:
    """Documented option for the variants study (not wired in): LOW < ``low`` <= NORMAL < ``high`` <= HIGH.
    The thresholds are placeholders to validate on the back-filled series, not tuned trading rules."""
    return "LOW" if close < low else "HIGH" if close >= high else "NORMAL"


async def _fetch(client, settings, headers, limiter, token, interval, start, end) -> list:
    """Chunks of whole days from ``start`` (a midnight, history_gaps.window): each ends one second before the next."""
    rows, cursor, step = [], start, timedelta(days=CHUNK_DAYS[interval])
    while cursor < end:
        chunk_end = min(cursor + step - timedelta(seconds=1), end)
        for attempt in range(3):
            try:
                rows.extend(await historical(client, token, interval, cursor, chunk_end))
            except httpx.HTTPStatusError as exc:
                from backtest.kite_session import raise_if_session_invalid
                raise_if_session_invalid(exc.response)
                raise
            break
        cursor = chunk_end + timedelta(seconds=1)
    return rows


async def main(first: date, last: date, *, settings=None, client_factory=None, out: Path | None = None,
               now: datetime | None = None) -> dict:
    """Raises KiteSessionInvalid on the first 401/403. Returns counts per interval (``asked``: the sessions asked of
    Kite, 0 when nothing was missing: no Kite call) plus ``gaps``."""
    from shared.contracts import history_gaps
    settings = settings
    now = now or datetime.now(IST)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
    result: dict = {}
    asked_all = _read_asked(out)
    async with factory() as client:
        token = None
        for interval in ("day", "5minute"):
            stored_days = {date.fromisoformat(stamp[:10]) for stamp in _read(path_for(interval, out))}
            if interval not in asked_all:      # T-3781 review S3: the first run after this record began
                asked_all[interval] = seed_record(interval, stored_days, now)
                _write_asked(out, asked_all)
            asked = dict(asked_all[interval])
            due = due_sessions(interval, first, last, stored_days, asked, now)
            if not due:
                result[interval] = {**append_bars(interval, [], out), "asked": 0}
                continue
            if token is None:
                rows = await instruments(client, "NSE")
                token = next((int(r["instrument_token"]) for r in rows
                              if r["tradingsymbol"] == SYMBOL and r["segment"] == "INDICES"), None)
                if token is None:
                    raise SystemExit(f"{SYMBOL} is not in the Kite NSE catalogue.")
            candles = await _fetch(client, settings, None, None, token, interval, *history_gaps.window(min(due), max(due)))
            got = {date.fromisoformat(_ts(c[0])[:10]) for c in candles}
            result[interval] = {**append_bars(interval, candles, out, replace={d.isoformat() for d in due}),
                                "asked": len(due)}
            asked.update(history_gaps.note_answers(interval, due, got, now))
            asked_all[interval] = asked
            _write_asked(out, asked_all)
    result["gaps"] = find_gaps(out)
    print(f"vix_history {first}..{last}: day {result['day']}, 5minute {result['5minute']}, gaps {len(result['gaps'])}"
          + (f" (first {result['gaps'][:5]})" if result["gaps"] else ""))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="first")
    parser.add_argument("--to", dest="last")
    parser.add_argument("--days", type=int, help="back-fill the last N calendar days up to --to (default today)")
    args = parser.parse_args()
    last = date.fromisoformat(args.last) if args.last else datetime.now(IST).date()
    first = last - timedelta(days=args.days) if args.days else date.fromisoformat(args.first or last.isoformat())
    try:
        summary = asyncio.run(main(first, last))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    from shared.contracts.batch_result import report
    report(summary["day"]["added"] + summary["5minute"]["added"],
           summary["day"]["stored"] + summary["5minute"]["stored"],
           detail=f"day +{summary['day']['added']} (rejected {summary['day']['rejected']}), "
                  f"5minute +{summary['5minute']['added']}, {len(summary['gaps'])} gap(s)")
    sys.exit(0)
