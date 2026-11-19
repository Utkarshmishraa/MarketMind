#!/usr/bin/env python3
"""Late-login readiness check (owner 20 Nov 2026: "tomorrow I will log in to Kite at 15:00; the system must be able to
download all the required details when I log in").

Run it on the Windows HOST a minute or two AFTER the Kite login (both accounts), on any trading day that began without a
login. One plain line per item, `PASS` / `WAIT` / `FAIL`, and what to do:

    PASS  done and proven now
    WAIT  not done yet and expected to be: it happens by itself later (the line says when)
    FAIL  something that should be done by now is not: the line says what to look at

Read-only, like scripts/go_no_go.py: GET requests through the web app's front door (production's url in
deploy/docker/environments.json, or MARKETMIND_WEB_ORIGIN), no write, no Kite call of its own (the one chart read it makes
is the page's own GET, answered by the broker from its cache or the one Kite history read the Charts page would make), no
credential. It never logs in, restarts, starts or changes anything.

    .\\.venv-win\\Scripts\\python.exe scripts\\late_login_check.py [--wait 12] [--base http://127.0.0.1:4000]

Exit 0 = no FAIL (WAIT lines are normal until 16:00), 1 = at least one FAIL, 2 = the web app does not answer at all.
Command list: docs/COMMANDS.md (the Kite login block).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, time as clock_time, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PASS, WAIT, FAIL = "PASS", "WAIT", "FAIL"
IST = timezone(timedelta(hours=5, minutes=30), "IST")   # no daylight saving; no tzdata needed on the host
_PROD = json.loads((ROOT / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))["environments"]["prod"]
WEB = os.environ.get("MARKETMIND_WEB_ORIGIN", _PROD["url"]).rstrip("/")
LOGIN_PAGE = "/system#kite"
# Kite tokens end at 06:00 IST the next day (https://kite.trade/docs/connect/v3/user/, retrieved 24 Oct 2026): a login from
# before today's 06:00 is not today's
TOKEN_RESET = clock_time(6, 0)
LOGIN_WAKE_NOTE = "the jobs loop starts nothing between 08:45 and the 16:00 chain (the day hold)"
CHAIN_AFTER_CLOSE_MINUTES = 30      # config/batches.yaml loop.batch_slots_ist "CM_NONCAS.close+30m"
FORMING_TAIL_MINUTES = 2            # the newest minutes of a chart read may still be forming at Kite
SYMBOLS_READ = ("NIFTY", "RELIANCE")


@dataclass
class Item:
    status: str
    name: str
    line: str
    action: str = ""

    def text(self) -> str:
        tail = f"  -> {self.action}" if self.action and self.status != PASS else ""
        return f"{self.status:<4}  {self.name}: {self.line}{tail}"


class Env:
    """Everything the check reads from the world (a test replaces it)."""

    def http(self, path: str, timeout: float = 20.0):
        """(status, parsed JSON or None) of one GET through the front door; (None, None) = no answer."""
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{WEB}{path}", method="GET"), timeout=timeout) as resp:
                raw = resp.read()
                try:
                    return resp.status, json.loads(raw)
                except ValueError:
                    return resp.status, None
        except urllib.error.HTTPError as exc:
            return exc.code, None
        except (urllib.error.URLError, OSError, TimeoutError):
            return None, None

    def logs(self, container: str, since: str = "10m") -> list[str]:
        """The last lines a container wrote (`docker logs --since`, read only; the services log plain words there)."""
        try:
            out = subprocess.run(["docker", "logs", "--since", since, container], capture_output=True, text=True,
                                 encoding="utf-8", errors="replace", timeout=30,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return []
        return [ln.strip() for ln in (out.stdout + out.stderr).splitlines() if ln.strip()]

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def _get(d, *path, default=None):
    for key in path:
        if not isinstance(d, dict):
            return default
        d = d.get(key)
    return default if d is None else d


def _when(text) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=IST)


def _hhmm(moment: datetime) -> str:
    return moment.astimezone(IST).strftime("%H:%M")


def _spans(minutes: list[str], shown: int = 4) -> str:
    """'09:15-11:02, 12:30' from sorted HH:MM minutes."""
    at = lambda m: int(m[:2]) * 60 + int(m[3:5])   # noqa: E731
    runs: list[list[str]] = []
    for minute in minutes:
        if runs and at(minute) == at(runs[-1][-1]) + 1:
            runs[-1].append(minute)
        else:
            runs.append([minute])
    parts = [r[0] if len(r) == 1 else f"{r[0]}-{r[-1]}" for r in runs[:shown]]
    return ", ".join(parts) + (f" and {len(runs) - shown} more" if len(runs) > shown else "")


class Day:
    """What today is, from the app's own session read (/api/ideas/health session_schedule: the one session owner's answer)."""

    def __init__(self, now: datetime, schedule: dict | None):
        self.now = now.astimezone(IST)
        sched = schedule or {}
        self.verified = bool(sched) and sched.get("verified") is True and sched.get("state") == "OPEN" \
            and sched.get("date") == self.now.date().isoformat()

        def window(segment: str) -> tuple[clock_time, clock_time]:
            """The segment's continuous window as the session owner served it. No time of ours: an unreadable one makes the
            day unverified (nothing is judged on a guessed time)."""
            pair = _get(sched, "segments", segment, "continuous")
            try:
                return clock_time.fromisoformat(pair[0]), clock_time.fromisoformat(pair[1])
            except (TypeError, ValueError, IndexError):
                self.verified = False
                return clock_time.min, clock_time.min

        self.open, self.stock_close = window("CM_CAS")
        _, self.fo_close = window("FO")
        _, self.cm_close = window("CM_NONCAS")

    def at(self, t: clock_time) -> datetime:
        return datetime.combine(self.now.date(), t, tzinfo=IST)

    @property
    def in_session(self) -> bool:
        return self.verified and self.at(self.open) <= self.now < self.at(self.fo_close)

    @property
    def chain_start(self) -> datetime:
        return self.at(self.cm_close) + timedelta(minutes=CHAIN_AFTER_CLOSE_MINUTES)

    @property
    def token_day_start(self) -> datetime:
        """The newest 06:00 reset at or before now: a token from before it is yesterday's."""
        reset = self.at(TOKEN_RESET)
        return reset if self.now >= reset else reset - timedelta(days=1)


def check_tokens(env: Env, day: Day) -> list[Item]:
    status, body = env.http("/api/broker/kite/accounts", 10)
    rows = [r for r in (body or {}).get("accounts") or [] if isinstance(r, dict)] if status == 200 else []
    if not rows:
        return [Item(FAIL, "Kite login", f"the accounts read did not answer (HTTP {status or 'no answer'})",
                     "scripts\\mm.ps1 status; open the app, System > Kite")]
    items = []
    for row in rows:
        label = row.get("label") or row.get("account") or "account"
        name = f"Kite token {label}"
        since = _when(row.get("connectedSince"))
        if not row.get("connected") or row.get("tokenExpired"):
            items.append(Item(FAIL, name, "not logged in" if not row.get("connected") else "Kite rejected the token",
                              f"log in on {WEB}{LOGIN_PAGE} (the owner logs in; this check never does)"))
        elif since is not None and since.astimezone(IST) < day.token_day_start:
            items.append(Item(FAIL, name, f"the login is from {since.astimezone(IST):%d %b %H:%M}, before the 06:00 IST reset",
                              f"log in again on {WEB}{LOGIN_PAGE}"))
        elif row.get("tokenUnverified"):
            items.append(Item(WAIT, name, "token saved, Kite has not been asked yet",
                              "wait a minute (market-data checks it with one read), then run this again"))
        else:
            when = f"since {_hhmm(since)}" if since else "connected"
            items.append(Item(PASS, name, f"valid, {when}"))
    status, health = env.http("/api/ideas/health", 10)
    if status == 200 and isinstance(health, dict):
        if health.get("zerodha") == "connected":
            items.append(Item(PASS, "market-data token", str(health.get("insight_detail") or "Kite accepted it")))
        else:
            items.append(Item(FAIL if day.in_session else WAIT, "market-data token",
                              str(health.get("zerodha_detail") or health.get("zerodha") or "not accepted"),
                              f"log in on {WEB}{LOGIN_PAGE}; market-data picks a new token up on its next read"))
    return items


def _ticks_accepted(view) -> int | None:
    value = _get(view, "parts", "collection", "body", "ticks", "accepted")
    return int(value) if isinstance(value, (int, float)) else None


def check_collector(env: Env, day: Day, wait_s: float) -> list[Item]:
    items = []
    status, stream = env.http("/api/shell/stream", 10)
    if status != 200 or not isinstance(stream, dict):
        return [Item(FAIL, "Collector", f"its stream state did not answer (HTTP {status or 'no answer'})",
                     "scripts\\mm.ps1 status; the collector is never restarted by a check (docs/OPERATIONS.md)")]
    age = stream.get("lastTickAgeS")
    connected, ticking = bool(stream.get("connected")), int(stream.get("ticking") or 0)
    if not day.in_session:
        items.append(Item(WAIT, "Collector stream", f"market closed ({stream.get('state')}): idle by design"))
    elif connected and ticking > 0 and isinstance(age, (int, float)) and age < 30:
        items.append(Item(PASS, "Collector stream", f"connected, {ticking} symbols ticking, last tick {age:.0f} s ago"))
    elif connected:
        items.append(Item(WAIT, "Collector stream", f"connected, ticking {ticking}, last tick "
                          f"{'none yet' if age is None else f'{age:.0f} s ago'}", "run this again in a minute"))
    else:
        said = [ln for ln in env.logs("marketmind-prod-collector", "10m")
                if any(w in ln.lower() for w in ("kite", "session", "token", "connect"))]
        last = f"; its log: {said[-1][:140]}" if said else ""
        items.append(Item(FAIL, "Collector stream", f"not connected ({stream.get('state')}; {stream.get('engineReason') or 'no reason given'}){last}",
                          "its connect is retried every minute with the new token; if it stays so, System > Health, never restart it in session"))
    if day.in_session and connected:
        _, first = env.http("/api/ideas/view/system/health", 30)
        before = _ticks_accepted(first)
        env.sleep(wait_s)
        _, second = env.http("/api/ideas/view/system/health", 30)
        after = _ticks_accepted(second)
        if before is None or after is None:
            items.append(Item(WAIT, "Collector counters", "the tick counter is not readable yet", "run this again in a minute"))
        elif after > before:
            items.append(Item(PASS, "Collector counters", f"{after - before:,} ticks accepted in {wait_s:g} s"))
        else:
            items.append(Item(FAIL, "Collector counters", f"no tick accepted in {wait_s:g} s ({after:,} today)",
                              "System > Health > Market data stream"))
    return items


def _events(env: Env, name: str) -> list[dict]:
    status, body = env.http(f"/api/ideas/operations/events?event={name}&limit=50", 15)
    return [i for i in (body or {}).get("items") or [] if isinstance(i, dict)] if status == 200 else []


def check_rewarm(env: Env, day: Day, since: datetime | None) -> list[Item]:
    """The collector's R-095 re-warm after a late login, and what its refills left unfilled (events, today only)."""
    today_start = day.at(clock_time(0, 0)).astimezone(timezone.utc)
    mine = lambda e: (_when(e.get("timestamp")) or today_start) >= today_start   # noqa: E731
    rewarm = [e for e in _events(env, "rewarm_after_late_login") if mine(e)]
    refills = [e for e in _events(env, "gap_refilled") if mine(e)]
    invalid = [e for e in _events(env, "kite_session_invalid") if mine(e)]
    failed = sum(int(_get(e, "data", "fields", "failed", default=0) or 0) for e in refills
                 if since is None or (_when(e.get("timestamp")) or since) >= since)
    if rewarm:
        at = _when(rewarm[0].get("timestamp"))
        if failed:
            return [Item(WAIT, "Collector re-warm", f"ran at {_hhmm(at)}; {failed} symbol reads failed since the login and are asked "
                         "again by the collector (30 s, 1 min, 2 min, 5 min back-off)", "run this again in 5 minutes; FAIL if the number does not fall")]
        return [Item(PASS, "Collector re-warm", f"ran at {_hhmm(at)}: today's minutes were read from Kite for every symbol")]
    if since is not None and day.in_session and day.now - since.astimezone(IST) > timedelta(minutes=3):
        why = "; the stream saw the session refused" if invalid else ""
        return [Item(WAIT, "Collector re-warm", "no re-warm event today (it runs once if the collector started the session "
                     f"without a token; none is needed if the token was there){why}",
                     "if the collector started with no token it should have run within 10 s of the login: check System > Health")]
    return [Item(WAIT, "Collector re-warm", "not needed or not due yet")]


def check_bars(env: Env, day: Day) -> list[Item]:
    items = []
    if not day.in_session and not (day.verified and day.now >= day.at(day.fo_close)):
        return [Item(WAIT, "Today's bars", "market not open: nothing to compare")]
    for symbol in SYMBOLS_READ:
        status, body = env.http(f"/api/broker/zerodha/candles/history?symbol={symbol}&interval=minute&range=1D", 60)
        if status != 200 or not isinstance(body, dict):
            items.append(Item(FAIL, f"Today's bars {symbol}", f"the chart read failed (HTTP {status or 'no answer'})",
                              "System > Health; the broker needs the Kite login"))
            continue
        have = sorted({_hhmm(_when(c.get("date"))) for c in body.get("candles") or []
                       if (_when(c.get("date")) or day.now).astimezone(IST).date() == day.now.date()})
        stop = min(day.now - timedelta(minutes=FORMING_TAIL_MINUTES), day.at(day.stock_close) - timedelta(minutes=1))
        want, cursor = [], day.at(day.open)
        while cursor <= stop:
            want.append(cursor.strftime("%H:%M"))
            cursor += timedelta(minutes=1)
        missing = [m for m in want if m not in set(have)]
        if not have:
            items.append(Item(FAIL, f"Today's bars {symbol}", "no minute bar of today at all", "System > Health: market-data / broker"))
        elif missing:
            items.append(Item(FAIL, f"Today's bars {symbol}", f"{len(have)} of {len(want)} minutes; missing {_spans(missing)}",
                              "the collector fills them from Kite after the login; if they stay missing the 16:00 chain's capture_recover reads them"))
        else:
            items.append(Item(PASS, f"Today's bars {symbol}", f"all {len(want)} minutes from {want[0]} to {want[-1]} (chart read: Kite history + our store)"))
    return items


def check_ideas(env: Env, day: Day) -> list[Item]:
    status, health = env.http("/api/ideas/health", 10)
    if status != 200 or not isinstance(health, dict):
        return [Item(FAIL, "Ideas pass", f"ideas did not answer (HTTP {status or 'no answer'})", "scripts\\mm.ps1 status")]
    worker = _get(health, "workers", "ideas_worker") or {}
    nifty = health.get("nifty_context") or {}
    beat = worker.get("seconds_since_heartbeat")
    if worker.get("state") != "running" or (isinstance(beat, (int, float)) and beat > 120):
        return [Item(FAIL, "Ideas pass", f"the ideas worker is {worker.get('state') or 'not reported'}"
                     f"{'' if beat is None else f', last beat {beat:.0f} s ago'}", "System > Health")]
    if not day.in_session:
        return [Item(WAIT, "Ideas pass", "worker running; market closed, no pass expected")]
    if nifty.get("runs") and not nifty.get("last_error"):
        return [Item(PASS, "Ideas pass", f"running: NIFTY context {nifty.get('runs')} runs, last {nifty.get('last_run_at') or 'now'}")]
    if nifty.get("last_error"):
        return [Item(FAIL, "Ideas pass", f"NIFTY context error: {str(nifty.get('last_error'))[:120]}", "System > Health")]
    return [Item(WAIT, "Ideas pass", "worker running; the first NIFTY context read has not happened yet", "run this again in a minute")]


def check_trades(env: Env, day: Day, login_at: datetime | None) -> list[Item]:
    status, body = env.http("/api/trades/health/ready", 15)
    sync = _get(body, "personal_sync") if status == 200 else None
    if not isinstance(sync, dict):
        return [Item(FAIL, "Trades sync", f"the Tracker did not answer (HTTP {status or 'no answer'})", "scripts\\mm.ps1 status")]
    ok_at, state = _when(sync.get("last_ok_sync_at")), sync.get("last_sync_status")
    reads = sync.get("account_reads")
    detail = f" ({reads.get('reason')})" if isinstance(reads, dict) and reads.get("reason") else ""
    if ok_at is not None and (login_at is None or ok_at >= login_at):
        return [Item(PASS, "Trades sync", f"positions, orders, margins and charges read OK at {_hhmm(ok_at)}{detail}")]
    if state == "OK" and ok_at is not None:
        return [Item(WAIT, "Trades sync", f"last good read {_hhmm(ok_at)} is from before the login",
                     "the login asks the Tracker to read at once (debounced); run this again in a minute")]
    return [Item(FAIL if day.in_session else WAIT, "Trades sync", f"no good read yet (last status {state or 'none'}; "
             f"{str(sync.get('last_error') or 'no error given')[:100]})", "open Trades; the read repeats every few seconds in session")]


def check_jobs(env: Env, day: Day) -> list[Item]:
    status, body = env.http("/api/ideas/batch-health", 20)
    jobs = [j for j in (body or {}).get("jobs") or [] if isinstance(j, dict)] if status == 200 else []
    if not jobs:
        return [Item(FAIL, "Batch jobs", f"the job state did not answer (HTTP {status or 'no answer'})", "System > Jobs")]
    items = []
    today = day.now.date().isoformat()
    waiting = [j for j in jobs if j.get("failure_class") == "LOGIN_NEEDED" and j.get("status") in ("FAILED", "TIMEOUT")]
    held_by_day = day.verified and day.now < day.chain_start
    if not waiting:
        items.append(Item(PASS, "Jobs waiting for the login", "none"))
    else:
        names = ", ".join(sorted(f"{j.get('job')}@{j.get('session')}" for j in waiting)[:6])
        if held_by_day:
            items.append(Item(WAIT, "Jobs waiting for the login", f"{len(waiting)} wait ({names}); they run in the "
                              f"{_hhmm(day.chain_start)} chain: {LOGIN_WAKE_NOTE}"))
        else:
            stuck = [j for j in waiting if str(j.get("session")) >= today or j.get("retry_stopped")]
            items.append(Item(FAIL if stuck else WAIT, "Jobs waiting for the login", f"{len(waiting)} still wait ({names})",
                              "the loop runs them at the next pass after a verified login; System > Jobs shows each one's reason"))
    for name in ("capture_recover", "session_backfill", "backtest_fetch", "live_reconcile"):
        mine = [j for j in jobs if j.get("job") == name]
        record = next((j for j in mine if j.get("session") == today), None) or (mine[0] if mine else None)
        if record is None:
            items.append(Item(FAIL, f"Job {name}", "not in the job list", "System > Jobs"))
        elif record.get("session") == today and record.get("status") == "SUCCESS":
            items.append(Item(PASS, f"Job {name}", f"done for {today}"))
        elif held_by_day:
            items.append(Item(WAIT, f"Job {name}", f"due in the {_hhmm(day.chain_start)} chain for {today} "
                              f"(last: {record.get('status')} for {record.get('session')})"))
        else:
            status_now = record.get("status")
            level = FAIL if status_now in ("FAILED", "TIMEOUT") else WAIT
            items.append(Item(level, f"Job {name}", f"{status_now} for {record.get('session')}"
                              f"{'' if not record.get('retry_status') else '; ' + str(record.get('retry_status'))[:140]}",
                              "System > Jobs; it carries on at its next pass (the chain is one pass a day)"))
    return items


def check_readiness(env: Env) -> list[Item]:
    status, view = env.http("/api/ideas/view/system/readiness", 20)
    body = _get(view, "parts", "readiness", "body")
    stages = body.get("stages") if isinstance(body, dict) else None
    if status != 200 or not isinstance(stages, list):
        return [Item(FAIL, "Readiness stages", f"not readable (HTTP {status or 'no answer'})", "System > Health")]
    bad = [s for s in stages if s.get("ok") is not True]
    if not bad:
        return [Item(PASS, "Readiness stages", f"all {len(stages)} stages ready (instrument list, start-up reads, market)")]
    return [Item(FAIL if s.get("level") == "act" else WAIT, f"Readiness {s.get('title') or s.get('id')}",
                 str(s.get("words") or s.get("glance") or "not ready"), "System > Health") for s in bad]


def run_checks(env: Env, wait_s: float = 12.0) -> list[Item]:
    now = env.now()
    status, health = env.http("/api/ideas/health", 10)
    day = Day(now, _get(health, "session_schedule") if status == 200 else None)
    if not day.verified:
        return [Item(WAIT, "Day", "today is not a verified trading day (or the session read failed): nothing to check")]
    accounts_status, accounts = env.http("/api/broker/kite/accounts", 10)
    logins = [_when(r.get("connectedSince")) for r in (accounts or {}).get("accounts") or []
              if isinstance(r, dict) and r.get("connected")] if accounts_status == 200 else []
    login_at = max((m for m in logins if m), default=None)
    items = [Item(PASS, "Now", f"{day.now:%a %d %b %H:%M} IST; the session {'is open' if day.in_session else 'is not open'}; the "
                  f"after-close chain starts {_hhmm(day.chain_start)}")]
    items += check_tokens(env, day)
    items += check_collector(env, day, wait_s)
    items += check_rewarm(env, day, login_at)
    items += check_bars(env, day)
    items += check_ideas(env, day)
    items += check_trades(env, day, login_at)
    items += check_jobs(env, day)
    items += check_readiness(env)
    return items


def verdict(items: list[Item]) -> tuple[str, int]:
    fails = sum(1 for i in items if i.status == FAIL)
    waits = sum(1 for i in items if i.status == WAIT)
    if fails:
        return f"{fails} FAIL, {waits} WAIT: fix the FAIL lines (each says what to look at)", 1
    if waits:
        return f"no FAIL; {waits} WAIT line(s) happen by themselves (each says when)", 0
    return "all PASS", 0


def main(argv: list[str] | None = None, env: Env | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wait", type=float, default=12.0, help="seconds between the two tick-counter reads (default 12)")
    parser.add_argument("--base", default=None, help="the web origin (default: production's url in environments.json)")
    args = parser.parse_args(argv)
    global WEB
    if args.base:
        WEB = args.base.rstrip("/")
    env = env or Env()
    status, _ = env.http("/home", 10)
    if status != 200:
        print(f"FAIL  Web app ({WEB}): /home HTTP {status or 'no answer'}  -> scripts\\mm.ps1 status")
        return 2
    items = run_checks(env, args.wait)
    for item in items:
        print(item.text())
    line, code = verdict(items)
    print(f"-- {line}")
    return code


if __name__ == "__main__":
    sys.exit(main())
