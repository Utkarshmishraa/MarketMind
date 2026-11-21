"""T-2443 (reliability review 30 Oct, section 3): GET /api/ideas/operations/reliability, the daily reliability numbers for
the trader on System > Health ("Daily reliability").

Six measures of one trading session (``?day=YYYY-MM-DD``, default the session ``shared.session.session_of(now)``
belongs to), each computed only from what is ALREADY recorded. A measure that is not recorded says so
(``status: not_measured`` / ``not_available`` with ``what_would_record``); nothing is estimated or invented.

1. ``freshness`` - decision moments whose quote was older than its limit, by IST hour. Moments: each live entry card
   when it was first shown (``idea_card_verdicts.quote_age_s``, T-1579) and each alert firing that rests on a quote
   (``alert_events`` FIRED / REFIRED with ``data_age_s``, alerts ``data_source = 'quote'``). Limit: the gate's own
   live-quote limit IDEAS_QUOTE_MAX_AGE_SECONDS (ideas.liquidity). Bars (T-2457): each live card's bar age when it
   was first recorded (its trigger bar's close is the card's inbox ``event_at``), p50 / p95 / max, information only.
2. ``alerts`` - firings, alerts withdrawn within WITHDRAWN_WITHIN_S of firing (ended RESOLVED / EXPIRED; a trader's
   dismissal and a stronger alert that superseded it are not withdrawals) and repeat firings of the same setup
   (same kind and symbol fired again that session), from the append-only ``alert_events`` (T-911). Test alerts out.
3. ``capture`` - session minutes captured per dataset by the market-data session recorder (option chains per index,
   the index strip) against the minutes of the F&O continuous session so far (shared.session), plus the labelled
   gaps (T-2424 ``snapshot_gaps``), from market-data's GET /api/snapshots/status. T-2457: the engine's ticks and
   closed 1-minute bars per minute (the collector's day spool, GET /capture/minutes): session minutes with a tick and
   with a bar, and the first quiet runs (information only: a quiet minute can be a quiet market).
4. ``deploys`` - the deploy record (local-data/deploy-smoke/deploy-log.tsv) is written on the host and no container
   mounts it: not available here. What the stack does see is said instead: whole-stack restarts that day (probe
   reports, ops_board_history.restart_events) and the watchdog folder's ``last-deploy`` line.
5. ``restart_latency`` - per service, the read times (operational_events http_request, GET/HEAD, no stream, no
   expected-unavailable answer, no /health) in the AFTER_RESTART_S after each restart that day vs the rest of the
   day (T-3025: that rest also split in session / off session and user-facing / batch); over its perf-budget.json
   ``apiP95Ms`` budget after a restart = watch.
6. ``memory`` (T-2603) - per service from the host watchdog's hourly ``docker stats`` samples (watchdog folder
   memory.jsonl): now, the day's high, the day's first sample, growth since the container started, the limit; watch
   above the watchdog's UNCALIBRATED ops.conf MEMORY_SERIES_WARN_PCT / MEMORY_SERIES_GROWTH_MB_PER_HOUR (status.json).

Levels: ``watch`` only where a configured limit exists (the quote limit, the API budgets, a labelled gap in the
recorder); everything else is information. Built in a worker thread, cached ``TTL_SECONDS`` per day (ops_board._Timed:
one build at a time, an expired answer served while one refresh runs). Read-only: no Kite, no order, no write.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Query

SCHEMA = "mm.reliability_day.v1"
TTL_SECONDS = 60.0
WITHDRAWN_WITHIN_S = 60.0
AFTER_RESTART_S = 300.0
MIN_READS = 5                 # fewer reads after a restart than this: shown, never judged
MAX_HTTP_ROWS = 60000         # read rows of one day (newest first); a busy day is a few thousand sampled rows
MAX_CACHED_DAYS = 7
SNAPSHOT_TIMEOUT_S = 3.0
CALLER = "orchestrator-reliability"
NOTIFY = ("FIRED", "REFIRED")
ENDED = ("RESOLVED", "EXPIRED")
NOT_WITHDRAWN = ("DISMISSED", "SUPERSEDED")   # the trader cleared it / a stronger alert replaced it
# T-3809 (16 Nov: "alerts withdrawn 29 of 309" counted "position closed" notices, which end the moment they are told);
# review 17 Nov: judged by the end's reason, not the alert's kind
ENDS_WHEN_TOLD = ("POSITION_CLOSED",)
# probe report name (operational_reports) -> request telemetry service (operational_events) where they differ
PROBE_TO_SERVICE = {"INSIGHT": "INSIGHT_DATA"}


def service_name(telemetry: str) -> str:
    """T-2599 (owner 1 Nov: the card said 'Decisions', 'Server'): today's service name of a telemetry service id, the
    one map shared.observability.ops_minutes.BUDGET_SERVICES (ORCHESTRATOR -> ideas, SERVER -> broker, INSIGHT_DATA ->
    market-data, TRACKER -> trades); any other id in lower case with dashes (BATCH_SCHEDULER -> batch-scheduler)."""
    from shared.observability.ops_minutes import BUDGET_SERVICES
    return BUDGET_SERVICES.get(telemetry) or str(telemetry).lower().replace("_", "-")
DEPLOY_RECORD = "local-data/deploy-smoke/deploy-log.tsv"
_STAMP = "%Y-%m-%dT%H:%M:%S"


def _parse(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _ist(value: Any):
    from ideas.clock import IST
    moment = value if isinstance(value, datetime) else _parse(value)
    return moment.astimezone(IST) if moment else None


def _missing_table(exc: sqlite3.OperationalError) -> bool:
    return "no such table" in str(exc) or "no such column" in str(exc)


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """[00:00, next 00:00) IST of ``day`` as UTC instants."""
    from ideas.clock import IST
    lo = datetime(day.year, day.month, day.day, tzinfo=IST)
    return lo.astimezone(timezone.utc), (lo + timedelta(days=1)).astimezone(timezone.utc)


# ── 1. freshness at decision moments ────────────────────────────────────────────────────────────────────────────
def freshness(conn: sqlite3.Connection, day: str, limit_s: float) -> dict[str, Any]:
    """Decision moments of ``day`` (live entry cards when first shown + quote-based alert firings) by IST hour: how many,
    how many with a quote older than ``limit_s``, how many with no quote time at all."""
    moments: list[tuple[str, float | None, str, str | None]] = []   # (when, age or None, kind, why no quote time)
    parts: list[str] = []
    try:
        moments += [(at, age, "card", why) for at, age, why in conn.execute(
            "SELECT recorded_at, quote_age_s, quote_missing_reason FROM idea_card_verdicts WHERE mode='LIVE' AND"
            " session=?", (day,))]
        parts.append("cards")
    except sqlite3.OperationalError as exc:
        if not _missing_table(exc):
            raise
    try:
        moments += [(at, age, "alert", f"{str(kind).replace('_', ' ').lower()} alert: its quote carried no time")
                    for at, age, kind in conn.execute(
            "SELECT e.at, e.data_age_s, a.kind FROM alert_events e JOIN alerts a ON a.alert_id = e.alert_id "
            "WHERE a.session=? AND a.test=0 AND a.data_source='quote' AND e.action IN (?,?)", (day, *NOTIFY))]
        parts.append("alerts")
    except sqlite3.OperationalError as exc:
        if not _missing_table(exc):
            raise
    if not parts:
        return {"id": "freshness", "status": "not_measured", "level": "info",
                "what_would_record": "the Desk's card record (idea_card_verdicts) and the alert log; neither exists yet"}
    hours: dict[str, dict[str, int]] = {}
    why_no_time: Counter = Counter()
    for at, age, kind, why in moments:
        stamp = _ist(at)
        if stamp is None:
            continue
        row = hours.setdefault(f"{stamp.hour:02d}", {"moments": 0, "old": 0, "no_time": 0, "cards": 0, "alerts": 0})
        row["moments"] += 1
        row["cards" if kind == "card" else "alerts"] += 1
        if not isinstance(age, (int, float)):
            row["no_time"] += 1
            # T-2696: each moment without a quote time says why (the card's recorded reason), never just a count
            why_no_time[str(why or "card: a quote was read but carried no quote time")[:120]] += 1
        elif age > limit_s:
            row["old"] += 1
    total = sum(h["moments"] for h in hours.values())
    old = sum(h["old"] for h in hours.values())
    no_time = sum(h["no_time"] for h in hours.values())
    return {"id": "freshness", "status": "measured", "level": "watch" if old else "info",
            "limit_seconds": limit_s, "limit_source": "ideas.yaml approval_quote.max_quote_age_seconds",
            "moments": total, "old": old, "no_time": no_time,
            "no_time_reasons": [{"reason": why, "count": n} for why, n in why_no_time.most_common()],
            "old_share": round(old / total, 4) if total else None,
            "by_hour": [{"hour": h, **hours[h]} for h in sorted(hours)],
            "bars": bar_age(conn, day)}


def bar_age(conn: sqlite3.Connection, day: str) -> dict[str, Any]:
    """T-2457 part 1: how old each live entry card's bar was when the card was first recorded. The bar close time is
    stored with every card: its inbox row's ``event_at`` IS the trigger bar's close for every family
    (ideas/service._note_latency; store.py writes event.at), joined on the card's event id; the decision moment is
    the card record's ``recorded_at``. Information only: no bar-age limit is configured."""
    try:
        rows = conn.execute(
            "SELECT v.event_id, v.recorded_at, i.event_at FROM idea_card_verdicts v "
            "LEFT JOIN notification_inbox i ON i.event_id = v.event_id WHERE v.mode='LIVE' AND v.session=?",
            (day,)).fetchall()
    except sqlite3.OperationalError as exc:
        if not _missing_table(exc):
            raise
        return {"status": "not_measured", "what_would_record": "the card record (idea_card_verdicts) and its inbox row"}
    ages, no_bar = [], 0
    for _event_id, recorded_at, bar_close in rows:
        seen, close = _parse(recorded_at), _parse(bar_close)
        if seen is None or close is None:
            no_bar += 1
            continue
        ages.append(max(0.0, (seen - close).total_seconds()))
    return {"status": "measured", "cards": len(rows), "no_bar_time": no_bar,
            "p50_s": _pct(ages, 0.5), "p95_s": _pct(ages, 0.95), "max_s": round(max(ages), 1) if ages else None,
            "source": "card first recorded (idea_card_verdicts.recorded_at) minus its trigger bar's close (inbox event_at)"}


# ── 2. alert quality ────────────────────────────────────────────────────────────────────────────────────────────
def alert_quality(conn: sqlite3.Connection, day: str, within_s: float = WITHDRAWN_WITHIN_S) -> dict[str, Any]:
    """Firings of ``day``, alerts ended (resolved / expired, not by the trader, not superseded) within ``within_s`` of
    firing, and repeat firings of one setup.

    T-3868 (17 Nov 2026: "73 repeat firings of 229"; 18 Nov: 153 of 379): one setup was the alert kind and the
    UNDERLYING, so twenty separate trades of the owner on NIFTY read as nineteen repeats of 'position opened NIFTY', and
    every 'not offered' contract of one index as a repeat of the first. A setup is now what can fire again: the alert
    kind on one CONTRACT (an idea ready again on the contract it was ready on, a second idea on it), and for an alert on
    your own position, or one that names no contract, the alert itself (its subject: a re-fire). Each example names the
    contract when it has one."""
    try:
        rows = conn.execute(
            "SELECT e.alert_id, e.at, e.action, e.reason, a.kind, COALESCE(NULLIF(a.symbol, ''), a.subject), a.title, "
            "CASE WHEN COALESCE(a.position_id, '') = '' THEN NULLIF(a.tradingsymbol, '') END, a.subject "
            "FROM alert_events e JOIN alerts a ON a.alert_id = e.alert_id WHERE a.session=? AND a.test=0 "
            "ORDER BY e.alert_id, e.id", (day,)).fetchall()
    except sqlite3.OperationalError as exc:
        if not _missing_table(exc):
            raise
        return {"id": "alerts", "status": "not_measured", "level": "info",
                "what_would_record": "the one alert service's log (alert_events); it does not exist on this machine"}
    fired_at: dict[str, datetime] = {}
    firings: Counter = Counter()
    named: dict[tuple, tuple] = {}   # setup -> (symbol, contract) as its example says it
    withdrawn: list[dict[str, Any]] = []
    for aid, at, action, reason, kind, symbol, title, contract, subject in rows:
        when = _parse(at)
        if action in NOTIFY:
            setup = (str(kind), str(contract or subject))
            firings[setup] += 1
            named.setdefault(setup, (str(symbol), contract))
            if when:
                fired_at[aid] = when
        elif action in ENDED and aid in fired_at and when:
            start = fired_at.pop(aid)
            why = str(reason or "")
            if action == "RESOLVED" and why.upper().startswith(NOT_WITHDRAWN):
                continue
            if why.upper().startswith(ENDS_WHEN_TOLD):   # T-3809: a notice that ends when it is told is not withdrawn
                continue
            seconds = (when - start).total_seconds()
            if seconds <= within_s:
                withdrawn.append({"kind": kind, "symbol": symbol, "title": title, "seconds": round(seconds, 1),
                                  "reason": why[:120] or action.lower(), "at": at})
    repeats = sorted(({"kind": setup[0], "symbol": named[setup][0], "firings": n,
                       **({"contract": named[setup][1]} if named[setup][1] else {})}
                      for setup, n in firings.items() if n > 1),
                     key=lambda r: (-r["firings"], r["symbol"], str(r.get("contract") or "")))
    total = sum(firings.values())
    # T-3809: why the withdrawn ones ended, by kind and reason (the page said only "29 of 309")
    by_reason = Counter((str(w["kind"]), str(w["reason"]).split(" (")[0]) for w in withdrawn)
    return {"id": "alerts", "status": "measured", "level": "info", "within_seconds": within_s,
            "firings": total, "withdrawn": len(withdrawn), "withdrawn_examples": withdrawn[:5],
            "withdrawn_by_reason": [{"kind": k, "reason": r, "count": n} for (k, r), n in by_reason.most_common(6)],
            "repeat_firings": sum(r["firings"] - 1 for r in repeats), "repeat_setups": len(repeats),
            "repeat_examples": repeats[:5]}


# ── 3. capture completeness ─────────────────────────────────────────────────────────────────────────────────────
def session_minutes(day: date, now: datetime, schedule) -> tuple[int | None, str]:
    """Minutes of ``day``'s F&O continuous session up to ``now`` (None + why when the day is not a verified session)."""
    import shared.session
    state = schedule.day_state(day)
    if state != shared.session.OPEN:
        return None, {"WEEKEND": "weekend", "HOLIDAY": "market holiday"}.get(state, "calendar not verified")
    window = schedule.window(day, "FO")
    if not window:
        return None, "no session times for this day"
    start, end = schedule.at(day, window[0]), schedule.at(day, window[1])
    upto = min(now, end)
    return max(0, int((upto - start).total_seconds() // 60)), "session"


def _gap_runs(gaps: list[dict]) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    for gap in gaps:
        at = _parse(gap.get("timestamp"))
        reason = str(gap.get("reason") or "not recorded")
        if runs and at and runs[-1]["reason"] == reason and runs[-1]["_last"] and at - runs[-1]["_last"] == timedelta(minutes=1):
            runs[-1].update(to=gap.get("time"), minutes=runs[-1]["minutes"] + 1, _last=at)
        else:
            runs.append({"from": gap.get("time"), "to": gap.get("time"), "minutes": 1, "reason": reason, "_last": at})
    return [{k: v for k, v in r.items() if k != "_last"} for r in runs]


def engine_minutes(engine: tuple[dict | None, str | None] | None, day: date, now: datetime, schedule) -> dict[str, Any]:
    """T-2457 part 2: the collector's per-minute ticks and closed 1-minute bars (its day spool) over the F&O continuous
    session minutes of ``day`` so far: how many minutes had a tick, how many a bar, and the first quiet runs."""
    import shared.session
    from ideas.clock import IST
    if engine is None:
        return {"status": "not_measured", "what_would_record": "the collector's per-minute counts (GET /capture/minutes)"}
    body, error = engine
    if body is None:
        return {"status": "error", "why": f"the collector did not answer ({error or 'no reply'})"}
    window = schedule.window(day, "FO") if schedule.day_state(day) == shared.session.OPEN else None
    if not window:
        return {"status": "no_session"}
    start, end = schedule.at(day, window[0]), schedule.at(day, window[1])
    counts = body.get("minutes") or {}
    keys, cursor = [], start.astimezone(IST)
    while cursor < min(now, end).astimezone(IST):
        keys.append(f"{cursor:%H:%M}")
        cursor += timedelta(minutes=1)
    if not keys:
        return {"status": "measured", "expected_minutes": 0, "tick_minutes": 0, "bar_minutes": 0, "quiet": []}
    if not counts:
        return {"status": "not_kept", "expected_minutes": len(keys),
                "why": "the collector kept no per-minute counts for this day (a collector without T-2457, or no capture)"}
    row = lambda k: counts.get(k) or {}   # noqa: E731
    quiet: list[dict[str, Any]] = []
    for key in keys:
        if row(key).get("ticks"):
            continue
        if quiet and quiet[-1]["_next"] == key:
            quiet[-1].update(to=key, minutes=quiet[-1]["minutes"] + 1)
        else:
            quiet.append({"from": key, "to": key, "minutes": 1})
        quiet[-1]["_next"] = (datetime.strptime(key, "%H:%M") + timedelta(minutes=1)).strftime("%H:%M")
    return {"status": "measured", "expected_minutes": len(keys),
            "tick_minutes": sum(1 for k in keys if row(k).get("ticks")),
            "bar_minutes": sum(1 for k in keys if row(k).get("bars")),
            "ticks": sum(int(row(k).get("ticks") or 0) for k in keys),
            "bars": sum(int(row(k).get("bars") or 0) for k in keys),
            "quiet": [{k: v for k, v in q.items() if k != "_next"} for q in quiet[:5]], "quiet_runs": len(quiet)}


def engine_resting(engine: dict[str, Any], day: date, now: datetime, schedule, state_dir: Path | None,
                   datasets: list[dict] | None, expected: int | None) -> dict[str, Any]:
    """T-3018: a collector that did not answer while it may rest (off-market, ops_board.collector_resting, time only
    through shared.session) is ``resting`` (information) with what the session captured; in session it stays an error."""
    if engine.get("status") != "error":
        return engine
    from ideas import ops_board
    import shared.session
    words = ops_board.collector_resting(now, state_dir=state_dir, schedule=schedule)
    if words is None:
        return engine
    which = "last session" if shared.session.session_of(now, schedule) == day else f"the session of {day.isoformat()}"
    low = min((d["minutes"] for d in datasets or []), default=None)
    captured = f"; {which} captured {low} of {expected} minutes" if low is not None and expected else ""
    return {"status": "resting", "level": "info", "why": f"{words}{captured}", "answer": engine.get("why")}


def capture(status: dict | None, error: str | None, day: date, now: datetime, schedule,
            engine: tuple[dict | None, str | None] | None = None, state_dir: Path | None = None) -> dict[str, Any]:
    expected, why = session_minutes(day, now, schedule)
    line = engine_minutes(engine, day, now, schedule)
    base = {"id": "capture", "engine": line}
    if expected is None:
        return {**base, "engine": engine_resting(line, day, now, schedule, state_dir, None, None),
                "status": "no_session", "level": "info", "why": why}
    if status is None:
        return {**base, "engine": engine_resting(line, day, now, schedule, state_dir, None, None),
                "status": "error", "level": "watch", "why": f"market-data did not answer ({error or 'no reply'})"}
    symbols = status.get("symbols") or {}
    datasets = []
    for sym in sorted(symbols):
        minutes = (symbols[sym] or {}).get("minutes")
        if isinstance(minutes, int):
            datasets.append({"name": f"{sym} option chain", "minutes": minutes})
    if isinstance(status.get("index_minutes"), int):
        datasets.append({"name": "Index prices", "minutes": status["index_minutes"]})
    base["engine"] = engine_resting(line, day, now, schedule, state_dir, datasets, expected)
    if not datasets and symbols:
        return {**base, "status": "not_measured", "level": "info",
                "what_would_record": "market-data's snapshot status with per-minute counts (deploy market-data with T-2443)"}
    for d in datasets:
        d["expected"] = expected
        d["share"] = round(min(1.0, d["minutes"] / expected), 4) if expected else None
    runs = _gap_runs(list(status.get("gaps") or []))
    return {**base, "status": "measured", "level": "watch" if runs else "info", "expected_minutes": expected,
            "datasets": datasets, "gap_minutes": sum(r["minutes"] for r in runs), "gaps": runs}


# ── 4. deploys ──────────────────────────────────────────────────────────────────────────────────────────────────
def _started_iso(value: Any) -> str | None:
    """Docker's start time (nanoseconds, 'Z') as an ISO UTC time with microseconds, or None."""
    moment = _parse(re.sub(r"(\.\d{6})\d+", r"\1", str(value or "")))
    return moment.astimezone(timezone.utc).isoformat() if moment else None


DEPLOYS_FILE = "deploys.json"     # deploy/docker/watchdog.py deploys_step (T-3809)
DEPLOY_TARGET_SERVICE = {"web": "client"}   # a deploy target's name -> the request telemetry's service name here
DEPLOY_MATCH_BEFORE = 300.0    # a deploy finished at most this long BEFORE the restart was seen (the probe interval)
DEPLOY_MATCH_AFTER = 1800.0    # ...or up to this long after it (a deploy's smoke and checks run after the recreate)


def deploy_counts(state_dir: Path | None, lo: datetime, hi: datetime) -> dict[str, Any] | None:
    """T-3809: the day's deploys from the watchdog's copy of the deploy record: whole-app deploys and rollbacks, and
    the restarts each service had from a deploy (whole app or its own hotfix). None when the copy is not there."""
    if state_dir is None:
        return None
    try:
        body = json.loads((state_dir / DEPLOYS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(body, dict) or not isinstance(body.get("rows"), list):
        raise ValueError("the deploy record copy is not the watchdog's shape")
    stack, rollbacks, lanes = 0, 0, Counter()
    per_service: Counter = Counter()
    times: dict[str, list[str]] = defaultdict(list)   # target ('all' or a service) -> when each deploy finished
    for row in body["rows"]:
        if not isinstance(row, dict):
            continue
        at = _parse(row.get("at"))
        if at is None or not (lo <= at < hi) or not row.get("reached"):
            continue
        target = str(row.get("target") or "")
        lanes[str(row.get("lane") or "deploy")] += 1
        times["all" if target == "all" else DEPLOY_TARGET_SERVICE.get(target, target)].append(at.isoformat())
        if target == "all":
            stack += 1
            rollbacks += 1 if row.get("rollback") else 0
        else:
            per_service[DEPLOY_TARGET_SERVICE.get(target, target)] += 1
    return {"stack": stack, "rollbacks": rollbacks, "service_deploys": dict(per_service), "lanes": dict(lanes),
            "times": dict(times)}


def split_restarts(restart: dict[str, Any], counts: dict[str, Any] | None) -> dict[str, Any]:
    """T-3809: each service's restarts that day told apart: from a deploy (a whole-app deploy restarts every service,
    a hotfix its own) and the rest, unplanned. Unknown (None) without the deploy record."""
    if counts is None or restart.get("status") != "measured":
        return restart
    services = []
    for s in restart.get("services") or []:
        # review 17 Nov: a restart counts as a deploy's only when a deploy of the whole app or of this service finished
        # within DEPLOY_MATCH of it (a whole-app deploy does not recreate an unchanged service; its crash stays unplanned)
        deploys_at = [_parse(x) for x in (counts.get("times") or {}).get("all", []) + (counts.get("times") or {}).get(s.get("service"), [])]
        deploys_at = [d for d in deploys_at if d is not None]
        at = [_parse(x) for x in s.get("restarts_at") or []]
        if at and all(a is not None for a in at):
            planned = sum(1 for a in at if any(-DEPLOY_MATCH_BEFORE <= (d - a).total_seconds() <= DEPLOY_MATCH_AFTER for d in deploys_at))
        else:   # no restart times (an older answer): the count rule
            planned = min(int(s.get("restarts") or 0), counts["stack"] + counts["service_deploys"].get(s.get("service"), 0))
        services.append({**s, "deploys": planned, "unplanned": max(0, int(s.get("restarts") or 0) - planned)})
    return {**restart, "services": services, "unplanned": sum(s["unplanned"] for s in services)}


def deploys(state_dir: Path | None, stack_restarts: int | None,
            counts: dict[str, Any] | None = None) -> dict[str, Any]:
    last = None
    if state_dir is not None:
        try:
            line = (state_dir / "last-deploy").read_text(encoding="utf-8-sig").strip().splitlines()[0]
            m = re.match(r"^([a-z-]+)\s+([0-9a-f]{7,40})\b", line)
            if m:
                at = datetime.fromtimestamp((state_dir / "last-deploy").stat().st_mtime, timezone.utc)
                last = {"kind": m.group(1), "sha": m.group(2)[:9], "at": at.isoformat()}
        except (OSError, IndexError):
            last = None
    if counts is not None:
        # T-3809: the app restarts that were not a whole-app deploy or rollback are unplanned (a crash, Docker, the PC)
        unplanned = max(0, int(stack_restarts or 0) - counts["stack"]) if stack_restarts is not None else None
        return {"id": "deploys", "status": "measured", "level": "watch" if unplanned else "info", "record": DEPLOY_RECORD,
                "stack_restarts": stack_restarts, "stack_deploys": counts["stack"], "rollbacks": counts["rollbacks"],
                "service_deploys": counts["service_deploys"], "lanes": counts["lanes"],
                "unplanned_stack_restarts": unplanned, "last_deploy": last}
    return {"id": "deploys", "status": "not_available", "level": "info", "record": DEPLOY_RECORD,
            "what_would_record": "the deploy record copied (or mounted read-only) into the watchdog folder the "
                                 "decisions service already reads",
            "stack_restarts": stack_restarts, "last_deploy": last}


# ── 6. memory per service (T-2603) ──────────────────────────────────────────────────────────────────────────────
MEMORY_WARM_UP_S = 3600.0            # T-3071, UNCALIBRATED: the opening burst and a start fill caches; not a leak
MEMORY_FILE = "memory.jsonl"        # deploy/docker/watchdog.py MEMORY_SERIES_FILE, in the read-only watchdog folder


def _memory_limits(state_dir: Path) -> dict[str, float] | None:
    """The watchdog's warn limits (status.json memory_series_limits, from ops.conf MEMORY_SERIES_*; UNCALIBRATED)."""
    try:
        raw = json.loads((state_dir / "status.json").read_text(encoding="utf-8")).get("memory_series_limits") or {}
        return {"warn_pct": float(raw["warn_pct"]), "growth_mb_per_hour": float(raw["growth_mb_per_hour"])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _warmed_at(first: datetime) -> datetime:
    """T-3071: from when a container's memory says something about growth: an hour after its first sample and, when it
    started before or in a session, an hour after that session opened (the collector read 65 MB/h only on its warm-up)."""
    import shared.session
    from ideas.clock import IST
    warm = timedelta(seconds=MEMORY_WARM_UP_S)
    day = first.astimezone(IST).date()
    if shared.session.load().day_state(day) != shared.session.OPEN:
        return first + warm
    open_at, close_at = shared.session.fetch_start(day), shared.session.fetch_end(day)
    return open_at + warm if first < close_at and first < open_at + warm else first + warm


def memory(state_dir: Path | None, day: date, now: datetime) -> dict[str, Any]:
    """Per service from the host watchdog's hourly samples: now (the day's last sample), the day's high, the day's first
    sample, the growth of the running container since its warm-up (``_warmed_at``) and per hour over at least an hour, and
    the container limit. ``watch`` above warn_pct of the limit or above growth_mb_per_hour (when the limits are known)."""
    base = {"id": "memory", "source": "host watchdog docker stats, hourly and at each container start"}
    if state_dir is None:
        return {**base, "status": "not_available", "level": "info",
                "what_would_record": "the watchdog folder mounted read-only (MARKETMIND_STATE_DIR)"}
    try:
        lines = (state_dir / MEMORY_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return {**base, "status": "not_measured", "level": "info",
                "what_would_record": "the host watchdog's memory series (deploy/docker/watchdog.py, T-2603)"}
    lo, hi = day_bounds(day)
    hi = min(hi, now) if now > lo else hi
    rows: dict[str, list[dict]] = defaultdict(list)
    for line in lines:
        try:
            row = json.loads(line)
            at = _parse(row["at"])
            used, limit = float(row["used_mb"]), float(row["limit_mb"])
        except (ValueError, KeyError, TypeError):
            continue
        if at is None or at >= hi or not row.get("service"):
            continue
        rows[str(row["service"])].append({"at": at, "used": used, "limit": limit, "started_at": row.get("started_at") or ""})
    limits = _memory_limits(state_dir)
    services = []
    for svc in sorted(rows):
        series = sorted(rows[svc], key=lambda r: r["at"])
        today = [r for r in series if r["at"] >= lo]
        if not today:
            continue
        last = today[-1]
        own = [r for r in series if r["started_at"] == last["started_at"]]
        warmed_at = _warmed_at(own[0]["at"])
        settled = next((r for r in own if r["at"] >= warmed_at), None)
        start = settled or own[0]
        grown = round(last["used"] - start["used"], 1)
        hours = (last["at"] - start["at"]).total_seconds() / 3600
        per_hour = round(grown / hours, 1) if settled and hours >= 1 else None
        share = last["used"] / last["limit"] if last["limit"] else None
        why = []
        if limits and share is not None and share * 100 > limits["warn_pct"]:
            why.append("above_limit_share")
        if limits and per_hour is not None and per_hour > limits["growth_mb_per_hour"]:
            why.append("growing")
        services.append({"service": svc, "now_mb": last["used"], "limit_mb": last["limit"],
                         "share": round(share, 4) if share is not None else None, "at": last["at"].isoformat(),
                         "high_mb": max(r["used"] for r in today), "day_start_mb": today[0]["used"],
                         "day_start_at": today[0]["at"].isoformat(), "since_start_mb": grown,
                         "since_at": start["at"].isoformat(), "per_hour_mb": per_hour, "samples": len(today),
                         # T-3809: when this container started (docker's own start time in the sample), for "Since"
                         "started_at": _started_iso(last["started_at"]),
                         "level": "watch" if why else "info", "why": why})
    if not services:
        return {**base, "status": "not_measured", "level": "info", "limits": limits,
                "what_would_record": "a memory sample of this day (the watchdog samples hourly while the stack runs)"}
    return {**base, "status": "measured", "level": "watch" if any(s["why"] for s in services) else "info",
            "limits": limits, "limits_status": "UNCALIBRATED", "services": services}


# ── 5. first reads after a restart ──────────────────────────────────────────────────────────────────────────────
def _pct(values: list[float], q: float, weights: list[float] | None = None) -> float | None:
    from shared.observability.percentile import nearest_rank
    v = nearest_rank(values, q, weights)
    return round(v, 1) if v is not None else None


def http_rows(conn: sqlite3.Connection, lo: datetime, hi: datetime) -> list[tuple[str, str, float, float]]:
    """(timestamp, service, ms, weight) of the services' timed GET/HEAD answers in [lo, hi): no stream, no
    expected-unavailable answer, no /health probe, no start-up warm read (T-2985: the same rows page_timing.api_rows_since
    judges). T-3019: weight = the requests the row stands for; every slow read is kept but a fast one only at the sampling
    rate, so unweighted the slow tail read as p95 (market-data 6 Nov: 1239 ms against 272 ms over all its reads)."""
    from ideas.ops_board_history import _stamp
    from shared.observability.client import STARTUP_WARM_CALLER
    from shared.observability.ops_minutes import request_weight
    from shared.observability.packed_read import packed_rows
    sql = ("SELECT timestamp, service, json_extract(payload,'$.data.duration_ms'), "
           "COALESCE(json_extract(payload,'$.data.route'), json_extract(payload,'$.data.path')), "
           "json_extract(payload,'$.data.sampled'), json_extract(payload,'$.data.caller') "
           "FROM operational_events{idx} WHERE event='http_request' AND timestamp >= ? AND timestamp < ? "
           "AND service != 'CLIENT' AND json_extract(payload,'$.data.method') IN ('GET','HEAD') "
           "AND COALESCE(json_extract(payload,'$.data.streaming'),0) IN (0,'false') "
           "AND json_extract(payload,'$.data.unavailable') IS NULL "
           "AND COALESCE(json_extract(payload,'$.data.caller'),'') != ? ORDER BY timestamp DESC LIMIT ?")
    args = (_stamp(lo), _stamp(hi), STARTUP_WARM_CALLER, MAX_HTTP_ROWS)
    try:
        raw = packed_rows(conn, sql.format(idx=" INDEXED BY operational_event_time"), args, 6)   # T-4303: one step
    except sqlite3.OperationalError as exc:
        if "no such index" not in str(exc):
            raise
        raw = packed_rows(conn, sql.format(idx=""), args, 6)
    return [(str(ts), str(svc), float(ms), request_weight(sampled), caller) for ts, svc, ms, path, sampled, caller in raw
            if isinstance(ms, (int, float)) and not str(path or "").startswith("/health")]


def _user_facing(caller: str | None) -> bool:
    """T-3025: a read a person waits for: the browser, the web server (or its tagged reads ``server-*``, ``desk-*``), or a
    row that names no caller. Everything else is a service's own or a batch's read (shared.observability.caller_class)."""
    name = str(caller or "")
    return name in ("", "browser", "web-server") or name.startswith(("server-", "desk-"))


def _read_times(rows: list[tuple[float, float]]) -> dict[str, Any]:
    values, weights = [r[0] for r in rows], [r[1] for r in rows]
    return {"reads": len(values), "p50_ms": _pct(values, 0.5, weights), "p95_ms": _pct(values, 0.95, weights)}


def _session_span(lo: datetime) -> tuple[datetime, datetime] | None:
    """The trading span of the IST day ``lo`` opens, or None on a day with no session."""
    import shared.session
    from ideas.clock import IST
    day = lo.astimezone(IST).date()
    if shared.session.load().day_state(day) != shared.session.OPEN:
        return None
    return shared.session.fetch_start(day), shared.session.fetch_end(day)


def restart_latency(conn: sqlite3.Connection, lo: datetime, hi: datetime, budgets: dict[str, float],
                    after_s: float = AFTER_RESTART_S) -> tuple[dict[str, Any], int]:
    """(the measure, how many whole-stack restart events the day had)."""
    from ideas import ops_board_history
    _names, events = ops_board_history.restart_events(conn, lo - timedelta(minutes=10), hi)
    events = [e for e in events if e["at"] is not None and lo <= e["at"] < hi]
    stack_events = 0
    last_stack: datetime | None = None
    windows: dict[str, list[tuple[datetime, datetime]]] = defaultdict(list)
    for e in events:
        if e["stack"] and (last_stack is None or (e["at"] - last_stack).total_seconds() > ops_board_history.STACK_RESTART_WINDOW_S):
            stack_events += 1
        if e["stack"]:
            last_stack = e["at"]
        start = e["previous_at"] if e["previous_at"] and (e["at"] - e["previous_at"]).total_seconds() <= 180 \
            else e["at"] - timedelta(seconds=60)
        for name in e["services"]:
            windows[PROBE_TO_SERVICE.get(name, name)].append((start, start + timedelta(seconds=after_s)))
    if not events:
        return {"id": "restart_latency", "status": "measured", "level": "info", "restarts": 0, "services": [],
                "after_seconds": after_s}, 0
    rows = http_rows(conn, lo, hi)
    after: dict[str, list[tuple[datetime, float, float]]] = defaultdict(list)
    steady: dict[str, dict[str, list[tuple[float, float]]]] = defaultdict(lambda: defaultdict(list))
    span = _session_span(lo)
    for ts, svc, ms, weight, caller in rows:
        at = _parse(ts)
        if at is None:
            continue
        if any(a <= at < b for a, b in windows.get(svc, ())):
            after[svc].append((at, ms, weight))
        else:
            # T-3025: the whole IST day hid what a trader waits for: the total stays, with its splits beside it
            groups = steady[svc]
            groups["all"].append((ms, weight))
            groups["session" if span and span[0] <= at < span[1] else "off_session"].append((ms, weight))
            groups["user_facing" if _user_facing(caller) else "batch"].append((ms, weight))
    out = []
    for svc in sorted(windows):
        first = sorted(after.get(svc, []))
        values, weights = [r[1] for r in first], [r[2] for r in first]
        calm = steady.get(svc, {})
        budget = budgets.get(svc)
        p95 = _pct(values, 0.95, weights)
        over = bool(budget and p95 is not None and len(values) >= MIN_READS and p95 > budget)
        out.append({"service": service_name(svc), "restarts": len(windows[svc]),
                    # review 17 Nov: each restart's time, so a deploy can be matched to it (split_restarts)
                    "restarts_at": [(a + timedelta(seconds=60)).isoformat() for a, _b in windows[svc]],
                    "after": {"reads": len(values), "p50_ms": _pct(values, 0.5, weights), "p95_ms": p95,
                              "first_ms": round(first[0][1], 1) if first else None},
                    "steady": {**_read_times(calm.get("all", [])),
                               **{part: _read_times(calm.get(part, []))
                                  for part in ("session", "off_session", "user_facing", "batch")}},
                    "budget_ms": budget, "over_budget": over})
    return {"id": "restart_latency", "status": "measured", "level": "watch" if any(s["over_budget"] for s in out) else "info",
            # T-4164 (live 19 Nov: 'service restarts 4 · 5 unplanned'): the figure counts service restarts, the same unit
            # as each service's own count and the unplanned split (one probe event can restart several services)
            "restarts": sum(s["restarts"] for s in out), "after_seconds": after_s, "services": out,
            "budget_source": "core/config/ui/perf-budget.json apiP95Ms"}, stack_events


def api_budgets() -> dict[str, float]:
    """perf-budget.json ``apiP95Ms`` keyed by the telemetry service name (ORCHESTRATOR, INSIGHT_DATA, ...)."""
    from shared.observability.ops_minutes import BUDGET_SERVICES
    from shared.observability.page_timing import BUDGET_FILE
    try:
        p95 = json.loads(BUDGET_FILE.read_text(encoding="utf-8")).get("apiP95Ms") or {}
    except (OSError, ValueError):
        return {}
    return {svc: float(p95[name]) for svc, name in BUDGET_SERVICES.items() if isinstance(p95.get(name), (int, float))}


# ── the day ─────────────────────────────────────────────────────────────────────────────────────────────────────
def build(day: date, now: datetime, *, schedule, idea_connect: Callable, ops_connect: Callable,
          snapshot: tuple[dict | None, str | None], state_dir: Path | None, quote_limit_s: float | None,
          budgets: dict[str, float], engine: tuple[dict | None, str | None] | None = None) -> dict[str, Any]:
    """Every measure of ``day``; a part that cannot be read is that measure with the reason, never a failed answer."""
    key = day.isoformat()
    lo, hi = day_bounds(day)
    hi = min(hi, now) if now > lo else hi

    def guarded(measure_id: str, fn):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - one unreadable store is that measure's error, never the page's
            return {"id": measure_id, "status": "error", "level": "watch", "why": f"could not be read ({type(exc).__name__})"}

    def ideas(fn):
        with idea_connect() as conn:
            return fn(conn)

    fresh = guarded("freshness", lambda: ideas(lambda c: freshness(c, key, quote_limit_s))) if quote_limit_s is not None \
        else {"id": "freshness", "status": "error", "level": "watch",
              "why": "the quote age limit (ideas.yaml approval_quote.max_quote_age_seconds) is not configured"}
    alerts = guarded("alerts", lambda: ideas(lambda c: alert_quality(c, key)))
    stack: list[int | None] = [None]

    def latency():
        with ops_connect() as conn:
            conn.execute("PRAGMA temp_store = MEMORY")
            measure, stack[0] = restart_latency(conn, lo, hi, budgets)
            return measure

    restart = guarded("restart_latency", latency)
    cap = guarded("capture", lambda: capture(snapshot[0], snapshot[1], day, now, schedule, engine, state_dir))
    counted: list[dict[str, Any] | None] = [None]   # T-3809: None without the watchdog's copy of the deploy record

    def deploy_measure():
        # review S8: an unreadable or odd deploy record is the deploys measure's error, never the card's
        counted[0] = deploy_counts(state_dir, lo, hi)
        return deploys(state_dir, stack[0], counted[0])

    dep = guarded("deploys", deploy_measure)
    restart = guarded("restart_latency", lambda: split_restarts(restart, counted[0])) if counted[0] else restart
    mem = guarded("memory", lambda: memory(state_dir, day, now))   # T-2603
    return {"schema": SCHEMA, "day": key, "computed_at": now.astimezone(timezone.utc).isoformat(), "read_only": True,
            "measures": [fresh, alerts, cap, dep, restart, mem]}


def _state_dir() -> Path | None:
    value = os.environ.get("MARKETMIND_STATE_DIR")
    return Path(value) if value else None


async def _snapshot_status(base: str, day: str) -> tuple[dict | None, str | None]:
    from ideas.loopback_url import caller_headers, service_client, within

    async def call():
        async with service_client(SNAPSHOT_TIMEOUT_S, headers=caller_headers(CALLER)) as client:
            response = await client.get(f"{base}/api/snapshots/status", params={"date": day})
            return response.status_code, (response.json() if response.status_code == 200 else None)
    try:
        code, body = await within(call(), SNAPSHOT_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 - market-data down is the capture measure's "did not answer"
        return None, type(exc).__name__
    return (body, None) if isinstance(body, dict) else (None, f"HTTP {code}")


async def read_engine_minutes(day: str) -> tuple[dict | None, str | None]:
    """T-2457: the collector's GET /capture/minutes for ``day`` (SIGNAL_ENGINE_URL), bounded like the snapshot read.
    T-3520: while the collector rests for the night (shared.collector_state) nothing is asked: the engine line then reads
    "resting" (engine_resting), never "did not answer"."""
    from ideas import clock as clk
    from ideas.loopback_url import caller_headers, require_loopback, service_client, within
    from shared import collector_state
    if collector_state.resting(clk.now(), reader="ideas.reliability_day"):
        return None, "collector resting"
    base = require_loopback(os.environ.get("SIGNAL_ENGINE_URL"), "http://127.0.0.1:8005", "SIGNAL_ENGINE_URL")

    async def call():
        async with service_client(SNAPSHOT_TIMEOUT_S, headers=caller_headers(CALLER)) as client:
            response = await client.get(f"{base}/capture/minutes", params={"date": day})
            return response.status_code, (response.json() if response.status_code == 200 else None)
    try:
        code, body = await within(call(), SNAPSHOT_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 - the collector down is the engine line's "did not answer"
        return None, type(exc).__name__
    return (body, None) if isinstance(body, dict) else (None, f"HTTP {code}")


def default_day(now: datetime, schedule) -> date:
    """The session ``now`` belongs to (shared.session.session_of); on an unverified calendar the IST date (the
    capture measure then says the calendar is not verified)."""
    import shared.session
    return shared.session.session_of(now, schedule) or _ist(now).date()


class ReliabilityView:
    """Per day: an ops_board._Timed read (single flight, served stale-while-revalidate), at most MAX_CACHED_DAYS."""

    def __init__(self, *, idea_connect: Callable, ops_connect: Callable, insight_url: str,
                 snapshot: Callable[[str, str], Awaitable[tuple[dict | None, str | None]]] = _snapshot_status,
                 engine: Callable[[str], Awaitable[tuple[dict | None, str | None]]] | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                 monotonic: Callable[[], float] = time.monotonic, ttl: float = TTL_SECONDS,
                 schedule_load: Callable | None = None, state_dir: Callable[[], Path | None] = _state_dir,
                 quote_limit: Callable[[], float] | None = None, budgets: Callable[[], dict] = api_budgets):
        import shared.session
        self.idea_connect, self.ops_connect, self.insight_url = idea_connect, ops_connect, insight_url
        self._snapshot, self._now, self._monotonic, self.ttl = snapshot, now, monotonic, ttl
        self._engine = engine   # T-2457: the collector's per-minute counts (None: not read)
        self._schedule = schedule_load or shared.session.load
        self._state_dir, self._budgets = state_dir, budgets
        if quote_limit is None:
            from shared.contracts.ideas_params import quote_max_age_seconds
            quote_limit = quote_max_age_seconds
        self._quote_limit = quote_limit
        self._days: dict[str, Any] = {}

    def _timed(self, day: date):
        import asyncio
        from ideas.ops_board import _Timed
        key = day.isoformat()
        if key not in self._days:
            while len(self._days) >= MAX_CACHED_DAYS:
                self._days.pop(next(iter(self._days)))

            async def compute() -> dict:
                snap = await self._snapshot(self.insight_url, key)
                eng = await self._engine(key) if self._engine is not None else None
                now, schedule = self._now(), self._schedule()
                try:
                    limit = self._quote_limit()
                except ValueError:   # T-2500: QuoteAgeNotConfigured: the freshness measure says so, the rest still reads
                    limit = None
                return await asyncio.to_thread(build, day, now, schedule=schedule, idea_connect=self.idea_connect,
                                               ops_connect=self.ops_connect, snapshot=snap, state_dir=self._state_dir(),
                                               quote_limit_s=limit, budgets=self._budgets(), engine=eng)
            self._days[key] = _Timed(compute, self.ttl, self._monotonic)
        return self._days[key]

    async def get(self, day: str | None = None) -> dict:
        if day:
            try:
                wanted = date.fromisoformat(day)
            except ValueError as exc:
                raise HTTPException(422, "day must be YYYY-MM-DD") from exc
        else:
            wanted = default_day(self._now(), self._schedule())
        timed = self._timed(wanted)
        view = await timed.get()
        held = timed._cached
        age = round(self._monotonic() - held[0], 1) if held and held[1] is view else 0.0
        return {**view, "cache_age_seconds": age, "refreshing": timed.refreshing}


def build_router(view: ReliabilityView) -> APIRouter:
    router = APIRouter()

    @router.get("/api/ideas/operations/reliability")
    async def get_reliability(day: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")) -> dict[str, Any]:
        """T-2443: the day's reliability numbers (freshness at decision time, alert quality, capture, deploys, first
        reads after a restart), from recorded data only. Read-only."""
        return await view.get(day)

    router.reliability_view = view
    return router
