"""Read-only shared-service 1-minute (and daily) history for the F&O stock universe and NSE sector indices.

Feeds the sector-input test on past sessions (docs/PROJECT_TRACKER.md). Resumable: one file per symbol,
skipped when it already covers the requested range. The Insight data service owns Kite credentials and rate limits.

    python -m backtest.tools.fetch_minute_history --from 2026-07-01 --to 2026-10-01

T-3187, the backfill of what the replay read and live never recorded (owner 7 Nov): ``--set non-fno`` the recorded
universe's stocks without derivatives, ``--set options`` the option contracts the replay asked for or a late lease
left short, ``--set both``; ``--only A,B`` narrows, ``--from`` / ``--to`` change the span (default 26 Oct - 6 Nov 2026),
``--dry-run`` prints the reads and minutes without one network call. One read per symbol, through market-data's limiter
(caller replay-lab, the bulk lane). Refused in the change freeze (shared.session); a run that reaches it stops, and the
next run carries on from ``minute_history/backfill_ledger.json``. A session's stored bars are replaced only by more
minutes; the one exception is a Kite re-adjustment (T-820). backtest.tools.backfill_coverage reports the ledger.
The after-close chain runs it for the session just closed (backtest.tools.session_backfill); a stock whose stream bars are
complete for the day costs no read, so reads fall by themselves as the stream-only stocks start recording.

What Kite history cannot give: bid and ask quotes (a record is "Timestamp, Open, High, Low, Close, Volume, OI"), and
expired contracts ("It is not possible to retrieve instrument_tokens for expired contracts from the API", the exchange
flushes them at each expiry; https://kite.trade/docs/connect/v3/historical/, retrieved 2026-11-07). A contract the live
list no longer holds is therefore never asked, also not with an old recorded token.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

import httpx

from backtest.kite_session import KiteSessionInvalid, exit_session_invalid, raise_if_session_invalid
from backtest.tools.catalogue import option_underlyings
from backtest.tools.fetch_universe import IST
from shared.contracts.history_gaps import KITE_EMPTY   # a session Kite answered with no minute (the ledger's why)
from shared.contracts.market_data_client import (historical, history_run, history_stage, instruments,
                                                 note_history_retry, note_history_skipped)
from shared.contracts.kite_history import READJUST_OVERLAP_DAYS, history_reads_per_second, moved_closes
from shared.contracts.minute_universe import NON_FNO_KIND, SECTOR_INDICES  # T-2262: the one universe (minute_history_symbols)
from shared.contracts.minute_universe import recorded_non_fno_stocks

OUT = BACKTEST_DATA_DIR / "minute_history"
CHUNK_DAYS = 55  # Kite serves at most 60 days of 1-minute candles per request
ATTEMPTS = 4                 # DF-3: per chunk; 429, 5xx and network errors back off exponentially
BACKOFF_S = 2.0
RETRYABLE = {429, 500, 502, 503, 504}
BACKFILL_FIRST, BACKFILL_LAST = date(2026, 10, 26), date(2026, 11, 6)   # T-3187: the span the owner asked for
NON_FNO, OPTIONS = "NON_FNO_STOCK", "OPTION"                            # T-3187: the backfill's classes
CLASS_SEGMENT = {NON_FNO: "CM_NONCAS", OPTIONS: "FO"}                   # their sessions (config/session_schedule.yaml)
LEDGER_FILE = "backfill_ledger.json"
LEDGER_EVERY = 25
NOT_IN_KITE = "NOT_IN_KITE"   # T-3407: a forced name Kite's NSE instrument list does not hold (no token, no history)
RETRY_OUTCOMES = ("REFUSED", "FAILED")                                  # a later run asks these again
STREAM_COMPLETE = "STREAM_COMPLETE"                                     # the stream holds the day: no read
OPTION_NAME = re.compile(r"\d(CE|PE)$")
GAP_PREFIX = "bars:1m:"                                                 # backtest.sandbox.run_day's manifest key


async def fetch(client, settings, headers, limiter, token: int, interval: str, start: datetime, end: datetime,
                sleep=asyncio.sleep, served: list | None = None, recheck: bool = False) -> list:
    """Chunked history. DF-3 (the old loop never retried): a rate limit, server error or network failure is retried
    with exponential backoff up to ATTEMPTS; an invalid Kite session stops at once (KiteSessionInvalid); any other
    HTTP error is raised for this symbol. ``served`` (owner decision D2): gets the account ids of the keys that served.
    Each chunk ends one second before the next one starts, so a window from midnight (history_gaps.window) is asked in
    whole days (midnight to 23:59:59) and market-data serves the days it holds. ``recheck``: market-data's
    once-per-session corporate-action re-read (T-2636)."""
    rows, cursor = [], start
    step = timedelta(days=CHUNK_DAYS if interval == "minute" else 1900)
    extra = {} if served is None else {"served": served}
    if recheck:
        extra["recheck"] = True
    while cursor < end:
        chunk_end = min(cursor + step - timedelta(seconds=1), end)
        for attempt in range(ATTEMPTS):
            try:
                rows.extend(await historical(client, token, interval, cursor, chunk_end, **extra))
                break
            except httpx.HTTPStatusError as exc:
                raise_if_session_invalid(exc.response)
                if exc.response.status_code not in RETRYABLE or attempt == ATTEMPTS - 1:
                    raise
            except httpx.TransportError:
                if attempt == ATTEMPTS - 1:
                    raise
            note_history_retry()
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
# re-reads READJUST_OVERLAP_DAYS before the file's last stored day; a moved close on a completed stored session means
# the history was re-adjusted, and the whole span is refetched and REPLACED (header records it). T-2798: the detector
# is the shared one (shared.contracts.kite_history.moved_closes), also used by the backtest's night fetch.


# T-1741: index minutes refused only for lying after the INDEX close are kept to the CM_NONCAS close
# (data_quality.keep_index_tail, the one rule the backtest's night cache uses too, T-2799).


def merge_candles(existing: list, fresh: list) -> list:
    """Union by candle timestamp; a re-fetched candle replaces the stored one. Sorted by time."""
    merged = {row[0]: row for row in existing}
    merged.update({row[0]: row for row in fresh})
    return [merged[key] for key in sorted(merged)]


async def read_stock_minutes(client, settings, symbol: str, token: int, kind: str, old: dict | None, first: date,
                             start: datetime, end: datetime) -> tuple[list, dict | None]:
    """(1-minute rows, the re-adjustment note or None) of one stock or index. T-820: a stock with stored bars is read
    from READJUST_OVERLAP_DAYS before its last stored day; a moved close refetches the whole stored span, to replace.
    Owner 16 Nov 2026 (audit 17 Nov): that overlap ended at 16:00, a bar open, so market-data asked Kite on every run;
    it is now asked in whole days (shared.contracts.history_gaps.window) as market-data's once-per-session
    corporate-action re-read (``recheck``, T-2636): the first read of the session is fresh from Kite (a re-adjusted
    history drops market-data's held days too), every later one is served from the days market-data holds."""
    from shared.contracts import history_gaps
    old_candles = (old or {}).get("candles") or []
    fetch_start, recheck = start, False
    if kind != "INDEX" and old_candles:   # T-820: always overlap stored completed days to detect re-adjustment
        last_stored = date.fromisoformat(max(str(r[0])[:10] for r in old_candles))
        overlap_from = history_gaps.window(last_stored - timedelta(days=READJUST_OVERLAP_DAYS), last_stored)[0]
        fetch_start, recheck = min(start, overlap_from), True
    minute = await fetch(client, settings, None, None, token, "minute", fetch_start, end, recheck=recheck)
    moved = moved_closes(old_candles, minute) if kind != "INDEX" else []
    if not moved:
        return minute, None
    # Kite re-adjusted this stock's history: refetch the whole stored span and replace it
    span_start = history_gaps.window(min(first, date.fromisoformat(old.get("from") or first.isoformat())), first)[0]
    minute = await fetch(client, settings, None, None, token, "minute", span_start, end)
    print(f"{symbol}: history re-adjusted by Kite ({moved[0]}); whole span refetched", flush=True)
    return minute, {"detected_at": datetime.now(IST).isoformat(timespec="seconds"), "moved": moved[:3],
                    "basis": "Kite re-adjusts past candles on a corporate-action ex-date; span refetched"}


def covers(meta: dict, first: date, last: date, kind: str, now: datetime | None = None) -> bool:
    """A stored file covers [first, last] when its span does, every stored session in it is complete (DF-3) and, owner
    10 Nov 2026 (a stock absent on Mon 9 Nov stayed "not recovered yet": a session with NO stored minute is not in the
    series report, so the file passed as complete and was skipped every pass), every trading session of the span is
    answered (shared.contracts.history_gaps): it holds minutes, or Kite answered nothing for it once it was final
    (recorded in the file's ``asked``, owner 16 Nov 2026: before, a suspended stock was asked again on every pass).
    Pure apart from the session calendar and the clock."""
    if not (str(meta.get("from") or "9") <= first.isoformat() and str(meta.get("to") or "") >= last.isoformat()):
        return False
    if incomplete_sessions(meta, first, last, kind):
        return False
    import shared.session
    from shared.contracts import history_gaps
    sched = shared.session.load()
    held = {date.fromisoformat(str(row[0])[:10]) for row in meta.get("candles") or []
            if isinstance(row, (list, tuple)) and row}
    days = [first + timedelta(days=k) for k in range((last - first).days + 1)]
    days = [d for d in days if shared.session.may_be_session(d, schedule=sched)]
    return not history_gaps.still_missing("minute", days, held, meta.get("asked") or {}, now or datetime.now(IST))


def empty_answers(first: date, last: date, minute: list, now: datetime) -> dict[str, dict]:
    """The sessions of [first, last] a read answered with no minute, final at ``now`` (history_gaps.note_answers): the
    file's ``asked`` record, so ``covers`` never asks them again (an empty answer before the session settled is asked
    once more after it, history_gaps.still_missing). Only the sessions the read's whole-day window covered
    (history_gaps.covered_sessions). Sessions with minutes need no record (they are held)."""
    import shared.session
    from shared.contracts import history_gaps
    got = {date.fromisoformat(str(row[0])[:10]) for row in minute}
    days = [first + timedelta(days=k) for k in range((last - first).days + 1)]
    days = [d for d in days if shared.session.may_be_session(d) and d not in got]
    return history_gaps.note_answers("minute", history_gaps.covered_sessions(days, *history_gaps.window(first, last)),
                                     got, now)


async def main(first: date, last: date, daily_days: int, *, settings=None, client_factory=None,
               out: Path | None = None, force: set[str] | frozenset[str] = frozenset()) -> dict:
    """``_main`` counted (owner review brief): the result's ``history_reads`` and one plain line in the jobs log say what
    the run's history reads cost (market_data_client.history_run)."""
    with history_run("minute history") as run:
        result = await _main(first, last, daily_days, settings=settings, client_factory=client_factory, out=out,
                             force=force)
    return {**result, "history_reads": run.result()}


async def _main(first: date, last: date, daily_days: int, *, settings=None, client_factory=None,
                out: Path | None = None, force: set[str] | frozenset[str] = frozenset()) -> dict:
    """Raises KiteSessionInvalid on the first HTTP 401/403. Returns {"written", "skipped", "failed", "symbols", "forced"}.
    ``force``: names read whatever their file says (the capture recovery's lost names), a stock outside today's F&O
    list or an NSE index included. ``forced`` is Kite's answer for each of them (T-3407): READ (the history read
    answered and its bars were merged), FAILED (the read did not answer: a later run asks again) or NOT_IN_KITE (Kite's
    NSE instrument list has no stock or index of that name, so it has no history to read)."""
    from shared.contracts import history_gaps
    settings = settings
    out = Path(out) if out else OUT
    start, end = history_gaps.window(first, last)   # whole days: market-data serves what it holds (audit 17 Nov)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
    async with factory() as client:
        rows = await instruments(client, "NSE")
        stocks = {r["tradingsymbol"]: int(r["instrument_token"]) for r in rows if r["segment"] == "NSE"}
        indices = {r["tradingsymbol"]: int(r["instrument_token"]) for r in rows if r["segment"] == "INDICES"}
        # T-1444: a renamed stock keeps its token; fold the old-name file into the current one before anything is read.
        from backtest.tools.renames import fold_renamed_files
        folded = fold_renamed_files(out / "minute", {t: s for s, t in {**stocks, **indices}.items()})
        if folded:
            print("history follows the token after a rename:", ", ".join(folded), flush=True)
        jobs = [(s, stocks[s], "STOCK") for s in sorted(option_underlyings()) if s in stocks]
        jobs += [(s, indices[s], "INDEX") for s in SECTOR_INDICES if s in indices]
        jobs += [(s, stocks[s], "STOCK") for s in sorted(force) if s in stocks and all(j[0] != s for j in jobs)]
        jobs += [(s, indices[s], "INDEX") for s in sorted(force) if s in indices and all(j[0] != s for j in jobs)]
        # an empty catalogue answer proves nothing: such a name stays FAILED (asked again), never a gap on a guess
        forced = {s: NOT_IN_KITE if stocks and indices else "FAILED" for s in force if s not in stocks and s not in indices}
        missing = [s for s in SECTOR_INDICES if s not in indices]
        if missing:
            print("indices not in the Kite catalogue:", ", ".join(missing))
        done = failed = skipped = 0
        for symbol, token, kind in jobs:
            path = out / "minute" / f"{symbol.replace(' ', '_')}.json"
            if path.exists() and symbol not in force:
                meta = json.loads(path.read_text(encoding="utf-8"))
                if covers(meta, first, last, kind):   # DF-3 + every trading session held (missing-period detection)
                    skipped += 1
                    note_history_skipped()
                    continue
            old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
            old_candles = (old or {}).get("candles") or []
            readjusted = None
            try:
                minute, readjusted = await read_stock_minutes(client, settings, symbol, token, kind, old, first, start, end)
                daily = (await fetch(client, settings, None, None, token, "day",
                                     *history_gaps.window(last - timedelta(days=daily_days), last))
                         if kind == "INDEX" else None)
            except (httpx.HTTPError, KeyError, ValueError) as exc:
                failed += 1
                print(f"{symbol}: {type(exc).__name__}", flush=True)
                if symbol in force:
                    forced[symbol] = "FAILED"
                continue
            # DF-2: invalid candles (impossible OHLC, outside the session, unparseable) never reach the archive;
            # how many were refused and why is kept in the file header, not dropped silently.
            from data_quality import keep_index_tail, split_valid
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
            asked = {**((old or {}).get("asked") or {}), **empty_answers(first, last, minute, datetime.now(IST))}
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({"symbol": symbol, "kind": kind, "instrument_token": token, "interval": "minute",
                                       "from": span_from, "to": span_to, "source": "KITE_HISTORICAL",
                                       **({"asked": asked} if asked else {}),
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
            if symbol in force:
                forced[symbol] = "READ"
            if done % 25 == 0:
                print(f"{done} written, {skipped} already complete, {failed} failed", flush=True)
        if forced:
            print("forced names:", ", ".join(f"{s} {forced[s]}" for s in sorted(forced)), flush=True)
        print(f"complete: {done} written, {skipped} already complete, {failed} failed, {len(jobs)} symbols")
    return {"written": done, "skipped": skipped, "failed": failed, "symbols": len(jobs), "forced": forced}


def exit_code(summary: dict) -> int:
    """1 when symbols were due but none was written (it used to exit 0 = SUCCESS with nothing archived)."""
    return 1 if summary["failed"] and not summary["written"] else 0


# --- T-3187: the backfill ----------------------------------------------------------------------------------------------
def sessions_in(first: date, last: date) -> list[str]:
    """The verified sessions of [first, last] (shared.session); a day the calendar cannot verify is not asked."""
    import shared.session
    sched, day, out = shared.session.load(), first, []
    while day <= last:
        if sched.is_trading_day(day):
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def expected_minutes(session: str, cls: str) -> int | None:
    """Minutes of the class's continuous session that day (shared.session); None when the schedule has no answer."""
    import shared.session
    window = shared.session.load().window(date.fromisoformat(session), CLASS_SEGMENT[cls], any_day=True)
    if window is None:
        return None
    return (window[1].hour * 60 + window[1].minute) - (window[0].hour * 60 + window[0].minute)


def rows_by_session(rows: list) -> dict[str, list]:
    out: dict[str, list] = {}
    for row in rows:
        out.setdefault(str(row[0])[:10], []).append(row)
    return out


def merge_sessions(stored: list, fresh: list) -> list:
    """Stored and fresh rows by session: a session's bars are replaced only by more minutes, so a shorter answer from
    Kite never overwrites a better day; a session only one side holds is kept. Sorted by time."""
    held, got = rows_by_session(stored), rows_by_session(fresh)
    better = {day: rows for day, rows in got.items() if len(rows) > len(held.get(day, []))}
    return sorted((row for rows in {**held, **better}.values() for row in rows), key=lambda row: str(row[0]))


@dataclass(frozen=True)
class BackfillJob:
    cls: str
    symbol: str
    sessions: tuple[str, ...]

    @property
    def key(self) -> str:
        return f"{self.cls}:{self.symbol}"

    def path(self, data: Path) -> Path:
        folder = data / "minute_history" / "minute" if self.cls == NON_FNO else data / "universe" / "options_minute"
        return folder / f"{self.symbol.replace(' ', '_').replace('/', '_')}.json"


def read_stored(path: Path) -> dict | None:
    """A stored bar file, or None when there is none. Raises on an unreadable one: it is never overwritten blind."""
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def peek_stored(path: Path) -> dict | None:
    """For planning only: an unreadable file counts as none here; ``backfill_one`` reports it and leaves it alone."""
    try:
        return read_stored(path)
    except (OSError, ValueError) as exc:
        print(f"{path.name}: stored file not read ({type(exc).__name__})", flush=True)
        return None


def option_gaps(data: Path, runs: Path | None, sessions: list[str]) -> dict[str, set[str]]:
    """{contract: sessions} the replay would read and the archive does not hold: every ``bars:1m:<contract>`` gap of a
    Test-a-day run's manifest, and every contract with live bars of a session (a lease, often started late) but none in
    ``universe/options_minute``, where the replay then reads the short Parquet series. Read-only."""
    wanted = set(sessions)
    found: dict[str, set[str]] = {}
    for path in sorted(Path(runs).glob("*/manifest.json")) if runs else []:
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"{path.parent.name}: manifest not read ({type(exc).__name__})", flush=True)
            continue
        if manifest.get("session") not in wanted:
            continue
        for gap in manifest.get("data_gaps") or []:
            key = str(gap.get("key") or "")
            if key.startswith(GAP_PREFIX) and OPTION_NAME.search(key):
                found.setdefault(key[len(GAP_PREFIX):], set()).add(manifest["session"])
    live = data / "market_minds" / "bars_1m"
    for folder in sorted(live.glob("symbol=*")) if live.is_dir() else []:
        name = folder.name[len("symbol="):]
        if not OPTION_NAME.search(name):
            continue
        days = {d.name[len("date="):] for d in folder.glob("date=*")} & wanted
        if days:
            stored = peek_stored(data / "universe" / "options_minute" / f"{name}.json") or {}
            days -= set(rows_by_session(stored.get("candles") or []))
        if days:
            found.setdefault(name, set()).update(days)
    return found


def backfill_jobs(data: Path, which: str, sessions: list[str], only: set[str] | None, runs: Path | None) -> list[BackfillJob]:
    jobs: list[BackfillJob] = []
    if which in ("non-fno", "both"):
        recorded = recorded_non_fno_stocks(data / "universe" / "day", data / "catalogue" / "nfo_options.json")
        if recorded["unreadable"]:
            print("daily files not read:", ", ".join(recorded["unreadable"]), flush=True)
        jobs += [BackfillJob(NON_FNO, s, tuple(sessions)) for s in sorted(recorded["stocks"])]
    if which in ("options", "both"):
        jobs += [BackfillJob(OPTIONS, name, tuple(sorted(days))) for name, days in sorted(option_gaps(data, runs, sessions).items())]
    return [j for j in jobs if only is None or j.symbol in only]


def load_ledger(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"rows": {}}


def save_ledger(path: Path, ledger: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(ledger), encoding="utf-8")
    tmp.replace(path)


def session_counts(job: BackfillJob, stored: list, returned: list | None, *, outcome: str, why: str | None,
                   asked_at: str | None = None) -> dict:
    """One row per asked session: expected, returned (None: not read this time) and stored minutes, and its state.
    ``asked_at`` (the instant of this read, ISO IST) goes with every session the read answered with nothing
    (history_gaps: an empty answer is final only when asked after the session settled)."""
    held, got = rows_by_session(stored), rows_by_session(returned or [])
    out = {}
    for session in job.sessions:
        expected, have = expected_minutes(session, job.cls), len(held.get(session, []))
        state = "NONE" if not have else "FULL" if expected is not None and have >= expected else "PARTIAL"
        reason = None if have else (why or (KITE_EMPTY if outcome == "OK" else outcome))
        out[session] = {"expected": expected, "returned": None if returned is None else len(got.get(session, [])),
                        "stored": have, "state": state, "why": reason,
                        **({"asked_at": asked_at} if reason == KITE_EMPTY and asked_at else {})}
    return out


def row_settled(row: dict | None, job: BackfillJob, now: datetime | None = None) -> bool:
    """A ledger row that needs no new read: this job's sessions asked, each with an answer a retry would not change. One
    row holds many sessions, so a session refused earlier stays due whatever a later session's read answered. Owner
    16 Nov 2026: a session Kite answered with NOTHING is settled by the one rule (shared.contracts.history_gaps
    .still_missing): only an empty answer asked after the session settled is final; one asked the same evening or night
    is asked once more after the settle instant (and not again before it); a row without the instant asked (written
    before this rule) is asked once more."""
    from shared.contracts import history_gaps
    sessions = (row or {}).get("sessions") or {}
    if not (bool(row) and row.get("outcome") not in RETRY_OUTCOMES and set(job.sessions) <= set(sessions)
            and not any(str(sessions[s].get("why") or "").startswith(RETRY_OUTCOMES) for s in job.sessions)):
        return False
    empty = {s: {"state": KITE_EMPTY, "asked_at": sessions[s].get("asked_at")}
             for s in job.sessions if sessions[s].get("why") == KITE_EMPTY}
    return not history_gaps.still_missing("minute", [date.fromisoformat(s) for s in sorted(empty)], set(), empty,
                                          now or datetime.now(IST))


def ledger_row(ledger: dict, job: BackfillJob, at: str, row: dict) -> None:
    """Write one symbol's answer. Its earlier sessions stay: a nightly run asks one session of a row that holds many."""
    prior = (ledger["rows"].get(job.key) or {}).get("sessions") or {}
    ledger["rows"][job.key] = {"cls": job.cls, "symbol": job.symbol, "at": at, **row,
                               "sessions": {**prior, **(row.get("sessions") or {})}}


def read_capture_check(data: Path, session: str) -> dict | None:
    """The session's capture check (data_quality.reconcile_day), or None when there is none to rely on."""
    try:
        body = json.loads((data / "reconcile" / f"capture-{session}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) and body.get("verdict") != "UNVERIFIED" else None


def stream_complete(data: Path, symbol: str, session: str, capture: dict | None) -> bool:
    """The stream's 1-minute bars hold this stock's day, so Kite has nothing to add. Every minute of the session; or, by the
    capture check's own rule for a stream-only stock (it trades thinly, and Kite has no candle for a minute with no trade
    either), every minute the whole stream lost that day (or never built: ``stream_missed_minutes``). No capture check: only every minute counts. Read only."""
    from backtest.sandbox.ports import RecordedBars
    day = date.fromisoformat(session)
    try:
        rows = RecordedBars(data, day).recorded_rows(symbol)
        held = {datetime.fromisoformat(row[0]).astimezone(IST).strftime("%H:%M") for row in rows}
    except (OSError, ValueError, KeyError) as exc:
        print(f"{symbol}: stream bars not read ({type(exc).__name__})", flush=True)
        return False
    if not held:
        return False
    expected = expected_minutes(session, NON_FNO)
    if expected is not None and len(held) >= expected:
        return True
    stocks = (capture.get("stocks") or {}) if capture is not None else {}
    # the minutes the whole stream lost, and (late-login readiness, 20 Nov 2026) those it never built that a Kite fill gave the
    # F&O stocks: a stream-only stock that started recording at a late login is not complete, whatever its own file says
    lost = set(stocks.get("outage_minutes") or []) | set(stocks.get("stream_missed_minutes") or [])
    return capture is not None and not lost - held


def stream_counts(job: BackfillJob) -> dict:
    return {s: {"expected": expected_minutes(s, job.cls), "returned": None, "stored": None, "state": "STREAM", "why": None}
            for s in job.sessions}


def backfill_plan(data: Path, which: str, first: date, last: date, *, only: set[str] | None = None,
                  runs: Path | None = None, now: datetime | None = None) -> dict:
    """What a run would do, no network. Per job one of: ``reads``; ``settled`` (the ledger has the answer); ``full``
    (the stored bars hold every session); ``stream`` (the stream's bars hold every session: no read); ``nightly`` (a
    ``STOCK`` file: BAJAJHLDNG, JPL, on the stream and owned by the nightly path, left alone so no replacement changes what
    the collector warms up from)."""
    sessions = sessions_in(first, last)
    jobs = backfill_jobs(data, which, sessions, only, runs)
    rows = load_ledger(data / "minute_history" / LEDGER_FILE)["rows"]
    plan: dict = {"sessions": sessions, "jobs": jobs, "reads": [], "settled": [], "full": [], "stream": [], "nightly": []}
    checks: dict[str, dict | None] = {}
    for session in sessions if any(j.cls == NON_FNO for j in jobs) else []:
        checks[session] = read_capture_check(data, session)
    for job in jobs:
        stored = peek_stored(job.path(data))
        if stored and stored.get("kind") == "STOCK":
            plan["nightly"].append(job)
        elif row_settled(rows.get(job.key), job, now):
            plan["settled"].append(job)
        elif stored and all(c["state"] == "FULL" for c in session_counts(
                job, stored.get("candles") or [], None, outcome="OK", why=None).values()):
            plan["full"].append(job)
        elif job.cls == NON_FNO and all(stream_complete(data, job.symbol, s, checks.get(s)) for s in job.sessions):
            plan["stream"].append(job)
        else:
            plan["reads"].append(job)
    return plan


def dry_run_text(plan: dict, data: Path) -> str:
    """The dry run's words, from recorded files alone: the real run takes tokens from market-data's live lists."""
    catalogue = data / "catalogue" / "nfo_options.json"
    listed = {r.get("tradingsymbol") for r in json.loads(catalogue.read_text(encoding="utf-8"))["rows"]} if catalogue.is_file() else set()
    gone = [j.symbol for j in plan["reads"] if j.cls == OPTIONS and j.symbol not in listed]
    reads = len(plan["reads"]) - len(gone)
    per_second = history_reads_per_second()
    days = plan["sessions"]
    lines = [f"DRY RUN, nothing read or written. Sessions {days[0] if days else '-'} to {days[-1] if days else '-'}: {len(days)}.",
             f"Reads: {reads} (one per symbol), about {reads / per_second / 60:.1f} minutes at the Kite budget of "
             f"{per_second:g} per second; longer if market-data answers slower or shares the budget."]
    for cls in (NON_FNO, OPTIONS):
        total = [j for j in plan["jobs"] if j.cls == cls]
        if total:
            due = [j.symbol for j in plan["reads"] if j.cls == cls and j.symbol not in gone]
            done = {name: sum(j.cls == cls for j in plan[name]) for name in ("settled", "full", "stream", "nightly")}
            lines.append(f"{cls}: {len(total)} symbols, {len(due)} to read, {done['settled']} answered in the ledger, "
                         f"{done['full']} already full, {done['stream']} complete on the stream, {done['nightly']} kept by "
                         f"the nightly fetch. To fetch: "
                         f"{', '.join(due[:12])}{' ...' if len(due) > 12 else ''}")
    if gone:
        lines.append(f"Not asked, {len(gone)} contracts no longer in the recorded option list (expired; the real run "
                     f"reports them UNKNOWN_INSTRUMENT): {', '.join(gone[:12])}{' ...' if len(gone) > 12 else ''}")
    return "\n".join(lines)


def freeze_note(now: datetime) -> str | None:
    """The refusal's words inside the change freeze (the one window of shared.session), else None."""
    import shared.session
    frozen = shared.session.change_freeze(now)
    if not frozen["held"]:
        return None
    return f"refused: change freeze {frozen['start']}-{frozen['end']} IST on {frozen['day']} ({frozen['clock']} now)"


def backfill_write(job: BackfillJob, data: Path, token: int, stored: dict | None, rows: list, readjusted: dict | None,
                   refused: list[dict], now: datetime) -> list:
    """Merge into the file the replay reads, source KITE_HISTORICAL. Returns the rows now stored; no rows, no file."""
    old = stored or {}
    merged = rows if readjusted else merge_sessions(old.get("candles") or [], rows)
    if not merged:
        return []
    days = sorted(rows_by_session(merged))
    path = job.path(data)
    body = {"symbol": job.symbol, "kind": old.get("kind") or (NON_FNO_KIND if job.cls == NON_FNO else OPTIONS),
            "instrument_token": token, "interval": "minute",
            "from": min(old.get("from") or days[0], days[0]), "to": max(old.get("to") or days[-1], days[-1]),
            "source": "KITE_HISTORICAL",
            "quality": {"refused": len(refused), "refused_sample": refused[:5],
                        "validated_at": now.isoformat(timespec="seconds")},
            **({"readjusted": readjusted} if readjusted else {}), "candles": merged}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(body), encoding="utf-8")
    tmp.replace(path)
    return merged


async def backfill_one(client, settings, job: BackfillJob, data: Path, token: int | None, first: date, now: datetime) -> dict:
    """One symbol: read, merge, count. Only a Kite session problem raises (KiteSessionInvalid)."""
    from data_quality import split_valid
    try:
        stored = read_stored(job.path(data))
    except (OSError, ValueError) as exc:   # never overwrite a file that could not be read
        why = f"stored file unreadable: {type(exc).__name__}"
        return {"outcome": "FAILED", "why": why, "sessions": session_counts(job, [], None, outcome="FAILED", why=why)}
    now_stored = (stored or {}).get("candles") or []
    if token is None:
        why = "not in market-data's live Kite list (expired or renamed)"
        return {"outcome": "UNKNOWN_INSTRUMENT", "why": why,
                "sessions": session_counts(job, now_stored, None, outcome="UNKNOWN_INSTRUMENT", why="UNKNOWN_INSTRUMENT")}
    from shared.contracts import history_gaps
    start, end = history_gaps.window(date.fromisoformat(min(job.sessions)), date.fromisoformat(max(job.sessions)))
    outcome, why, refused, returned, readjusted = "OK", None, [], None, None
    try:
        if job.cls == NON_FNO:
            returned, readjusted = await read_stock_minutes(client, settings, job.symbol, token, NON_FNO_KIND, stored,
                                                            first, start, end)
            valid, refused = split_valid(returned, kind=NON_FNO_KIND)
        else:
            returned = valid = await fetch(client, settings, None, None, token, "minute", start, end)
        now_stored = backfill_write(job, data, token, stored, valid, readjusted, refused, now) or now_stored
    except httpx.HTTPStatusError as exc:
        outcome, why = "REFUSED", f"HTTP {exc.response.status_code}"
    except (httpx.ConnectError, httpx.ConnectTimeout):
        raise                              # market-data is gone: not this symbol's answer, the run stops here
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        outcome, why = "FAILED", type(exc).__name__
    if why:
        print(f"{job.symbol}: {outcome} {why}", flush=True)
    return {"outcome": outcome, "why": why, "token": token, "refused": len(refused), "readjusted": bool(readjusted),
            "sessions": session_counts(job, now_stored, returned, outcome=outcome, why=why and f"{outcome} {why}",
                                       asked_at=now.isoformat(timespec="seconds"))}


async def live_tokens(client, jobs: list[BackfillJob]) -> dict[str, int]:
    """Symbol -> today's instrument token from market-data's Kite lists, only the lists the jobs need."""
    tokens: dict[str, int] = {}
    for exchange, cls in (("NSE", NON_FNO), ("NFO", OPTIONS)):
        if any(j.cls == cls for j in jobs):
            tokens.update({r["tradingsymbol"]: int(r["instrument_token"]) for r in await instruments(client, exchange)})
    return tokens


async def backfill(data: Path, which: str, first: date, last: date, *, only: set[str] | None = None,
                   runs: Path | None = None, client_factory=None, settings=None, clock=None,
                   max_reads: int | None = None) -> dict:
    """``_backfill`` counted (owner review brief): every read is backfill-triggered; ``history_reads`` in the result and
    one plain line in the jobs log."""
    with history_run("minute backfill") as run, history_stage("backfill"):
        result = await _backfill(data, which, first, last, only=only, runs=runs, client_factory=client_factory,
                                 settings=settings, clock=clock, max_reads=max_reads)
    return {**result, "history_reads": run.result()}


async def _backfill(data: Path, which: str, first: date, last: date, *, only: set[str] | None = None,
                    runs: Path | None = None, client_factory=None, settings=None, clock=None,
                    max_reads: int | None = None) -> dict:
    """The real run. Returns {"asked", "read", "failed", "settled", "full", "stream", "nightly", "stopped"}; ``stopped``
    names the change freeze (at the start: nothing is read; on the way: the next run carries on) or the spent ``max_reads``.
    Raises KiteSessionInvalid on the first 401/403 and httpx's connection errors, with the ledger saved."""
    clock = clock or (lambda: datetime.now(IST))
    started = clock()
    plan = backfill_plan(data, which, first, last, only=only, runs=runs, now=started)
    summary = {"asked": len(plan["jobs"]), "read": 0, "failed": 0, "settled": len(plan["settled"]), "full": len(plan["full"]),
               "stream": len(plan["stream"]), "nightly": len(plan["nightly"]), "stopped": freeze_note(started)}
    note_history_skipped(summary["settled"] + summary["full"] + summary["stream"] + summary["nightly"])
    if summary["stopped"]:
        return summary
    ledger_path = data / "minute_history" / LEDGER_FILE
    ledger = load_ledger(ledger_path)
    ledger.update(source="KITE_HISTORICAL", first=min(ledger.get("first") or first.isoformat(), first.isoformat()),
                  last=max(ledger.get("last") or last.isoformat(), last.isoformat()))
    stamp = clock().isoformat(timespec="seconds")
    for name, outcome in (("full", "ALREADY_FULL"), ("nightly", "NIGHTLY_FILE")):
        for job in plan[name]:
            ledger_row(ledger, job, stamp, {"outcome": outcome, "sessions": session_counts(
                job, read_stored(job.path(data))["candles"], None, outcome="OK", why=None)})
    for job in plan["stream"]:
        ledger_row(ledger, job, stamp, {"outcome": STREAM_COMPLETE, "sessions": stream_counts(job)})
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=90))
    try:
        async with factory() as client:
            tokens = await live_tokens(client, plan["reads"]) if plan["reads"] else {}
            for job in plan["reads"]:
                now = clock()
                summary["stopped"] = freeze_note(now)
                if not summary["stopped"] and max_reads is not None and summary["read"] >= max_reads:
                    summary["stopped"] = f"the night's budget of {max_reads} reads is spent"
                if summary["stopped"]:
                    break
                row = await backfill_one(client, settings, job, data, tokens.get(job.symbol), first, now)
                ledger_row(ledger, job, now.isoformat(timespec="seconds"), row)
                summary["read"] += 1
                summary["failed"] += row["outcome"] in RETRY_OUTCOMES
                if summary["read"] % LEDGER_EVERY == 0:
                    save_ledger(ledger_path, ledger)
                    print(f"{summary['read']} of {len(plan['reads'])} done", flush=True)
    finally:
        save_ledger(ledger_path, ledger)
    return summary


def backfill_cli(args) -> int:
    from backtest.sandbox.day_runs import runs_dir
    data = Path(args.data) if args.data else BACKTEST_DATA_DIR
    first = date.fromisoformat(args.first) if args.first else BACKFILL_FIRST
    last = date.fromisoformat(args.last) if args.last else BACKFILL_LAST
    only = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None
    runs = Path(args.runs) if args.runs else runs_dir()
    if args.dry_run:
        print(dry_run_text(backfill_plan(data, args.set, first, last, only=only, runs=runs), data))
        return 0
    try:
        result = asyncio.run(backfill(data, args.set, first, last, only=only, runs=runs))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    if result["stopped"] and not result["read"]:
        print(result["stopped"], file=sys.stderr, flush=True)
        return 2
    print(f"complete: {result['read']} read, {result['settled']} answered earlier, {result['full']} already full, "
          f"{result['stream']} complete on the stream, {result['nightly']} kept by the nightly fetch, of {result['asked']} symbols"
          + (f"; stopped, {result['stopped']}; run it again after the window" if result["stopped"] else ""))
    return 0


def nightly_cli(args) -> None:
    try:
        result = asyncio.run(main(date.fromisoformat(args.first), date.fromisoformat(args.last), args.daily_days))
    except KiteSessionInvalid as exc:
        exit_session_invalid(exc)
    from shared.contracts.batch_result import report
    report(result["written"], result["written"] + result["skipped"], result["symbols"],
           detail=f"{result['written']} written, {result['skipped']} already complete, {result['failed']} failed "
                  f"of {result['symbols']} symbols")
    code = exit_code(result)
    if code:
        print(f"FAILED: nothing written ({result['failed']} of {result['symbols']} symbols failed)", file=sys.stderr)
    sys.exit(code)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="first", help="first session (YYYY-MM-DD)")
    parser.add_argument("--to", dest="last", help="last session (YYYY-MM-DD)")
    parser.add_argument("--daily-days", type=int, default=500, help="daily history for indices")
    parser.add_argument("--set", choices=("non-fno", "options", "both"), help="T-3187: backfill this set (default span 26 Oct - 6 Nov 2026)")
    parser.add_argument("--only", help="T-3187: only these symbols of the set (A,B)")
    parser.add_argument("--dry-run", action="store_true", help="T-3187: print reads and minutes; no network, nothing written")
    parser.add_argument("--data", help="T-3187: data folder (default: the replay's)")
    parser.add_argument("--runs", help="T-3187: Test-a-day runs folder (default: MIA_TEST_DAY_RUNS_DIR)")
    cli = parser.parse_args()
    if cli.set:
        sys.exit(backfill_cli(cli))
    if cli.dry_run or cli.only or not (cli.first and cli.last):
        parser.error("--from and --to are required without --set; --only and --dry-run need --set")
    nightly_cli(cli)
