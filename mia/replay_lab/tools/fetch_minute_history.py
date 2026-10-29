"""Read-only shared-service 1-minute (and daily) history for the F&O stock universe and NSE sector indices.

Feeds the sector-input test on past sessions (docs/PROJECT_TRACKER.md). Resumable: one file per symbol,
skipped when it already covers the requested range. The Insight data service owns Kite credentials and rate limits.

    python -m replay_lab.tools.fetch_minute_history --from 2026-07-01 --to 2026-10-01
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx

from replay_lab.kite_session import KiteSessionInvalid, exit_session_invalid, raise_if_session_invalid
from replay_lab.tools.catalogue import option_underlyings
from replay_lab.tools.fetch_universe import IST
from market_contracts.market_data_client import historical, instruments

OUT = Path(__file__).resolve().parents[1] / "data" / "minute_history"
CHUNK_DAYS = 55  # Kite serves at most 60 days of 1-minute candles per request
ATTEMPTS = 4                 # DF-3: per chunk; 429, 5xx and network errors back off exponentially
BACKOFF_S = 2.0
RETRYABLE = {429, 500, 502, 503, 504}
SECTOR_INDICES = ["NIFTY 50", "NIFTY BANK", "NIFTY AUTO", "NIFTY FIN SERVICE", "NIFTY FMCG", "NIFTY IT",
                  "NIFTY MEDIA", "NIFTY METAL", "NIFTY PHARMA", "NIFTY PSU BANK", "NIFTY PVT BANK", "NIFTY REALTY",
                  "NIFTY ENERGY", "NIFTY INFRA", "NIFTY COMMODITIES", "NIFTY CONSUMPTION", "NIFTY HEALTHCARE",
                  "NIFTY OIL AND GAS", "NIFTY CONSR DURBL", "NIFTY CHEMICALS", "NIFTY CAPITAL MKT", "NIFTY IND DEFENCE"]


def minute_history_symbols() -> dict[str, str]:
    """The one universe the minute_history job archives: file stem -> kind (F&O stocks + sector indices).
    Readiness (orchestrator.batch_health) counts exactly these, so a renamed or delisted symbol's old file stays as
    history without failing the previous-session check (T-1960)."""
    stems = {s.replace(" ", "_"): "STOCK" for s in option_underlyings()}
    stems.update({s.replace(" ", "_"): "INDEX" for s in SECTOR_INDICES})
    return stems


async def fetch(client, settings, headers, limiter, token: int, interval: str, start: datetime, end: datetime,
                sleep=asyncio.sleep) -> list:
    """Chunked history. DF-3 (the old loop never retried): a rate limit, server error or network failure is retried
    with exponential backoff up to ATTEMPTS; an invalid Kite session stops at once (KiteSessionInvalid); any other
    HTTP error is raised for this symbol."""
    rows, cursor = [], start
    step = timedelta(days=CHUNK_DAYS if interval == "minute" else 1900)
    while cursor < end:
        chunk_end = min(cursor + step, end)
        for attempt in range(ATTEMPTS):
            try:
                rows.extend(await historical(client, token, interval, cursor, chunk_end))
                break
            except httpx.HTTPStatusError as exc:
                raise_if_session_invalid(exc.response)
                if exc.response.status_code not in RETRYABLE or attempt == ATTEMPTS - 1:
                    raise
            except httpx.TransportError:
                if attempt == ATTEMPTS - 1:
                    raise
            await sleep(BACKOFF_S * 2 ** attempt)
        cursor = chunk_end + timedelta(seconds=1)
    unique = {row[0]: row for row in rows}
    return [unique[key] for key in sorted(unique)]


def incomplete_sessions(meta: dict, first: date, last: date, kind: str) -> list[str]:
    """Sessions in [first, last] that the stored file holds with missing minutes (judged against the schedule)."""
    from data_quality.validate import parse_kite_ts, series_report
    stamps = []
    for row in meta.get("candles") or []:
        try:
            ts = parse_kite_ts(row[0])
        except (ValueError, TypeError, IndexError):
            continue
        if first <= ts.date() <= last:
            stamps.append(ts)
    report = series_report(stamps, interval_minutes=1, kind=kind)
    return [day for day, s in report["by_session"].items() if s["state"] == "INCOMPLETE"]


# T-820 (corporate actions): Kite adjusts past candles for splits / bonuses / rights / spin-offs / extraordinary
# dividends on the ex-date, retroactively (Zerodha support + Kite Connect forum staff, read 15 Oct 2026). Merging a
# fresh range into an older file would then mix unadjusted old candles with adjusted new ones. Each stock refresh
# re-reads OVERLAP_DAYS before the file's last stored day; a moved close on a completed stored session means the
# history was re-adjusted, and the whole span is refetched and REPLACED (header records it).
OVERLAP_DAYS = 7
READJUST_TOLERANCE = 1e-4


def moved_closes(existing: list, fresh: list, tol: float = READJUST_TOLERANCE) -> list[str]:
    """Candles present in both whose close moved (relative > tol). The stored file's LAST session is excluded: it may
    be a partial day legitimately re-fetched (see merge_candles)."""
    if not existing:
        return []
    last_day = max(str(r[0])[:10] for r in existing)
    old = {r[0]: r[4] for r in existing if str(r[0])[:10] < last_day and len(r) > 4}
    out = []
    for r in fresh:
        o, c = old.get(r[0]), (r[4] if len(r) > 4 else None)
        if isinstance(o, (int, float)) and isinstance(c, (int, float)) and c and abs(c - o) > tol * abs(c):
            out.append(f"{r[0]} {o:g}->{c:g}")
    return out


# T-1741 (24 Oct audit, docs/designs/backtest-data-freshness.md 1.3): Kite serves index minutes 09:15-15:29 and the
# backtest's own Kite cache keeps them all (375 a session), but this archive refused the 15:15-15:29 minutes as "outside
# the session": data_quality's INDEX window ends at 15:15 in the CAS era (the CAS-stock part of an index freezes then,
# NSE/CMTR/73362 sec. 6.5.2; its non-CAS members trade to the CM_NONCAS close). So 23 Oct NIFTY had 360 minutes here
# and the backtest replayed the index sessions without their last 15 minutes. Index minutes are kept to this anchor.
INDEX_MINUTE_END = "CM_NONCAS.close"


def keep_index_tail(refused: list[dict], kind: str) -> tuple[list, list[dict]]:
    """(rows to keep, rows still refused): an INDEX minute refused ONLY for lying after the INDEX close but before
    ``INDEX_MINUTE_END`` of its day is kept (every other check passed); anything else stays refused."""
    if kind != "INDEX":
        return [], refused
    import market_schedule
    from data_quality.validate import parse_kite_ts
    kept, still = [], []
    for item in refused:
        reasons, row = item.get("reasons") or [], item.get("row") or []
        try:
            ts = parse_kite_ts(row[0]).astimezone(IST)
            end = market_schedule.resolve_time(INDEX_MINUTE_END, ts.date())
        except (ValueError, TypeError, IndexError):
            still.append(item)
            continue
        if (len(reasons) == 1 and reasons[0].startswith("outside the session") and end is not None
                and ts.time().replace(tzinfo=None) < end):
            kept.append(row)
        else:
            still.append(item)
    return kept, still


def merge_candles(existing: list, fresh: list) -> list:
    """Union by candle timestamp; a re-fetched candle replaces the stored one. Sorted by time."""
    merged = {row[0]: row for row in existing}
    merged.update({row[0]: row for row in fresh})
    return [merged[key] for key in sorted(merged)]


async def main(first: date, last: date, daily_days: int, *, settings=None, client_factory=None,
               out: Path | None = None) -> dict:
    """Raises KiteSessionInvalid on the first HTTP 401/403. Returns {"written", "skipped", "failed", "symbols"}."""
    settings = settings
    out = Path(out) if out else OUT
    start = datetime.combine(first, datetime.min.time(), IST)
    end = datetime.combine(last, datetime.min.time(), IST) + timedelta(hours=16)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
    async with factory() as client:
        rows = await instruments(client, "NSE")
        stocks = {r["tradingsymbol"]: int(r["instrument_token"]) for r in rows if r["segment"] == "NSE"}
        indices = {r["tradingsymbol"]: int(r["instrument_token"]) for r in rows if r["segment"] == "INDICES"}
        # T-1444: a renamed stock keeps its token; fold the old-name file into the current one before anything is read.
        from replay_lab.tools.renames import fold_renamed_files
        folded = fold_renamed_files(out / "minute", {t: s for s, t in {**stocks, **indices}.items()})
        if folded:
            print("history follows the token after a rename:", ", ".join(folded), flush=True)
        jobs = [(s, stocks[s], "STOCK") for s in sorted(option_underlyings()) if s in stocks]
        jobs += [(s, indices[s], "INDEX") for s in SECTOR_INDICES if s in indices]
        missing = [s for s in SECTOR_INDICES if s not in indices]
        if missing:
            print("indices not in the Kite catalogue:", ", ".join(missing))
        done = failed = skipped = 0
        for symbol, token, kind in jobs:
            path = out / "minute" / f"{symbol.replace(' ', '_')}.json"
            if path.exists():
                meta = json.loads(path.read_text(encoding="utf-8"))
                # DF-3: "covers the range" also needs every stored session in it complete (missing-period detection).
                if (meta.get("from") <= first.isoformat() and meta.get("to") >= last.isoformat()
                        and not incomplete_sessions(meta, first, last, kind)):
                    skipped += 1
                    continue
            old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
            old_candles = (old or {}).get("candles") or []
            fetch_start = start
            if kind == "STOCK" and old_candles:   # T-820: always overlap stored completed days to detect re-adjustment
                last_stored = date.fromisoformat(max(str(r[0])[:10] for r in old_candles))
                fetch_start = min(start, datetime.combine(last_stored - timedelta(days=OVERLAP_DAYS), datetime.min.time(), IST))
            readjusted = None
            try:
                minute = await fetch(client, settings, None, None, token, "minute", fetch_start, end)
                moved = moved_closes(old_candles, minute) if kind == "STOCK" else []
                if moved:   # Kite re-adjusted this stock's history: refetch the whole stored span and replace it
                    span_start = datetime.combine(min(first, date.fromisoformat(old.get("from") or first.isoformat())),
                                                  datetime.min.time(), IST)
                    minute = await fetch(client, settings, None, None, token, "minute", span_start, end)
                    readjusted = {"detected_at": datetime.now(IST).isoformat(timespec="seconds"), "moved": moved[:3],
                                  "basis": "Kite re-adjusts past candles on a corporate-action ex-date; span refetched"}
                    print(f"{symbol}: history re-adjusted by Kite ({moved[0]}); whole span refetched", flush=True)
                daily = (await fetch(client, settings, None, None, token, "day", end - timedelta(days=daily_days), end)
                         if kind == "INDEX" else None)
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                failed += 1
                print(f"{symbol}: {type(exc).__name__}", flush=True)
                continue
            # DF-2: invalid candles (impossible OHLC, outside the session, unparseable) never reach the archive;
            # how many were refused and why is kept in the file header, not dropped silently.
            from data_quality import split_valid
            minute, refused = split_valid(minute, kind=kind)
            tail, refused = keep_index_tail(refused, kind)   # T-1741: index minutes to 15:29, as the backtest cache
            if tail:
                minute = merge_candles(minute, tail)
            path.parent.mkdir(parents=True, exist_ok=True)
            # Merge with what is already archived: fetching one new day must never shrink a longer history. After a
            # re-adjustment (T-820) the refetched span REPLACES the file: old unadjusted candles must not survive.
            span_from, span_to = first.isoformat(), last.isoformat()
            if old is not None:
                if readjusted is None:
                    minute = merge_candles(old_candles, minute)
                span_from = min(span_from, old.get("from") or span_from)
                span_to = max(span_to, old.get("to") or span_to)
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"symbol": symbol, "kind": kind, "instrument_token": token, "interval": "minute",
                                       "from": span_from, "to": span_to, "source": "KITE_HISTORICAL",
                                       "quality": {"refused": len(refused), "refused_sample": refused[:5],
                                                   "validated_at": datetime.now(IST).isoformat(timespec="seconds")},
                                       **({"readjusted": readjusted} if readjusted else {}),
                                       "candles": minute}), encoding="utf-8")
            tmp.replace(path)
            if daily is not None:
                day_path = out / "day" / f"{symbol.replace(' ', '_')}.json"
                day_path.parent.mkdir(parents=True, exist_ok=True)
                if day_path.exists():
                    daily = merge_candles(json.loads(day_path.read_text(encoding="utf-8")).get("candles") or [], daily)
                day_path.write_text(json.dumps({"symbol": symbol, "kind": kind, "instrument_token": token,
                                                "interval": "day", "source": "KITE_HISTORICAL", "candles": daily}),
                                    encoding="utf-8")
            done += 1
            if done % 25 == 0:
                print(f"{done} written, {skipped} already complete, {failed} failed", flush=True)
        print(f"complete: {done} written, {skipped} already complete, {failed} failed, {len(jobs)} symbols")
    return {"written": done, "skipped": skipped, "failed": failed, "symbols": len(jobs)}


def exit_code(summary: dict) -> int:
    """1 when symbols were due but none was written (it used to exit 0 = SUCCESS with nothing archived)."""
    return 1 if summary["failed"] and not summary["written"] else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="first", required=True, help="first session (YYYY-MM-DD)")
    parser.add_argument("--to", dest="last", required=True, help="last session (YYYY-MM-DD)")
    parser.add_argument("--daily-days", type=int, default=500, help="daily history for indices")
    args = parser.parse_args()
    try:
        result = asyncio.run(main(date.fromisoformat(args.first), date.fromisoformat(args.last), args.daily_days))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    from batch_scheduler.result import report
    report(result["written"], result["written"] + result["skipped"], result["symbols"],
           detail=f"{result['written']} written, {result['skipped']} already complete, {result['failed']} failed "
                  f"of {result['symbols']} symbols")
    code = exit_code(result)
    if code:
        print(f"FAILED: nothing written ({result['failed']} of {result['symbols']} symbols failed)", file=sys.stderr)
    sys.exit(code)
