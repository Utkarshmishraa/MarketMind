"""Live-session recorder (T-001) — polls the Orchestrator inbox during a trading session and logs
event delivery timing and lag to replay_lab/data/live_sessions/<date>/session_log.jsonl.

The jobs container starts it on verified trading days only (jobs.loop); it also refuses by itself to
record a day shared.session does not call a trading day (a holiday or an UNKNOWN day has no session to log, G8 #20).
By default it stops at the day's F&O close (STOP_SPEC, resolved in the day's era: 15:40 now, Muhurat too).

    python -m backtest.tools.live_session_recorder            # auto-detects today's date
    python -m backtest.tools.live_session_recorder --date 2026-10-05
    python -m backtest.tools.live_session_recorder --date 2026-10-05 --stop 15:40

After the session completes, archive the day's 1-minute bars:

    python -m backtest.tools.fetch_minute_history --from 2026-10-05 --to 2026-10-05
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date, datetime, time
from pathlib import Path

import httpx

import shared.session
from shared.data_dirs import BACKTEST_DATA_DIR
from shared.session import IST

DATA = BACKTEST_DATA_DIR   # T-2508: the replay data keeps its folder (core/replay_lab/data)

STOP_SPEC = "FO.close"   # G8 #20: the last trading phase of the day (was a fixed 15:35, before the 15:40 F&O close)
EXIT_NOT_A_SESSION = 0   # nothing to record is not a failure (the loop must not restart it)
# T-1964: the inbox's identity view (GET /api/ideas/inbox?view=events: the fields logged below, no card
# annotation) and this caller's tag in the request log (shared.observability X-MarketMind-Caller)
RECORDER_QUERY = {"mode": "live", "view": "events", "limit": 100}
RECORDER_HEADERS = {"X-MarketMind-Caller": "session-recorder"}


def _now_ist() -> datetime:
    return datetime.now(IST)


def log_file(session_date: date) -> Path:
    """The session log of ``session_date`` (not created here; the jobs loop reads its last write, T-2162)."""
    return DATA / "live_sessions" / session_date.isoformat() / "session_log.jsonl"


def _log_path(session_date: date) -> Path:
    path = log_file(session_date)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


async def poll_once(client: httpx.AsyncClient, base_url: str, seen_ids: set[str],
                    log_path: Path) -> tuple[int, int]:
    """Fetch /api/ideas/inbox, record new events with delivery lag. Returns (new, total)."""
    polled_at = _now_ist()
    try:
        # T-1964: the identity view (no card annotation: this log needs no gate, quote or backtest), named as its caller
        resp = await client.get(f"{base_url}/api/ideas/inbox", params=RECORDER_QUERY, headers=RECORDER_HEADERS,
                                timeout=10)
        resp.raise_for_status()
        items = resp.json().get("items", [])
    except Exception as exc:
        _append(log_path, {"type": "POLL_ERROR", "at": polled_at.isoformat(), "error": str(exc)})
        return 0, len(seen_ids)

    new = 0
    for item in items:
        eid = item.get("event_id") or item.get("id")
        if not eid or eid in seen_ids:
            continue
        seen_ids.add(eid)
        event_at_str = item.get("event_at") or item.get("created_at")
        lag_seconds: float | None = None
        if event_at_str:
            try:
                event_at = datetime.fromisoformat(event_at_str)
                if event_at.tzinfo is None:
                    event_at = event_at.replace(tzinfo=IST)
                lag_seconds = (polled_at - event_at).total_seconds()
            except ValueError:
                pass
        record = {
            "type": "EVENT",
            "polled_at": polled_at.isoformat(),
            "event_id": eid,
            "category": item.get("category"),
            "symbol": item.get("symbol"),
            "title": item.get("title"),
            "event_at": event_at_str,
            "lag_seconds": lag_seconds,
            "source": item.get("source"),
        }
        _append(log_path, record)
        new += 1

    return new, len(seen_ids)


def acquire_single_instance(log_path: Path):
    """F-01-02: only one recorder may append to a day's log (two timers once fired together and every event
    was written twice). Returns the open lock handle (keep it referenced), or None when another recorder
    holds the lock. The lock dies with the process, so a crash never leaves a stale lock."""
    try:
        import fcntl
    except ImportError:  # Windows dev checkout: no advisory locks, nothing to enforce
        return open(os.devnull)
    handle = open(log_path.with_suffix(".lock"), "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def _append(log_path: Path, record: dict) -> None:
    with log_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, default=str) + "\n")


async def run(session_date: date, base_url: str, stop_time: time, poll_interval: int) -> None:
    log_path = _log_path(session_date)
    lock = acquire_single_instance(log_path)
    if lock is None:
        print(f"Session recorder: Another recorder already writes {log_path}; this one exits (no duplicate evidence).", flush=True)
        return
    seen_ids: set[str] = set()

    # Recover seen IDs from a prior run of the same session
    if log_path.exists():
        for line in log_path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                if r.get("event_id"):
                    seen_ids.add(r["event_id"])
            except json.JSONDecodeError:
                pass

    _append(log_path, {"type": "SESSION_START", "at": _now_ist().isoformat(),
                        "session_date": session_date.isoformat(), "base_url": base_url,
                        "stop_time_ist": stop_time.isoformat(), "poll_interval_seconds": poll_interval})
    print(f"Session recorder: Live recorder started for {session_date}. Log: {log_path}", flush=True)
    print(f"        Polls every {poll_interval}s until {stop_time} IST. Ctrl-C to stop early.", flush=True)

    async with httpx.AsyncClient() as client:
        while True:
            now = _now_ist()
            if now.time() >= stop_time:
                print(f"Session recorder: Stop time reached ({stop_time} IST). Wrapping up.", flush=True)
                break
            new, total = await poll_once(client, base_url, seen_ids, log_path)
            # T-1103: one heartbeat per poll, so the readiness check can tell a running, quiet recorder (no new
            # events) from a dead one; event readers keep only type EVENT.
            _append(log_path, {"type": "HEARTBEAT", "at": now.isoformat(), "new": new, "total": total})
            if new:
                print(f"Session recorder: {now.strftime('%H:%M:%S IST')}  +{new} new events  (total seen: {total})", flush=True)
            await asyncio.sleep(poll_interval)

    # Write summary
    events = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(line)
            if r.get("type") == "EVENT":
                events.append(r)
        except json.JSONDecodeError:
            pass
    lags = [e["lag_seconds"] for e in events if e.get("lag_seconds") is not None]
    summary = {
        "type": "SESSION_END",
        "at": _now_ist().isoformat(),
        "total_events": len(events),
        "categories": _count_by(events, "category"),
        "symbols": _count_by(events, "symbol"),
        "lag_seconds": {
            "min": round(min(lags), 1) if lags else None,
            "max": round(max(lags), 1) if lags else None,
            "median": round(sorted(lags)[len(lags) // 2], 1) if lags else None,
            "p90": round(sorted(lags)[int(len(lags) * 0.9)], 1) if lags else None,
        },
    }
    _append(log_path, summary)
    print(f"Session recorder: Session ended. {len(events)} events recorded.", flush=True)
    if lags:
        print(f"        Delivery lag — min:{summary['lag_seconds']['min']}s "
              f"median:{summary['lag_seconds']['median']}s p90:{summary['lag_seconds']['p90']}s "
              f"max:{summary['lag_seconds']['max']}s", flush=True)
    print(f"        Next step: python -m backtest.tools.fetch_minute_history "
          f"--from {session_date} --to {session_date}", flush=True)


def _count_by(events: list[dict], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for e in events:
        v = e.get(key) or "unknown"
        counts[v] = counts.get(v, 0) + 1
    return dict(sorted(counts.items(), key=lambda x: -x[1]))


def plan(session_date: date, stop: str | None) -> tuple[time | None, str | None]:
    """(stop time, None) to record ``session_date``, or (None, why not). Only a verified trading day is recorded; the
    default stop is STOP_SPEC in that day's era."""
    if shared.session.load().is_trading_day(session_date) is not True:
        state = shared.session.load().day_state(session_date)
        return None, f"{session_date.isoformat()} is not a verified trading day ({state}): nothing to record"
    stop_time = shared.session.resolve_time(stop or STOP_SPEC, session_date)
    if stop_time is None:
        return None, f"no session schedule row for {session_date.isoformat()}"
    return stop_time, None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=None, help="Session date YYYY-MM-DD (default: today IST)")
    parser.add_argument("--stop", default=None, help=f"Stop polling at this time IST (HH:MM or anchor; default {STOP_SPEC})")
    parser.add_argument("--url", default="http://127.0.0.1:8001", help="ideas service base URL")
    parser.add_argument("--interval", type=int, default=60, help="Poll interval in seconds")
    args = parser.parse_args(argv)

    session_date = date.fromisoformat(args.date) if args.date else _now_ist().date()
    stop_time, why = plan(session_date, args.stop)
    if stop_time is None:
        print(f"Session recorder: {why}; no session log written.", flush=True)
        return EXIT_NOT_A_SESSION
    try:
        asyncio.run(run(session_date, args.url, stop_time, args.interval))
    except KeyboardInterrupt:
        print("\nSession recorder: Interrupted by user.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
