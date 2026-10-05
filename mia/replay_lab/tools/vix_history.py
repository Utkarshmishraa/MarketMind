"""T-344: India VIX history (daily + 5-minute bars) for the replay tools. Read-only Kite historical API.

Nightly (batch job ``vix_history``): one daily-candle request and one 5-minute request for the session, using the
same RateLimiter / Kite-session handling as fetch_minute_history. Credentials come from orchestrator.config and are
never printed.

    python -m replay_lab.tools.vix_history --from 2026-10-06 --to 2026-10-06
    # First back-fill (NOT run automatically; needs a valid Kite session, run on the live machine after the close):
    python -m replay_lab.tools.vix_history --days 400

Storage: replay_lab/data/vix/india_vix_day.csv and india_vix_5minute.csv (columns ts_ist,open,high,low,close).
Append-only: a timestamp already stored is never overwritten, so a re-run is idempotent and a half-finished
back-fill resumes. Bars outside 5 < value < 100 are rejected (counted, never stored). Gaps (NSE sessions missing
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

import httpx

from orchestrator.config import load_settings
from replay_lab.kite_session import KiteSessionInvalid, exit_session_invalid, raise_if_session_invalid
from replay_lab.tools.fetch_universe import IST, RateLimiter

OUT = Path(__file__).resolve().parents[1] / "data" / "vix"
SYMBOL = "INDIA VIX"
VIX_MIN, VIX_MAX = 5.0, 100.0
CHUNK_DAYS = {"day": 1900, "5minute": 95}          # Kite per-request limits
FIELDS = ["ts_ist", "open", "high", "low", "close"]
CALENDAR = Path(__file__).resolve().parents[2] / "config" / "market_calendar.json"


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


def append_bars(interval: str, candles: list, out: Path | None = None) -> dict:
    """Append new, plausible bars. Stored timestamps are kept untouched. Atomic write. -> counts."""
    path = path_for(interval, out)
    stored = _read(path)
    added = rejected = 0
    for bar in candles:
        if not plausible(bar):
            rejected += 1
            continue
        stamp = _ts(bar[0])
        if stamp in stored:
            continue
        stored[stamp] = [stamp] + [repr(float(x)) for x in bar[1:5]]
        added += 1
    if added:
        path.parent.mkdir(parents=True, exist_ok=True)
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(FIELDS)
        for stamp in sorted(stored):
            writer.writerow(stored[stamp])
        tmp = path.with_suffix(".csv.tmp")
        tmp.write_text(buffer.getvalue(), encoding="utf-8")
        tmp.replace(path)
    return {"added": added, "rejected": rejected, "stored": len(stored)}


def _sessions(first: date, last: date) -> list[date]:
    """NSE sessions in [first, last], only for the calendar's verified year(s); other years are not judged."""
    try:
        data = json.loads(CALENDAR.read_text(encoding="utf-8"))
        holidays = {str(h) for h in data.get("holidays") or []}
        years = {int(data["year"])}
    except (OSError, ValueError, KeyError):
        return []
    days, cursor = [], first
    while cursor <= last:
        if cursor.year in years and cursor.weekday() < 5 and cursor.isoformat() not in holidays:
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
    rows, cursor, step = [], start, timedelta(days=CHUNK_DAYS[interval])
    while cursor < end:
        chunk_end = min(cursor + step, end)
        for attempt in range(3):
            await limiter.wait()
            response = await client.get(f"{settings.zerodha_api_base_url}/instruments/historical/{token}/{interval}",
                                        headers=headers, params={"from": cursor.strftime("%Y-%m-%d %H:%M:%S"),
                                                                 "to": chunk_end.strftime("%Y-%m-%d %H:%M:%S")})
            raise_if_session_invalid(response)
            if response.status_code != 429:
                break
            await asyncio.sleep(2 * (attempt + 1))
        response.raise_for_status()
        rows.extend(response.json()["data"]["candles"])
        cursor = chunk_end + timedelta(seconds=1)
    return rows


async def main(first: date, last: date, *, settings=None, client_factory=None, out: Path | None = None) -> dict:
    """Raises KiteSessionInvalid on the first 401/403. Returns counts per interval plus ``gaps``."""
    settings = settings or load_settings()
    if not settings.zerodha_api_key or not settings.zerodha_access_token:
        raise SystemExit("Kite credentials are not configured.")
    headers = {"X-Kite-Version": "3", "Authorization": f"token {settings.zerodha_api_key}:{settings.zerodha_access_token}"}
    start = datetime.combine(first, datetime.min.time(), IST)
    end = datetime.combine(last, datetime.min.time(), IST) + timedelta(hours=16)
    limiter = RateLimiter(2.5)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
    result: dict = {}
    async with factory() as client:
        response = await client.get(f"{settings.zerodha_api_base_url}/instruments/NSE", headers=headers)
        raise_if_session_invalid(response)
        response.raise_for_status()
        token = next((int(r["instrument_token"]) for r in csv.DictReader(io.StringIO(response.text))
                      if r["tradingsymbol"] == SYMBOL and r["segment"] == "INDICES"), None)
        if token is None:
            raise SystemExit(f"{SYMBOL} is not in the Kite NSE catalogue.")
        for interval in ("day", "5minute"):
            candles = await _fetch(client, settings, headers, limiter, token, interval, start, end)
            result[interval] = append_bars(interval, candles, out)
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
    from batch_scheduler.result import report
    report(summary["day"]["added"] + summary["5minute"]["added"],
           summary["day"]["stored"] + summary["5minute"]["stored"],
           detail=f"day +{summary['day']['added']} (rejected {summary['day']['rejected']}), "
                  f"5minute +{summary['5minute']['added']}, {len(summary['gaps'])} gap(s)")
    sys.exit(0)
