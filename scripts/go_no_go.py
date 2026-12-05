#!/usr/bin/env python3
"""Morning go / no-go for the Docker stack (T-255, ported to Docker by T-1211): GO or NO-GO with reasons, before the
open, on the live machine.

Runs on the Windows HOST (scheduled by deploy/docker/Install-MorningCheck.ps1 at 08:30 IST, Monday-Friday), never in a
container. Everything it reads comes from two places only:

* Docker: the Compose project's containers (the watchdog's own `docker inspect` reader, deploy/docker/watchdog.py).
  Every tier-1 service must be running and healthy. T-1258: on a host with ai-mode always (deploy/docker/AiMode.ps1)
  ai is required too (it writes the news; an unloaded model is normal); on an on-demand host it is advisory and
  "AI off" is a normal state.
* The published web origin (production's url in deploy/docker/environments.json, or MARKETMIND_WEB_ORIGIN): each service through the web app's
  same-origin proxy (/api/<service>/...). No service port is probed directly.

Read-only: GET requests, `docker inspect`, `git rev-parse` / `git ls-remote`, free disk space. It never logs in to Kite,
restarts, starts or changes anything. Fail closed: a source that does not answer or answers something unreadable is a
FAIL, never a guessed PASS. Exit 0 = GO (or not a trading day), 1 = NO-GO, 2 = not armed (not the live machine).

The result goes to local-data/docker/orchestrator-state/morning-check/ as go-no-go-<IST stamp>.md (the format the
Desk's pre-market plan reads: the ideas service sees the folder as /var/lib/core/orchestrator/morning-check, so a
NO-GO shows as a BLOCK row on the Desk checklist) plus go-no-go-latest.json. Thresholds come from deploy/ops.conf.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mm_policy  # noqa: E402

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
# T-1575: production's web origin from the one list of environments (deploy/docker/environments.json)
PROD = json.loads((mm_policy.ROOT / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))["environments"]["prod"]
WEB = os.environ.get("MARKETMIND_WEB_ORIGIN", PROD["url"]).rstrip("/")
# the web app's front door to each service (core/web/lib/front-door-routes.json); never the framed Desk's /api/* paths
# Tier 1 (T-1172): every compose service except the on-demand AI ones. T-1495: read from the one service list,
# deploy/docker/services.json, which tests/ops checks against compose.yaml.
TIER1 = tuple(s["name"] for s in json.loads((mm_policy.ROOT / "deploy" / "docker" / "services.json")
                                            .read_text(encoding="utf-8"))["services"] if s["tier"] == 1)
DATA_ROOT = mm_policy.ROOT / "local-data" / "docker"
VERIFY_DIR = Path(os.environ.get("MARKETMIND_VERIFY_DIR", str(DATA_ROOT / "orchestrator-state" / "morning-check")))
WATCHDOG = mm_policy.ROOT / "deploy" / "docker" / "watchdog.py"
REST_CYCLE = mm_policy.ROOT / "deploy" / "docker" / "rest_cycle.py"
# Advisory reminder (AI resource panel D6, 8 Oct): never a check, never part of the verdict.
POWER_REMINDER = "Reminder: Windows on AC power and 'Best performance' power mode during market hours (not checked)."


@dataclass
class Result:
    name: str
    status: str
    detail: str = ""
    action: str = ""


def _watchdog():
    """The Docker watchdog's container reader (one `docker inspect` parser, not a second one)."""
    spec = importlib.util.spec_from_file_location("mm_docker_watchdog", WATCHDOG)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Env:
    """Everything that touches the machine; tests substitute a fake."""

    def http(self, url: str, timeout: float = 8) -> tuple[int, object]:
        try:
            with urllib.request.urlopen(urllib.request.Request(url), timeout=timeout) as r:
                body = r.read()
                try:
                    return r.status, json.loads(body)
                except ValueError:
                    return r.status, None
        except urllib.error.HTTPError as e:
            return e.code, None
        except Exception:  # noqa: BLE001 - unreachable is a result
            return 0, None

    def http_date(self, url: str, timeout: float = 8):
        try:
            req = urllib.request.Request(url, method="HEAD")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                value = r.headers.get("Date")
            return parsedate_to_datetime(value) if value else None
        except Exception:  # noqa: BLE001
            return None

    def containers(self) -> list[dict] | None:
        """[{name, service, status, health}] of the Compose project; None when Docker cannot be read."""
        try:
            wd = _watchdog()
            ids = wd._docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={wd.PROJECT}", timeout=30)
            if ids.returncode != 0:
                return None
            return wd.containers(wd.inspect_project())   # T-2123: both projects (app and the collector's feed)
        except Exception:  # noqa: BLE001 - Docker not running / not installed: fail closed in the caller
            return None

    def desired(self, services) -> dict[str, str]:
        """T-3088: service -> the commit the desired-stack record names (deploy/docker/rest_cycle.py desired_stack, the
        one reader of local-data/deploy-smoke/desired.json; last-good.txt for a service it does not name); {} unknown."""
        try:
            spec = importlib.util.spec_from_file_location("mm_rest_cycle_go_no_go", REST_CYCLE)
            rc = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(rc)
            return rc.desired_stack(services=tuple(services), fallback=rc.last_good())
        except Exception:  # noqa: BLE001 - unreadable record: the caller falls back to the one-commit rule
            return {}

    def ai_host_mode(self) -> dict:
        """T-1258: this host's ai-mode (the watchdog's reader of the same file as AiMode.ps1)."""
        try:
            return _watchdog().ai_host_mode(DATA_ROOT)
        except Exception as exc:  # noqa: BLE001 - unreadable: fail closed in the caller
            return {"mode": "on-demand", "error": f"ai-mode unreadable ({type(exc).__name__})"}

    def git(self, *args: str) -> str | None:
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            out = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(mm_policy.ROOT), *args], capture_output=True,
                                 text=True, timeout=25, creationflags=flags)
            return out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else None
        except (OSError, subprocess.TimeoutExpired):
            return None

    def disk_free_gb(self, path: Path) -> float | None:
        try:
            return shutil.disk_usage(path if path.exists() else mm_policy.ROOT).free / 1e9
        except OSError:
            return None

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def hostname(self) -> str:
        import socket
        return socket.gethostname()


def _get(d, *path, default=None):
    for key in path:
        if not isinstance(d, dict) or key not in d:
            return default
        d = d[key]
    return d


def _check_containers(env: Env, add) -> None:
    # T-1258: on an ai-mode always host ai (the one news writer, T-1257) is a required service (an unloaded model is
    # normal); on an on-demand host it is advisory and "AI off" is normal.
    host = env.ai_host_mode() if hasattr(env, "ai_host_mode") else {"mode": "on-demand", "error": ""}
    always = host.get("mode") == "always"
    required = TIER1 + (("ai",) if always else ())
    rows = env.containers()
    if rows is None:
        add("Containers healthy", FAIL, "Docker could not be read (Docker Desktop not running?)",
            "start Docker Desktop, then scripts\\mm.ps1 status")
        if not always:
            add("Local AI service (advisory)", WARN, "not checked: Docker could not be read")
        return
    by_service = {r.get("service"): r for r in rows if r.get("service")}
    bad = []
    for svc in required:
        row = by_service.get(svc)
        if row is None:
            bad.append(f"{svc} missing")
        elif row.get("status") != "running":
            bad.append(f"{svc} {row.get('status')}")
        elif row.get("health") != "healthy":   # every tier-1 service has a health check; none yet = starting
            bad.append(f"{svc} {row.get('health') or 'no health result'}")
    if bad:
        add("Containers healthy", FAIL, "; ".join(bad), "scripts\\mm.ps1 status; do not deploy, roll back if a release caused it")
    else:
        add("Containers healthy", PASS, f"all {len(required)} required services running and healthy"
            + (" (ai included: it writes the news; the model may be unloaded, that is normal)" if always else ""))
    if always:
        return
    ai = by_service.get("ai")
    if ai is None or ai.get("status") != "running":
        add("Local AI service (advisory)", PASS, "AI is off (on demand: scripts\\mm.ps1 ai on) - never required for the session")
    elif ai.get("health") == "healthy":
        add("Local AI service (advisory)", PASS, "AI is on and healthy")
    else:
        add("Local AI service (advisory)", WARN, f"AI is on but {ai.get('health') or 'has no health result'} - never required", "")


BACKTEST_ITEM = "Backtest data (advisory)"


def _day(iso: str | None) -> str:
    try:
        return date.fromisoformat(str(iso)[:10]).strftime("%a %d %b")
    except ValueError:
        return "unknown"


def chain_job_label(job: dict, prev: str) -> str:
    """T-4061 (17 Nov 2026 19:34 IST: "for 2026-11-17: mood_history (FAILED)" while that failure was of session
    2026-11-16 and the job had not run yet for 2026-11-17): one job of the chain row that has no success for ``prev``,
    in words that name the session its last result is of. batch-health's ``session`` is the session of ``status``; a
    result of an earlier session means the job has not run yet for ``prev``. The row's level is decided as before."""
    name, status, own = job.get("job"), job.get("status"), job.get("session")
    if not status:
        return f"{name} (not run yet)"
    if not own or str(own) >= prev:
        return f"{name} ({status})"
    return f"{name} (not run yet; its last run, for {own}: {status})"


def backtest_data_item(bt) -> tuple[str, str, str, str]:
    """T-1742 (docs/designs/backtest-data-freshness.md P5; 24 Oct: the morning would have said GO with the night Kite
    fetch failed): the session the backtest's data runs through and where it came from, from batch-health's
    backtest_results (ideas/backtest_freshness.py). Never a NO-GO: the shadow gate blocks nothing, the owner
    decides. PASS only when the results are current."""
    if not isinstance(bt, dict):
        return BACKTEST_ITEM, WARN, "freshness not reported by batch-health", "see core -> System -> Batch jobs"
    coverage = bt.get("data_coverage") or {}
    newest = coverage.get("newest_session")
    stores = sorted({name for layer in (coverage.get("layers") or {}).values()
                     for name, day in (layer.get("sources") or {}).items() if newest and day == newest})
    source = ", ".join("Kite night fetch" if s == "backtest" else f"Kite cache ({s})" for s in stores) \
        or "not recorded (no data coverage record)"
    through = f"data through {_day(bt.get('covered_through')) if bt.get('covered_through') else 'unknown'}; source {source}"
    if bt.get("state") == "CURRENT" and not bt.get("stale"):
        return BACKTEST_ITEM, PASS, through, ""
    return (BACKTEST_ITEM, WARN, f"{through} - {bt.get('message') or bt.get('state') or 'state unknown'}",
            "advisory only (nothing is blocked); the night backtest run catches up, see core -> System -> Batch jobs")


READINESS_VIEW = "/api/ideas/view/system/readiness"
STAGE_ACTIONS = {"PROCESS_STARTED": "scripts\\mm.ps1 status; do not deploy, roll back if a release caused it",
                 "DEPENDENCIES_READY": "scripts\\mm.ps1 status; roll back if a release caused it",
                 "AUTH_READY": "core -> System -> Kite and accounts: log in (the user logs in; this tool never does)",
                 "DATA_READY": "core -> System -> Health, Market data stream (the collector is never restarted for it)",
                 "WARM_COMPLETE": "core -> System -> Health, Start-up reads: a failed read is asked again on its own",
                 "MARKET_READY": "core -> System -> Health: fix the stages above first"}


def readiness_results(env: Env, add) -> None:
    """T-3509: one result per readiness stage from GET /api/ideas/view/system/readiness (stage not ready: FAIL when it
    needs fixing now, WARN when it is only to watch), and the optional sources other than the AI (its container line
    is above) as advisory lines that never block."""
    code, view = env.http(f"{WEB}{READINESS_VIEW}", 15)
    part = _get(view, "parts", "readiness") or {}
    body = part.get("body") if isinstance(part, dict) else None
    stages = _get(body, "stages") if isinstance(body, dict) else None
    if code != 200 or not isinstance(stages, list) or not stages or part.get("status") != "AVAILABLE":
        why = (f"HTTP {code or 'no answer'}" if code != 200
               else f"not built ({part.get('reason') or part.get('status') or 'no readiness part'})")
        add("Session readiness", FAIL, f"the readiness view could not be read through the web app: {why}",
            "scripts\\mm.ps1 status; do not deploy, roll back if a release caused it")
        return
    for stage in stages:
        status = PASS if stage.get("ok") is True else FAIL if stage.get("level") == "act" else WARN
        detail = stage.get("words") or stage.get("glance") or ""
        if stage.get("lines") and status != PASS:
            detail += " (" + "; ".join(str(x) for x in stage["lines"][:4]) + ")"
        add(stage.get("title") or str(stage.get("id")), status, detail,
            STAGE_ACTIONS.get(stage.get("id"), "core -> System -> Health") if status != PASS else "")
    for source in body.get("optional") or []:
        if source.get("id") == "ai":
            continue
        add(f"{source.get('title')} (advisory)", PASS if source.get("level") == "info" else WARN,
            source.get("words") or "", "")


def run_checks(env: Env, conf: dict[str, str], root: Path = mm_policy.ROOT) -> list[Result]:
    out: list[Result] = []
    add = lambda *a, **k: out.append(Result(*a, **k))  # noqa: E731
    now = env.now()
    ist = ZoneInfo(conf["FREEZE_TZ"])
    today = now.astimezone(ist).date()

    # 1. containers (Docker's own health checks)
    _check_containers(env, add)

    # 2. the web origin answers, and every service answers through it with one commit
    code, _ = env.http(f"{WEB}/home", 10)
    if code != 200:
        add(f"Web app ({WEB})", FAIL, f"/home HTTP {code or 'no answer'}",
            "the owner's browser cannot open MarketMind; scripts\\mm.ps1 status")
    else:
        add(f"Web app ({WEB})", PASS, "dashboard answers")
    commits, unread = {}, []
    # through the web app's front door: broker and trades answer <service>/version; ideas carries it in its health read
    for name, url, read in (("broker", f"{WEB}/api/broker/version", lambda b: _get(b, "commit")),
                            ("ideas", f"{WEB}/api/ideas/health", lambda b: _get(_get(b, "version") or {}, "commit")),
                            ("trades", f"{WEB}/api/trades/version", lambda b: _get(b, "commit"))):
        _, body = env.http(url, 6)
        commit = read(body)
        if not commit or commit == "unknown":
            unread.append(name)
        else:
            commits[name] = commit
    if unread:
        add("Running code", FAIL, f"version unreadable through the web app: {', '.join(unread)}", "scripts\\mm.ps1 status")
    elif len({c[:7] for c in commits.values()}) > 1:
        # T-3088: a deploy of some services leaves services on different commits by design; the desired-stack record says
        # which commit each service should run. Only a service off its recorded commit is a mixed stack.
        desired = env.desired(commits)
        off = [k for k, v in commits.items() if not desired.get(k) or desired[k][:7] != v[:7]]
        running = ", ".join(f"{k} {v[:8]}" for k, v in commits.items())
        if desired and not off:
            add("Running code", PASS, f"each service on its recorded commit (desired-stack record): {running}")
        else:
            add("Running code", FAIL, "services run different commits: " + running
                + ("; off the desired-stack record: " + ", ".join(f"{k} (recorded {desired.get(k, 'none')[:8]})"
                                                                  for k in off) if desired else ""),
                "a partial deploy: redeploy the known-good release after the close")
    else:
        running = next(iter(commits.values()))
        remote = env.git("ls-remote", "origin", "refs/heads/main")
        origin = remote.split()[0] if remote else env.git("rev-parse", "refs/remotes/origin/main")
        if not origin:
            add("Running code", WARN, f"{running[:8]} on every service; origin/main unknown (offline?)", "")
        elif origin.startswith(running) or running.startswith(origin[:7]):
            add("Running code", PASS, f"{running[:8]} on every service = origin/main")
        else:   # a candidate deployed from develop is a legitimate state; it is named, not blocked
            add("Running code", WARN, f"{running[:8]} on every service; origin/main is {origin[:8]}",
                "run the session on the deployed release; update only in the evening window")

    # 3. T-3509: the staged readiness (services started, services ready, Kite login verified, market data stream,
    # start-up reads, ready for the session): the same view System > Health draws, judged once by the ideas service
    # (core/ideas/system_view/readiness.py). Fail closed: an unread view is a FAIL for every stage.
    readiness_results(env, add)

    # 4. data freshness: contract facts
    code, facts = env.http(f"{WEB}/api/ideas/contract-facts", 10)
    state = _get(facts, "symbols", "NIFTY", "state", default=None)
    if state == "FRESH":
        add("Contract facts (NIFTY)", PASS, "FRESH")
    else:
        add("Contract facts (NIFTY)", FAIL, f"state {state or f'HTTP {code}'}", "log in to Kite; facts reload within 2 minutes, then run this again")

    # 5/6. batch health: ban list, last night's chain (the scoreboard job labels the session)
    code, bh = env.http(f"{WEB}/api/ideas/batch-health", 15)
    if code != 200 or not isinstance(bh, dict):
        for n in ("Today's F&O ban list", "Last night's batch chain"):
            add(n, FAIL, f"batch-health HTTP {code or 'no answer'}", "open core -> System -> Batch jobs")
    else:
        ban = bh.get("ban_list") or {}
        if ban.get("trading_day") is False:
            add("Today's F&O ban list", PASS, "not a trading day")
        elif ban.get("loaded") is True:
            add("Today's F&O ban list", PASS, f"loaded for {ban.get('session')}")
        elif isinstance(ban.get("fallback"), dict):
            # D-35 (user 9 Oct 2026 ~09:20): the previous day's list is shown for information only; stock F&O ideas
            # are blocked until today's list loads (index ideas unaffected) -> WARN, not NO-GO
            label = ban["fallback"].get("label") or "previous day's ban list"
            add("Today's F&O ban list", WARN, f"{label} - shown for information; stock F&O ideas blocked until "
                "today's list loads (index ideas unaffected)", "the retry timer keeps trying; or load it on core -> System")
        elif "fallback" in ban:
            # user 9 Oct 2026: no list from the last 3 trading days -> NO-GO (the gates fail closed for stock F&O)
            add("Today's F&O ban list", FAIL, "NOT LOADED and no list from the last 3 trading days - stock F&O ideas blocked",
                "LOAD IT on core -> System (it tries NSE, otherwise you paste the list)")
        else:
            add("Today's F&O ban list", WARN, "NOT LOADED - stock F&O ideas stay blocked (index ideas unaffected)",
                "LOAD IT on core -> System (it tries NSE, otherwise you paste the list)")
        # G9: the day and today's freeze end from the one hold rule (a special session's end included), the previous
        # session from the one walk (core/shared/session.py previous_session)
        freeze = mm_policy.freeze_at(now, conf, root)
        closed_today = bool(freeze["session"]) and freeze["end"] is not None and freeze["clock"] >= freeze["end"]
        walk = mm_policy.session_module(root).previous_session
        prev = (today if closed_today else walk(today, schedule=mm_policy.session_reader(conf, root))).isoformat()   # last COMPLETED session
        bad, missing, advisory = [], [], []
        advisory_jobs = set(str(conf.get("ADVISORY_BATCH_JOBS", "")).replace(",", " ").split())
        for job in bh.get("jobs") or []:
            ok_session = job.get("last_success_session")
            if ok_session and ok_session >= prev:
                continue
            label = chain_job_label(job, prev)
            if job.get("job") in advisory_jobs:
                advisory.append(label)
            else:
                (bad if job.get("status") in ("FAILED", "TIMEOUT") else missing).append(label)
        if advisory and not bad:
            add("NSE-dependent batch job (advisory)", WARN, f"for {prev}: " + ", ".join(advisory),
                "stock F&O ideas stay blocked until the ban list is loaded; see core -> System -> Batch jobs")
        if bad:
            add("Last night's batch chain", FAIL, f"for {prev}: " + ", ".join(bad), "evidence for the last session is incomplete; see core -> System -> Batch jobs")
        elif missing:
            add("Last night's batch chain", WARN, f"not yet done for {prev}: " + ", ".join(missing), "check core -> System -> Batch jobs")
        else:
            add("Last night's batch chain", PASS, f"all {len(bh.get('jobs') or [])} jobs succeeded for {prev}")
        add(*backtest_data_item(bh.get("backtest_results")))

    # 8. disk: the drive that holds the Docker data (same limits as the watchdog)
    free = env.disk_free_gb(DATA_ROOT)
    warn_gb, fail_gb = float(conf.get("DISK_WARN_GB", 20)), float(conf.get("DISK_FAIL_GB", 10))
    if free is None:
        add("Disk space", FAIL, "free space unreadable", "check the drive that holds local-data")
    else:
        st = FAIL if free < fail_gb else WARN if free < warn_gb else PASS
        add("Disk space", st, f"{free:.1f} GB free on the local-data drive (warn {warn_gb:g}, fail {fail_gb:g})",
            "free space on the drive that holds local-data before the open" if st != PASS else "")

    # 9. clock / timezone
    if now.year < 2026:
        add("Clock and timezone", FAIL, f"system year {now.year}", "fix the Windows clock (sync time)")
    else:
        ref = env.http_date(conf["CLOCK_REFERENCE_URL"])
        if ref is None:
            add("Clock and timezone", WARN, f"IST now {now.astimezone(ist):%H:%M:%S}; offset UNAVAILABLE (could not compare with an external clock)", "")
        else:
            offset = abs((now - ref.astimezone(timezone.utc)).total_seconds())
            st = FAIL if offset > float(conf["CLOCK_FAIL_SECONDS"]) else WARN if offset > float(conf["CLOCK_WARN_SECONDS"]) else PASS
            add("Clock and timezone", st, f"IST now {now.astimezone(ist):%H:%M:%S}, offset {offset:.0f}s",
                "sync the Windows clock" if st != PASS else "")

    # 10. Orchestrator in Live mode
    code, tm = env.http(f"{WEB}/api/ideas/test-mode", 8)
    code2, st = env.http(f"{WEB}/api/ideas/status", 8)
    if code == 200 and isinstance(tm, dict) and not tm.get("active") and code2 == 200:
        add("Orchestrator mode", PASS, "LIVE data")
    elif (code == 200 and isinstance(tm, dict) and tm.get("active") and code2 == 200
          and tm.get("market_session") in ("CLOSED", "POST_MARKET", "HOLIDAY")):
        # backtest/settings.yaml ships test_mode.enabled with allow_during_market_hours false: the Orchestrator
        # turns replay off by itself from 09:00 IST (ideas/test_mode.py), so a closed-market read is expected.
        add("Orchestrator mode", PASS, f"replay mode is on while the market is {tm.get('market_session')}; it switches itself off "
            "from 09:00 IST. Re-check after 09:00: it must read LIVE")
    else:
        add("Orchestrator mode", FAIL, "TEST/REPLAY mode is active" if _get(tm, "active") else f"mode unreadable (HTTP {code}/{code2})",
            "switch off test mode in backtest/settings.yaml (after the close), then restart")
    return out


def render(results: list[Result], verdict: str, role: str, conf_state: dict, commit: str | None, color: bool, now: datetime) -> str:
    paint = (lambda s, c: f"\033[{c}m{s}\033[0m") if color else (lambda s, c: s)
    col = {PASS: "32", WARN: "33", FAIL: "31"}
    head = paint(f" {verdict} ", "1;42" if verdict == "GO" else "1;41")
    lines = [f"MARKETMIND MORNING CHECK  {now.astimezone(ZoneInfo('Asia/Kolkata')):%a %d %b %Y %H:%M IST}   role: {role}   commit: {(commit or '?')[:8]}",
             "", f"   {head}", ""]
    for r in results:
        lines.append(f"  {paint('[' + r.status + ']', col[r.status])} {r.name:<32} {r.detail}")
        if r.action and r.status != PASS:
            lines.append(f"         -> {r.action}")
    fails = [r.name for r in results if r.status == FAIL]
    warns = [r.name for r in results if r.status == WARN]
    lines += ["", f"  {len(fails)} blocking, {len(warns)} warning(s)." + (f" NO-GO because: {', '.join(fails)}." if fails else " Everything required is green."),
              "  This check changed nothing. Any red: run the session on the deployed release, do not hot-fix (docs/PROCESS.md).",
              f"  {POWER_REMINDER}"]
    return "\n".join(lines)


def write_log(text: str, results: list[Result], verdict: str, now: datetime, verify_dir: Path | None = None) -> Path | None:
    """go-no-go-<IST stamp>.md (read by the Desk pre-market plan: its first line carries the verdict) and
    go-no-go-latest.json. An unwritable folder returns None (the exit code still says NO-GO)."""
    verify_dir = verify_dir or VERIFY_DIR
    try:
        verify_dir.mkdir(parents=True, exist_ok=True)
        stamp = f"{now.astimezone(ZoneInfo('Asia/Kolkata')):%Y%m%d-%H%M%S}"
        payload = {"verdict": verdict, "at": now.isoformat(), "results": [r.__dict__ for r in results]}
        path = verify_dir / f"go-no-go-{stamp}.md"
        path.write_text(f"# Morning go/no-go - {verdict}\n\n```\n{text}\n```\n\n" + json.dumps(payload, indent=1) + "\n", encoding="utf-8")
        (verify_dir / "go-no-go-latest.json").write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
        return path
    except OSError:
        return None


def main(argv: list[str] | None = None, env: Env | None = None) -> int:
    ap = argparse.ArgumentParser(prog="go_no_go")
    ap.add_argument("--any-machine", action="store_true", help="run on a machine that is not listed as live")
    ap.add_argument("--any-day", action="store_true", help="run on a weekend or exchange holiday too")
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    env = env or Env()
    conf = mm_policy.load_conf()
    role = mm_policy.machine_role(conf=conf, hostname=env.hostname())
    now = env.now()
    if role != "live" and not a.any_machine:
        print(f"NOT ARMED: this machine ({env.hostname()}) is not listed in local-data/live-machines.txt (role {role}).\n"
              "The morning go/no-go only judges the live machine. Use --any-machine to run it anyway.")
        return 2
    today = now.astimezone(ZoneInfo(conf["FREEZE_TZ"])).date()
    sched = mm_policy.session_reader(conf)   # None (reader missing): the check runs (fail safe: check more)
    if not a.any_day and sched is not None and not sched.may_be_session(today):
        print(f"Not a trading day ({today:%a %d %b %Y}, exchange calendar): no morning check.")
        return 0
    results = run_checks(env, conf)
    if role != "live":
        results.insert(0, Result("Machine role", WARN, f"{env.hostname()} is not the live machine (role {role})"))
    verdict = "NO-GO" if any(r.status == FAIL for r in results) else "GO"
    commit = env.git("rev-parse", "HEAD")
    text = render(results, verdict, role, {}, commit, sys.stdout.isatty() or os.environ.get("FORCE_COLOR") == "1", now)
    if not a.json:   # R-091: the limits in force this morning, read-only, never part of the verdict
        try:
            import settings_overview
            text += "\n\n" + settings_overview.glance_text()
        except Exception:  # noqa: BLE001 - display only
            text += "\n\n  (Your limits at a glance are unavailable here.)"
    print(json.dumps({"verdict": verdict, "results": [r.__dict__ for r in results]}) if a.json else text)
    if not a.no_log:
        path = write_log(text, results, verdict, now)
        if path and not a.json:
            print(f"  Logged: {path}")
        elif path is None:
            print(f"  NOT LOGGED: {VERIFY_DIR} is not writable", file=sys.stderr)
    return 0 if verdict == "GO" else 1


if __name__ == "__main__":
    sys.exit(main())
