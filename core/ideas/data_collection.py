"""T-2124 (owner 28 Oct 2026): GET /api/ideas/operations/data-collection, the read behind System > Health "Data collection".

Per dataset (ticks, 1-minute bars built live, index 1-minute, index and stock 5-minute, stock 15-minute, stock and
index daily bars, the live option-quote tape, option 1-minute prices, INDIA VIX): how many sessions are held (first and
newest), which of the last 20 trading sessions are missing, and one plain verdict (Healthy / N gaps / Collecting now /
Not collecting / Stale); plus today's ticks accepted and rejected with the top reasons in words.

Where the facts come from (read-only; nothing here writes, fetches or calls Kite):
  * our own recordings, listed from the shared data volume (MM_BACKTEST_DATA_DIR): the engine's Parquet store
    ``market_minds/ticks|bars_1m/symbol=X/date=D`` (collector/store.py) plus the day spool not yet compacted
    (``market_minds/spool/D``), and the option-quote tape ``<MM_QUOTE_TAPE_DIR>/D`` (quote_tape.py). Directory names
    only: the sessions held are exact;
  * T-3374: the Kite archive days on D: (``MM_ARCHIVE_OUTBOX/date=D/manifest.json``, backtest.tools.kite_archive): a
    session the tick keep rule (T-3028) moved off the live volume is stored there, so it is never a gap;
  * the Kite history layers from the backtest data-coverage record (backtest/core/coverage.py, written by the
    nightly gate run, read through ideas.backtest_freshness.coverage_record): each layer's newest 21 sessions
    with how many series hold them and its first session. Its session count is the trading sessions from the first to
    the newest (``count_basis: span``); gaps are judged inside the 20-session window by the layer's own rule (index /
    VIX: every series, stocks: at least half, options: any contract);
  * the signal engine's GET /health ``ticks_today`` / ``ticks_latest_day`` (collector/collector.py): packets
    accepted and rejected today by reason (T-1149 tick_reject_reason).

Time-aware (shared.session, the one session owner): in session the live datasets say Collecting now / Not collecting
from the engine and the window ends at the previous session; off-market the window ends at the session whose close began
the quiet spell, the tick counts are the last day with packets, labelled; an unverified day fails closed (no verdict
of Healthy, "Calendar not verified"). The history window ends at the session the night jobs must hold by now
(backtest_freshness.night_session), so the evening before the night run is not called stale.
Built in a worker thread, cached ``_TTL_SECONDS``, one build at a time; a part that cannot be read is that dataset's
row with the reason, never a failed page.
"""
from __future__ import annotations

import asyncio
import os
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter

SCHEMA = "mm.data_collection.v1"
WINDOW_SESSIONS = 20
_TTL_SECONDS = 60.0
_ENGINE_TIMEOUT_S = 3.0
LEVELS = ("act", "check", "ok")
TONE_LEVEL = {"act": "act", "check": "check", "ok": "ok", "info": "ok"}

# T-1149's reject reasons (collector/collector.py tick_reject_reason) in plain words
REASON_WORDS = {"bad_token": "no instrument number", "bad_ltp": "price missing or not above zero",
                "bad_volume": "day volume not a whole number", "bad_quantity": "traded quantity not a whole number"}

# (id, label, where it comes from); order = the card's order
LIVE = {"ticks": ("Ticks (tick tape)", "the engine's own Kite WebSocket ticks, stored per stock and day"),
        "bars_1m": ("1-minute bars (built live)", "built by the engine from its own ticks"),
        "quote_tape": ("Option quotes (live tape)", "every live option quote the app used, taped per day")}
HISTORY = {"index_minute": "Index 1-minute bars", "index_5minute": "Index 5-minute bars",
           "stock_5minute": "Stock 5-minute bars", "stock_15minute": "Stock 15-minute bars",
           "stock_day": "Stock daily bars", "index_day": "Index daily bars", "options": "Option prices (1-minute)",
           "vix_day": "INDIA VIX (daily)"}
ORDER = ("ticks", "bars_1m", "index_minute", "index_5minute", "stock_5minute", "stock_15minute", "stock_day",
         "index_day", "quote_tape", "options", "vix_day")


def _is_day(name: str) -> bool:
    try:
        date.fromisoformat(name)
        return len(name) == 10
    except ValueError:
        return False


def hive_sessions(base: Path) -> dict[str, int] | None:
    """{session: how many symbols hold it} of a ``symbol=X/date=D`` store; None when the folder is not there."""
    if not base.is_dir():
        return None
    out: dict[str, int] = {}
    with os.scandir(base) as symbols:
        for sym in symbols:
            if not sym.is_dir() or not sym.name.startswith("symbol="):
                continue
            with os.scandir(sym.path) as days:
                for entry in days:
                    day = entry.name.removeprefix("date=")
                    if entry.is_dir() and entry.name.startswith("date=") and _is_day(day):
                        out[day] = out.get(day, 0) + 1
    return out


def day_folders(base: Path | None) -> dict[str, int] | None:
    """{session: files in it} of a ``<base>/YYYY-MM-DD/`` folder (the spool, the quote tape); None when absent."""
    if base is None or not base.is_dir():
        return None
    out: dict[str, int] = {}
    with os.scandir(base) as days:
        for entry in days:
            if entry.is_dir() and _is_day(entry.name):
                out[entry.name] = sum(1 for f in os.scandir(entry.path) if f.is_file())
    return out


# T-3374: the Kite archive's dataset name of each live dataset (backtest.tools.kite_archive manifest.json)
ARCHIVE_DATASET = {"ticks": "ticks", "bars_1m": "bars_1m_live", "quote_tape": "quotes_tape"}   # 9 Dec 2026: Kite's bars_1m is no longer archived


def archived_sessions(outbox: Path | None) -> dict[str, dict[str, bool]]:
    """T-3374 (board review 12 Nov: "missing Fri 30 Oct, Mon 2 Nov, Tue 3 Nov" while those days were captured and archived):
    {live dataset: {session: has the external-drive receipt}} of the Kite archive days on D: (``<outbox>/date=D/
    manifest.json``, the dataset listed with rows). Read-only and cheap: the manifests and the receipt's presence only (the
    checksums are verified by the keep rule before a day leaves a live store, shared.contracts.archive_copy)."""
    out: dict[str, dict[str, bool]] = {k: {} for k in ARCHIVE_DATASET}
    if outbox is None or not outbox.is_dir():
        return out
    import json
    from shared.contracts.archive_copy import RECEIPT
    with os.scandir(outbox) as entries:
        for entry in entries:
            day = entry.name.removeprefix("date=")
            if not (entry.is_dir() and entry.name.startswith("date=") and _is_day(day)):
                continue
            folder = Path(entry.path)
            try:
                manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue   # no readable manifest: not archived (an unfinished or broken day)
            rows: dict[str, int] = {}
            for f in manifest.get("files") or []:
                if isinstance(f, dict) and not f.get("missing"):
                    rows[str(f.get("dataset"))] = rows.get(str(f.get("dataset")), 0) + int(f.get("rows") or 0)
            receipted = (folder / RECEIPT).is_file()
            for key, name in ARCHIVE_DATASET.items():
                if rows.get(name, 0) > 0:
                    out[key][day] = receipted
    return out


def read_live(root: Path | None, tape_root: Path | None, outbox: Path | None = None) -> dict[str, dict]:
    """The live datasets' sessions from the data volume: {id: {"held": {session: n} | None, "error": str | None,
    "archived": {session: receipted}}}. T-3374: a session the keep rule moved to the Kite archive is stored, not missing."""
    archived = archived_sessions(outbox)
    if root is None:
        return {k: {"held": None, "error": "no data folder on this machine", "archived": archived[k]} for k in LIVE}
    store = root / "market_minds"
    ticks, spool = hive_sessions(store / "ticks"), day_folders(store / "spool")
    # T-3186: a day still in the spool counts one symbol until it is compacted: not yet a partial day
    in_spool = [d for d, files in (spool or {}).items() if files and d not in (ticks or {})]
    if ticks is not None or spool is not None:
        merged = dict(ticks or {})
        for day, files in (spool or {}).items():   # the day's spool before the close compacts it into the store
            if files:
                merged.setdefault(day, 1)
        ticks = merged
    bars = hive_sessions(store / "bars_1m")
    tape = day_folders(tape_root)
    missing = "nothing recorded on this machine yet"
    return {"ticks": {"held": ticks, "error": None if ticks is not None else missing, "uncompacted": in_spool,
                      "archived": archived["ticks"]},
            "bars_1m": {"held": bars, "error": None if bars is not None else missing, "archived": archived["bars_1m"]},
            "quote_tape": {"held": tape, "error": None if tape is not None else
                           ("the quote tape is off (MM_QUOTE_TAPE_DIR not set)" if tape_root is None else missing),
                           "archived": archived["quote_tape"]}}


def _day_text(iso: str | None) -> str | None:
    if not iso:
        return None
    day = date.fromisoformat(iso)
    return f"{day:%a} {day.day} {day:%b}"


def phase_of(now: datetime, schedule) -> tuple[str, date | None]:
    """('session' | 'closed' | 'unverified', the newest session whose close has passed)."""
    import shared.session
    since = shared.session.quiet_since(now, schedule)
    if since is not None:
        return "closed", since.date()
    today = now.astimezone(shared.session.IST).date()
    if schedule.day_state(today) == shared.session.OPEN:
        return "session", shared.session.previous_session(today, schedule=schedule)
    return "unverified", None


def window_of(end: date | None, schedule, n: int = WINDOW_SESSIONS) -> list[str]:
    """The ``n`` trading sessions ending at ``end`` (inclusive), oldest first."""
    import shared.session
    if end is None:
        return []
    days, cursor = [], end
    if not schedule.may_be_session(cursor):
        cursor = shared.session.previous_session(cursor, schedule=schedule)
    while len(days) < n:
        days.append(cursor.isoformat())
        cursor = shared.session.previous_session(cursor, schedule=schedule)
    return days[::-1]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _span_count(first: str, newest: str, schedule) -> int:
    import shared.session
    start, end = date.fromisoformat(first), date.fromisoformat(newest)
    return 1 + shared.session.sessions_between(start, end, closed=schedule.closed_days(), schedule=schedule)


def _verdict(*, kind: str, phase: str, window: list[str], newest: str | None, gaps: list[str],
             collecting: bool | None, error: str | None) -> tuple[str, str, str]:
    """(word, tone, plain line) of one dataset."""
    gap_text = f"missing {', '.join(_day_text(d) for d in gaps[-3:])}{' and more' if len(gaps) > 3 else ''}" if gaps else ""
    if error and newest is None:
        return "Unavailable", "check", error
    behind = [d for d in window if newest is None or d > newest]
    if phase == "session" and kind == "live" and collecting is not None:
        extra = "; ".join(t for t in ((f"{_plural(len(behind), 'earlier session')} not held" if behind else ""), gap_text) if t)
        if collecting:
            return "Collecting now", "ok", "receiving data this session" + (f"; {extra}" if extra else "")
        return "Not collecting", "act", "no data received this session yet" + (f"; {extra}" if extra else "")
    if phase == "unverified":
        return "Calendar not verified", "check", "today's session calendar is not verified, so gaps are not judged"
    if behind:
        return "Stale", "act", (f"newest session {_day_text(newest)}" if newest else "no session held") + \
            f"; {_plural(len(behind), 'session')} not collected yet" + (f"; {gap_text}" if gap_text else "")
    if gaps:
        return _plural(len(gaps), "gap"), "check", f"{gap_text} in the last {len(window)} sessions"
    return "Healthy", "ok", f"every one of the last {len(window)} sessions held"


# T-3186: a session counted as held when ONE symbol had a folder. A stored session with under this share of the window's usual
# symbols says partial. A technical line for "far fewer than usual", UNCALIBRATED; the day's own check is the capture check.
PARTIAL_SHARE = 0.8
# the datasets with one folder per symbol (a quote tape's file count says nothing about coverage)
PER_SYMBOL = ("ticks", "bars_1m")
# owner 10 Nov 2026 ("Ticks: 10 gaps" from 19 Oct to 2 Nov read as act now): the live tapes Kite keeps no history of (a gap
# there is never recovered), and how many newest sessions of the window a gap must touch to need you. Older gaps are info.
NO_KITE_HISTORY = ("ticks", "quote_tape")
RECENT_GAP_SESSIONS = 2


def _special_sessions() -> list[str]:
    """T-3809: the calendar's special sessions (Muhurat and the like: short by design), from the one session owner."""
    import shared.session
    return sorted(getattr(shared.session.load(), "special", {}) or {})


def partial_sessions(held: dict[str, int], window: list[str], skip=()) -> list[str]:
    """The window's sessions that hold far fewer symbols than the window's usual count (its median)."""
    counts = sorted(held[d] for d in window if d in held and d not in skip)
    if not counts:
        return []
    usual = counts[len(counts) // 2]
    return [d for d in window if d in held and d not in skip and held[d] < PARTIAL_SHARE * usual]


def read_capture(root: Path | None) -> dict | None:
    """T-3186: the newest session's capture check (data_quality.reconcile_day), through its one reader."""
    from ideas.alerts.ops_facts import read_capture as newest
    return newest(root)


def read_backfill(root: Path | None) -> dict | None:
    """The newest session's Kite minute backfill report (backtest.tools.session_backfill), or None. Backfill words only: the
    job's failure is an Operations incident of its own, and this line never raises the card's level."""
    from ideas.alerts.ops_facts import read_newest_report
    body = read_newest_report(root, "backfill_coverage-")
    if not body or not body.get("plain"):
        return None
    done = body.get("state") == "COMPLETE"
    return {"session": body.get("session"), "state": body.get("state"), "tone": "ok" if done else "check",
            "label": "Kite minute backfill", "word": "Done" if done else "Waiting", "text": str(body["plain"])}


def read_quality(root: Path | None) -> dict | None:
    """T-3737 D-6: the newest session's per-index data-quality rows (data_quality.root_sla), or None. A measurement with
    no target: it never raises the card's level; "check" only when stored bars fail the candle check."""
    from ideas.alerts.ops_facts import read_newest_report
    body = read_newest_report(root, "sla-")
    rows = list(((body or {}).get("roots") or {}).values())
    if not rows:
        return None
    bad = sum(r["integrity"]["suspect_bars"] + r["integrity"]["repeated_minutes"] for r in rows)
    return {"session": body.get("session"), "label": "Data quality by index", "tone": "check" if bad else "ok",
            "word": f"{bad:,} bad bars" if bad else "No bad bars", "lines": [str(r["plain"]) for r in rows]}


def live_row(key: str, entry: dict, window: list[str], phase: str, collecting: bool | None,
             capture: dict | None = None) -> dict:
    label, what = LIVE[key]
    live_held = entry.get("held") or {}
    # T-3374: a session only in the Kite archive (moved off the live volume by the keep rule) is stored, never a gap
    archived = {d: r for d, r in (entry.get("archived") or {}).items() if d not in live_held}
    held = {**{d: 0 for d in archived}, **live_held}
    days = sorted(held)
    first, newest = (days[0], days[-1]) if days else (None, None)
    complete = [d for d in days if not window or d <= window[-1]]   # today's partial session is not a "newest held"
    newest_complete = complete[-1] if complete else None
    gaps = [d for d in window if first and d >= first and d <= (newest_complete or "") and d not in held]
    word, tone, text = _verdict(kind="live", phase=phase, window=[d for d in window if not first or d >= first],
                                newest=newest_complete, gaps=gaps, collecting=collecting, error=entry.get("error"))
    if key == "quote_tape" and word == "Not collecting":   # the tape grows only when quotes are read: a check, not act
        word, tone = "Nothing taped yet today", "check"
    if key in NO_KITE_HISTORY and tone == "check" and gaps and not set(gaps) & set(window[-RECENT_GAP_SESSIONS:]):
        # owner 10 Nov 2026: old gaps of a tape Kite keeps no history of cannot be filled: information, the count only
        word, tone, text = _plural(len(gaps), "old gap"), "ok", "older sessions; not recoverable"
    skip = set(entry.get("uncompacted") or ()) | set(archived)   # an archived day's symbol count is not on the volume
    partial = partial_sessions(held, window, skip) if key in PER_SYMBOL else []
    # T-3809 (System page 17 Nov: "Ticks 1 partial session" = Sun 8 Nov, the one-hour Muhurat session; "1-minute bars
    # 4 partial sessions" = 19-23 Oct, three weeks old): a special session is short by design, never partial; an older
    # partial session (outside the newest RECENT_GAP_SESSIONS) is information with what can still be done, as old gaps
    special = set(_special_sessions())
    short = [d for d in partial if d in special]
    partial = [d for d in partial if d not in special]
    old_partial = [d for d in partial if d not in window[-RECENT_GAP_SESSIONS:]]
    in_window = [d for d in window if d in archived]
    if in_window and word == "Healthy":
        unmirrored = [d for d in in_window if not archived[d]]
        text += (f"; {_plural(len(in_window), 'older session')} kept in the archive on D:"
                 + (" and the external drive" if not unmirrored else
                    f" ({_plural(len(unmirrored), 'session')} not yet copied to the external drive)"))
    if partial and tone == "ok" and len(old_partial) < len(partial):
        word, tone = f"{_plural(len(partial), 'partial session')}", "check"
        text = f"held, but far fewer symbols than usual on {', '.join(_day_text(d) for d in partial[-3:])}"
    elif old_partial and tone == "ok":
        days = ", ".join(_day_text(d) for d in old_partial[-3:])
        word = _plural(len(old_partial), "old partial session")
        text += (f"; fewer symbols than usual on {days} (older sessions; Kite keeps no tick history: not recoverable)"
                 if key in NO_KITE_HISTORY else
                 f"; fewer symbols than usual on {days} (older sessions: only Kite's 1-minute history can fill them, "
                 "by the off-market bar repair; the minute history store holds Kite's candles)")
    if short and tone == "ok":
        text += f"; {', '.join(_day_text(d) for d in short)}: a short special session, fewer symbols by design"
    verdict = (capture or {}).get("verdict")
    if key == "bars_1m" and phase != "session" and (capture or {}).get("session") in window:
        if verdict == "LOSS" and (capture.get("recovery") or {}).get("state") == "RECOVERED":
            word, tone, text = "Recovered from Kite", "check", str(capture.get("plain"))
        elif verdict == "LOSS":
            word, tone, text = "Data lost", "act", str(capture.get("plain"))
        elif verdict == "PARTIAL" and tone == "ok":
            word, tone, text = "Partial", "check", str(capture.get("plain"))
    return {"id": key, "label": label, "what": what, "kind": "live", "sessions": len(days) or None,
            "count_basis": "held", "first_session": first, "newest_session": newest, "gaps": gaps, "partial": partial,
            "archived": sorted(archived),
            "word": word, "tone": tone, "text": text}


def history_row(key: str, layer: dict | None, window: list[str], phase: str, schedule, error: str | None) -> dict:
    label = HISTORY[key]
    layer = layer or {}
    recent = layer.get("recent_sessions") or {}
    first, newest = layer.get("first_session"), layer.get("newest_session")
    with_data = int(layer.get("with_data") or 0)
    rule = layer.get("rule")
    need = (lambda n: n >= with_data) if rule == "all" else (lambda n: 2 * n >= with_data) if rule == "median" \
        else (lambda n: n >= 1)
    known_from = min(recent) if recent else None
    gaps = [d for d in window if known_from and first and d >= max(first, known_from) and newest and d <= newest
            and not need(int(recent.get(d) or 0))]
    reason = error if not layer else (None if recent else "this layer's recent sessions are not in the record yet")
    as_window = [d for d in window if not first or d >= first]
    word, tone, text = _verdict(kind="history", phase=phase, window=as_window, newest=newest, gaps=gaps,
                                collecting=None, error=reason)
    if reason and newest is not None and not recent:
        word, tone, text = "Unknown gaps", "check", f"newest session {_day_text(newest)}; {reason}"
    count = _span_count(first, newest, schedule) if first and newest else None
    return {"id": key, "label": label, "what": "Kite history, fetched by the evening and night jobs", "kind": "history",
            "sessions": count, "count_basis": "span", "first_session": first, "newest_session": newest, "gaps": gaps,
            "series": with_data or None, "word": word, "tone": tone, "text": text}


def ticks_block(engine: dict | None, engine_error: str | None, phase: str, today: str, resting: str | None = None) -> dict:
    """Today's packets accepted / rejected with the top reasons in words; off-market the last day with packets.
    T-3018: an engine that does not answer while it may rest (``resting``: ops_board.collector_resting's words, None in
    session) is resting (information), never "did not answer"."""
    if engine is None and resting:
        return {"state": "resting", "text": resting}
    if engine is None:
        return {"state": "unavailable", "text": f"the signal engine did not answer ({engine_error or 'no reply'})"}
    day = engine.get("ticks_today") if phase == "session" else (engine.get("ticks_latest_day") or engine.get("ticks_today"))
    if not isinstance(day, dict):
        return {"state": "unavailable", "text": "the signal engine does not report tick counts yet (older version)"}
    reasons = sorted(((REASON_WORDS.get(k, "other problem"), int(v)) for k, v in (day.get("reasons") or {}).items()),
                     key=lambda r: -r[1])[:3]
    session = day.get("session")
    label = ("today so far" if phase == "session" else "today" if session == today
             else f"{_day_text(session)}, the last day with ticks (market closed)" if session else "no ticks yet")
    return {"state": "live" if phase == "session" else "last_good", "session": session, "label": label,
            "accepted": int(day.get("accepted") or 0), "rejected": int(day.get("rejected") or 0),
            "reasons": [{"text": t, "count": n} for t, n in reasons],
            "ws": (engine.get("ws") or {}).get("state"), "last_tick_age_s": engine.get("last_tick_age_s"),
            "instrument_capacity": engine.get("instrument_capacity")}   # T-3050: instruments against Kite's limit


def raw_capture_line(engine: dict | None, phase: str = "session") -> dict | None:
    """MVP-008 (owner 11 Nov 2026): the collector's raw capture verdict in its own words (collector/raw_capture.py
    CaptureHealth: act = a data failure, check = minutes with no update, ok = capturing or market closed). It raises the
    card's level, so a data failure never looks like a quiet market. None when the engine did not answer or is older.
    ``phase`` (phase_of): off-market the coverage rows count what was updated today (T-3710)."""
    raw = (engine or {}).get("raw_capture")
    if not isinstance(raw, dict) or not raw.get("word"):
        return None
    cov = raw.get("coverage") or {}
    inst = raw.get("instruments") or {}
    cover = (f" Coverage: {int(cov.get('subscribed') or 0):,} of {int(cov.get('intended') or 0):,} intended F&O contracts "
             f"subscribed, {int(cov.get('received') or 0):,} updated today." if cov.get("intended") else "")
    checks = "; ".join(raw.get("checks") or [])
    return {"label": "Raw market capture", "word": str(raw["word"]), "tone": raw.get("level") or "check",
            "text": f"{raw.get('text') or ''}.{cover}{(' Check: ' + checks + '.') if checks else ''}".strip(),
            "subscribed": inst.get("subscribed"), "received": inst.get("received"),
            "coverage_rows": coverage_rows(cov, phase), "connection_rows": connection_rows(raw)}


def feed_breaks_line(engine: dict | None, today: str) -> dict | None:
    """T-4075 (3): today's breaks of the live feed and what was refilled, from the collector's /health ``gap_refills``.
    None when the collector did not answer, is older, or reports another day."""
    gaps = (engine or {}).get("gap_refills")
    if not isinstance(gaps, dict) or gaps.get("day") != today:
        return None
    count = int(gaps.get("breaks_today") or 0)
    holes = int(gaps.get("symbols_with_a_hole") or 0)
    minute = gaps.get("minute_refills") or {}
    refilled, failed, waiting, capped = (int(minute.get(k) or 0) for k in ("refilled", "failed", "waiting", "capped"))
    parts = [f"{count} break(s) of the live feed today" if count else "No break of the live feed today"]
    last = (gaps.get("breaks") or [None])[-1]
    if last:
        parts.append(f"The last one was from {last.get('from')} to {last.get('to')}")
    if refilled or failed or waiting or capped:
        parts.append(f"One-minute candles refilled from Kite: {refilled} done, {failed} failed, {waiting} waiting"
                     + (f", {capped} left out by the daily limit" if capped else ""))
    if holes:
        parts.append(f"Symbols still missing candles: {holes}")
    return {"label": "Feed breaks", "word": f"{count} today" if count else "None today",
            "tone": "check" if failed or capped or holes else "ok", "text": ". ".join(parts) + "."}


# collector/capture_pool.py KEY_WORDS: the word a capture connection carries when it runs on the same Kite key as the
# collector's live stream (its engine connection). Read as data from the collector's status, never imported.
ENGINE_KEY_WORD = "the engine's key"
CONNECTION_STATE_WORDS = {"noreconnect": "stopped reconnecting", "idle": "not open"}


def stream_account(raw: dict | None) -> dict | None:
    """T-3856 (17 Nov 2026: the owner could not see which Kite key runs the live stream): the account whose key the
    collector's live stream runs on, in the collector's own words: the engine connection's ``account`` when its status
    says one, else the account of a capture connection on "the engine's key" (the same key by the collector's rule,
    collector.StreamKeys). None when the status names neither: said as not reported, never guessed. Id, letter, label
    and role only (shared.contracts.kite_session.account_meta)."""
    from shared.contracts.kite_session import account_meta
    conns = [c for c in (raw or {}).get("connections") or [] if isinstance(c, dict)]
    named = ({str(c["account"]) for c in conns if c.get("connection") == 0 and c.get("account")}
             or {str(c["account"]) for c in conns if c.get("key") == ENGINE_KEY_WORD and c.get("account")})
    return account_meta(named.pop()) if len(named) == 1 else None


def connection_rows(raw: dict | None) -> list[dict]:
    """T-3856: one row per Kite WebSocket connection of the collector (raw_capture ``connections``: the live stream
    first, then each capture connection), saying the account whose key it runs on, its state and what it holds."""
    from shared.contracts.kite_session import account_meta
    conns = [c for c in (raw or {}).get("connections") or [] if isinstance(c, dict)]
    engine = stream_account(raw)
    rows = []
    for c in conns:
        number = int(c.get("connection") or 0)
        main = number == 0
        account = engine if main else account_meta(str(c["account"])) if c.get("account") else None
        state = str(c.get("state") or "not reported")
        words = CONNECTION_STATE_WORDS.get(state, state)
        open_now = state not in ("idle", "not reported")
        if account:
            short, where = account["label"], f"on {account['label']}"
        elif main or open_now:
            short, where = "Account not reported", "account not reported by the collector"
        else:
            short, where = "No account", "on no account"
        name = "Live stream" if main else f"Capture connection {number}"
        own = " (the collector engine's own Kite connection)" if main else ""
        detail = str(c.get("detail") or "").strip()
        note = f" ({detail})" if detail and not main else ""
        rows.append({"key": f"connection-{number}", "label": name, "account": account, "value": f"{short} · {words}",
                     "level": "info" if state in ("connected", "idle") else "watch",
                     "text": f"{name}{own}: {where}, {words}, "
                             f"{int(c.get('subscribed') or 0):,} instruments subscribed{note}."})
    return rows


def stream_facts(engine: dict | None, engine_error: str | None, today: str) -> dict:
    """T-3509: the collector's stream facts the morning readiness view (system_view.readiness) judges DATA_READY on,
    from the same engine /health read (no second read): the day of the instrument list it planned on and the contracts
    of each exchange in it (raw capture plan + coverage), whether its Kite stream is connected, the packets taken today
    and the engine's own readiness block (kite_auth, ticks_flowing). Facts only; the judgement is the view's."""
    if engine is None:
        return {"answered": False, "error": engine_error or "no reply"}
    raw = engine.get("raw_capture") if isinstance(engine.get("raw_capture"), dict) else {}
    plan, cov = raw.get("plan") or {}, raw.get("coverage") or {}
    updates, capture = raw.get("updates") or {}, engine.get("capture") or {}
    ticks = engine.get("ticks_today") if isinstance(engine.get("ticks_today"), dict) else {}
    packets = int(updates.get("today") or 0) if raw.get("day") == today else 0
    if not packets and ticks.get("session") == today:
        packets = int(ticks.get("accepted") or 0)
    connected = bool(capture.get("ticker_connected")) or (engine.get("ws") or {}).get("state") == "connected"
    return {"answered": True, "plan_day": plan.get("day"), "plan_note": plan.get("note"),
            "account": stream_account(raw),   # T-3856: the Kite account whose key runs the live stream (None: not reported)
            "lists": {str(ex): int((row or {}).get("intended") or 0) for ex, row in (cov.get("by_exchange") or {}).items()},
            "connected": connected, "ws_state": (engine.get("ws") or {}).get("state"), "packets_today": packets,
            "last_update_age_s": updates.get("last_update_age_s", engine.get("last_tick_age_s")),
            "readiness": engine.get("readiness") if isinstance(engine.get("readiness"), dict) else None}


EXCHANGE_WORDS = {"NFO": "NSE F&O", "BFO": "BSE F&O"}
BAND_WORDS = {"near": "near the money", "wings": "spread wings and hedges", "far": "far strikes", "future": "futures"}


def coverage_rows(cov: dict, phase: str = "session") -> list[dict]:
    """T-3515: captured vs not captured in plain words, one row per exchange and strike band (collector coverage record
    ``bands``: intended, subscribed now, seen today). A count, never 'complete': every row names what is NOT captured;
    a BSE row says its quiet contracts are not judged (no BSE session in the one schedule).
    T-3710: the value is the contracts updated today (seen), never "subscribed now": after the close the sockets are
    idle, so "0 of N captured" read as a loss. Outside the session a row is information (nothing is held to lose)."""
    rows = []
    unjudged = cov.get("unjudged") or {}
    in_session = phase == "session"
    for b in cov.get("bands") or []:
        ex, band = str(b.get("exchange") or ""), str(b.get("band") or "")
        intended, sub, seen = (int(b.get(k) or 0) for k in ("intended", "subscribed", "seen"))
        if not intended:
            continue
        label = f"{EXCHANGE_WORDS.get(ex, ex)} {BAND_WORDS.get(band, band)}"
        missing = intended - sub
        if in_session:
            text = (f"{label}: {sub:,} of {intended:,} contracts captured now, {seen:,} updated today; "
                    f"{missing:,} not captured.")
        else:
            text = (f"{label}: {seen:,} of {intended:,} contracts updated today; {max(intended - seen, 0):,} not "
                    "updated. Market closed: no contract is held now.")
        if ex in unjudged:
            text += " BSE session hours are not verified, so a quiet BSE contract is not judged."
        rows.append({"key": f"{ex}-{band}", "label": label, "value": f"{seen:,} of {intended:,} updated today",
                     "level": "watch" if in_session and missing else "info", "text": text})
    return rows


def index_sessions(root: Path | None) -> dict[str, dict[str, int]] | None:
    """T-3660: {F&O root: {session: 1}} of the engine's tick store per recorded index (shared.contracts.kite_names):
    the folder ``market_minds/ticks/symbol=<spot name>`` (collector/store.py names it by the spot tradingsymbol, spaces
    as '_'); None when this machine has no data folder. Directory names only (exact, cheap)."""
    from shared.contracts.kite_names import INDEX_SPOT_NAMES
    if root is None:
        return None
    base = root / "market_minds" / "ticks"
    out: dict[str, dict[str, int]] = {}
    for idx, spot in INDEX_SPOT_NAMES.items():
        folder = base / f"symbol={spot.replace(' ', '_')}"
        days: dict[str, int] = {}
        if folder.is_dir():
            with os.scandir(folder) as entries:
                for entry in entries:
                    day = entry.name.removeprefix("date=")
                    if entry.is_dir() and entry.name.startswith("date=") and _is_day(day):
                        days[day] = 1
        out[idx] = days
    return out


def _feed_by_spot(feed: dict | None) -> dict[str, dict]:
    return {str(r.get("symbol")): r for r in (feed or {}).get("indices") or [] if isinstance(r, dict)}


def index_rows(held: dict[str, dict[str, int]] | None, feed: dict | None = None) -> list[dict]:
    """T-3660 (owner 16 Nov 2026: "new indices nowhere visible"): one row per recorded index, in kite_names order: the
    sessions of its ticks held and the newest, or "Not recorded" in plain words (never a 0). Information rows: they never
    change the card's level (an index the collector does not stream yet is a fact, not a fault).
    T-4232 (19 Nov 2026: "BANKEX: ticks recorded for 3 sessions, newest Thu 19 Nov" judged by the day, so a series lost at
    11:14 read as fine): ``feed`` is the collector's per-index verdict (``index_feed`` of its /health, collector/index_feed):
    each row also says the TIME of the index's newest tick today, and an index silent for the limit, or whose 1-minute
    series trails its ticks, is an "act" row saying since when. Off-market the time is the last good data, labelled."""
    from shared.contracts.kite_names import INDEX_LABELS, INDEX_SPOT_NAMES
    rows = []
    live = _feed_by_spot(feed)
    for idx, spot in INDEX_SPOT_NAMES.items():
        days = sorted((held or {}).get(idx) or {})
        label = INDEX_LABELS[idx]
        fed = live.get(spot)
        if fed and fed.get("state") in ("silent", "series_behind"):
            rows.append({"key": idx, "label": label, "value": f"no ticks since {fed.get('since')}"
                         if fed["state"] == "silent" else f"series ends {fed.get('since')}", "level": "act",
                         "text": f"{fed.get('text')} Last tick {fed.get('last_tick') or 'none today'}; the collector refills "
                                 "the minutes from Kite by itself."})
            continue
        if not days:
            why = "no data folder on this machine" if held is None else "no ticks of it are stored yet"
            rows.append({"key": idx, "label": label, "value": "Not recorded", "level": "watch",
                         "text": f"{label}: not recorded ({why})."})
            continue
        newest = _day_text(days[-1]) or days[-1]
        last = f", last tick today {fed['last_tick']}" if fed and fed.get("last_tick") else ""
        rows.append({"key": idx, "label": label,
                     "value": f"to {newest}" + (f", last tick {fed['last_tick'][:5]}" if last else ""), "level": "info",
                     "text": f"{label}: ticks recorded for {_plural(len(days), 'session')}, newest {newest}{last}."})
    return rows


def build_view(now: datetime, *, schedule, live: dict[str, dict], record: dict | None, record_error: str | None,
               engine: dict | None, engine_error: str | None, night: date | None,
               collector_rest: str | None = None, capture: dict | None = None, backfill: dict | None = None,
               indices: dict[str, dict[str, int]] | None = None, quality: dict | None = None) -> dict:
    """The page body (pure: every fact is passed in; ``collector_rest``: ops_board.collector_resting at ``now``)."""
    import shared.session
    phase, newest_closed = phase_of(now, schedule)
    today = now.astimezone(shared.session.IST).date().isoformat()
    live_window = window_of(newest_closed, schedule) if phase != "unverified" else []
    history_end = min(night, newest_closed) if night and newest_closed else newest_closed
    history_window = window_of(history_end, schedule) if phase != "unverified" else []
    ticks = ticks_block(engine, engine_error, phase, today, collector_rest)
    flowing = engine is not None and ticks.get("session") == today and ticks.get("accepted", 0) > 0 \
        and (engine.get("ws") or {}).get("state") == "connected"
    collecting = {"ticks": flowing, "bars_1m": flowing,
                  "quote_tape": bool(((live.get("quote_tape") or {}).get("held") or {}).get(today))}
    layers = (record or {}).get("layers") or {}
    rows = {k: live_row(k, live.get(k) or {"held": None, "error": "not read"}, live_window, phase,
                        collecting[k] if phase == "session" else None, capture) for k in LIVE}
    rows.update({k: history_row(k, layers.get(k), history_window, phase, schedule,
                                record_error or "not in the data coverage record") for k in HISTORY})
    datasets = [rows[k] for k in ORDER]
    raw = raw_capture_line(engine, phase)
    if raw and phase == "session" and raw["word"] == "Market closed" and shared.session.segments_split(now, schedule):
        # T-4042: the collector judges its capture in stock trading hours only, so after the stock close it says "Market
        # closed" while F&O still trades; say which segment is open and that F&O capture is not judged now
        raw = {**raw, "word": "Stocks closed",
               "text": f"{shared.session.segments_text(now, schedule)}. The collector does not judge F&O capture after the "
                       "stock close. "
                       + raw["text"]}
    toned = datasets + ([raw] if raw else [])
    idx_rows = index_rows(indices, (engine or {}).get("index_feed"))
    level = next((lv for lv in LEVELS if any(TONE_LEVEL.get(r["tone"]) == lv for r in toned)), "ok")
    act = [r["label"] for r in toned if r["tone"] == "act"]
    quiet = [f"{r['label']} index feed" for r in idx_rows if r["level"] == "act"]   # T-4232: a silent index is an incident
    if quiet:
        level, act = "act", [*act, *quiet]
    check = [r["label"] for r in toned if r["tone"] == "check"]
    headline = (f"Act now: {', '.join(act)}" if act else f"Check: {', '.join(check)}" if check
                else "Every dataset holds the last 20 sessions" + (" and is collecting now" if phase == "session" else ""))
    phase_text = {"session": "Market open: live counts", "closed": "Market closed: the last good data",
                  "unverified": "Session calendar not verified: verdicts held back"}[phase]
    return {"schema": SCHEMA, "computed_at": now.astimezone(timezone.utc).isoformat(), "phase": phase,
            "phase_text": phase_text, "level": level, "headline": headline,
            "window": {"sessions": WINDOW_SESSIONS, "from": live_window[0] if live_window else None,
                       "to": live_window[-1] if live_window else None,
                       "history_to": history_window[-1] if history_window else None},
            "datasets": datasets, "ticks": ticks, "backfill": backfill, "quality": quality, "raw_capture": raw,
            "index_rows": idx_rows, "feed_breaks": feed_breaks_line(engine, today),
            "stream": stream_facts(engine, engine_error, today),
            "record": {"written_at": (record or {}).get("written_at"), "error": record_error},
            "read_only": True}


def _engine_health() -> tuple[dict | None, str | None]:
    from ideas import collector_health   # the one reader of the collector's /health (also the alert producer's, T-3891)
    return collector_health.read(_ENGINE_TIMEOUT_S)


def collect(now: datetime) -> dict:
    """Read every source (worker thread) and build the view."""
    import shared.session
    import quote_tape
    from ideas import backtest_freshness
    root, record, record_error = backtest_freshness.coverage_record()
    if root is None and os.getenv("MM_BACKTEST_DATA_DIR"):
        root = Path(os.environ["MM_BACKTEST_DATA_DIR"])
    from ideas import ops_board
    from shared import collector_state
    schedule = shared.session.load()
    # T-3520: while the collector rests for the night it is not asked; the ticks block then says it rests
    engine, engine_error = ((None, "collector resting")
                            if collector_state.resting(now, reader="ideas.data_collection", schedule=schedule)
                            else _engine_health())
    rest = ops_board.collector_resting(now, schedule=schedule) if engine is None else None
    from shared.contracts.archive_copy import OUTBOX_ENV, outbox
    archive = outbox() if os.getenv(OUTBOX_ENV) else None   # T-3374: the Kite archive days, mounted read-only
    return build_view(now, schedule=schedule, live=read_live(root, quote_tape.tape_dir(), archive),
                      record=record, record_error=record_error, engine=engine, engine_error=engine_error,
                      night=backtest_freshness.night_session(now), collector_rest=rest, capture=read_capture(root), backfill=read_backfill(root),
                      indices=index_sessions(root), quality=read_quality(root))


class DataCollectionView:
    """Off-loop build, single flight, served stale-while-revalidate through the operations board's one cached read
    (``ops_board._Timed``). T-2254 (live 29-30 Oct: 0.5-0.85 s on every probe): the view was rebuilt inside the read
    once a minute (engine /health over HTTP plus the coverage files), so a System > Health open after the minute waited
    for it. Now only the very first read waits; later an expired view is served at once, its ``cache_age_seconds`` and
    ``refreshing`` saying how old it is, while ONE background build replaces it."""

    def __init__(self, build: Callable[[datetime], dict] = collect, *, ttl: float = _TTL_SECONDS,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 monotonic: Callable[[], float] = time.monotonic):
        from ideas.ops_board import _Timed
        self._build, self.ttl, self._now, self._monotonic = build, ttl, now, monotonic
        self._timed = _Timed(lambda: asyncio.to_thread(self._build, self._now()), ttl, monotonic)

    async def get(self) -> dict:
        view = await self._timed.get()
        held = self._timed._cached
        age = round(self._monotonic() - held[0], 1) if held and held[1] is view else 0.0
        return {**view, "cache_age_seconds": age, "refreshing": self._timed.refreshing}


def build_router(view: DataCollectionView | None = None) -> APIRouter:
    router = APIRouter()
    reader = view or DataCollectionView()

    @router.get("/api/ideas/operations/data-collection")
    async def get_data_collection() -> dict[str, Any]:
        """T-2124: per dataset sessions held, gaps in the last 20 sessions, today's ticks and a plain verdict."""
        return await reader.get()

    router.data_collection_view = reader
    return router
