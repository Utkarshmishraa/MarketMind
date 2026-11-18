"""T-3186: Kite's corrected day closes into the backtest and replay day stores, once per session, by itself.

    python -m backtest.tools.day_close_reread     # started by jobs.loop inside shared.session.day_close_reread_due

The evening chain's day candle can hold the pre-auction close (6 Nov 2026: 193 of 223 names; M&M 3,261 against the final
3,287.20). This job reads each stored name's last days once through market-data's settled read (``close_reread``: one
Kite call per token per session, shared with ideas' own morning pass, so about 750 reads in all) and merges them into
``backtest/day/<NAME>/`` and ``universe/day/<NAME>.json``. It never drops a bar and leaves ``meta.json``'s coverage as it
is, so the night fetch still re-reads the session. A name whose open moved with its close was re-adjusted (split, bonus):
its files are left whole for the night fetch's re-adjust rule (``moved_closes``), never half replaced here. A day missing
between the store and Kite's answer is not bridged.

The progress file ``backtest/day_close_reread.json`` holds the session, what was read and how many closes moved; a stopped
run goes on from it. Exit: 0 = finished for the session, or outside the window (the window closes at the pre-open, what was
not reached waits for the next chain); NO_LOGIN = no Kite login yet, nothing written; DOWN = market-data not reachable;
1 = too many reads failed; INPUTS_BUSY = a backtest replay holds the input lock (backtest.core.input_guard), nothing read.
The loop tries every other exit again while the window lasts. Only exit 0 with the record's state COMPLETE lets a replay
start (input_guard.replay_wait): RUNNING, NO_LOGIN, DOWN and WINDOW_ENDED never count. The job holds the input lock
exclusive for its whole run, from before its first Kite read (one settled read per token and session: a read must not be
spent when its write would be refused). Reads only; never an order."""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

import shared.session
from backtest.core import data_root, input_guard, load_config
from backtest.core.data import (Cache, _read_candles, file_name, merge_candles, write_partitioned)
from backtest.kite_session import KiteSessionInvalid, raise_if_session_invalid
from shared.contracts import history_gaps
from shared.contracts.kite_history import READJUST_OVERLAP_DAYS, candle_readjusted
from shared.contracts.market_data_client import historical, history_run, instruments, note_history_skipped

DOWN = 3
NO_LOGIN = 4
INPUTS_BUSY = 5                   # a backtest replay reads the stores now (input_guard): nothing read, asked again
MAX_FAILED_SHARE = 0.2            # as backtest.tools.fetch_universe: a technical limit, no trading value
PROGRESS = input_guard.REREAD_PROGRESS


def _day(row: list) -> str:
    return str(row[0])[:10]


def mergeable(stored: list[list], fresh: list[list]) -> list[list] | None:
    """The rows of ``fresh`` to merge into ``stored``, or None when a bar's open moved with its close (a re-adjustment).
    A row newer than ``stored`` joins only without a session missing in between."""
    held = {_day(r): r for r in stored if len(r) > 4}
    fresh = sorted((r for r in fresh if len(r) > 4), key=_day)
    if any(candle_readjusted(held[_day(r)], r) for r in fresh if _day(r) in held):
        return None
    if not held:
        return []                     # nothing stored: the night fetch's first load, not a correction
    newest = max(held)
    out = []
    for row in fresh:
        day = _day(row)
        if day <= newest:
            out.append(row)
        elif shared.session.previous_session(date.fromisoformat(day)).isoformat() <= newest:
            out.append(row)
            newest = day
    return out


def _changed(stored: list[list], rows: list[list]) -> int:
    held = {_day(r): r for r in stored if len(r) > 4}
    return sum(1 for r in rows if _day(r) not in held or held[_day(r)][4] != r[4])


def _update_partitions(directory: Path, fresh: list[list]) -> int | None:
    """Merged into the yearly files; ``meta.json`` (the coverage record) is written back unchanged."""
    stored = [r for path in sorted(directory.glob("*.json.gz")) for r in _read_candles(path)]
    rows = mergeable(stored, fresh)
    if rows is None:
        return None
    changed = _changed(stored, rows)
    if changed:
        meta_path = directory / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        write_partitioned(directory, rows, meta)
    return changed


def _update_file(path: Path, fresh: list[list]) -> int | None:
    payload = json.loads(path.read_text(encoding="utf-8"))
    stored = payload.get("candles") or []
    rows = mergeable(stored, fresh)
    if rows is None:
        return None
    changed = _changed(stored, rows)
    if changed:
        payload["candles"] = merge_candles(stored, rows)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(path)
    return changed


def _stores(root: Path, cache: Cache, symbol: str) -> list[tuple[str, Path]]:
    out = []
    partitions = cache.partition_dir("day", symbol)
    if partitions.is_dir():
        out.append(("backtest", partitions))
    universe = root / "universe" / "day" / f"{symbol}.json"
    if universe.is_file():
        out.append(("universe", universe))
    return out


def _load_progress(path: Path, session: date) -> dict:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    if saved.get("session") == session.isoformat():
        return saved
    return {"session": session.isoformat(), "state": "RUNNING", "done": [], "closes_moved": 0, "readjusted": [],
            "failed": 0, "read_at": None, "source": "KITE_DAY_CANDLE_SETTLED_READ"}


def _save_progress(path: Path, progress: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(progress), encoding="utf-8")
    tmp.replace(path)


async def run(root: Path, config: dict, *, now: Callable[[], datetime] | None = None,
              client_factory: Callable[[], Any] | None = None) -> tuple[int, dict]:
    clock = now or (lambda: datetime.now(timezone.utc))
    session = shared.session.day_close_reread_due(clock())
    if session is None:
        return 0, {"status": "OUTSIDE_WINDOW"}
    root = Path(root)
    path = root / PROGRESS
    progress = _load_progress(path, session)
    if progress["state"] == "COMPLETE":
        return 0, progress
    lock = input_guard.take(root, exclusive=True, role=input_guard.WRITER, clock=clock)
    if lock is None:   # a replay reads the stores now: nothing read (no settled read spent), the loop asks again
        found = input_guard.holder(root)
        return INPUTS_BUSY, {"status": "INPUTS_BUSY", "holder": input_guard.holder_line(found, clock())}
    try:
        with history_run("day close re-read") as reads:
            code, result = await _run_locked(root, config, session, path, progress, clock, client_factory)
        return code, {**result, "history_reads": reads.result()}
    finally:
        lock.close()


async def _run_locked(root: Path, config: dict, session: date, path: Path, progress: dict, clock,
                      client_factory) -> tuple[int, dict]:
    cache = Cache(root, config)
    factory = client_factory or (lambda: httpx.AsyncClient(timeout=60))
    done, failed = set(progress["done"]), 0
    # owner 16 Nov 2026 (audit 17 Nov): whole days (shared.contracts.history_gaps.window). A day window from the open
    # to fetch_end (09:15-15:40) is an exact window at market-data: never split into held days, so once the settled
    # read was spent (market-data's one per token and session, shared with ideas' morning pass) this read asked Kite
    # again; in whole days it is served from the days market-data holds.
    start, end = history_gaps.window(session - timedelta(days=READJUST_OVERLAP_DAYS), session)
    try:
        async with factory() as client:
            rows = await instruments(client, "NSE")
            tokens: dict[str, int] = {}
            for row in rows:
                if row.get("segment") in {"NSE", "INDICES"}:
                    tokens.setdefault(row["tradingsymbol"], int(row["instrument_token"]))
            first = [s for s in cache.underlyings() if s in tokens]   # the names ideas act on first
            wanted = [s for s in dict.fromkeys(first + sorted(tokens)) if s not in done and _stores(root, cache, s)]
            note_history_skipped(len(done))          # re-read earlier in this session's window
            reads = 0
            for symbol in wanted:
                if shared.session.day_close_reread_due(clock()) != session:
                    progress["state"] = "WINDOW_ENDED"
                    break
                try:
                    candles = await historical(client, tokens[symbol], "day", start, end, close_reread=True)
                except httpx.HTTPStatusError as exc:
                    raise_if_session_invalid(exc.response)
                    failed += 1
                    continue
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    raise
                except (httpx.HTTPError, KeyError, ValueError):
                    failed += 1
                    continue
                reads += 1
                for _name, store in _stores(root, cache, symbol):
                    moved = (_update_partitions(store, candles) if store.is_dir() else _update_file(store, candles))
                    if moved is None:
                        if symbol not in progress["readjusted"]:
                            progress["readjusted"].append(symbol)
                    else:
                        progress["closes_moved"] += moved
                done.add(symbol)
                progress["done"] = sorted(done)
                if reads % 50 == 0:
                    _save_progress(path, progress)
    except KiteSessionInvalid:
        _save_progress(path, progress)
        return NO_LOGIN, {"status": "NO_LOGIN"}
    except (httpx.ConnectError, httpx.ConnectTimeout):
        _save_progress(path, progress)
        return DOWN, {"status": "DOWN"}
    progress["failed"] = failed
    progress["read_at"] = clock().astimezone(shared.session.IST).isoformat(timespec="seconds")
    if progress["state"] != "WINDOW_ENDED":
        progress["state"] = "COMPLETE" if not failed else "RUNNING"
    _save_progress(path, progress)
    if progress["state"] == "WINDOW_ENDED":
        return 0, progress
    if failed and failed > MAX_FAILED_SHARE * max(1, len(wanted)):
        return 1, progress
    return (0 if not failed else 1), progress


def main() -> int:  # pragma: no cover - process entry; run() carries the logic
    config = load_config()
    root = data_root(config)
    if root is None:
        print("no replay data root found", file=sys.stderr)
        return 2
    code, out = asyncio.run(run(Path(root), config))
    keep = {k: v for k, v in out.items() if k != "done"}
    print(json.dumps({**keep, "read": len(out.get("done") or [])}), flush=True)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
