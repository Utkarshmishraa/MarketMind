#!/usr/bin/env python3
"""Docker-aware watchdog and disk guard for the MarketMind Compose stack (T-765, C-07). Standard library only.

Runs on the HOST (Windows Task Scheduler via Install-DockerWatchdog.ps1, or by hand), never in a container, so no
container gets the Docker socket. Each run:

1. Reads every container of the Compose project (`docker inspect`). A container whose health check has said
   ``unhealthy`` for READY_FAIL_LIMIT consecutive runs is restarted, at most RESTART_BUDGET times per container per
   rolling hour; past the budget it is handed to a human (incident, no restart). Docker itself restarts a container
   that CRASHED (restart: unless-stopped), so the watchdog only reports those; one that stays exited under that policy
   was stopped on purpose (``stopped``: shown as not running, never an incident row; not_running_action). T-3484: the
   collector has restart "no": its crash is an incident, never restarted inside the change freeze (collector_crashed).
2. Before restarting the Orchestrator it sends SIGUSR1 (all-thread stack dump, T-793) and saves the last minutes of
   its log to diagnostics/, so a hang's cause survives the restart that ends it.
3. Checks free space on the drive that holds the Docker data root (DISK_WARN_GB / DISK_FAIL_GB, deploy/ops.conf).
4. T-1497: records a recreated container (new id: a deploy) as "recreated" with its image, a Docker that does not
   answer as one "docker" row, and an ongoing condition as one incidents.jsonl row whose count rises each run.
5. T-1661: the dev perf capture (deploy/docker/perf_capture.py, only while ops.conf PERF_CAPTURE_ENABLED=1): starts the
   read-only live perf probe every 30 minutes and keeps one board ticket per slow page, read or API.
6. T-1519: runs at most one restart the owner asked for on System > Health (restart-requests/pending.json, written by
   ideas), under its own rules (allow-list, in-session guard, hourly budget), and publishes the outcome in
   restarts.json plus one incidents.jsonl audit row.
7. T-1665 (dev tooling, DEV_MEMORY_GUARD): below MEMORY_GUARD_FREE_PCT Windows free memory, drops the WSL page cache and
   holds new heavy test runs until it is above MEMORY_GUARD_RESUME_PCT; every REAPER_EVERY_MINUTES stops leftover test
   processes in WSL (scripts/agent-scratch-cleanup.sh --processes). One plain line in status.json for System > Health.
   T-1279 (not dev tooling, always on): every 30 minutes while the WSL distro is up, the one reclaim step
   deploy/docker/wsl-cache-drop.sh (it drops only when the cache or stranded free memory is large).
8. T-2063: the night rest. Once the after-close chain's summary says done (deploy/docker/rest_cycle.py rest_step), it
   starts ``scripts/mm.ps1 rest`` once for that session; while the stack rests (the resting marker) it reports one
   "resting" row instead of a stack that is not answering, and heals nothing until ``scripts/mm.ps1 start``.
   T-3304: jobs that wait (DEFERRED) or failed with no retry left hold it at most REST_HOLD_MAX_MINUTES, then it goes
   ahead with one incident row naming them; the nightly full suite starts without the rest (rest_cycle.nightly_step).
9. T-2603: the memory series. Every hour and once after each container start, `docker stats` memory used + limit per
   running container of both projects into <state>/memory.jsonl (14 days), for System > Services' memory line.
10. T-2685: the live checks. Every LIVE_CHECKS_EVERY_MINUTES inside LIVE_CHECKS_START-END of a verified session day it
   starts `scripts/live_checks.py run --record` (read-only GETs; closes deployed PASS tickets); never while resting.
11. T-3477: the whole-day logs. Every run copies each container's new docker-log lines (both projects) into
   <data root>/logs/<IST date>/<service>/<IST hour>.log (deploy/docker/log_copy.py; `--copy-logs` alone is what
   Run-Docker.ps1 runs before it recreates or removes containers); date folders past LOG_COPY_KEEP_DAYS are deleted.

Never deletes data (its own whole-day log copies past their kept days aside), never touches Kite, orders, credentials or trading rules. A maintenance flag
(<state>/maintenance, written by a deploy, expires after 2 hours) pauses healing.

  python deploy/docker/watchdog.py               # one run (heals)
  python deploy/docker/watchdog.py --dry-run     # decide and print, change nothing
  python deploy/docker/watchdog.py --json
Exit 0 ok, 1 warn (restart done, disk warn, handover), 2 fail (disk fail).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[2]
# T-1575: production's compose project and published web port from the one list of environments
PROD = json.loads((ROOT / "deploy" / "docker" / "environments.json").read_text(encoding="utf-8"))["environments"]["prod"]
PROJECT = PROD["name"]
DATA_ROOT = ROOT / "local-data" / "docker"
STATE_DIR = DATA_ROOT / "watchdog"
DIAG_SERVICES = {"ideas"}          # services that get a stack dump + log capture before a restart
# T-1172 (owner 21 Oct, tier 3 on demand): the AI service sits behind the compose profile 'ai' (T-1225: its ai-web page is retired). Absent or stopped is a
# normal state ("AI off"): never an action, incident or warning. Running and unhealthy is healed like any other service.
SERVICES = json.loads((ROOT / "deploy" / "docker" / "services.json").read_text(encoding="utf-8"))["services"]   # T-1495
ON_DEMAND = {s["name"] for s in SERVICES if s["tier"] != 1}
# T-2123 (owner 28-29 Oct 2026: "no deployment touches data collection until a fix is pushed to that service, in
# off-market hours"): the collector runs in its own compose project <prod>-feed (services.json project "feed"). The
# watchdog sees its containers like any other, but NEVER restarts them: a capture-down or unhealthy collector is an
# incident and an alert (T-2126); only `scripts/mm.ps1 deploy collector <sha>` (off-market) changes it.
FEED_PROJECT = f"{PROJECT}-feed"
FEED = {s["name"] for s in SERVICES if s.get("project") == "feed"}
AI_MODES = ("always", "on-demand")


def ai_host_mode(data_root: Path = DATA_ROOT) -> dict:
    """T-1258: this host's AI mode, the same file and rule as deploy/docker/AiMode.ps1 (read by Run-Docker.ps1, mm.ps1
    and the morning check). Unset = on-demand; ``error`` names an unreadable value. T-1257: the news-writer setting is
    deleted (the AI app is the one news writer)."""
    def read(name: str) -> str:
        try:
            return (data_root / name).read_text(encoding="utf-8").strip().lower()
        except OSError:
            return ""
    mode = read("ai-mode") or "on-demand"
    if mode not in AI_MODES:
        return {"mode": "on-demand", "error": f"ai-mode holds {mode!r}: it must be always or on-demand"}
    return {"mode": mode, "error": ""}


def on_demand_services(data_root: Path = DATA_ROOT) -> set[str]:
    """T-1258: ai is on demand unless this host runs it always (then it is a required service like tier 1)."""
    return set() if ai_host_mode(data_root)["mode"] == "always" else set(ON_DEMAND)
MAINTENANCE_MAX_S = 7200
# T-1883: Run-Docker.ps1 writes <state>/last-deploy ('deploy <sha>') when its compose up ends and the maintenance flag is
# removed; a container that started inside that deploy is its planned recreation (DEPLOYED_ACTION, never an incident).
DEPLOY_MARK = "last-deploy"
DEPLOYED_ACTION = "deployed"
DEPLOY_MARK_SLACK_S = 120   # the Docker VM clock and the Windows file time may differ by this much
HOUR = 3600.0
GIB = 1024 ** 3
REDACT_MODULE = ROOT / "core" / "shared" / "observability" / "redact.py"
POLICY_MODULE = ROOT / "scripts" / "mm_policy.py"


def _load_policy(path: Path = POLICY_MODULE):
    """T-1521: scripts/mm_policy.py (standard library only) by file: the one ops.conf parser and the one reading of the
    change-freeze window, shared with scripts/market_hours_guard.py and the morning go/no-go."""
    spec = importlib.util.spec_from_file_location("mm_policy_watchdog", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


POLICY = _load_policy()


def _load_rest(path: Path = ROOT / "deploy" / "docker" / "rest_cycle.py", name: str = "mm_rest_cycle_watchdog"):
    """T-2063: the night rest / morning start rules (deploy/docker/rest_cycle.py), loaded by file like the policy."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REST = _load_rest()
LOGCOPY = _load_rest(ROOT / "deploy" / "docker" / "log_copy.py", "mm_log_copy_watchdog")   # T-3477: whole-day logs
RESTING_ACTION = "resting"   # T-2063: the stack is down for the night on purpose (never an incident row)


def resting_action(marker: dict) -> dict:
    """T-2063: the one row of a run while the stack rests (the resting marker written by scripts/mm.ps1 rest).
    T-3220: services the rest kept running for news before a day without a session (marker ``kept``) are named."""
    kept = [str(k) for k in marker.get("kept") or []]
    return {"service": "stack", "action": RESTING_ACTION,
            "reason": f"stopped for the night after the after-close chain of {marker.get('session')} "
                      f"(since {marker.get('since')})"
                      + (f"; kept running for news: {', '.join(kept)}" if kept else "")
                      + "; morning: scripts\\mm.ps1 start"}


def started_since_rest(marker: dict, inspect: list[dict] | None) -> bool:
    """T-2666 (live 1-2 Nov: the night rest counted as 108 'docker not answering: 0 containers' incident runs, 05:46-07:48
    IST): ``mm rest`` writes the resting marker BEFORE its `docker compose down`, so a watchdog run during the down saw
    the marker and containers still running, read that as 'started again without mm start' and cleared the marker; the
    stopped stack then read as Docker not answering all night. The stack has started again only when a container of it
    runs that STARTED after the marker's ``since``; an unreadable ``since`` keeps the old rule (any running container).
    T-3220: a service the rest kept running (marker ``kept``: ai before a day without a session) never ends the rest,
    also when it restarted in the night (its restart policy): the stopped services stay stopped and unreported."""
    kept = {str(k) for k in marker.get("kept") or []}
    try:
        since = datetime.fromisoformat(str(marker.get("since"))).timestamp()
    except (TypeError, ValueError):
        since = None
    for c in inspect or []:
        labels = (c.get("Config") or {}).get("Labels") or {}
        state = c.get("State") or {}
        if str(labels.get("com.docker.compose.oneoff", "")).lower() == "true" or state.get("Status") != "running":
            continue
        if labels.get("com.docker.compose.service", "") in kept:
            continue
        started = _docker_epoch(state.get("StartedAt", ""))
        if since is None or started is None or started >= since:
            return True
    return False


WITHHELD = "[log capture withheld: the shared redaction (core/shared/observability/redact.py) could not be loaded]\n"


def _load_redactor(path: Path = REDACT_MODULE):
    """T-490: the ONE redaction engine (shared.observability), loaded by file so this host script stays free of the
    mia package; None when it cannot load (the caller then withholds the text instead of writing it raw)."""
    try:
        spec = importlib.util.spec_from_file_location("mm_redact", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.redact_text
    except Exception:   # noqa: BLE001 - any failure means "cannot redact": fail closed below
        return None


_REDACTOR: list = []   # T-1532: [redact_text or None] after the first load; loaded once per process, not per call


def shared_redactor():
    """The ONE redaction's redact_text (loaded once per process), or None when it cannot load."""
    if not _REDACTOR:
        _REDACTOR.append(_load_redactor())
    return _REDACTOR[0]


def redact(text: str, redactor=None) -> str:
    """Credential redaction for anything this watchdog writes to disk (incident rows, diagnostics logs)."""
    redactor = redactor or shared_redactor()
    return WITHHELD if redactor is None else redactor(text)


def _int(conf: dict, key: str, default: int) -> int:
    try:
        return int(conf.get(key, default))
    except (TypeError, ValueError):
        return default


# ── pure ideas (unit-tested) ─────────────────────────────────────────────────────────────────────────────────────
def containers(inspect: list[dict]) -> list[dict]:
    """`docker inspect` rows -> {name, service, status, health}. One-off `docker compose run` containers (the nightly
    snapshot, T-814) are not services: they share a service's label and healthcheck but serve nothing, so they are
    never counted, diagnosed or restarted."""
    rows = []
    for c in inspect or []:
        labels = (c.get("Config") or {}).get("Labels") or {}
        if str(labels.get("com.docker.compose.oneoff", "")).lower() == "true":
            continue
        state = c.get("State") or {}
        row = {"name": str(c.get("Name", "")).lstrip("/"), "service": labels.get("com.docker.compose.service", ""),
               "status": state.get("Status"), "health": (state.get("Health") or {}).get("Status")}
        if state.get("Status") != "running":   # 24 Oct live check: why it is not running (intended stop vs crash), from Docker
            row.update(exit_code=state.get("ExitCode"), oom_killed=bool(state.get("OOMKilled")),
                       finished_at=state.get("FinishedAt") or "",
                       restart_policy=((c.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name") or "")
        rows.append(row)
    return rows


# 24 Oct live check (23 Oct 19:28Z - 24 Oct 00:26Z: 299 runs of "container exited (Docker restarts it)" for web, trades,
# collector, broker, market-data and ai while the owner had stopped them on purpose; Docker restarted none of them).
# Every app service runs with restart: unless-stopped (compose.yaml; T-3484: the collector has "no", its exit is always
# reported), so a CRASHED container is restarted by Docker itself
# (status "restarting", or running again with a higher RestartCount: lifecycle_actions). One that stays "exited" under
# that policy was stopped (docker stop / compose stop / Docker Desktop): an intended state, not an incident.
SELF_RESTART_POLICIES = ("unless-stopped", "always")
STOPPED_ACTION = "stopped"
# T-2043 (live 26 Oct 12:31-12:44 IST: 14 incident rows "ideas: container exited (exit code 0) ... restart policy
# no"): a throwaway `docker run` of a service image (no --rm, or caught while --rm removes it) inherits the image's
# compose project / service labels but not the oneoff label, so containers() reads it as that service. It is not the
# service's own container (compose names that one <project>-<service>, restart unless-stopped) and Docker never restarts
# it: a one-off job. Its clean exit (0, not OOM) is a finished job, never an incident; a non-zero exit still reports.
FINISHED_ACTION = "finished"
JOB_POLICIES = ("no", "on-failure")      # Docker's explicit non-restarting policies ("" = unknown: not judged)
JOB_DONE_STATUSES = ("exited", "removing")


def finished_job(svc: str, row: dict) -> bool:
    """True for a one-off job container of ``svc`` that ended cleanly (T-2043). Never the service's own container."""
    own = str(row.get("name") or "") in {f"{PROJECT}-{svc}", f"{FEED_PROJECT}-{svc}"}
    return (not own and row.get("status") in JOB_DONE_STATUSES and row.get("restart_policy") in JOB_POLICIES
            and row.get("exit_code") == 0 and not row.get("oom_killed"))


def not_running_action(svc: str, row: dict) -> dict:
    """The watchdog's reading of one container that is not running, from Docker's own state fields."""
    status, code = row.get("status"), row.get("exit_code")
    exit_text = f"exit code {code}" if code is not None else "exit code unknown"
    if finished_job(svc, row):
        return {"service": svc, "name": row.get("name"), "action": FINISHED_ACTION,
                "reason": f"one-off job container {row.get('name')} finished ({exit_text}): not the service, not an incident"}
    if row.get("oom_killed"):
        return {"service": svc, "action": "report",
                "reason": f"container {status}: killed for running out of memory ({exit_text})"}
    if status == "restarting":
        return {"service": svc, "action": "report",
                "reason": f"container crashed and Docker is restarting it (last {exit_text})"}
    if status == "exited" and row.get("restart_policy") in SELF_RESTART_POLICIES:
        when = f", stopped at {row['finished_at']}" if row.get("finished_at") else ""
        return {"service": svc, "action": STOPPED_ACTION,
                "reason": f"container stopped on purpose ({exit_text}{when}): Docker does not restart a stopped "
                          "container; a deploy or `docker start` starts it again"}
    policy = row.get("restart_policy") or "unknown"
    return {"service": svc, "action": "report",
            "reason": f"container {status} ({exit_text}) and Docker will not restart it (restart policy {policy})"}


def _feed_stop(inspect: list[dict] | None) -> tuple[float | None, list[float]]:
    """(the stopped collector container's FinishedAt epoch or None, the running app containers' StartedAt epochs)."""
    feed_finished, app_started = None, []
    for c in inspect or []:
        labels = (c.get("Config") or {}).get("Labels") or {}
        if str(labels.get("com.docker.compose.oneoff", "")).lower() == "true":
            continue
        svc, state = labels.get("com.docker.compose.service", ""), c.get("State") or {}
        if svc in FEED and str(c.get("Name", "")).lstrip("/") == f"{PROJECT}-{svc}":
            if state.get("Status") in ("exited", "dead"):
                feed_finished = _docker_epoch(state.get("FinishedAt", ""))
        elif svc and svc not in FEED and state.get("Status") == "running":
            started = _docker_epoch(state.get("StartedAt", ""))
            if started is not None:
                app_started.append(started)
    return feed_finished, app_started


def collector_crashed(inspect: list[dict] | None) -> bool:
    """T-3484 (pure): the collector's own container stopped while Docker kept running, i.e. it crashed (or was stopped
    by hand) rather than going down with the PC or Docker. Its restart policy is "no", so after a PC or Docker restart
    it is the one container still exited while the app containers (unless-stopped) were started again by Docker: their
    oldest StartedAt is after its FinishedAt. A crash in session finishes after the app containers started. No running
    app container (the stack is down: a rest, a reboot before Docker started them) is never a crash."""
    feed_finished, app_started = _feed_stop(inspect)
    return feed_finished is not None and bool(app_started) and feed_finished >= min(app_started)


def collector_down_with_docker(inspect: list[dict] | None) -> float | None:
    """T-3598 (pure): the FinishedAt (epoch s) of a collector container that is STOPPED (exited, not removed) because
    Docker or the WSL VM restarted under it: the app containers (unless-stopped) run again, every one started after
    the collector finished. None otherwise: no collector container (a rest or a deploy removes it: ``compose down``),
    a running one, a crash (it finished after the app started, ``collector_crashed``), or no app container running."""
    feed_finished, app_started = _feed_stop(inspect)
    if feed_finished is None or not app_started or feed_finished >= min(app_started):
        return None
    return feed_finished


AI_FIREWALL_STAMP = "ai-firewall.json"   # T-3642: written by AiHostFirewall.ps1 each time the rule is applied


def ai_firewall_due(inspect: list[dict] | None, applied_at: float | None) -> str:
    """T-3642 (pure): why the ai host firewall (T-3533) must be applied again now, '' when it need not. The rule lives
    in the Docker Desktop VM and is lost when Docker Desktop or the WSL VM restarts by itself; Docker then starts ai
    again (restart unless-stopped) with no rule. So a RUNNING ai container that STARTED AFTER the rule was last applied
    (``applied_at``: the stamp's epoch, None when there is no stamp) may reach every host port. A start by a deploy or
    `mm ai on` is followed by the apply (the stamp moves past it); a plain crash restart keeps the rule, and applying it
    again is harmless (the script is idempotent)."""
    for c in inspect or []:
        labels = (c.get("Config") or {}).get("Labels") or {}
        state = c.get("State") or {}
        if (labels.get("com.docker.compose.service") != "ai" or str(c.get("Name", "")).lstrip("/") != f"{PROJECT}-ai"
                or state.get("Status") != "running"):
            continue
        started = _docker_epoch(state.get("StartedAt", ""))
        if started is None:
            return "the ai container runs and its start time is unreadable"
        if applied_at is None:
            return "the ai container runs and the host firewall was never recorded as applied"
        if started > applied_at:
            return (f"the ai container started at {datetime.fromtimestamp(started, timezone.utc).isoformat()}, after the "
                    "host firewall was last applied (Docker Desktop / the VM restarted under it)")
    return ""


def read_ai_firewall_stamp(state_dir: Path) -> float | None:
    try:   # PowerShell 5.1 writes a BOM
        return float(json.loads((state_dir / AI_FIREWALL_STAMP).read_text(encoding="utf-8-sig"))["applied_at_epoch"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def ai_firewall_command(root: Path = ROOT) -> list[str]:
    """Known problem 3 (a child powershell.exe): the T-3533 function itself; it stops ai when the rule cannot apply."""
    module = root / "deploy" / "docker" / "AiHostFirewall.ps1"
    return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
            f". '{module}'; if (Set-MmAiHostFirewall -Project '{PROJECT}' -RepoRoot '{root}' -AiContainer "
            f"'{PROJECT}-ai') {{ exit 0 }} else {{ exit 1 }}"]


def ai_firewall_step(inspect: list[dict] | None, state_dir: Path, *, resting: bool, maintenance: bool, deploying: str,
                     dry_run: bool, run=None, stop=None) -> dict:
    """T-3642: on a Docker Desktop / VM restart (``ai_firewall_due``) apply the T-3533 rule again, at once, inside this
    run; when that fails or cannot finish, stop ai (fail closed: news pauses, trading untouched). Never while the stack
    rests (ai is down) or inside a deploy (its own up applies the rule). ``run(argv) -> exit code`` and ``stop(name)``:
    the real calls are passed by ``run``; tests pass fakes. {"action": "apply"|"none", "reason", "result"}."""
    why = "" if resting else ai_firewall_due(inspect, read_ai_firewall_stamp(state_dir))
    if not why:
        return {"action": "none", "reason": "the ai host firewall is applied after ai's last start (or ai is not running)"}
    if maintenance or deploying:
        return {"action": "none", "reason": f"{why}; a deploy is running and its up applies the rule"}
    decision = {"action": "apply", "reason": why}
    if dry_run or run is None:
        decision["skipped"] = "dry run"
        return decision
    try:
        code = run(ai_firewall_command())
    except Exception as exc:   # noqa: BLE001 - a launcher failure or timeout must still close it
        code = f"{type(exc).__name__}: {exc}"[:200]
    if code == 0:
        decision["result"] = "rule applied again"
        return decision
    if stop is not None:
        stop(f"{PROJECT}-ai")
    decision["result"] = f"rule NOT applied ({code}): the ai container was stopped (fail closed); scripts\\mm.ps1 ai on"
    return decision


def decide(rows: list[dict], state: dict, now: float, *, fail_limit: int = 3, budget: int = 3,
           on_demand: set[str] | None = None) -> tuple[list[dict], dict]:
    """Actions for this run and the new state. ``state``: {"fails": {svc: n}, "restarts": {svc: [epoch, ...]}}.
    ``on_demand``: services whose absence or stop is normal (default ON_DEMAND; T-1258: empty on an ai-mode always
    host, where a missing or stopped ai is reported like any other service)."""
    on_demand = set(ON_DEMAND) if on_demand is None else on_demand
    fails = dict(state.get("fails") or {})
    restarts = {k: [t for t in v if now - t < HOUR] for k, v in (state.get("restarts") or {}).items()}
    actions: list[dict] = []
    present = {row["service"] or row["name"] for row in rows}
    for svc in sorted(set(ON_DEMAND) - on_demand - present):   # required here, but no container at all
        actions.append({"service": svc, "action": "report", "reason": "container missing (ai-mode always: run a deploy)"})
    for row in rows:
        svc = row["service"] or row["name"]
        if row["status"] != "running":
            if finished_job(svc, row):   # T-2043: a finished one-off job; the service's own count is left alone
                actions.append(not_running_action(svc, row))
                continue
            fails.pop(svc, None)
            if svc in on_demand:   # T-1172: stopped AI is "AI off" (mm ai off), not an incident
                continue
            actions.append(not_running_action(svc, row))
            continue
        if row["health"] != "unhealthy":
            fails.pop(svc, None)
            continue
        fails[svc] = fails.get(svc, 0) + 1
        if svc in FEED:   # T-2123: never a restart; one alert (handover = the T-2126 incident), the stream state too
            if fails[svc] >= fail_limit:
                actions.append({"service": svc, "action": "handover",
                                "reason": f"collector unhealthy for {fails[svc]} runs: the watchdog never restarts the "
                                          "collector (scripts/mm.ps1 deploy collector, off-market)"})
            else:
                actions.append({"service": svc, "action": "wait", "fails": fails[svc],
                                "reason": f"unhealthy {fails[svc]}/{fail_limit}"})
            continue
        if fails[svc] < fail_limit:
            actions.append({"service": svc, "action": "wait", "fails": fails[svc],
                            "reason": f"unhealthy {fails[svc]}/{fail_limit}"})
            continue
        if len(restarts.get(svc, [])) >= budget:
            actions.append({"service": svc, "action": "handover",
                            "reason": f"unhealthy and {budget} restarts in the last hour: a human must look"})
            continue
        restarts.setdefault(svc, []).append(now)
        fails[svc] = 0
        actions.append({"service": svc, "name": row["name"], "action": "restart", "diagnose": svc in DIAG_SERVICES,
                        "reason": f"unhealthy for {fail_limit} runs"})
    return actions, {"fails": fails, "restarts": restarts}


# ── T-1497: recreations, Docker stalls and repeated rows ─────────────────────────────────────────────────────────────
# A deploy recreates containers (a new container id, RestartCount 0); Docker's restart policy keeps the id and raises
# RestartCount. Before, the watchdog saw only status snapshots, so a deploy read as "container exited (Docker restarts
# it)" for every service, a dead Docker as "ai container missing" (tier 1 was never named), and an ongoing condition
# wrote the same row every run (3 694 rows by 23 Oct, most of them repeats).
def container_ids(inspect: list[dict] | None) -> dict[str, dict]:
    """service -> {id, started_at, restart_count, image} from `docker inspect` rows (one-off runs skipped, like containers)."""
    out = {}
    for c in inspect or []:
        config = c.get("Config") or {}
        labels = config.get("Labels") or {}
        svc = labels.get("com.docker.compose.service", "")
        if not svc or str(labels.get("com.docker.compose.oneoff", "")).lower() == "true":
            continue
        out[svc] = {"id": str(c.get("Id", ""))[:12], "started_at": (c.get("State") or {}).get("StartedAt", ""),
                    "restart_count": int(c.get("RestartCount") or 0), "image": config.get("Image", "")}
    return out


def _docker_epoch(stamp: str) -> float | None:
    """Docker's StartedAt ('2026-10-25T04:07:03.552734358Z') as epoch seconds; None when unreadable."""
    try:
        return datetime.fromisoformat(str(stamp)[:19]).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def deploy_mark(state_dir: Path) -> tuple[str, float] | None:
    """T-1883: (text, written at) of DEPLOY_MARK, which Run-Docker.ps1 writes when its compose up has ended."""
    path = state_dir / DEPLOY_MARK
    try:
        return " ".join(path.read_text(encoding="utf-8-sig").split())[:80], path.stat().st_mtime
    except OSError:
        return None


def _planned_by(mark: tuple[str, float] | None, started_at: str) -> str:
    """The deploy that started this container: the last finished deploy's text when the container started inside
    that deploy (at most MAINTENANCE_MAX_S before its mark, at most DEPLOY_MARK_SLACK_S after it), else ''."""
    started = _docker_epoch(started_at)
    if mark is None or started is None:
        return ""
    text, at = mark
    return text if at - MAINTENANCE_MAX_S <= started <= at + DEPLOY_MARK_SLACK_S else ""


def lifecycle_actions(now_ids: dict, prev_ids: dict, deploy_note: str = "",
                      mark: tuple[str, float] | None = None) -> list[dict]:
    """A new container id = recreated, recorded as such; the same id with a higher RestartCount = it crashed and
    Docker restarted it between two runs. T-1883: a recreation by a planned deploy (the maintenance flag's
    ``deploy_note`` while it runs, or the finished deploy's ``mark``) is DEPLOYED_ACTION: listed in the run's report,
    never an incident row (live 25 Oct: the flag is removed right after compose up, so the next run saw every deploy's
    recreation unflagged and wrote it as an incident). Any other new id (a compose up by hand) stays 'recreated'."""
    actions = []
    for svc, cur in sorted(now_ids.items()):
        old = prev_ids.get(svc)
        if not old or not cur.get("id"):
            continue
        if cur["id"] != old.get("id"):
            planned = deploy_note or _planned_by(mark, cur.get("started_at", ""))
            by = f"by a deploy ({planned})" if planned else "by a deploy or compose up"
            actions.append({"service": svc, "action": DEPLOYED_ACTION if planned else "recreated", "image": cur["image"],
                            "reason": f"container recreated {by}: image {cur['image']}, new container {cur['id']}, "
                                      f"started {cur['started_at']}, restart count {cur['restart_count']}"})
        elif cur["restart_count"] > int(old.get("restart_count") or 0):
            actions.append({"service": svc, "action": "report",
                            "reason": f"container crashed and Docker restarted it (restart count {cur['restart_count']}, "
                                      f"started {cur['started_at']})"})
    return actions


# ── T-4096 (18 Nov 2026 07:55: every app container started again in the middle of a backtest rebuild; it took a search of
# the Windows logs to find the display-driver timeout, LiveKernelEvent 117, 19 s before it, and the same pair at 02:09,
# 06:10 and 08:32): a restart of the Docker engine or the WSL VM is one incident row that names the Windows events
# just before it. Seen from the containers themselves: several services run again in their OLD containers (a deploy
# and the morning start make new ones), started within minutes of each other, later than the last run saw them.
ENGINE_RESTART_MIN = 3           # services started again together; one alone is a crash or a restart by hand
ENGINE_RESTART_SPREAD_S = 180
ENGINE_EVENTS_BEFORE_S = 600     # the Windows events of the 10 minutes before the restart are read
ENGINE_EVENTS_SHOWN = 4
_TELLING = ("Windows Error Reporting", "Kernel-Power", "Display", "EventLog", "Hyper-V", "WHEA", "volmgr", "disk", "Ntfs")


def engine_restart(now_ids: dict, prev_ids: dict) -> dict | None:
    """Pure: {"at": epoch of the first start, "services": [...], "started_at": that start as Docker wrote it} when at
    least ENGINE_RESTART_MIN services run in the same container as on the last run with a later start, within
    ENGINE_RESTART_SPREAD_S of the first; else None."""
    again = []
    for svc, cur in (now_ids or {}).items():
        old = (prev_ids or {}).get(svc) or {}
        new, was = _docker_epoch(cur.get("started_at", "")), _docker_epoch(old.get("started_at", ""))
        if cur.get("id") and cur.get("id") == old.get("id") and new is not None and was is not None and new > was:
            again.append((new, svc, cur.get("started_at", "")))
    if len(again) < ENGINE_RESTART_MIN:
        return None
    first = min(again)
    together = sorted(svc for at, svc, _ in again if at - first[0] <= ENGINE_RESTART_SPREAD_S)
    if len(together) < ENGINE_RESTART_MIN:
        return None
    return {"at": first[0], "services": together, "started_at": first[2]}


def parse_windows_events(text: str) -> list[dict]:
    """The lines ``windows_events`` prints ('<epoch>\\t<provider>\\t<id>\\t<level>\\t<message, one line>') as rows. Pure."""
    rows = []
    for line in str(text or "").splitlines():
        parts = line.split("\t", 4)
        try:
            rows.append({"at": float(parts[0]), "provider": parts[1].strip(), "id": int(parts[2]),
                         "level": parts[3].strip(), "message": parts[4].strip()})
        except (IndexError, ValueError):
            continue
    return rows


def _event_name(event: dict) -> str:
    """One event in a few words: its provider and id, and for a Windows Error Reporting row the event it reports
    ('LiveKernelEvent 117': the name and its first parameter)."""
    import re
    name = re.search(r"Event Name:\s*(\S+)", event.get("message") or "")
    code = re.search(r"\bP1:\s*(\S+)", event.get("message") or "")
    extra = f" ({name.group(1)}{' ' + code.group(1) if code else ''})" if name else ""
    return f"{event.get('provider')} {event.get('id')}{extra}"


def windows_event_words(events: list[dict] | None, at: float) -> str:
    """Pure: the Windows events before a restart at ``at`` in one plain sentence: the telling ones first (an error
    report, power, the display driver, an unexpected shutdown, the disk), then the nearest; each kind once."""
    if events is None:
        return "The Windows event logs could not be read."
    before = [e for e in events if at - ENGINE_EVENTS_BEFORE_S <= e["at"] <= at + 5]
    if not before:
        return f"No Windows error, crash or power event in the {ENGINE_EVENTS_BEFORE_S // 60} minutes before it."
    before.sort(key=lambda e: (not any(t.lower() in e["provider"].lower() for t in _TELLING), at - e["at"]))
    seen, shown = set(), []
    for event in before:
        name = _event_name(event)
        if name in seen:
            continue
        seen.add(name)
        shown.append(f"{datetime.fromtimestamp(event['at'], IST):%H:%M:%S} {name}")
        if len(shown) == ENGINE_EVENTS_SHOWN:
            break
    more = len({_event_name(e) for e in before}) - len(shown)
    return "Windows just before it: " + "; ".join(shown) + (f" (and {more} more kinds)" if more > 0 else "") + "."


def windows_events(at: float) -> list[dict] | None:   # pragma: no cover - the Windows event logs
    """The System and Application events of the ENGINE_EVENTS_BEFORE_S before ``at`` that can explain a restart: every
    critical, error and warning row, Windows Error Reporting (its rows are informational), power and shutdown rows.
    None when the logs cannot be read (not Windows, PowerShell failed)."""
    if os.name != "nt":
        return None
    script = (
        f"$from = [DateTimeOffset]::FromUnixTimeSeconds({int(at) - ENGINE_EVENTS_BEFORE_S}).LocalDateTime; "
        f"$to = [DateTimeOffset]::FromUnixTimeSeconds({int(at) + 5}).LocalDateTime; "
        "Get-WinEvent -FilterHashtable @{LogName='System','Application'; StartTime=$from; EndTime=$to} -ErrorAction SilentlyContinue | "
        "Where-Object { $_.Level -in 1,2,3 -or $_.ProviderName -eq 'Windows Error Reporting' -or $_.ProviderName -like '*Kernel-Power*' "
        "-or $_.Id -in 1074,6005,6006,6008 } | ForEach-Object { $m = ([string]$_.Message) -replace '\\s+', ' '; "
        "if ($m.Length -gt 400) { $m = $m.Substring(0, 400) }; "
        "@(([DateTimeOffset]$_.TimeCreated).ToUnixTimeSeconds(), $_.ProviderName, $_.Id, $_.LevelDisplayName, $m) -join [char]9 }; "
        "exit 0")   # no double quote and no backtick in it; an empty window is exit 0 with no line
    try:
        out = hidden_run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_windows_events(out.stdout) if out.returncode == 0 else None


def engine_restart_step(now_ids: dict, prev_ids: dict, state: dict, new_state: dict, *, events_fn=None,
                        deploy_note: str = "", mark: tuple[str, float] | None = None) -> list[dict]:
    """One incident row per restart of the Docker engine or the WSL VM (``engine_restart``), with the Windows events
    just before it (``events_fn(at)``; None = not read, e.g. a dry run). A deploy's own restart is not one."""
    mine = dict(state.get("engine_restart") or {})
    new_state["engine_restart"] = mine
    found = engine_restart(now_ids, prev_ids)
    if found is None or found["at"] <= float(mine.get("at") or 0):
        return []
    mine["at"] = found["at"]
    if deploy_note or _planned_by(mark, found["started_at"]):
        return []
    events = events_fn(found["at"]) if events_fn is not None else None
    names = ", ".join(found["services"])
    return [{"service": "docker-engine", "action": "report",
             "reason": f"Docker started {len(found['services'])} services again in their old containers at "
                       f"{datetime.fromtimestamp(found['at'], IST):%H:%M:%S} IST ({names}): the Docker engine or the "
                       "WSL VM restarted (not a deploy, not a restart by this watchdog). "
                       + windows_event_words(events, found["at"])}]


def stall_reason(inspect: list[dict] | None, prev_ids: dict) -> str:
    """'' unless Docker is not answering: `docker ps` failed, or it lists no container of the stack that ran last time."""
    if inspect is None:
        return "docker not answering: `docker ps` failed or timed out"
    if not containers(inspect) and prev_ids:
        return f"docker not answering: 0 containers of {PROJECT} (the last run saw {len(prev_ids)})"
    return ""


INCIDENT_ACTIONS = ("handover", "report", "recreated")


def incident_key(report: dict) -> str:
    """What makes two incident rows the same condition: the actions and the levels, never times or byte counts."""
    acts = sorted((a.get("service", ""), a.get("action", ""), a.get("reason", "")) for a in report.get("actions") or []
                  if a.get("action") in INCIDENT_ACTIONS + ("restart", "owner-restart"))
    load_failed = str((report.get("ai_warm") or {}).get("result", "")).startswith("load failed")
    key = [acts, (report.get("disk") or {}).get("level"), (report.get("storage") or {}).get("state"),
           (report.get("kernel") or {}).get("level"), load_failed]
    if vm_low(report):   # owner 11 Nov 2026: a VM short of memory is its own condition (older rows keep their key)
        key.append("vm low")
    return json.dumps(key)


def vm_low(report: dict) -> bool:
    """Owner 11 Nov 2026: the WSL VM had less than VM_FREE_INCIDENT_MB free in this run (an incident row)."""
    return ((report.get("heavy_work") or {}).get("vm") or {}).get("level") == "low"


def write_incident(path: Path, report: dict) -> None:
    """Append the run's incident row, or, when the last row is the same condition (incident_key), rewrite that row with
    count + 1 and last_at: 60 identical minutes give one row with count 60."""
    key = incident_key(report)
    row = {**report, "repeat_key": key, "count": 1, "last_at": report["at"]}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as fh:
        fh.seek(0, os.SEEK_END)
        end = fh.tell()
        start = max(0, end - 262144)
        fh.seek(start)
        tail = fh.read()
        body = tail.rstrip(b"\n")
        cut = body.rfind(b"\n") + 1
        last_start = start + cut
        try:
            last = json.loads(body[cut:].decode("utf-8")) if body else None
        except ValueError:
            last = None
        if isinstance(last, dict) and last.get("repeat_key") == key and (cut > 0 or start == 0):
            row = {**row, "at": last.get("at", report["at"]), "count": int(last.get("count") or 1) + 1}
            fh.truncate(last_start)
        fh.seek(0, os.SEEK_END)
        fh.write((json.dumps(row) + "\n").encode("utf-8"))


def ai_state(rows: list[dict]) -> str:
    """T-1172: 'on' when an AI container is running, else 'off' (a normal state)."""
    return "on" if any(r.get("service") in ON_DEMAND and r.get("status") == "running" for r in rows) else "off"


# ── T-1221: the local model is loaded in market hours on trading days ─────────────────────────────────────────────────
# Owner 22 Oct: "default should be on in market hours and need basis when required". Under Docker nothing loaded the
# model at the window start (the 08:55 warm-up was a WSL timer), so every run checks: a verified session day, inside the
# warm window, the ai container running, Ollama answering on this host, and no successful load yet this IST day ->
# `ai-router warm --until <end>` in the container (the same load as `mm ai on`). G9 (24 Oct 2026): the window is the one
# hold rule (scripts/mm_policy.py day_window) over schedule anchors, so it is 08:55-15:45 on a regular day and
# 14:00-15:50 on Muhurat Sun 8 Nov 2026 (widened to the special session's span); --until tells ai that end, so no
# keep-alive lasts beyond it (ai/core/warm.py has no clock rule of its own).
# Owner decision 30 Oct 2026 (T-2459, replacing T-2206's 30-minute idle unload): the model is loaded ONCE per
# verified session day, so the first answer at the open is fast, and ai keeps it until the session end told here;
# the watchdog never loads it again that day (state `ai_warm_day`). The next
# question, or the board's Start AI, loads it when needed. A failed load is retried after AI_WARM_RETRY_S until one
# succeeds. An unknown or pending day is never warmed (fails closed).
AI_WARM_START = "CM_CAS.open-20m"    # 08:55 on a regular day: loaded before the 09:00 pre-open
AI_WARM_END = "FO.close+5m"          # 15:45 on a regular day: the change-freeze end
AI_WARM_RETRY_S = 600          # a failed load is retried after 10 minutes, not every run
IST = POLICY.session_module().IST   # the reader's zone (no second IST constant)
# T-1271: `mm ai off` (scripts/mm.ps1 -> deploy/docker/AiMode.ps1 Set-AiManualOff) writes this marker with the IST day;
# while it names today the market-hours load leaves the model unloaded for the rest of the window. `mm ai on` and the board's
# Start AI (ai POST /v1/model/warm; ai clears it in its data dir, the same folder) undo it. A marker for another day is
# ignored, so it lapses at the window end by itself.
MANUAL_OFF_FILE = Path("aiad-state") / "ai-manual-off"


def manual_off_day(data_root: Path = DATA_ROOT) -> str | None:
    """The IST day ('YYYY-MM-DD') of the last `mm ai off`, or None (no marker / unreadable: no manual off)."""
    try:
        body = json.loads((data_root / MANUAL_OFF_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    day = body.get("day") if isinstance(body, dict) else None
    return day if isinstance(day, str) else None


def _load_schedule():
    """The one session schedule (scripts/mm_policy.py session_reader over ops.conf CALENDAR_FILE), or None when it
    cannot load (then: no automatic warm; the freeze holds every weekday whole)."""
    try:
        return POLICY.session_reader(POLICY.load_conf())
    except Exception:   # noqa: BLE001 - an unreadable calendar means "no automatic load", never a crash
        return None


def ai_warm_decision(now: datetime, rows: list[dict], models: list[dict] | None, *, window: dict,
                     last_try: float | None = None, now_epoch: float | None = None,
                     manual_off: str | None = None, warmed_day: str | None = None) -> dict:
    """Pure. {"action": "warm" | "none", "reason", "name"?, "until"?}. ``window``: POLICY.day_window over
    AI_WARM_START / AI_WARM_END for the IST day (warm only on a verified session day: ``verified``). ``models``: Ollama
    /api/ps models, None = Ollama not answering. ``manual_off``: the IST day of the last `mm ai off` (T-1271); today's
    means no load for the rest of the window. ``warmed_day``: the IST day of the last successful load (T-2206); today's
    means no second load, so a model that unloaded from being idle stays unloaded until someone asks."""
    local = now.astimezone(IST)
    ai = next((r for r in rows if r.get("service") in ON_DEMAND and r.get("status") == "running"), None)
    if ai is None:
        return {"action": "none", "reason": "ai container not running"}
    if not window.get("verified"):
        why = "not a trading day" if not window.get("session") else f"day not verified ({window.get('state')})"
        return {"action": "none", "reason": why}
    (sh, sm), (eh, em) = (int(x) for x in window["start"].split(":")), (int(x) for x in window["end"].split(":"))
    start = local.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end = local.replace(hour=eh, minute=em, second=0, microsecond=0)
    if not (start <= local < end):
        return {"action": "none", "reason": "outside the market window"}
    if manual_off == local.date().isoformat():
        return {"action": "none", "reason": "turned off by hand today (mm ai off); mm ai on or Start AI loads it again"}
    if warmed_day == local.date().isoformat():
        return {"action": "none", "reason": "loaded once today already; the next question or Start AI loads it again"}
    if models is None:
        return {"action": "none", "reason": "Ollama not answering on this host"}
    if last_try is not None and now_epoch is not None and now_epoch - last_try < AI_WARM_RETRY_S:
        return {"action": "none", "reason": "load tried under 10 minutes ago"}
    return {"action": "warm", "name": ai["name"], "until": window["end"], "reason": "market window, first load today"}
def ollama_models(url: str = "http://127.0.0.1:11434", timeout: float = 3.0) -> list[dict] | None:
    import urllib.request
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/api/ps", timeout=timeout) as resp:   # noqa: S310 - fixed local URL
            body = json.loads(resp.read().decode("utf-8") or "{}")
        return [m for m in body.get("models") or [] if isinstance(m, dict)]
    except (OSError, ValueError):
        return None


HOST_DISK_FILE = "host-disk.json"   # collector.raw_capture.HOST_DISK_FILE reads it through its archive-outbox bind


def write_host_disk_facts(folder: Path, usage, now: float, conf: dict) -> dict:
    """16 Nov 2026 (storage audit): the raw capture's floor could not fire because the container sees the Docker disk
    (hundreds of GB free) while D:, which holds that disk file, fills. Each run writes the data drive's free space
    into the archive outbox, which the collector already binds read-only, so its raw spool stops under the floor
    (signal_engine.yaml capture.min_free_mb) and never the bars or the alert path. warn_gb = deploy/ops.conf
    DISK_FREE_FLOOR_GB (the watchdog's disk line warns there too)."""
    body = {"schema": "mm.host_disk.v1", "at": datetime.fromtimestamp(now, timezone.utc).isoformat(), "at_epoch": int(now),
            "drive": str(DATA_ROOT.anchor or ""), "free_gb": round(usage.free / 1024**3, 2),
            "total_gb": round(getattr(usage, "total", 0) / 1024**3, 2) or None, "warn_gb": float(conf.get("DISK_FREE_FLOOR_GB", 60))}
    if not Path(folder).is_dir():
        raise FileNotFoundError(str(folder))
    _write_atomic(Path(folder) / HOST_DISK_FILE, body)
    return body


def host_disk_facts_step(folder: Path, usage, now: float, conf: dict) -> dict:
    """T-3788 (review 17 Nov 2026: the write error was swallowed, so the raw capture's D: guard could switch off unseen):
    write the facts file and say what happened, never raising: {} when written, else {"host_facts_error": plain line}.
    The line goes into status.json for System; a failed write into an existing outbox (permissions, a full drive) also
    makes the run an incident row (a repeat raises its count). No outbox folder at all (a machine or test without the
    collector's archive bind) is the line only."""
    try:
        write_host_disk_facts(folder, usage, now, conf)
    except Exception as exc:   # noqa: BLE001 - never breaks a watchdog run; reported instead
        return {"host_facts_error": (f"the host drive's free space for the raw capture's disk guard could not be written to "
                                     f"{Path(folder) / HOST_DISK_FILE} ({type(exc).__name__}: {exc}"[:300]
                                     + "): the collector judges raw capture on its own disk view, which does not see D: fill"),
                "host_facts_incident": Path(folder).is_dir()}
    return {}


def disk_state(free_bytes: int, *, warn_gb: float, fail_gb: float) -> dict:
    free_gb = free_bytes / GIB
    level = "fail" if free_gb < fail_gb else "warn" if free_gb < warn_gb else "ok"
    return {"level": level, "free_gb": round(free_gb, 1), "warn_gb": warn_gb, "fail_gb": fail_gb}


def folder_sizes(root: Path) -> dict[str, int]:
    """Bytes per top-level data folder (T-810). Read-only walk; run once a day, not every check."""
    out: dict[str, int] = {}
    for child in sorted(p for p in root.iterdir() if p.is_dir()) if root.exists() else []:
        total = 0
        for dirpath, _dirs, files in os.walk(child):
            for name in files:
                try:
                    total += os.lstat(os.path.join(dirpath, name)).st_size
                except OSError:
                    pass
        out[child.name] = total
    return out


def storage_budget(samples: list[dict], free_bytes: int, *, days: int = 7, safety: float = 1.5) -> dict:
    """T-810 (master prompt 5.2): the laptop-offline buffer sized from MEASURED growth. ``samples``: one per IST day,
    {"day": "YYYY-MM-DD", "total": bytes}. Growth per day = the largest day-to-day increase seen (per elapsed day);
    budget = days x that x safety. Fewer than two samples: UNKNOWN (never a guessed number)."""
    pts = sorted((s["day"], s["total"]) for s in samples if isinstance(s.get("total"), int))
    # T-1117: a one-day spike that is gone the next day (19 Oct: 81 GB between 4.4 GB days, a transient file in a
    # data folder) is not growth. A sample more than 3x BOTH neighbours is dropped and named; the newest sample is
    # always kept, so real growth today still warns.
    spikes = [pts[i][0] for i in range(1, len(pts) - 1)
              if pts[i][1] > 3 * max(pts[i - 1][1], 1) and pts[i][1] > 3 * max(pts[i + 1][1], 1)]
    pts = [p for p in pts if p[0] not in spikes]
    if len(pts) < 2:
        return {"state": "UNKNOWN", "reason": "needs two daily size samples", "samples": len(pts)}
    from datetime import date as _d
    rates = []
    for (d0, b0), (d1, b1) in zip(pts, pts[1:]):
        gap = max(1, (_d.fromisoformat(d1) - _d.fromisoformat(d0)).days)
        rates.append(max(0, b1 - b0) / gap)
    peak = max(rates)
    budget = int(days * peak * safety)
    covers = None if peak <= 0 else round(free_bytes / peak, 1)
    state = "ok" if peak <= 0 or free_bytes >= budget else "warn"
    return {"state": state, "samples": len(pts), "peak_growth_mb_per_day": round(peak / 2**20, 1), "budget_days": days,
            "safety": safety, "budget_gb": round(budget / GIB, 2), "free_gb": round(free_bytes / GIB, 1), "covers_days": covers,
            "dropped_spikes": spikes}


SIZE_TREND_DAYS = 7   # T-3889: the window of the local-data folders' growth trend (daily sizes.jsonl samples)


def size_trend(samples: list[dict], *, days: int = SIZE_TREND_DAYS) -> dict:
    """T-3889: the local-data folders' growth in bytes per day over the newest ``days`` days of the daily samples
    (sizes.jsonl, {"day", "total"}): the newest total minus the oldest one inside the window, per elapsed day. It may
    be negative (a clean-up). Fewer than two days inside the window: None (never a guess). Pure."""
    from datetime import date as _d
    pts = sorted((s["day"], s["total"]) for s in samples
                 if isinstance(s, dict) and isinstance(s.get("total"), int) and isinstance(s.get("day"), str))
    if not pts:
        return {"bytes_per_day": None, "days": 0, "samples": 0}
    newest = _d.fromisoformat(pts[-1][0])
    inside = [p for p in pts if (newest - _d.fromisoformat(p[0])).days <= days]
    span = (newest - _d.fromisoformat(inside[0][0])).days
    if len(inside) < 2 or span <= 0:
        return {"bytes_per_day": None, "days": span, "samples": len(inside)}
    return {"bytes_per_day": round((inside[-1][1] - inside[0][1]) / span), "days": span, "samples": len(inside)}


def host_drive_facts(usage, drive: str, samples: list[dict], now: datetime) -> dict:
    """T-3889 (17 Nov 2026: System > Storage read "Docker data disk 951.7 GB free" while D: had 109 GB): the free
    space of the host drive that holds local-data and the Docker and WSL disk files, measured on the host, with the
    newest daily folder sizes (bytes per folder of local-data/docker, sizes.jsonl) and their trend. Pure."""
    newest = max((s for s in samples if isinstance(s, dict) and isinstance(s.get("folders"), dict)),
                 key=lambda s: str(s.get("day")), default=None)
    trend = size_trend(samples)
    return {"drive": str(drive or "").rstrip("\\/") or str(drive or ""), "free_bytes": int(usage.free),
            "total_bytes": int(getattr(usage, "total", 0)) or None, "measured_at": now.astimezone(timezone.utc).isoformat(),
            "folders": {k: v for k, v in (newest or {}).get("folders", {}).items() if isinstance(v, int)},
            "folders_day": (newest or {}).get("day"), "folders_growth_bytes_per_day": trend["bytes_per_day"],
            "folders_trend_days": trend["days"]}


def kernel_state(paged_bytes: int | None, handles: int | None, top: dict | None = None, *,
                 paged_warn_gb: float = 3.0, handles_warn: int = 2_000_000) -> dict:
    """20 Oct 2026 (owner: RAM 82% off market): a runaway process (a background `find /`) held 8.88 M handles and
    6.2 GB of Windows paged pool for 5.5 h. Warn above the limits and name the process holding the most handles. Pure."""
    if paged_bytes is None or handles is None:
        return {"level": "unknown"}
    paged_gb = round(paged_bytes / 1024 ** 3, 2)
    warn = paged_gb > paged_warn_gb or handles > handles_warn
    out = {"level": "warn" if warn else "ok", "paged_pool_gb": paged_gb, "handles": handles}
    if warn and top:
        out["top"] = top
    return out


def _perf_info():
    """Windows GetPerformanceInfo (pages; PageSize bytes each), or None off Windows / on a failed call."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class PerfInfo(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("CommitTotal", ctypes.c_size_t), ("CommitLimit", ctypes.c_size_t),
                    ("CommitPeak", ctypes.c_size_t), ("PhysicalTotal", ctypes.c_size_t), ("PhysicalAvailable", ctypes.c_size_t),
                    ("SystemCache", ctypes.c_size_t), ("KernelTotal", ctypes.c_size_t), ("KernelPaged", ctypes.c_size_t),
                    ("KernelNonpaged", ctypes.c_size_t), ("PageSize", ctypes.c_size_t), ("HandleCount", wintypes.DWORD),
                    ("ProcessCount", wintypes.DWORD), ("ThreadCount", wintypes.DWORD)]
    info = PerfInfo(); info.cb = ctypes.sizeof(info)
    return info if ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info), info.cb) else None


def windows_free_pct() -> float | None:
    """T-1665: Windows free (available) physical memory in percent of the total; None off Windows."""
    info = _perf_info()
    if info is None or not info.PhysicalTotal:
        return None
    return round(100.0 * info.PhysicalAvailable / info.PhysicalTotal, 1)


def windows_memory_mb() -> tuple[float | None, float | None]:
    """T-3202: Windows (available MB, total MB) of physical memory; Nones off Windows."""
    info = _perf_info()
    if info is None or not info.PhysicalTotal:
        return None, None
    page_mb = info.PageSize / (1024 * 1024)
    return info.PhysicalAvailable * page_mb, info.PhysicalTotal * page_mb


def windows_kernel(find_top: bool = False) -> tuple[int | None, int | None, dict | None]:
    """(paged pool bytes, total handles, {name, pid, handles} of the biggest holder when asked); Nones off Windows."""
    info = _perf_info()
    if info is None:
        return None, None, None
    import ctypes
    from ctypes import wintypes
    top = None
    if find_top:
        k32 = ctypes.windll.kernel32
        pids = (wintypes.DWORD * 4096)(); got = wintypes.DWORD()
        if ctypes.windll.psapi.EnumProcesses(ctypes.byref(pids), ctypes.sizeof(pids), ctypes.byref(got)):
            best = (0, 0, "")
            for pid in pids[:got.value // ctypes.sizeof(wintypes.DWORD)]:
                h = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
                if not h:
                    continue
                try:
                    n = wintypes.DWORD()
                    if k32.GetProcessHandleCount(h, ctypes.byref(n)) and n.value > best[0]:
                        buf = ctypes.create_unicode_buffer(260); size = wintypes.DWORD(260)
                        name = buf.value if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else "?"
                        best = (n.value, pid, name)
                finally:
                    k32.CloseHandle(h)
            if best[0]:
                top = {"name": best[2].split("\\")[-1], "pid": best[1], "handles": best[0], "path": best[2]}
    return info.KernelPaged * info.PageSize, info.HandleCount, top


# 20 Oct 2026: after `wsl --shutdown` Docker Desktop kept the containers healthy but stopped forwarding their published
# ports, so the owner's browser got "connection refused" while every health check (inside the container) passed.
PUBLISHED = {"web": int(PROD["port"])}   # compose service -> 127.0.0.1 port on Windows


def port_open(port: int, host: str = "127.0.0.1", timeout: float = 3.0) -> bool:
    import socket
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def port_actions(rows: list[dict], state: dict, now: float, probe=port_open, *, fail_limit: int = 3,
                 budget: int = 3) -> list[dict]:
    """A running, healthy container whose published port refuses from Windows: restart it (re-registers the port).
    T-3499 (review 13 Nov 2026: one failed 3 s probe restarted web every run, in session too, dropping the Desk): the
    same rule as an unhealthy container (decide): ``fail_limit`` refusing runs in a row before a restart, at most
    ``budget`` restarts of the container per hour (the one ``restarts`` list decide keeps, so health and port restarts
    share it), then a handover. Mutates ``state`` (decide's new state): its counter is ``fails['<service>:port']``."""
    out = []
    fails = state.setdefault("fails", {})
    restarts = state.setdefault("restarts", {})
    for row in rows:
        svc = row.get("service", "")
        port = PUBLISHED.get(svc)
        if not (port and row.get("status") == "running" and row.get("health") == "healthy"):
            continue
        key = f"{svc}:port"
        if probe(port):
            fails.pop(key, None)
            continue
        fails[key] = fails.get(key, 0) + 1
        why = f"published port {port} refuses connections from Windows while the container is healthy"
        if fails[key] < fail_limit:
            out.append({"name": row["name"], "service": svc, "action": "wait", "fails": fails[key],
                        "reason": f"{why} ({fails[key]}/{fail_limit})"})
            continue
        recent = [t for t in restarts.get(svc, []) if now - t < HOUR]
        if len(recent) >= budget:
            out.append({"name": row["name"], "service": svc, "action": "handover",
                        "reason": f"{why}, and {budget} restarts in the last hour: a human must look"})
            continue
        restarts[svc] = recent + [now]
        fails[key] = 0
        out.append({"name": row["name"], "service": svc, "action": "restart", "diagnose": False,
                    "reason": f"{why} for {fail_limit} runs"})
    return out


# P4: the ideas service's own readiness body, read inside its container (no published port): "degraded" names a loop
# that is alive but not doing its work (e.g. ideas_fast_pass). Reported as an incident, never a restart.
# T-1532: its port from the services.json row (compose.yaml's --port is checked against it).
READY_SERVICE = "ideas"
READY_URL = f"http://127.0.0.1:{next(s['port'] for s in SERVICES if s['name'] == READY_SERVICE)}/health/ready"
# T-1532: a body with no degraded loop is trusted for this long for the same container, so a healthy minute costs no
# `docker exec` (one every 5 runs); a degraded body is read again every run, so its recovery shows within a minute.
READY_PROBE_EVERY_S = 300
_READY_READ = ("import sys, urllib.request as u, urllib.error as e\n"
               "try:\n b = u.urlopen(sys.argv[1], timeout=5).read()\n"
               "except e.HTTPError as x:\n b = x.read()\n"
               "sys.stdout.write(b.decode('utf-8', 'replace'))")


def degraded_actions(service: str, body: dict | None) -> list[dict]:
    """P4 (pure): one ``report`` action naming every degraded loop in a /health/ready body; none when it is absent."""
    detail = [d for d in (body or {}).get("degraded_detail") or [] if isinstance(d, dict) and d.get("name")]
    names = [d["name"] for d in detail] or [str(n) for n in (body or {}).get("degraded") or []]
    if not names:
        return []
    why = {d["name"]: str(d.get("reason") or "") for d in detail}
    text = "; ".join(f"{n} ({why[n]})" if why.get(n) else n for n in names)
    return [{"service": service, "action": "report", "degraded": names, "reason": f"degraded: {text}"[:300]}]


def read_ready(name: str) -> dict | None:
    """The ideas /health/ready JSON, read with the container's own python; None when it cannot be read."""
    try:
        out = _docker("exec", name, "python", "-c", _READY_READ, READY_URL, timeout=20)
        return json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def cached_ready_reader(state: dict, new_state: dict, ids: dict, now: float, reader=read_ready):
    """T-1532: ``reader`` behind a cache in state.json (``ready_probe``: container id + time of the last body that named
    no degraded loop). The same container within READY_PROBE_EVERY_S -> no probe; a new container (deploy, restart),
    an older entry, a degraded or unreadable body -> probe now."""
    def read(name: str) -> dict | None:
        cid = (ids.get(READY_SERVICE) or {}).get("id", "")
        last = state.get("ready_probe") or {}
        try:
            fresh = bool(cid) and last.get("id") == cid and 0 <= now - float(last.get("at") or 0) < READY_PROBE_EVERY_S
        except (TypeError, ValueError):
            fresh = False
        if fresh:
            new_state["ready_probe"] = last
            return {"ready": True, "degraded": []}
        body = reader(name)
        if body is not None and not degraded_actions(READY_SERVICE, body) and cid:
            new_state["ready_probe"] = {"id": cid, "at": now}
        else:
            new_state.pop("ready_probe", None)
        return body
    return read


def ready_actions(rows: list[dict], reader=read_ready) -> list[dict]:
    """P4: a running, healthy ideas container whose readiness body says degraded -> one report action."""
    for row in rows:
        if row.get("service") == READY_SERVICE and row.get("status") == "running" and row.get("health") == "healthy":
            body = reader(row["name"])
            return [{**a, "name": row["name"]} for a in degraded_actions(READY_SERVICE, body)]
    return []


def _flag_text(flag: Path) -> str:
    """The maintenance flag's text ('deploy <sha>', written by Run-Docker.ps1), one line, for a recreation row."""
    try:
        return " ".join(flag.read_text(encoding="utf-8-sig").split())[:80]
    except OSError:
        return ""


def maintenance_active(flag: Path, now: float) -> bool:
    try:
        return now - flag.stat().st_mtime < MAINTENANCE_MAX_S
    except OSError:
        return False


# 11 Nov 2026 review: Run-Docker.ps1 writes the maintenance flag and removes it when it ends; a Run-Docker killed on
# the way (a PC restart, a closed console) left it, and for MAINTENANCE_MAX_S the watchdog healed nothing, started
# nothing and saved no state. Every writer of the flag holds Run-Docker's machine-wide mutex (RunDockerLock.ps1) for its
# whole run, and a deploy, rollback or hotfix also holds the deploy lock: a fresh flag with neither held belongs to no
# running process and is ignored (one incident row names it).
RUN_DOCKER_MUTEX = r"Global\MarketMind-RunDocker"


def run_docker_running(name: str = RUN_DOCKER_MUTEX) -> bool | None:   # pragma: no cover - a Windows kernel object
    """Is a Run-Docker.ps1 running now (its named mutex exists)? None when this cannot be told (not Windows)."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenMutexW.restype = wintypes.HANDLE
    k32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    handle = k32.OpenMutexW(0x00100000, False, name)   # SYNCHRONIZE
    if handle:
        k32.CloseHandle(handle)
        return True
    return ctypes.get_last_error() == 5                 # access denied: it exists (another user's process)


def maintenance_state(flag: Path, now: float, *, lock_held: bool, run_docker=run_docker_running) -> tuple[bool, str]:
    """(the flag pauses this run, why it is ignored or ''). A fresh flag counts only while a Run-Docker or a deploy
    lock holder runs; when that cannot be told (not Windows) the age rule alone decides, as before."""
    if not maintenance_active(flag, now):
        return False, ""
    if lock_held:
        return True, ""
    running = run_docker()
    if running is False:
        return False, (f"the maintenance flag ({_flag_text(flag) or 'no text'}) is left over: no Run-Docker and no "
                       "deploy holds a lock; the watchdog no longer waits for it (local-data\\docker\\watchdog\\maintenance)")
    return True, ""


# ── T-1519: restarts the owner asks for on System › Health ─────────────────────────────────────────────────────────
# Owner 23 Oct: "if any service is failing user should get details on how to restart it or just a button for it". The
# button never reaches Docker: ideas only validates the request and writes ONE file, <data root>/restart-requests/
# pending.json (the only folder it may write outside its own stores). This host watchdog, which already runs docker,
# reads that file as untrusted data each run, re-checks every rule itself and runs only `docker restart
# marketmind-prod-<service>` for a name in services.json whose container it sees. Nothing from the file reaches argv
# except that matched name. The outcome is published in <state>/restarts.json (ideas mounts it read-only) with the
# allow-list, each service's cost (services.json "restart") and the command, and audited as one incidents.jsonl row.
REQUESTS_DIRNAME = "restart-requests"
PENDING_FILE = "pending.json"
TAKEN_FILE = "taken.json"          # the last decided request, kept for a look by hand
RESTARTS_FILE = "restarts.json"
REQUEST_MAX_BYTES = 4096
REQUEST_MAX_AGE_S = 600            # a request the watchdog did not see within 10 minutes is refused, never run late
OWNER_RESTART_BUDGET = 2           # deploy/ops.conf OWNER_RESTART_BUDGET: per service per rolling hour
RESULTS_KEPT = 20
SESSION_GUARDED_EXTRA = {"ideas"}   # besides the capture services: in session its cold caches delay ideas and alerts
OWNER_RESTART_ACTION = "owner-restart"


def restart_command(service: str) -> str:
    """The exact command a person runs by hand for the same restart (docs/COMMANDS.md, PowerShell on the PC)."""
    return f"docker restart {PROJECT}-{service}"


def session_guarded(service: str) -> bool:
    return any(s["name"] == service and s["capture"] for s in SERVICES) or service in SESSION_GUARDED_EXTRA


def _parse_iso(raw) -> datetime | None:
    if not isinstance(raw, str) or not raw:
        return None
    try:
        at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def parse_request(raw: bytes | None) -> tuple[dict | None, str]:
    """The pending file as untrusted data -> (request, '') or (None, why). Only these fields are kept, each checked."""
    import re
    if raw is None:
        return None, ""
    if len(raw) > REQUEST_MAX_BYTES:
        return None, f"request file is over {REQUEST_MAX_BYTES} bytes"
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, "request file is not JSON"
    if not isinstance(body, dict):
        return None, "request file is not a JSON object"
    rid, service = body.get("id"), body.get("service")
    if not isinstance(rid, str) or not re.fullmatch(r"[0-9a-f]{16,32}", rid):
        return None, "request id is missing or malformed"
    if not isinstance(service, str) or service not in {s["name"] for s in SERVICES}:
        return None, "service is not in deploy/docker/services.json"
    at = _parse_iso(body.get("requested_at"))
    if at is None:
        return None, "requested_at is missing or not a time"
    confirmed = body.get("confirm_in_session", False)
    if not isinstance(confirmed, bool):
        return None, "confirm_in_session is not true or false"
    reason = body.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return None, "reason is missing"
    reason = " ".join(redact(reason[:200]).split())
    return {"id": rid, "service": service, "requested_at": at.astimezone(timezone.utc).isoformat(), "reason": reason,
            "confirm_in_session": confirmed, "by": "owner (System > Health)"}, ""


def owner_restart_decision(req: dict, now: datetime, *, in_session: bool, recent: list[datetime],
                           budget: int, present: set[str], freeze: tuple[str, str], blocked: str = "") -> dict:
    """Pure. {"outcome": "restart" | "refused", "reason"}. ``in_session``: inside the freeze window on a day that is or
    may be a session (freeze_now: an unreadable calendar counts as one, so a guarded restart then needs the
    confirmation). ``recent``: this service's owner restarts (done or failed)
    in the last hour; ``present``: services with a container; ``blocked``: why nothing may run now (a deploy, Docker
    not answering, the watchdog restarted it this run), '' when free."""
    svc = req["service"]
    age = (now - _parse_iso(req["requested_at"])).total_seconds()
    if age > REQUEST_MAX_AGE_S:
        return {"outcome": "refused", "reason": f"expired: asked {int(age // 60)} min ago, the limit is "
                                                f"{REQUEST_MAX_AGE_S // 60} min (the watchdog did not run); ask again"}
    if blocked:
        return {"outcome": "refused", "reason": blocked}
    if svc not in present:
        return {"outcome": "refused", "reason": f"no {PROJECT}-{svc} container: a restart cannot start it (run a deploy)"}
    if svc in FEED and in_session:   # T-2123: no override; the collector changes only off-market
        return {"outcome": "refused", "reason": f"{svc} is the collector: never restarted {freeze[0]}-{freeze[1]} IST "
                                                "on a trading day (an alert instead; off-market: mm deploy collector)"}
    if session_guarded(svc) and in_session and not req["confirm_in_session"]:
        return {"outcome": "refused", "reason": f"{svc} is not restarted {freeze[0]}-{freeze[1]} IST on a trading day "
                                                f"without the owner's in-session confirmation of the cost"}
    window = [t for t in recent if (now - t).total_seconds() < HOUR]
    if len(window) >= budget:
        return {"outcome": "refused", "reason": f"restart budget used: {len(window)} owner restarts of {svc} in the "
                                                f"last hour (limit {budget}); look at its log before another"}
    return {"outcome": "restart", "reason": "all rules passed"
            + (" (in-session cost confirmed by the owner)" if req["confirm_in_session"] else "")}


def _read_json(path: Path) -> dict:
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        return body if isinstance(body, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_atomic(path: Path, body: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body), encoding="utf-8")
    os.replace(tmp, path)


# T-3498 (review 13 Nov 2026): state.json was written in place (the task has a 5-minute kill) and a parse error silently
# became {}: the restart budgets, the failure counters and the rest / start / nightly records reset with no trace.
STATE_SERVICE = "watchdog-state"


def state_backup(state_file: Path) -> Path:
    return state_file.with_name(state_file.name + ".bak")


def load_state(state_file: Path) -> tuple[dict, dict | None]:
    """(state, incident action or None). A missing file is the first run ({}); an unreadable or torn one falls back to
    the last good copy (<state>.bak) and is one ``report`` action naming what happened."""
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError(f"not a JSON object ({type(state).__name__})")
        return state, None
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError) as exc:
        why = f"{type(exc).__name__}: {exc}"[:160]
    bak = state_backup(state_file)
    try:
        state = json.loads(bak.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError):
        return {}, {"service": STATE_SERVICE, "action": "report",
                    "reason": f"{state_file.name} unreadable ({why}) and no readable {bak.name}: restart budgets and "
                              "rest / start / nightly records start empty"}
    return state, {"service": STATE_SERVICE, "action": "report",
                   "reason": f"{state_file.name} unreadable ({why}): the last good copy {bak.name} is used"}


def save_state(state_file: Path, body: dict, *, previous: dict | None) -> None:
    """Whole file or none (tmp + os.replace); the state this run started from, when it was good, is kept as .bak."""
    if previous:
        _write_atomic(state_backup(state_file), previous)
    _write_atomic(state_file, body)


def owner_restart_step(rows: list[dict], actions: list[dict], conf: dict, now: float, *, dry_run: bool, blocked: str,
                       data_root: Path = DATA_ROOT, docker=None, schedule_fn=None, sleep=time.sleep) -> dict:
    """Side effects around owner_restart_decision. Returns {"action": incident action or None, "body": the restarts.json
    body}. The pending file is consumed (renamed to taken.json) once decided, so a request runs at most once; a dry run reads only."""
    docker = docker or _docker
    at = datetime.fromtimestamp(now, timezone.utc)
    state_dir = data_root / "watchdog"
    previous = _read_json(state_dir / RESTARTS_FILE)
    results = [r for r in previous.get("results") or [] if isinstance(r, dict)][-RESULTS_KEPT:]
    budget = max(1, _int(conf, "OWNER_RESTART_BUDGET", OWNER_RESTART_BUDGET))
    held = freeze_now(at, conf, schedule_fn or _load_schedule)   # the change freeze, one rule (T-1516, G9)
    session_now = bool(held["held"])
    freeze = (held["start"], held["end"]) if held["start"] else ("", "")   # today's window ('' on a closed day)
    pending = data_root / REQUESTS_DIRNAME / PENDING_FILE
    raw, not_plain = None, ""
    try:
        mode = os.lstat(pending).st_mode
    except OSError:
        mode = None
    if mode is not None and not stat.S_ISREG(mode):
        # a link would make this host process read a file of the container's choosing: refused, never followed
        raw, not_plain = b"", "request file is not a plain file (a link or a folder), not read"
    elif mode is not None:
        try:
            with open(pending, "rb") as handle:
                raw = handle.read(REQUEST_MAX_BYTES + 1)   # bounded: parse_request refuses anything longer
        except OSError:
            raw = None
    action = None
    if raw is not None:
        req, bad = (None, not_plain) if not_plain else parse_request(raw)
        if req is None:
            result = {"id": "", "service": "", "outcome": "refused", "reason": f"unreadable request: {bad}"}
        else:
            svc = req["service"]
            recent = [t for r in results if r.get("service") == svc and r.get("outcome") in ("done", "failed")
                      for t in [_parse_iso(r.get("decided_at"))] if t]
            healed = any(a.get("service") == svc and a.get("action") == "restart" for a in actions)
            decision = owner_restart_decision(
                req, at, in_session=session_now, recent=recent, budget=budget,
                present={r["service"] for r in rows if r.get("name") == f"{PROJECT}-{r.get('service')}"},
                blocked=blocked or ("the watchdog restarted it this run" if healed else ""), freeze=freeze)
            result = {**{k: v for k, v in req.items() if k != "reason"}, "reason_given": req["reason"],
                      "outcome": decision["outcome"], "reason": decision["reason"]}
            if decision["outcome"] == "restart" and not dry_run:
                name = f"{PROJECT}-{svc}"
                if svc in DIAG_SERVICES:
                    result["diagnostics"] = str(diagnose(name, state_dir / "diagnostics",
                                                         at.strftime("%Y%m%dT%H%M%SZ"), docker=docker, sleep=sleep))
                done = docker("restart", name, timeout=120)
                result["outcome"] = "done" if done.returncode == 0 else "failed"
                result["reason"] = (f"restarted ({decision['reason']})" if done.returncode == 0
                                    else f"docker restart failed: {redact(done.stderr.strip()[:200])}")
        result["decided_at"] = at.isoformat()
        if dry_run:
            result["skipped"] = "dry run"
        else:
            results = (results + [result])[-RESULTS_KEPT:]
            try:   # consumed by a rename, never deleted (this watchdog deletes nothing): it can never run twice
                os.replace(pending, pending.with_name(TAKEN_FILE))
            except OSError:
                pass
        # the audit row: who asked, why, what was decided (the reason text is redacted and cut in parse_request)
        action = {"service": result.get("service") or "restart-request", "action": OWNER_RESTART_ACTION,
                  "request_id": result.get("id", ""), "outcome": result["outcome"],
                  "confirm_in_session": bool(result.get("confirm_in_session")),
                  "reason": f"owner restart {result['outcome']} (request {result.get('id') or '?'}): {result['reason']}"
                            + (f"; asked because: {result['reason_given']}" if result.get("reason_given") else "")}
    interval = 60 * max(1, _int(conf, "WIN_WATCHDOG_INTERVAL_MINUTES", 2))
    seen = {a.get("service"): a.get("reason") for a in actions if a.get("action") in ("report", "handover", "restart", "wait", STOPPED_ACTION)}
    body = {
        "schema": "mm.owner_restarts.v1", "checked_at": at.isoformat(), "interval_seconds": interval,
        "services": [{"name": s["name"], "capture": s["capture"], "tier": s["tier"], "cost": s.get("restart", ""),
                      "command": restart_command(s["name"]), "session_guarded": session_guarded(s["name"]),
                      "watchdog_saw": seen.get(s["name"]) or ""} for s in SERVICES],
        "rules": {"budget_per_hour": budget, "freeze_ist": f"{freeze[0]}-{freeze[1]}" if freeze[0] else "",
                  "in_session_now": session_now, "request_max_age_seconds": REQUEST_MAX_AGE_S},
        "results": results,
    }
    return {"action": action, "body": body}


# ── T-2126: a service problem becomes ONE critical alert (owner 28 Oct) ──────────────────────────────────────────────
# Each run the watchdog turns its own actions into incidents, one per service problem (a container: unhealthy, down,
# restarted, restart failed, restart budget used; the collector's price stream: down or silent in session), and publishes
# them in <state>/service-alerts.json (the read-only folder ideas already mounts for restarts.json). ideas'
# alert producer (core/ideas/alerts/ops_facts.py) reports each incident to the ONE alert service as a CRITICAL fact
# and resolves it once the incident is gone. A file, not an HTTP write: this host process holds no service token (a
# secret) and ideas has no published port. An incident keeps its id and start time until the service is healthy
# again, so one problem is one alert however many runs it lasts; a later problem is a new incident.
SERVICE_ALERTS_FILE = "service-alerts.json"
SERVICE_ALERTS_SCHEMA = "mm.service_alerts.v1"
STAGE_RANK = {"unhealthy": 1, "down": 2, "stream_down": 2, "restarted": 3, "restart_failed": 4, "budget_exhausted": 5}
UNHEALTHY_ALERT_RUNS = 2           # one unhealthy run is often a slow health check: the alert waits for the second
STREAM_SERVICE = "collector"    # the collector: the one Kite tick stream (services.json capture)
STREAM_HEALTH_URL = "http://127.0.0.1:8005/health"   # its /health (compose.yaml healthcheck), read inside the container
STREAM_REASONS = ("WEBSOCKET_", "NO_RECENT_TICKS")   # collector/health.py: stream down / no ticks while session_open


def _stage_of(action: dict) -> tuple[str, str, str] | None:
    """(stage, what failed, restarted by) for one watchdog action, or None when it is not a service problem."""
    kind, reason = action.get("action"), str(action.get("reason") or "")
    if kind == "restart":
        result = str(action.get("result") or "")
        if result.startswith("restarted"):
            return "restarted", reason, "watchdog"
        if result.startswith("restart failed"):
            return "restart_failed", f"{reason}; {result}", ""
        return None                                    # skipped (dry run, maintenance): a deploy, not a problem
    if kind == "handover":
        return "budget_exhausted", reason, ""
    if kind == "wait":
        return ("unhealthy", reason, "") if int(action.get("fails") or 0) >= UNHEALTHY_ALERT_RUNS else None
    if kind == "stream":
        return "stream_down", reason, ""
    if kind == "report" and reason.startswith("container"):   # crashed / exited / missing; never 'degraded: ...'
        if reason.startswith("container crashed and Docker restarted it"):
            return "restarted", reason, "docker"
        return "down", reason, ""
    return None


def stream_actions(rows: list[dict], reader) -> list[dict]:
    """The collector's price stream in session: one ``stream`` action when its /health body says the session is open
    and the WebSocket is not connected or has sent no tick lately (the engine's own rule and clock)."""
    row = next((r for r in rows if r.get("service") == STREAM_SERVICE and r.get("status") == "running"
                and r.get("health") == "healthy"), None)
    if row is None:
        return []                                      # down or unhealthy: the container incident covers it
    body = reader(row["name"])
    if not isinstance(body, dict) or not body.get("session_open"):
        return []
    parts = [p.strip() for p in str(body.get("reason") or "").split(";")]
    hits = [p for p in parts if p.startswith(STREAM_REASONS)]
    if not hits:
        return []
    age = body.get("last_tick_age_s")
    text = "price stream down: " + ", ".join(hits) + (f" (last tick {age} s ago)" if age is not None else "")
    return [{"service": STREAM_SERVICE, "name": row["name"], "action": "stream", "reason": text[:300]}]


def read_stream(name: str) -> dict | None:
    """The collector's /health JSON, read with the container's own python (like read_ready); None when unreadable."""
    try:
        out = _docker("exec", name, "python", "-c", _READY_READ, STREAM_HEALTH_URL, timeout=20)
        return json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def service_incidents(prev: dict, actions: list[dict], rows: list[dict], at: str, *, in_session: bool) -> dict:
    """Pure. The open incidents after this run: {key: incident}; key = the service, or '<service>:stream'. A problem this
    run opens or updates its incident (the id and start stay; the stage is the worst seen); an incident with no problem
    this run stays open until its container is running and healthy (or has no health check); a stream incident ends with
    the first run that does not see it. ``in_session``: the change freeze holds (no restart button for a capture service)."""
    capture = {s["name"]: bool(s["capture"]) for s in SERVICES}
    found: dict[str, tuple[str, str, str]] = {}
    for a in actions:
        stage = _stage_of(a)
        svc = str(a.get("service") or "")
        if stage is None or svc not in capture:
            continue
        key = f"{svc}:stream" if stage[0] == "stream_down" else svc
        if key not in found or STAGE_RANK[stage[0]] > STAGE_RANK[found[key][0]]:
            found[key] = stage
    healthy = {r["service"] for r in rows if r.get("status") == "running" and r.get("health") in ("healthy", None, "")}
    out = {}
    for key, inc in (prev or {}).items():
        if key not in found and isinstance(inc, dict):
            if (inc.get("kind") == "stream") or inc.get("service") in healthy:
                continue                                   # healthy again: resolved
            out[key] = inc
    for a in actions:   # T-1519: the owner's restart of a service that has an open incident
        svc = str(a.get("service") or "")
        if a.get("action") == OWNER_RESTART_ACTION and svc in out and svc not in found and a.get("outcome") in ("done", "failed"):
            found[svc] = (("restarted", out[svc].get("reason") or "", "owner") if a["outcome"] == "done"
                          else ("restart_failed", str(a.get("reason") or ""), ""))
    for key, (stage, reason, by) in found.items():
        svc = key.split(":", 1)[0]
        old = (prev or {}).get(key) if isinstance((prev or {}).get(key), dict) else None
        inc = dict(old) if old else {"id": f"{svc}-{at}", "service": svc, "since": at, "restarted": False,
                                     "restarted_at": None, "restarted_by": None}
        inc.update(kind="stream" if stage == "stream_down" else "container", capture=capture[svc], updated_at=at,
                   reason=redact(reason)[:300])
        worse = old is None or STAGE_RANK[stage] >= STAGE_RANK.get(str(old.get("stage")), 0)
        inc["stage"] = stage if worse or by else old["stage"]   # a restart that worked is the newest truth
        if by:
            inc.update(restarted=True, restarted_at=at, restarted_by=by)
        out[key] = inc
    for inc in out.values():
        inc["restart_offer"] = inc["kind"] == "container" and not (inc["capture"] and in_session)
    return out


def service_alerts_body(incidents: dict, at: str, *, in_session: bool) -> dict:
    return {"schema": SERVICE_ALERTS_SCHEMA, "checked_at": at, "in_session": bool(in_session),
            "incidents": sorted(incidents.values(), key=lambda i: (str(i.get("since")), str(i.get("id"))))}


# ── side effects ─────────────────────────────────────────────────────────────────────────────────────────────────────
# T-1031/T-1691: on Windows every console child (docker.exe, wsl.exe) opens its own window unless told not to; this
# task runs every minute, so each unhidden child flashed a console on the owner's desktop. Every child goes through here.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def hidden_run(argv: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(argv, creationflags=NO_WINDOW, **kwargs)


def _docker(*args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    return hidden_run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                      timeout=timeout, check=False)


def inspect_project() -> list[dict] | None:
    """`docker inspect` of every container of the project; None when Docker does not answer (T-1497: a failed or hung
    `docker ps` is a stall, not an empty stack)."""
    try:
        ids = []
        for project in (PROJECT, FEED_PROJECT):   # T-2123: the app project and the collector's own project
            ps = _docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={project}")
            if ps.returncode != 0:
                return None
            ids += ps.stdout.split()
        if not ids:
            return []
        out = _docker("inspect", *ids)   # a container removed meanwhile (a deploy) fails the call but prints the others
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        rows = json.loads(out.stdout) if out.stdout.strip() else ([] if out.returncode == 0 else None)
    except ValueError:
        return None
    return None if rows is None else compose_made(rows)


# 4 Nov 2026 21:35 IST: an agent's ad-hoc `docker run --rm marketmind/jobs:prod` (a backtest variant) cleared the
# night's resting marker and read as "jobs recreated" + "ai container missing": compose bakes the project and service
# labels into the IMAGE, so every container of that image matches the project filter. Only compose stamps a container
# with its container-number (and config-hash); a plain `docker run` of the image has neither.
COMPOSE_MADE_LABEL = "com.docker.compose.container-number"


def compose_made(inspect: list[dict]) -> list[dict]:
    """The `docker inspect` rows of containers Docker Compose created (services and `compose run` one-offs)."""
    return [c for c in inspect or [] if COMPOSE_MADE_LABEL in ((c.get("Config") or {}).get("Labels") or {})]


def diagnose(name: str, diag_dir: Path, stamp: str, *, docker=None, sleep=time.sleep) -> Path:
    """SIGUSR1 (faulthandler dump of every thread, T-793), then the last 10 minutes of the log to a file."""
    docker = docker or _docker
    docker("kill", "-s", "USR1", name, timeout=15)
    sleep(3)
    logs = docker("logs", "--since", "10m", name, timeout=60)
    diag_dir.mkdir(parents=True, exist_ok=True)
    path = diag_dir / f"{stamp}-{name}.log"
    path.write_text(redact(logs.stdout + logs.stderr), encoding="utf-8")   # T-490: never raw
    return path


def warm_step(rows: list[dict], state: dict, new_state: dict, conf: dict, now: float, *, dry_run: bool,
              models_fn=None, schedule_fn=_load_schedule, docker=None, data_root: Path = DATA_ROOT) -> dict:
    """T-1221 side effects around ai_warm_decision: Ollama is only asked when the ai container runs inside the day's
    warm window (POLICY.day_window over AI_WARM_START / AI_WARM_END: a special session's span included, G9); the load
    runs `ai-router warm --until <window end>` in the ai container. ``new_state['ai_warm_try']`` carries the last
    attempt so a failure is retried after AI_WARM_RETRY_S; ``new_state['ai_warm_day']`` carries the IST day of the last
    successful load, so the model is loaded once per session day (T-2206)."""
    docker = docker or _docker
    models_fn = models_fn or (lambda: ollama_models(conf.get("OLLAMA_HOST_URL", "http://127.0.0.1:11434")))
    last_try = state.get("ai_warm_try")
    if last_try is not None:
        new_state["ai_warm_try"] = last_try
    warmed_day = state.get("ai_warm_day")
    if warmed_day is not None:
        new_state["ai_warm_day"] = warmed_day
    at = datetime.fromtimestamp(now, timezone.utc)
    off = manual_off_day(data_root)
    if not any(r.get("service") in ON_DEMAND and r.get("status") == "running" for r in rows):
        return {"action": "none", "reason": "ai container not running"}       # cheap: no calendar, no Ollama
    schedule = schedule_fn()
    if schedule is None:
        return {"action": "none", "reason": "market calendar could not load (core/shared/session.py)"}
    try:   # G9: the one hold rule decides the day and the window
        window = POLICY.day_window(at.astimezone(IST).date(), AI_WARM_START, AI_WARM_END, schedule)
    except Exception:   # noqa: BLE001 - a reader that cannot answer means "no automatic load", never a crash
        return {"action": "none", "reason": "market calendar could not answer for today (core/shared/session.py)"}
    pre = ai_warm_decision(at, rows, [], window=window, manual_off=off, warmed_day=warmed_day)
    if pre["action"] == "none":
        return pre                           # Ollama is not asked outside the window or after the day's load
    decision = ai_warm_decision(at, rows, models_fn(), window=window, last_try=last_try, now_epoch=now, manual_off=off,
                                warmed_day=warmed_day)
    if decision["action"] != "warm":
        return decision
    if dry_run:
        return {**decision, "skipped": "dry run or maintenance"}
    new_state["ai_warm_try"] = now
    result = docker("exec", decision["name"], "ai-router", "warm", "--until", decision["until"], timeout=240)
    if result.returncode == 0:
        new_state["ai_warm_day"] = at.astimezone(IST).date().isoformat()
    done = "switched off" if "status: off" in str(getattr(result, "stdout", "")) else "loaded"
    decision["result"] = done if result.returncode == 0 else f"load failed: {redact(result.stderr.strip()[:200])}"
    return decision


def ai_unload_decision(rows: list[dict], models: list[dict] | None, heavy_why: str) -> dict:
    """Pure (owner 17 Nov 2026 night: the night configuration; the release gate was refused at 4.4 GB free Windows
    memory while the local AI model held ~7 GB beside a heavy night job): while a heavy job RUNS in the jobs container
    (heavy_why 'running: ...', jobs_heavy_why), a model loaded in Ollama is unloaded, so the jobs and the tests have the
    memory. The next question loads it again (ai-router, on use). {"action": "unload" | "none", "reason", "name"?}."""
    if not str(heavy_why or "").startswith("running:"):
        return {"action": "none", "reason": "no heavy job running"}
    ai = next((r for r in rows if r.get("service") in ON_DEMAND and r.get("status") == "running"), None)
    if ai is None:
        return {"action": "none", "reason": "ai container not running"}
    if models is None:
        return {"action": "none", "reason": "Ollama not answering on this host"}
    if not models:
        return {"action": "none", "reason": "no model loaded"}
    names = ", ".join(str(m.get("name") or "?") for m in models)
    return {"action": "unload", "name": ai["name"],
            "reason": f"a heavy job is {heavy_why}: the local AI model ({names}) is unloaded for its memory; the next question loads it"}


def ai_unload_step(rows: list[dict], conf: dict, *, heavy_fn=None, models_fn=None, docker=None, dry_run: bool) -> dict:
    """Side effects around ai_unload_decision: the same unload as `mm ai off` (ai-router warm --unload in the ai container)."""
    if heavy_fn is None:
        return {"action": "none", "reason": "not the live machine"}
    models_fn = models_fn or (lambda: ollama_models(conf.get("OLLAMA_HOST_URL", "http://127.0.0.1:11434")))
    decision = ai_unload_decision(rows, models_fn(), heavy_fn() or "")
    if decision["action"] != "unload" or dry_run:
        return decision if decision["action"] != "unload" else {**decision, "skipped": "dry run or maintenance"}
    result = (docker or _docker)("exec", decision["name"], "ai-router", "warm", "--unload", timeout=120)
    decision["result"] = "unloaded" if result.returncode == 0 else f"unload failed: {redact(result.stderr.strip()[:200])}"
    return decision


# ── T-1665: the dev memory guard (owner 24 Oct 2026: "again memory is throttling ... cleanup this automatically") ──
# Development tooling, one switch (deploy/ops.conf DEV_MEMORY_GUARD; retirement: docs/OPERATIONS.md "Dev memory guard").
# Below MEMORY_GUARD_FREE_PCT Windows free memory (owner: "make it 20%") the watchdog sets the heavy-run hold in WSL
# through scripts/wsl-run.sh, which drops the WSL page cache after the run; new heavy test runs (scripts/heavy-run.sh)
# wait until free memory is above MEMORY_GUARD_RESUME_PCT. Every REAPER_EVERY_MINUTES it runs the orphan reaper
# (scripts/agent-scratch-cleanup.sh --processes) when the WSL distro is up. Never touches a container.
WSL_DISTRO = "Ubuntu-22.04"
MEMORY_REFRESH_S = 300        # while held, the hold (and so a cache drop) is sent again every 5 minutes
MEMORY_RESUME_GAP = 5.0       # a resume value at or below the trigger is raised to trigger + 5 (no flapping)
# T-1279 / T-1671 (owner 22 Oct: "on machine startup only my usage is crossing 70%"): the WSL cache drop that a separate
# scheduled task ran every 30 minutes now runs here (owner 24 Oct: "everything old should be removed"). Live-machine
# care, not dev tooling: it runs whatever DEV_MEMORY_GUARD says, only while the distro is up, and
# deploy/docker/wsl-cache-drop.sh itself does nothing while the cache and the stranded free memory are small.
CACHE_DROP_EVERY_S = 1800
CACHE_DROP_SCRIPT = "deploy/docker/wsl-cache-drop.sh"
# T-2504 (owner 31 Oct: VmmemWSL 11.6 GB, the app ~3 GB): Ubuntu stops itself when no test runs, but Docker's own distro
# keeps the one WSL VM and its page cache alive, so a drop tied to Ubuntu almost never ran. Both distros share the VM's
# kernel: the same script run in Docker's distro drops the cache VM-wide (it reads /proc and writes /proc/sys/vm only).
DOCKER_DISTRO = "docker-desktop"


def memory_conf(conf: dict) -> dict:
    def num(key: str, default: float) -> float:
        try:
            return float(str(conf.get(key, default)).strip())
        except ValueError:
            return default
    trigger = num("MEMORY_GUARD_FREE_PCT", 20)
    resume = num("MEMORY_GUARD_RESUME_PCT", 30)
    return {"enabled": str(conf.get("DEV_MEMORY_GUARD", "1")).strip() == "1", "free_pct": trigger,
            "resume_pct": resume if resume > trigger else trigger + MEMORY_RESUME_GAP,
            "reap_every_s": 60 * num("REAPER_EVERY_MINUTES", 15)}


def memory_decision(free_pct: float | None, mem: dict, now: float, cfg: dict) -> dict:
    """Pure. {"action": off | none | hold | refresh | release, "hold": the state after it}."""
    held = bool(mem.get("hold"))
    if not cfg["enabled"]:
        return {"action": "release" if held else "off", "hold": False}
    if free_pct is None:
        return {"action": "none", "hold": held}
    if free_pct < cfg["free_pct"]:
        if not held:
            return {"action": "hold", "hold": True}
        if now - float(mem.get("refresh_at") or 0) >= MEMORY_REFRESH_S:
            return {"action": "refresh", "hold": True}
        return {"action": "none", "hold": True}
    if held and free_pct > cfg["resume_pct"]:
        return {"action": "release", "hold": False}
    return {"action": "none", "hold": held}


def _ist_clock(ts) -> str:
    return datetime.fromtimestamp(float(ts), IST).strftime("%H:%M") if ts else "?"


def memory_line(free_pct: float | None, mem: dict, cfg: dict) -> str:
    """The plain line System > Health shows (no codes)."""
    if not cfg["enabled"]:
        return "Memory guard for test runs is switched off."
    if free_pct is None:
        line = "Memory: not measured on this machine."
    elif mem.get("hold"):
        line = (f"Memory low: {free_pct:.0f}% free. New test runs wait until it is above {cfg['resume_pct']:.0f}%; "
                f"the WSL cache was cleared at {_ist_clock(mem.get('refresh_at'))}.")
    else:
        line = f"Memory: {free_pct:.0f}% free. Test runs are not held (they wait below {cfg['free_pct']:.0f}%)."
    if isinstance(mem.get("reaped"), int):
        line += f" Leftover test processes stopped at {_ist_clock(mem.get('reap_at'))}: {mem['reaped']}."
    return line


def wsl_path(path: Path) -> str:
    """D:\\MarketMind\\scripts\\x.sh -> /mnt/d/MarketMind/scripts/x.sh (a POSIX path is returned as is)."""
    drive = path.drive
    if not drive:
        return path.as_posix()
    return f"/mnt/{drive[0].lower()}{path.as_posix()[len(drive):]}"


def running_distros(timeout: float = 15) -> set[str]:
    try:
        out = hidden_run(["wsl.exe", "-l", "--running", "-q"], capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return set()
    text = out.stdout.decode("utf-16-le", errors="ignore").replace("\x00", "")
    return {ln.strip() for ln in text.splitlines() if ln.strip()}


def wsl_running(timeout: float = 15) -> bool:
    return WSL_DISTRO in running_distros(timeout)


def docker_vm_cache_drop(timeout: float = 120) -> subprocess.CompletedProcess | None:
    """T-2504: the cache drop in Docker's distro, only while it runs (never starts one). The script goes in on stdin with
    LF line ends: that distro has no repo checkout. None = Docker's distro is not running."""
    if DOCKER_DISTRO not in running_distros():
        return None
    script = (ROOT / CACHE_DROP_SCRIPT).read_bytes().replace(b"\r\n", b"\n")
    return hidden_run(["wsl.exe", "-d", DOCKER_DISTRO, "-u", "root", "--", "sh", "-s"], input=script,
                      capture_output=True, timeout=timeout)


def wsl_script(script: str, *args: str, keep_cache: bool, timeout: float = 120) -> subprocess.CompletedProcess:
    """One repo script (path from the repo root) in WSL through scripts/wsl-run.sh (keep_cache=False: wsl-run drops the
    page cache after it)."""
    run_sh = wsl_path(ROOT / "scripts" / "wsl-run.sh")
    return hidden_run(["wsl.exe", "-d", WSL_DISTRO, "-u", "root", "--", "env", f"MM_KEEP_CACHE={int(keep_cache)}",
                       "bash", run_sh, wsl_path(ROOT / script), *args],
                      capture_output=True, text=True, timeout=timeout)


def memory_step(conf: dict, state: dict, new_state: dict, now: float, *, dry_run: bool, free_fn=None,
                runner=None, running_fn=None, vm_dropper=None) -> dict:
    """The guard and the reaper schedule. ``runner`` None (tests, off Windows) = decide only, nothing runs in WSL.
    ``vm_dropper``: the cache drop in Docker's distro when Ubuntu is stopped (T-2504; None if that distro is down)."""
    cfg = memory_conf(conf)
    mem = dict(state.get("memory") or {})
    free = (free_fn or windows_free_pct)()
    decision = memory_decision(free, mem, now, cfg)
    out = {"free_pct": free, "action": decision["action"]}
    act = runner is not None and not dry_run
    if decision["action"] in ("hold", "refresh", "release") and act:
        args = ("release",) if decision["action"] == "release" else (
            "hold", f"{free:.0f}% free on Windows at {_ist_clock(now)}, below {cfg['free_pct']:.0f}%")
        try:
            res = runner("scripts/heavy-run.sh", *args, keep_cache=decision["action"] == "release")
            ok, why = res.returncode == 0, redact((res.stderr or "").strip()[-200:])
        except (OSError, subprocess.SubprocessError) as exc:
            ok, why = False, type(exc).__name__
        out["result"] = "done" if ok else f"failed: {why or 'no output'}"
        if ok:   # a failed call leaves the state as it was, so the next run tries again
            mem["hold"] = decision["hold"]
            if decision["action"] != "release":
                mem["refresh_at"] = now
    up = None   # asked once per run, only when a WSL job is due

    def distro_up() -> bool:
        nonlocal up
        if up is None:
            up = bool((running_fn or wsl_running)())
        return up

    if cfg["enabled"] and act and now - float(mem.get("reap_at") or 0) >= cfg["reap_every_s"]:
        mem["reap_at"] = now
        if distro_up():
            try:
                res = runner("scripts/agent-scratch-cleanup.sh", "--processes", keep_cache=True)
                lines = (res.stdout or "").splitlines()
                summary = next((ln for ln in reversed(lines) if ln.startswith("orphan reaper: stopped ")), "")
                mem["reaped"] = int(summary.split()[3]) if summary else None
                out["stopped"] = [redact(ln)[:220] for ln in lines if ln.startswith("stopped ")][:10]
            except (OSError, subprocess.SubprocessError, ValueError, IndexError):
                mem["reaped"] = None
    if act and now - float(mem.get("cache_drop_at") or 0) >= CACHE_DROP_EVERY_S:
        mem["cache_drop_at"] = now   # due again in 30 minutes, run or not (never wakes a stopped distro)
        try:   # no --always: the script's own thresholds decide; keep_cache: wsl-run must not force a second drop
            if distro_up():
                res = runner(CACHE_DROP_SCRIPT, keep_cache=True)
            else:   # T-2504: Ubuntu stopped; Docker's distro keeps the VM (and its cache) alive
                res = vm_dropper() if vm_dropper else None
            mem["cache_drop"] = "skipped" if res is None else "done" if res.returncode == 0 else "failed"
        except (OSError, subprocess.SubprocessError):
            mem["cache_drop"] = "failed"
        out["cache_drop"] = mem["cache_drop"]
    new_state["memory"] = mem
    out["hold"] = bool(mem.get("hold"))
    out["line"] = memory_line(free, mem, cfg)
    return out


# ── T-1516: the storage survey behind System > Storage ───────────────────────────────────────────────────────────────
# Every run refreshes the backup results and the backup drive's free space in <state>/storage.json (cheap: two small
# result files); every STORAGE_SURVEY_EVERY_S, outside the change freeze (POLICY.freeze_at), a throwaway
# container of the running ideas image mounts every data volume READ-ONLY and measures the stores
# (core/data_backup/storage_survey.py, at nice 19 / idle I/O, no network). Decisions reads the file read-only.
SURVEY_MODULE = ROOT / "core" / "data_backup" / "storage_survey.py"
VOLUMES_FILE = ROOT / "deploy" / "docker" / "data-volumes.json"
STORAGE_SURVEY_EVERY_S = 6 * 3600     # sizes change slowly; four measurements a day give the daily growth sample
STORAGE_SURVEY_TIMEOUT_S = 300
SNAPSHOT_KEEP = 1                     # Snapshot-Retention.ps1 -Keep default (T-907: keep ONE verified snapshot)


def _load_survey(path: Path = SURVEY_MODULE):
    spec = importlib.util.spec_from_file_location("mm_storage_survey", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def freeze_now(now: datetime, conf: dict, schedule_fn=_load_schedule) -> dict:
    """The change freeze at ``now``: POLICY.freeze_at, the one hold rule of market_hours_guard.py and MarketHoursHold.ps1
    (G9): ops.conf FREEZE_START / FREEZE_END anchors resolved for the day of the one schedule reader, a special session
    (Muhurat Sun 8 Nov 2026 13:20-15:50) widened to its span. ``held`` is the answer; an unreadable reader holds every
    weekday whole (fail safe: no load, no unconfirmed restart)."""
    try:
        schedule = schedule_fn()
    except Exception:   # noqa: BLE001 - treated as an unreadable calendar
        schedule = None
    return POLICY.freeze_at(now, conf, schedule=schedule)


def data_volume_keys(path: Path = VOLUMES_FILE) -> tuple[list[str], dict]:
    """The data volumes to measure (data-volumes.json; the disposable copy:false cache is left out) and the file."""
    body = json.loads(path.read_text(encoding="utf-8"))
    return [v["key"] for v in body.get("volumes", []) if v.get("copy", True) is not False], body


def run_survey(image: str, keys: list[str], docker=None) -> tuple[dict | None, str | None]:
    """(survey body, None) or (None, why): the survey in a throwaway container, every volume mounted read-only."""
    docker = docker or _docker
    mounts = [arg for key in keys for arg in ("-v", f"{PROJECT}-{key}:/v/{key}:ro")]
    try:
        out = docker("run", "--rm", "--network", "none", "--user", "0", "--cpus", "1", *mounts, image,
                     "nice", "-n", "19", "ionice", "-c", "3", "python", "-m", "data_backup.storage_survey",
                     "--root", "/v", "--catalogue", "/opt/core/config/storage_stores.json",
                     "--config-dir", "/opt/core/config", timeout=STORAGE_SURVEY_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"the survey container did not finish: {type(exc).__name__}"
    line = next((ln for ln in reversed((out.stdout or "").splitlines()) if ln.startswith("{")), None)
    try:
        body = json.loads(line) if line else None
    except ValueError:
        body = None
    if out.returncode != 0 or not isinstance(body, dict) or body.get("error"):
        why = (body or {}).get("error") or redact((out.stderr or "").strip()[-200:]) or "no output"
        return None, f"the survey failed (exit {out.returncode}): {why}"
    return body, None


def external_drive_state(target: str | None, previous: dict | None, now: datetime, exists=os.path.isdir) -> dict | None:
    """T-3353 (owner 12 Nov 2026: "E: drive must hold a backup at all times"): is the external backup drive attached?
    ``target`` = data-volumes.json after_close.external_copy (E:/MarketMind-Backups); its drive root is checked, never
    the folder (a fresh drive has none yet). ``missing_since`` stays from the first run that missed it, so the alert
    service raises ONE alert per outage (its subject); an attached drive clears it. None without a configured target."""
    if not target:
        return None
    drive = PureWindowsPath(str(target)).drive
    if not drive:
        return None
    at = now.astimezone(timezone.utc).isoformat()
    attached = bool(exists(drive + "\\"))
    prev = previous if isinstance(previous, dict) and previous.get("drive") == drive else {}
    since = None if attached else (prev.get("missing_since") if prev.get("attached") is False else None) or at
    return {"target": str(target), "drive": drive, "attached": attached, "missing_since": since, "checked_at": at}


def log_copy_step(inspect: list[dict] | None, data_root: Path, conf: dict, now: float, *, dry_run: bool,
                  docker=None) -> dict:
    """T-3477: every container's new docker-log lines into <data root>/logs (deploy/docker/log_copy.py). Tests (another
    data root) only decide unless they hand in their own ``docker``."""
    real = docker is not None or data_root == DATA_ROOT
    return LOGCOPY.copy_step(inspect, data_root / "watchdog", data_root / LOGCOPY.LOGS_DIRNAME, now,
                             docker=docker or _docker, redactor=shared_redactor(), tz=IST,
                             keep=LOGCOPY.keep_days(conf), dry_run=dry_run or not real,
                             budget=LOGCOPY.max_bytes(conf))


DEPLOY_LOG = ROOT / "local-data" / "deploy-smoke" / "deploy-log.tsv"
DEPLOYS_FILE = "deploys.json"     # read by core/ideas/reliability_day.py deploys (the watchdog folder is mounted read-only)
DEPLOYS_KEEP_LINES = 400


def deploys_step(state_dir: Path, *, log: Path = DEPLOY_LOG, dry_run: bool = False) -> dict:
    """T-3809 (System page 17 Nov: "app restarts 9, service restarts 25" with no way to tell a deploy from a crash; the
    deploy record is written on the host where no service can read it): the deploy record's newest rows as JSON in the
    watchdog folder, rewritten only when the record changed. Each row: when (ISO), sha, what was deployed (all, one
    service, collector), the lane (deploy/gate, hotfix, emergency, auto-rollback) and whether it reached the stack
    (DEPLOYED / ROLLBACK). No paths, no evidence folders."""
    import re
    try:
        info = log.stat()
    except OSError:
        return {"written": False, "why": "no deploy record on this machine"}
    target = state_dir / DEPLOYS_FILE
    try:
        if json.loads(target.read_text(encoding="utf-8")).get("source_mtime") == info.st_mtime:
            return {"written": False, "why": "unchanged"}
    except (OSError, ValueError):
        pass
    rows = []
    for line in log.read_text(encoding="utf-8-sig", errors="replace").splitlines()[-DEPLOYS_KEEP_LINES:]:
        part = line.split("\t")
        if len(part) < 4 or not re.match(r"^\d{4}-\d{2}-\d{2}T", part[0]):
            continue
        status = part[3]
        rows.append({"at": part[0], "sha": part[1][:9], "target": part[2], "lane": part[5] if len(part) > 5 else "",
                     "reached": status.startswith("DEPLOYED") or status.startswith("ROLLBACK"),
                     "rollback": status.startswith("ROLLBACK")})
    if dry_run:
        return {"written": False, "rows": len(rows)}
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps({"schema": "mm.deploys.v1", "source_mtime": info.st_mtime, "rows": rows}), encoding="utf-8")
    os.replace(tmp, target)
    return {"written": True, "rows": len(rows)}


def storage_step(data_root: Path, conf: dict, now: datetime, *, dry_run: bool, allow_survey: bool = True, docker=None,
                 survey_mod=None, schedule_fn=_load_schedule, volumes_file: Path = VOLUMES_FILE,
                 day_logs: dict | None = None, drive_exists=None, sizes: list[dict] | None = None) -> dict:
    """Refresh <state>/storage.json: the backups and backup drive every run, the volume survey when due.
    T-3477: ``day_logs`` (log_copy.storage_body) is the whole-day log copy's time and size. T-3353: ``external_drive``
    (external_drive_state; ``drive_exists`` replaces the drive check in tests). T-3889: ``host_drive`` is the free
    space of the host drive that holds local-data and both disk files (D:), never the VM's own view, with the
    folders' newest daily sizes and their trend from ``sizes`` (the sizes.jsonl samples)."""
    docker = docker or _docker
    mod = survey_mod or _load_survey()
    path = data_root / "watchdog" / "storage.json"
    local = data_root.parent            # local-data: volume-backup (after-close + safety results) and snapshots
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    try:
        last = datetime.fromisoformat(str(previous.get("survey_attempt_at")).replace("Z", "+00:00"))
    except ValueError:
        last = None
    due = last is None or (now - last).total_seconds() >= STORAGE_SURVEY_EVERY_S
    survey_body, error = None, None
    try:
        keys, volumes = data_volume_keys(volumes_file)
    except (OSError, ValueError, KeyError) as exc:
        keys, volumes, error = [], {}, f"data-volumes.json unreadable: {type(exc).__name__}"
    if not dry_run and allow_survey and due and keys and not freeze_now(now, conf, schedule_fn)["held"]:
        image = docker("inspect", "--format", "{{.Config.Image}}", f"{PROJECT}-ideas", timeout=30)
        if image.returncode != 0 or not image.stdout.strip():
            error = f"the {PROJECT}-ideas container is not there: no image to measure with"
        else:
            survey_body, error = run_survey(image.stdout.strip(), keys, docker)
    backup_folder = local / "volume-backup"
    rows = mod.backups(backup_folder / "copies.jsonl", local / "snapshots" / "nightly.jsonl")
    try:
        usage = shutil.disk_usage(backup_folder if backup_folder.exists() else local)
        host_disk = {"total_bytes": usage.total, "free_bytes": usage.free, "measured_on": "backup drive"}
    except OSError:
        host_disk = None
    policy = {"after_close_keep_days": (volumes.get("after_close") or {}).get("keep_days"), "snapshot_keep": SNAPSHOT_KEEP,
              "safety_keep": (volumes.get("safety") or {}).get("keep"),
              "disk_warn_gb": float(conf.get("DISK_WARN_GB", 20)), "disk_fail_gb": float(conf.get("DISK_FAIL_GB", 10)),
              # owner 16 Nov 2026 ("D: must hold at least 150 GB free"): System > Storage reads Watch below this
              "disk_watch_gb": float(conf.get("DISK_WATCH_GB", 150))}
    # T-3086: Docker's disk file against its data (the daily clean-up's record) and the weekly compact's last result
    disk_file_rows = mod.disk_files(local / "cleanup" / "cleanup.jsonl", local / "compact-disks-last.txt",
                                    local / "compact-disks.log", volumes.get("compact"))
    body = mod.host_body(previous, survey_body, error, rows, host_disk, policy, now, disk_file_rows)
    try:   # T-3889: the data drive itself (the survey's own disk is the VM's virtual disk, hundreds of GB free)
        body["host_drive"] = host_drive_facts(shutil.disk_usage(local), local.drive or local.anchor, sizes or [], now)
    except OSError:
        body["host_drive"] = None
    drive = external_drive_state((volumes.get("after_close") or {}).get("external_copy"), previous.get("external_drive"),
                                 now, exists=drive_exists or os.path.isdir)
    if drive is not None:
        body["external_drive"] = drive
    if day_logs is not None:
        body["day_logs"] = day_logs
    elif isinstance(previous.get("day_logs"), dict):   # a run that did not copy keeps the last copy's figures
        body["day_logs"] = previous["day_logs"]
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name("storage.json.tmp")   # whole file or none: the reader never sees half a write
        tmp.write_text(json.dumps(body), encoding="utf-8")
        os.replace(tmp, path)
    return {"surveyed": survey_body is not None, "error": error}


PERF_MODULE = ROOT / "deploy" / "docker" / "perf_capture.py"
_PERF: list = []


def _perf():
    """T-1661: the dev perf capture, loaded once by file (one delete retires it: docs/OPERATIONS.md)."""
    if not _PERF:
        spec = importlib.util.spec_from_file_location("mm_perf_capture", PERF_MODULE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _PERF.append(module)
    return _PERF[0]


# T-2603 (owner 1 Nov: ideas grew from a 432 MiB median to 1.3 GB over 14-21 Oct and ~20 restarts a day hide any
# growth): one memory sample per running MarketMind container (app and feed projects) every MEMORY_SERIES_EVERY_S and
# once right after each container start, from `docker stats --no-stream` (names and numbers only, never env or logs),
# appended to <state>/memory.jsonl and trimmed to MEMORY_SERIES_KEEP_DAYS. ideas reads it through the read-only watchdog
# mount (core/ideas/reliability_day.py memory) for System > Services; the warn limits travel in status.json.
MEMORY_SERIES_FILE = "memory.jsonl"
MEMORY_SERIES_EVERY_S = 3600
_MEM_UNITS = {"b": 1 / 1048576, "kb": 1 / 1024, "kib": 1 / 1024, "mb": 1.0, "mib": 1.0, "gb": 1024.0, "gib": 1024.0,
              "tb": 1048576.0, "tib": 1048576.0}


def memory_series_conf(conf: dict) -> dict:
    """ops.conf MEMORY_SERIES_* (UNCALIBRATED warn limits, the kept days); a bad value falls back to the default."""
    def num(key: str, default: float) -> float:
        try:
            return float(str(conf.get(key, default)).strip())
        except ValueError:
            return default
    return {"warn_pct": num("MEMORY_SERIES_WARN_PCT", 75), "growth_mb_per_hour": num("MEMORY_SERIES_GROWTH_MB_PER_HOUR", 50),
            "keep_days": max(1, int(num("MEMORY_SERIES_KEEP_DAYS", 14)))}


def mem_mb(text: str) -> float | None:
    """'463.2MiB' / '4GiB' / '1.3GB' / '0B' -> MB (MiB); None when unreadable."""
    raw = str(text).strip().lower().replace(" ", "")
    num = raw.rstrip("abcdefghijklmnopqrstuvwxyz")
    unit = raw[len(num):]
    try:
        return round(float(num) * _MEM_UNITS[unit], 1)
    except (ValueError, KeyError):
        return None


STATS_FORMAT = "{{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}"


def cpu_pct(text: str) -> float | None:
    """T-2991: '12.34%' -> 12.34 (100 = one CPU, Docker's own scale); None when unreadable."""
    try:
        return float(str(text).strip().rstrip("%"))
    except ValueError:
        return None


def parse_stats(stdout: str) -> dict[str, tuple[float, float, float | None]]:
    """`docker stats --no-stream --format STATS_FORMAT` -> {container name: (used MB, limit MB, CPU %)}."""
    out = {}
    for line in (stdout or "").splitlines():
        name, _, rest = line.partition("\t")
        usage, _, cpu = rest.partition("\t")
        used, _, limit = usage.partition("/")
        u, lim = mem_mb(used), mem_mb(limit)
        if name.strip() and u is not None and lim:
            out[name.strip()] = (u, lim, cpu_pct(cpu))
    return out


def memory_due(rows: list[dict], ids: dict, last: dict, now: float, every_s: float = MEMORY_SERIES_EVERY_S) -> dict[str, str]:
    """Pure. service -> why ('start' | 'hourly') for each RUNNING service due a sample: a container start not sampled yet
    (its StartedAt differs from the last sample's), or the last sample is ``every_s`` old."""
    due = {}
    for r in rows:
        svc = r.get("service")
        if r.get("status") != "running" or not svc or svc not in ids:
            continue
        prev = last.get(svc) or {}
        if prev.get("started_at") != ids[svc].get("started_at"):
            due[svc] = "start"
        elif now - float(prev.get("at") or 0) >= every_s:
            due[svc] = "hourly"
    return due


def trim_series(lines: list[str], now: float, keep_days: int) -> list[str]:
    """Pure. The rows of the last ``keep_days`` (an unreadable row is dropped)."""
    cutoff = now - keep_days * 86400
    kept = []
    for line in lines:
        try:
            at = datetime.fromisoformat(json.loads(line)["at"]).timestamp()
        except (ValueError, KeyError, TypeError):
            continue
        if at >= cutoff:
            kept.append(line)
    return kept


def memory_series_step(rows: list[dict], ids: dict, state: dict, new_state: dict, now: float, cfg: dict, *,
                       state_dir: Path, dry_run: bool, docker=None) -> dict:
    """Sample the due services (one `docker stats` call), append them, trim the file to the kept days once per IST day."""
    last = dict(state.get("memory_series") or {})
    due = memory_due(rows, ids, last, now)
    note = {"due": sorted(due), "sampled": []}
    new_state["memory_series"] = last
    if state.get("memory_series_trimmed"):
        new_state["memory_series_trimmed"] = state["memory_series_trimmed"]
    if not due or dry_run:
        return note
    names = {r["name"]: r["service"] for r in rows if r.get("service") in due}
    done = (docker or _docker)("stats", "--no-stream", "--format", STATS_FORMAT, *sorted(names), timeout=60)
    stats = parse_stats(done.stdout) if done.returncode == 0 or done.stdout else {}
    at = datetime.fromtimestamp(now, timezone.utc).isoformat()
    lines = []
    for name, svc in sorted(names.items()):
        if name not in stats:
            continue
        used, limit, cpu = stats[name]
        lines.append(json.dumps({"at": at, "service": svc, "name": name, "used_mb": used, "limit_mb": limit, "cpu_pct": cpu,
                                 "started_at": ids[svc].get("started_at", ""), "why": due[svc]}))
        last[svc] = {"at": now, "started_at": ids[svc].get("started_at", "")}
        note["sampled"].append(svc)
    path = state_dir / MEMORY_SERIES_FILE
    state_dir.mkdir(parents=True, exist_ok=True)
    today = datetime.fromtimestamp(now, IST).date().isoformat()
    trim = state.get("memory_series_trimmed") != today
    if (trim and path.exists()) or lines:
        # T-2926: every write replaces the file (temp file + os.replace), never appends in place: the ideas container
        # reads it through Docker Desktop's Windows bind mount, which kept serving a cached copy of an appended file
        # (5 Nov 15:30 the System memory read showed 06:37Z rows while the file held 09:42Z); status.json is written so
        old = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        kept = trim_series(old, now, cfg["keep_days"]) if trim else old
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(f"{x}\n" for x in kept + lines), encoding="utf-8")
        os.replace(tmp, path)
    new_state["memory_series_trimmed"] = today
    return note


def rest_incident_actions(rest_note: dict) -> list[dict]:
    """T-3304: the incident of a night rest (or a collector rest) that went ahead after its bounded wait on stuck jobs
    (rest_cycle.rest_step / collector_rest_step put it in their note only on the run that starts the rest)."""
    return [n["incident"] for n in (rest_note, rest_note.get("collector") or {}) if isinstance(n, dict) and n.get("incident")]


def stale_lock_actions(lock: dict) -> list[dict]:
    """T-2442 review: a stale deploy lock is one incident row (the same reason every run, so incidents.jsonl keeps one
    row with a count), never a silent wait."""
    if not lock.get("stale"):
        return []
    return [{"service": "deploy-lock", "action": "report",
             "reason": f"the deploy lock looks stale ({lock.get('reason')}): {lock.get('holder')}; the watchdog no longer "
                       "waits for it. Check that process; its lock goes when it ends (local-data\\deploy-smoke\\deploy.lock)"}]


SESSION_WAITS_FILE = "session-waits.json"   # T-3802 review S5: written by scripts/mm.ps1, read here


def session_wait_actions(smoke_dir: Path, freeze_held: bool) -> list[dict]:
    """T-3802 safety review S5: an in-session deploy that left services waiting (market-data without the owner's reason,
    the collector) writes local-data/deploy-smoke/session-waits.json; once the session hold is over this is one plain
    report row naming those services and the command, every run until a deploy covers them (mm.ps1 removes the file)."""
    if freeze_held:
        return []
    try:
        body = json.loads((Path(smoke_dir) / SESSION_WAITS_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    services = [s for s in body.get("services") or [] if isinstance(s, str)] if isinstance(body, dict) else []
    sha8 = str(body.get("sha8") or "")[:8] if isinstance(body, dict) else ""
    if not services or not sha8:
        return []
    cmds = []
    if [s for s in services if s != "collector"]:
        cmds.append(f"scripts\\mm.ps1 deploy {sha8} {' '.join(s for s in services if s != 'collector')}")
    if "collector" in services:
        cmds.append(f"scripts\\mm.ps1 deploy collector {sha8}")
    return [{"service": "deploy", "action": "report",
             "reason": f"after the in-session deploy of {sha8} ({body.get('at', '')}) {', '.join(services)} still run an "
                       f"older commit; the session is over: {' and '.join(cmds)}"}]


# ── T-4083 (2) (18 Nov 2026: the WSL and Docker disk files grew by test copies and never shrink; one daily clean-up record
# was the only measure): one size sample of each disk file and the drive's free space per hour, so a file that grows fast
# is a warning in the session and not a surprise at night. UNCALIBRATED (no measured growth yet): the window and the
# warning size are first values, set in deploy/ops.conf (DISK_FILE_SAMPLE_MINUTES / DISK_FILE_GROWTH_WINDOW_H /
# DISK_FILE_GROWTH_WARN_GB) from the first week of samples.
DISK_FILE_SAMPLES = "disk-file-sizes.jsonl"
DISK_FILE_DEFAULTS = {"DISK_FILE_SAMPLE_MINUTES": 60, "DISK_FILE_GROWTH_WINDOW_H": 6, "DISK_FILE_GROWTH_WARN_GB": 15}
DISK_FILE_KEEP_DAYS = 14
DISK_FILE_NAMES = {"docker_gb": "Docker's disk file", "wsl_gb": "the WSL disk file"}


def _disk_file_conf(conf: dict) -> tuple[int, int, float]:
    def number(key, kind):
        try:
            return kind(str(conf.get(key, DISK_FILE_DEFAULTS[key])).strip())
        except ValueError:
            return kind(DISK_FILE_DEFAULTS[key])
    return (max(1, number("DISK_FILE_SAMPLE_MINUTES", int)), max(1, number("DISK_FILE_GROWTH_WINDOW_H", int)),
            number("DISK_FILE_GROWTH_WARN_GB", float))


def _wsl_base_path(distro: str = "Ubuntu-22.04") -> str:  # pragma: no cover - the Windows registry
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss") as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                with winreg.OpenKey(root, winreg.EnumKey(root, i)) as key:
                    if winreg.QueryValueEx(key, "DistributionName")[0] == distro:
                        return winreg.QueryValueEx(key, "BasePath")[0]
    except (ImportError, OSError):
        pass
    return str(PureWindowsPath("D:/WSL") / distro)


def disk_file_paths(env: dict | None = None, *, read_text=None, wsl_base=None) -> dict:
    """Docker Desktop's data disk and the WSL distro's disk file, found the way DockerFootprint.ps1 finds them (Docker's
    settings-store.json CustomWslDistroDir, else %LOCALAPPDATA%\\Docker\\wsl; the distro's Lxss BasePath, else
    D:\\WSL\\Ubuntu-22.04). A file that is not there is None. Read-only."""
    env = os.environ if env is None else env
    read_text = read_text or (lambda path: Path(path).read_text(encoding="utf-8-sig"))
    folder = None
    try:
        folder = json.loads(read_text(Path(env.get("APPDATA", "")) / "Docker" / "settings-store.json")).get("CustomWslDistroDir")
    except (OSError, ValueError, AttributeError):
        folder = None
    folder = folder or str(Path(env.get("LOCALAPPDATA", "")) / "Docker" / "wsl")
    base = str((wsl_base or _wsl_base_path)()).removeprefix("\\\\?\\")
    found = {"docker": Path(folder) / "disk" / "docker_data.vhdx", "wsl": Path(base) / "ext4.vhdx"}
    return {key: path if path.is_file() else None for key, path in found.items()}


def size_on_disk(path: Path) -> int | None:  # pragma: no cover - the drive
    """Bytes the file takes on the drive (a sparse disk file's Length is its logical size, T-3086), or None."""
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            high = wintypes.DWORD(0)
            fn = ctypes.windll.kernel32.GetCompressedFileSizeW
            fn.restype = wintypes.DWORD
            low = fn(wintypes.LPCWSTR(str(path)), ctypes.byref(high))
            if low == 0xFFFFFFFF and ctypes.GetLastError() != 0:
                return path.stat().st_size
            return (high.value << 32) + low
        return path.stat().st_blocks * 512
    except OSError:
        return None


def disk_file_growth(samples: list[dict], now: float, window_h: int, warn_gb: float) -> dict:
    """Growth in GB of each disk file and the fall of the drive's free space over the newest ``window_h`` hours of the
    samples ({"at", "docker_gb", "wsl_gb", "free_gb"}): the newest minus the oldest sample inside the window; fewer than
    two samples inside it: no figure (never a guess). ``warn`` names the files that grew by ``warn_gb`` or more. Pure."""
    cutoff = now - window_h * 3600
    inside = sorted((s for s in samples if isinstance(s, dict) and isinstance(s.get("at"), (int, float)) and s["at"] >= cutoff),
                    key=lambda s: s["at"])
    out: dict = {"window_h": window_h, "samples": len(inside), "growth_gb": {}, "free_fell_gb": None, "warn": []}
    if len(inside) < 2:
        return out
    first, last = inside[0], inside[-1]
    for key in DISK_FILE_NAMES:
        if isinstance(first.get(key), (int, float)) and isinstance(last.get(key), (int, float)):
            grew = round(last[key] - first[key], 2)
            out["growth_gb"][key] = grew
            if grew >= warn_gb:
                out["warn"].append(key)
    if isinstance(first.get("free_gb"), (int, float)) and isinstance(last.get("free_gb"), (int, float)):
        out["free_fell_gb"] = round(first["free_gb"] - last["free_gb"], 2)
    return out


def disk_file_step(state_dir: Path, free_bytes: int | None, now: float, conf: dict, *, dry_run: bool,
                   paths: dict | None = None, size_of=size_on_disk) -> dict:
    """One watchdog run's disk-file sample: when the newest sample is DISK_FILE_SAMPLE_MINUTES old (or none), the two
    files' size on the drive and the drive's free GB are appended to disk-file-sizes.jsonl (kept DISK_FILE_KEEP_DAYS
    days; the file is written whole through a temp file), then the growth over the window is judged."""
    every, window_h, warn_gb = _disk_file_conf(conf)
    path = Path(state_dir) / DISK_FILE_SAMPLES
    try:
        samples = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        samples = []
    samples = [x for x in samples if isinstance(x, dict) and isinstance(x.get("at"), (int, float))]
    note: dict = {"sampled": False}
    if (not samples or now - max(x["at"] for x in samples) >= every * 60) and not dry_run:
        found = paths if paths is not None else disk_file_paths()
        row = {"at": now, "free_gb": None if free_bytes is None else round(free_bytes / GIB, 2)}
        for key in ("docker", "wsl"):
            size = size_of(found[key]) if found.get(key) else None
            row[f"{key}_gb"] = None if size is None else round(size / GIB, 2)
        samples = [x for x in [*samples, row] if x["at"] >= now - DISK_FILE_KEEP_DAYS * 86400]
        try:
            Path(state_dir).mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".jsonl.tmp")
            tmp.write_text("".join(json.dumps(x) + "\n" for x in samples), encoding="utf-8")
            os.replace(tmp, path)
            note = {"sampled": True}
        except OSError as exc:
            note = {"sampled": False, "error": f"{type(exc).__name__}: {exc}"[:160]}
    return {**note, **disk_file_growth(samples, now, window_h, warn_gb), "warn_gb": warn_gb}


def disk_file_actions(note: dict) -> list[dict]:
    """One plain report row when a disk file grew by the warning size inside the window (it never shrinks by itself)."""
    if not note.get("warn"):
        return []
    parts = ", ".join(f"{DISK_FILE_NAMES[k]} grew {note['growth_gb'][k]:g} GB" for k in note["warn"])
    return [{"service": "disk", "action": "report",
             "reason": f"in the last {note['window_h']} h {parts} (a warning from {note['warn_gb']:g} GB); a disk file only "
                       "shrinks by a compaction with Docker stopped: find what writes the data (test copies, a rebuild)"}]


ROLLBACK_FAILED_FILE = "rollback-failed.json"   # second review 17 Nov: written by scripts/mm.ps1 RollbackAlert


def rollback_failed_actions(smoke_dir: Path) -> list[dict]:
    """Second review 17 Nov (T-3802): services a failed deploy left on its build because the session refused or failed
    their rollback: one report row every run, in session too, until a passed deploy removes the file."""
    try:
        body = json.loads((Path(smoke_dir) / ROLLBACK_FAILED_FILE).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    services = [s for s in body.get("services") or [] if isinstance(s, str)] if isinstance(body, dict) else []
    if not services:
        return []
    return [{"service": "deploy", "action": "report",
             "reason": f"{', '.join(services)} still run the failed build {str(body.get('sha8') or '')[:8]} "
                       f"({body.get('why', '')}, {body.get('at', '')}): roll back by hand: scripts\\mm.ps1 rollback "
                       f"<good sha> {' '.join(services)} -OwnerReason '<why>'"}]


# ── T-2685 (owner 2 Nov 2026): live checks run by themselves in the session ─────────────────────────────────────────
# Every LIVE_CHECKS_EVERY_MINUTES between LIVE_CHECKS_START and LIVE_CHECKS_END (deploy/ops.conf anchors: 09:15-16:30 on
# a regular day) of a VERIFIED session day the watchdog starts `python scripts/live_checks.py run --record` from this
# checkout, detached and hidden (output to local-data/live-checks/run.log). Never while the stack rests for the night,
# while Docker does not answer, inside a deploy, in a dry run; an unknown day fails closed. LIVE_CHECKS_ENABLED=0 = off.
LIVE_CHECKS_SCRIPT = ROOT / "scripts" / "live_checks.py"
LIVE_CHECKS_LOG = ROOT / "local-data" / "live-checks" / "run.log"
LIVE_CHECKS_DEFAULTS = {"LIVE_CHECKS_START": "FO.open", "LIVE_CHECKS_END": "FO.close+50m",
                        "LIVE_CHECKS_EVERY_MINUTES": "10"}


def launch_live_checks(log: Path = LIVE_CHECKS_LOG) -> str:   # pragma: no cover - a process start on Windows
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "ab") as out:
        subprocess.Popen([REST.console_python(), str(LIVE_CHECKS_SCRIPT), "run", "--record"], cwd=ROOT, stdout=out,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    return "started"


def live_checks_step(conf: dict, state: dict, new_state: dict, now: float, *, blocked: str, dry_run: bool,
                     schedule_fn=_load_schedule, launch=launch_live_checks) -> dict:
    """One watchdog run's live-check start: {"action": "run" | "none", "reason", "result"?}. ``blocked``: why the stack
    cannot be read now (resting, Docker not answering, a deploy); ``new_state['live_checks_at']`` keeps the last start."""
    last = state.get("live_checks_at")
    if last is not None:
        new_state["live_checks_at"] = last
    if str(conf.get("LIVE_CHECKS_ENABLED", "1")).strip() == "0":
        return {"action": "none", "reason": "off (deploy/ops.conf LIVE_CHECKS_ENABLED=0)"}
    if blocked:
        return {"action": "none", "reason": blocked}
    cfg = {k: conf.get(k) or v for k, v in LIVE_CHECKS_DEFAULTS.items()}
    try:
        window = POLICY.hold_at(datetime.fromtimestamp(now, timezone.utc), cfg["LIVE_CHECKS_START"],
                                cfg["LIVE_CHECKS_END"], conf, schedule=schedule_fn())
    except Exception:   # noqa: BLE001 - a reader that cannot answer means no run (fail closed)
        return {"action": "none", "reason": "market calendar could not answer (core/shared/session.py)"}
    if not window.get("verified"):
        return {"action": "none", "reason": f"not a verified session day ({window.get('state')})"}
    if not window.get("held"):
        return {"action": "none", "reason": f"outside {window.get('start')}-{window.get('end')} IST"}
    try:
        every = 60 * max(1, int(str(cfg["LIVE_CHECKS_EVERY_MINUTES"]).strip()))
    except ValueError:
        every = 600
    if last is not None and now - float(last) < every:
        return {"action": "none", "reason": f"next in {int((every - (now - float(last))) // 60) + 1} min"}
    if dry_run:
        return {"action": "run", "reason": "due", "skipped": "dry run"}
    new_state["live_checks_at"] = now
    try:
        result = launch()
    except OSError as exc:
        result = f"start failed: {type(exc).__name__}"
    return {"action": "run", "reason": "due", "result": result}


# ── T-3134 (owner 6 Nov 2026): the jobs service's CPU limit follows market time ───────────────────────────────────────
# Owner 14 Nov 2026 night ("lower the limits for docker and WSL so the PC has bandwidth", then: "make power dynamic
# instead of fixed"): the WSL VM is only a ceiling (.wslconfig; autoMemoryReclaim gives unused memory back to Windows) and
# the jobs container's CPU AND memory follow need, three profiles, every value in deploy/ops.conf:
#   SESSION   the change-freeze window of a session day, or a day the calendar cannot vouch for: JOBS_CPUS_SESSION,
#             JOBS_MEMORY_MB (compose.yaml starts here, so a recreated container is small and safe);
#   OFF_IDLE  off-market, no heavy job running or due: JOBS_CPUS_OFF_MARKET, JOBS_MEMORY_MB;
#   OFF_HEAVY off-market AND a job of JOBS_HEAVY_JOBS is running in the jobs container (`docker top`) or due in the
#             after-close chain (the scheduler state: no final result yet for the chain's session): JOBS_CPUS_HEAVY,
#             JOBS_MEMORY_HEAVY_MB. Never while Windows uses more than JOBS_HEAVY_WINDOWS_RAM_MAX_PCT of its RAM (or the
#             use is unknown): it stays OFF_IDLE with one rest-log row per held streak. T-3803: above the ceiling
#             nothing NEW gets the heavy profile, but a container whose heavy job is RUNNING keeps the limits it has
#             (lowering its CPUs frees no memory and stopped the rebuild of 17 Nov 14 minutes from its end), and the
#             ceiling turns a profile back only JOBS_PROFILE_HOLD_MINUTES after the last change (no flip-flop).
#             The SESSION profile is never held back by either rule.
# `docker update --cpus --memory --memory-swap` changes only the running container's limits (no restart, no swap: memory
# and swap equal), the app project's own jobs container only (never the collector's project, never a one-off `docker run`
# of the jobs image). Memory is lowered only once the container uses less than the new limit (else the next run tries).
# The backtest pool sizes itself from the live CPU and memory limits when it starts (backtest.core.incremental).
JOBS_CPU_SERVICE = "jobs"
JOBS_CPU_CONTAINER = f"{PROJECT}-{JOBS_CPU_SERVICE}"
NANO = 1_000_000_000
MIB = 1024 * 1024
JOBS_CPU_FAILED = "CPU limit not changed"   # a report row, not a "container ..." one: never reads as the service being down
SESSION_PROFILE, IDLE_PROFILE, HEAVY_PROFILE = "SESSION", "OFF_IDLE", "OFF_HEAVY"
# the scheduler results after which a job of the chain's session is not due any more (jobs.chain FINAL)
JOB_FINAL = ("SUCCESS", "FAILED", "TIMEOUT", "SKIPPED", "DEFERRED")
# T-3863: CPUs the heavy profile leaves to the live services (ops.conf JOBS_HEAVY_LIVE_CPUS overrides). UNCALIBRATED:
# the first value (12-CPU market-hours VM -> jobs 10); the owner sets the real one in ops.conf.
JOBS_HEAVY_LIVE_CPUS_DEFAULT = 2.0
# T-3803: after a change between OFF_IDLE and OFF_HEAVY, the Windows RAM ceiling does not turn the profile back for this
# many minutes (ops.conf JOBS_PROFILE_HOLD_MINUTES overrides). UNCALIBRATED: a first value; on 16-17 Nov the RAM use
# crossed the ceiling and came back within 1-7 minutes eleven times in one night (rest-log.jsonl).
JOBS_PROFILE_HOLD_MINUTES_DEFAULT = 10.0
CEILING_HOLD = "windows_ram"   # heavy_target ``held_by``: the heavy profile is held by the Windows RAM ceiling


def _conf_number(conf: dict, key: str) -> float | None:
    try:
        value = float(str(conf.get(key)).strip())
    except ValueError:
        return None
    return value if 1 <= value < float("inf") else None


def jobs_cpu_target(now: datetime, conf: dict, schedule_fn=_load_schedule) -> dict:
    """{"cpus", "memory_mb", "profile", "phase", "state"} for the instant ``now`` (aware) without a heavy job (SESSION or
    OFF_IDLE), or {"error"} when ops.conf has no usable value (there is no second copy of the numbers: the container
    then keeps its limits). A day that is not a verified session and not a known closed day (UNKNOWN, a special session
    with timings pending, an unreadable calendar) takes the session profile all day: fail closed, the live services keep
    their room."""
    window = freeze_now(now, conf, schedule_fn)
    state = window.get("state")
    closed = (POLICY.session_module().HOLIDAY, POLICY.session_module().WEEKEND)
    unverified = not window.get("verified") and state not in closed
    phase = "session" if window.get("held") else "unverified day" if unverified else "off-market"
    key = "JOBS_CPUS_OFF_MARKET" if phase == "off-market" else "JOBS_CPUS_SESSION"
    # One dated owner exception (owner 8 Nov 2026: "16 all day" for the Muhurat session): on the IST date named by
    # JOBS_CPUS_OFF_MARKET_ON a verified session keeps the off-market profile; any other date, or an unverified day, never.
    if phase == "session" and str(conf.get("JOBS_CPUS_OFF_MARKET_ON") or "").strip() == now.astimezone(IST).date().isoformat():
        key, phase = "JOBS_CPUS_OFF_MARKET", "session (owner's dated exception)"
    cpus, memory = _conf_number(conf, key), _conf_number(conf, "JOBS_MEMORY_MB")
    if cpus is None or memory is None:
        bad = key if cpus is None else "JOBS_MEMORY_MB"
        return {"error": f"deploy/ops.conf {bad} is missing or not a number", "phase": phase, "state": state}
    profile = IDLE_PROFILE if key == "JOBS_CPUS_OFF_MARKET" else SESSION_PROFILE
    return {"cpus": cpus, "memory_mb": memory, "profile": profile, "phase": phase, "state": state}


def heavy_target(target: dict, conf: dict, why: str, windows_used_pct: float | None,
                 vm_size: tuple[float, int] | None = None, night_hold: bool = False,
                 live_used_mb: float | None = None) -> dict:
    """OFF_IDLE -> OFF_HEAVY for ``why`` (a heavy job running or due), unless Windows RAM use is above
    JOBS_HEAVY_WINDOWS_RAM_MAX_PCT or unknown: then the idle target with ``held`` (one line why). ``vm_size``: the VM's
    (MB, CPUs) now (docker info) or None; ``live_used_mb``: the other containers' memory use now (MB) or None. The heavy
    profile never asks for more than the VM has and leaves the live services their room (T-3863): CPUs at most the VM's
    minus JOBS_HEAVY_LIVE_CPUS, memory at most its size minus VM_DOCKER_RESERVE_MB minus the live use, never below the
    idle profile; a clamp is said in ``clamped`` (one plain line); an unknown VM size holds the idle profile. ``night_hold`` (T-3804, only where the size switch is on, MM_WSL_VM_SWITCH=1): below the night size
    (ops.conf WSL_VM_NIGHT_MEMORY_MB; unknown too) the profile is held, with ``held`` and a plain ``held_plain``. Pure."""
    cpus, memory = _conf_number(conf, "JOBS_CPUS_HEAVY"), _conf_number(conf, "JOBS_MEMORY_HEAVY_MB")
    ceiling = _conf_number(conf, "JOBS_HEAVY_WINDOWS_RAM_MAX_PCT")
    if cpus is None or memory is None or ceiling is None:
        return {**target, "held": "deploy/ops.conf JOBS_CPUS_HEAVY / JOBS_MEMORY_HEAVY_MB / "
                                  "JOBS_HEAVY_WINDOWS_RAM_MAX_PCT is missing or not a number", "heavy_why": why}
    holds = str(conf.get("JOBS_HEAVY_WINDOWS_RAM_HOLD", "1")).strip() != "0"   # owner 10 Dec 2026: 0 = warn, never shrink
    if holds and (windows_used_pct is None or windows_used_pct > ceiling):
        used = "unknown" if windows_used_pct is None else f"{windows_used_pct:g}%"
        return {**target, "held": f"Windows RAM use {used} is above the {ceiling:g}% ceiling (or unknown): "
                                  f"jobs stays at {IDLE_PROFILE} although {why}", "heavy_why": why,
                "held_by": CEILING_HOLD, "ceiling_line": f"Windows memory use is {used} (the ceiling is {ceiling:g}%)"}
    night = _conf_number(conf, "WSL_VM_NIGHT_MEMORY_MB")
    vm_mb, vm_cpus = vm_size if vm_size else (None, None)
    if not night_hold and (vm_mb is None or not vm_cpus):   # T-3863: read the VM, never assume its size
        return {**target, "held": f"the WSL VM's size is unknown (docker info): jobs stays at {IDLE_PROFILE} although {why}",
                "heavy_why": why,
                "held_plain": (f"Night jobs run small: Docker did not say how big the WSL VM is, so backtests and research "
                               f"get {target['cpus']:g} CPUs / {target['memory_mb'] / 1024:.1f} GB until it does.")}
    if night_hold and (night is None or vm_mb is None or vm_mb < night - VM_SIZE_SLACK_MB):
        shown = "unknown" if vm_mb is None else f"{vm_mb:.0f} MB"
        plain = (f"Night jobs run small: the WSL VM is {'of unknown size' if vm_mb is None else f'{vm_mb / 1024:.1f} GB'}, "
                 f"not the night size ({(night or 0) / 1024:g} GB), so backtests and research get "
                 f"{target['cpus']:g} CPUs / {target['memory_mb'] / 1024:.1f} GB instead of {cpus:g} CPUs / "
                 f"{memory / 1024:g} GB until the night rest switches the size.")
        return {**target, "held": f"the WSL VM is {shown}, not the night size (deploy/ops.conf WSL_VM_NIGHT_MEMORY_MB "
                                  f"{night or 'unset'}): jobs stays at {IDLE_PROFILE} although {why}", "heavy_why": why,
                "held_plain": plain}
    # T-3863 (17 Nov 08:03: `docker update --cpus 18` refused on the 12-CPU market-hours VM): the heavy profile fits
    # what the VM has NOW, with room left for the live services: CPUs = the VM's minus JOBS_HEAVY_LIVE_CPUS, memory = the
    # VM's minus VM_DOCKER_RESERVE_MB minus what the other containers use now (``live_used_mb``, docker stats; unknown =
    # the memory stays at the idle value). Never below the idle profile, never above the owner's heavy values.
    reserve = _conf_number(conf, "VM_DOCKER_RESERVE_MB") or 0.0
    live_cpus = _conf_number(conf, "JOBS_HEAVY_LIVE_CPUS")
    live_cpus = JOBS_HEAVY_LIVE_CPUS_DEFAULT if live_cpus is None else live_cpus
    idle_cpus, idle_mb = target["cpus"], target["memory_mb"]
    cpu_room = max(float(vm_cpus) - live_cpus, 1.0)
    give_cpus = min(cpus, max(idle_cpus, cpu_room), float(vm_cpus))
    mem_room = float(int(vm_mb - reserve - live_used_mb)) if live_used_mb is not None else idle_mb
    give_mb = min(memory, max(idle_mb, mem_room))
    out = {**target, "cpus": give_cpus, "memory_mb": give_mb,
           "profile": HEAVY_PROFILE, "phase": f"off-market, {why}", "heavy_why": why}
    if give_cpus < cpus or give_mb < memory:
        small = night is not None and vm_mb < night - VM_SIZE_SLACK_MB
        size = ("the VM is at its market-hours size" if small else f"the VM has {vm_cpus} CPUs / {vm_mb / 1024:.1f} GB")
        left_cpus, left_gb = float(vm_cpus) - give_cpus, (vm_mb - give_mb) / 1024
        memory_part = (f" and {give_mb / 1024:.1f} of {vm_mb / 1024:.1f} GB" if live_used_mb is not None
                       else f" and {give_mb / 1024:.1f} GB (the live services' memory use is unknown)")
        out["clamped"] = (f"Jobs given {give_cpus:g} of {vm_cpus} CPUs{memory_part}: {size}; {left_cpus:g} CPUs and "
                          f"{left_gb:.1f} GB stay with the live services (asked: JOBS_CPUS_HEAVY {cpus:g}, "
                          f"JOBS_MEMORY_HEAVY_MB {memory:g}).")
    return out


def heavy_fit_line(conf: dict) -> str:
    """T-3804 review: '' when ops.conf's heavy profile fits the night VM, else one plain line saying it does not (the
    owner's values are kept; heavy_target clamps to what the VM has). Pure."""
    cpus, night_cpus = _conf_number(conf, "JOBS_CPUS_HEAVY"), _conf_number(conf, "WSL_VM_NIGHT_CPUS")
    memory, night_mb = _conf_number(conf, "JOBS_MEMORY_HEAVY_MB"), _conf_number(conf, "WSL_VM_NIGHT_MEMORY_MB")
    reserve = _conf_number(conf, "VM_DOCKER_RESERVE_MB") or 0.0
    live_cpus = _conf_number(conf, "JOBS_HEAVY_LIVE_CPUS")
    live_cpus = JOBS_HEAVY_LIVE_CPUS_DEFAULT if live_cpus is None else live_cpus
    cut = []
    if cpus is not None and night_cpus is not None and cpus > night_cpus - live_cpus:
        cut.append(f"JOBS_CPUS_HEAVY {cpus:g} is above WSL_VM_NIGHT_CPUS {night_cpus:g} minus the {live_cpus:g} CPUs kept "
                   f"for the live services: heavy jobs get {night_cpus - live_cpus:g} CPUs")
    if memory is not None and night_mb is not None and memory > night_mb - reserve:
        cut.append(f"JOBS_MEMORY_HEAVY_MB {memory:g} is above WSL_VM_NIGHT_MEMORY_MB {night_mb:g} minus the "
                   f"{reserve:g} MB Docker reserve: heavy jobs get {night_mb - reserve:g} MB")
    return ("deploy/ops.conf: " + "; ".join(cut) + " (the owner's values are kept; the owner decides)") if cut else ""


def heavy_jobs(conf: dict) -> tuple[str, ...]:
    """ops.conf JOBS_HEAVY_JOBS: the config/batches.yaml job names that need the heavy profile."""
    return tuple(n.strip() for n in str(conf.get("JOBS_HEAVY_JOBS") or "").split(",") if n.strip())


def batch_jobs(path: Path | None = None) -> list[dict]:
    """config/batches.yaml jobs in order: {name, module, arg (the first fixed argument or ''), after_close}. Standard
    library only (the host has no YAML parser; the same reading as rest_cycle.collector_jobs)."""
    import re
    rows: list[dict] = []
    for line in (path or REST.BATCHES).read_text(encoding="utf-8").splitlines():
        found = re.match(r"^\s*-\s+name:\s*(\S+)", line)
        if found:
            rows.append({"name": found.group(1), "module": "", "arg": "", "after_close": False})
            continue
        if not rows:
            continue
        module = re.match(r"^\s+module:\s*(\S+)", line)
        arg = re.match(r'^\s+args:\s*\[\s*"([^"{]*)"', line)
        if module:
            rows[-1]["module"] = module.group(1)
        elif arg:
            rows[-1]["arg"] = arg.group(1)
        elif re.match(r"^\s+schedule:.*after_close_minutes", line):
            rows[-1]["after_close"] = True
    return rows


def heavy_running(top_text: str, jobs: list[dict], names: tuple[str, ...]) -> list[str]:
    """`docker top <jobs> -eo pid,args` -> the heavy jobs running in it (their module, followed by the job's first fixed
    argument when it has one, e.g. fo_bhavcopy load). Pure."""
    wanted = [j for j in jobs if j["name"] in names and j["module"]]
    found: list[str] = []
    for line in str(top_text or "").splitlines()[1:]:
        words = line.split()
        for job in wanted:
            for i in range(len(words) - 1):
                after = words[i + 2] if i + 2 < len(words) else ""
                if (words[i] == "-m" and words[i + 1] == job["module"] and (not job["arg"] or after == job["arg"])
                        and job["name"] not in found):
                    found.append(job["name"])
    return found


def heavy_due(state_jobs: dict | None, jobs: list[dict], names: tuple[str, ...]) -> list[str]:
    """The heavy jobs still to come in the after-close chain: the chain's session is the newest session any after-close
    job has a result for (the chain has started); a heavy job is due while it has no final result for it, or a failed
    one the runner will try again. Pure; an unreadable state = nothing due."""
    if not isinstance(state_jobs, dict):
        return []
    chain = [j["name"] for j in jobs if j["after_close"]]
    keys = [k for name in chain for k in (state_jobs.get(name) or {}) if isinstance(k, str)]
    if not keys:
        return []
    session = max(keys)
    due = []
    for name in names:
        if name not in chain:
            continue
        record = (state_jobs.get(name) or {}).get(session) or {}
        status = record.get("status") if isinstance(record, dict) else None
        retrying = (status in ("FAILED", "TIMEOUT") and not record.get("stopped")
                    and bool(record.get("next_attempt_at") or record.get("retry_until")))
        if status not in JOB_FINAL or retrying:
            due.append(name)
    return due


def jobs_heavy_why(conf: dict, docker=None) -> str:   # pragma: no cover - Docker calls; heavy_running/heavy_due tested
    """'' or why the jobs container needs the heavy profile now (read-only: `docker top`, `docker exec cat`)."""
    docker = docker or _docker
    names, jobs = heavy_jobs(conf), batch_jobs()
    try:
        out = docker("top", JOBS_CPU_CONTAINER, "-eo", "pid,args", timeout=20)
        running = heavy_running(out.stdout, jobs, names) if out.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        running = []
    if running:
        return "running: " + ", ".join(running)
    due = heavy_due(REST.read_state_jobs(docker), jobs, names)
    return ("due in the after-close chain: " + ", ".join(due)) if due else ""


def windows_used_pct() -> float | None:
    """Windows physical memory in use, percent; None off Windows."""
    free = windows_free_pct()
    return None if free is None else round(100.0 - free, 1)


def parse_mem_usage(text: str) -> float | None:
    """`docker stats` MemUsage ('1.2GiB / 12GiB') -> the used MB; None when unreadable. Pure."""
    used = str(text or "").strip().split("/")[0].strip()
    units = {"KiB": 1 / 1024, "MiB": 1.0, "GiB": 1024.0, "TiB": 1024.0 * 1024, "kB": 1000 / MIB, "MB": 1e6 / MIB,
             "GB": 1e9 / MIB, "B": 1 / MIB}
    for unit, scale in units.items():
        if used.endswith(unit):
            try:
                return float(used[: -len(unit)]) * scale
            except ValueError:
                return None
    return None


def jobs_memory_used_mb(docker=None) -> float | None:   # pragma: no cover - a Docker call; parse_mem_usage tested
    """The jobs container's memory in use (MB) from `docker stats --no-stream`; None when Docker does not say."""
    docker = docker or _docker
    try:
        out = docker("stats", "--no-stream", "--format", "{{.MemUsage}}", JOBS_CPU_CONTAINER, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_mem_usage(out.stdout) if out.returncode == 0 else None


def live_used_mb(stats_text: str) -> float | None:
    """`docker stats --no-stream --format "{{.Name}} {{.MemUsage}}"` -> the memory (MB) every container but the jobs one
    uses now (both projects, anything else in the VM); None when a line is unreadable or there is none. Pure."""
    total, seen = 0.0, False
    for line in str(stats_text or "").splitlines():
        name, _, usage = line.strip().partition(" ")
        if not name:
            continue
        if name.lstrip("/") == JOBS_CPU_CONTAINER:
            seen = True
            continue
        used = parse_mem_usage(usage)
        if used is None:
            return None
        total, seen = total + used, True
    return total if seen else None


def live_containers_used_mb(docker=None) -> float | None:   # pragma: no cover - a Docker call; live_used_mb tested
    """T-3863: what the live services use now (read-only `docker stats`; it never touches a container)."""
    docker = docker or _docker
    try:
        out = docker("stats", "--no-stream", "--format", "{{.Name}} {{.MemUsage}}", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return live_used_mb(out.stdout) if out.returncode == 0 else None


def jobs_container(inspect: list[dict] | None) -> dict | None:
    """The app project's own jobs container, from `docker inspect` rows; None when it is not there. Exact name and
    project label: the watchdog also inspects the collector's project, and a `docker run` of the image carries labels."""
    for c in inspect or []:
        labels = (c.get("Config") or {}).get("Labels") or {}
        if (str(c.get("Name", "")).lstrip("/") == JOBS_CPU_CONTAINER and labels.get("com.docker.compose.project") == PROJECT
                and labels.get("com.docker.compose.service") == JOBS_CPU_SERVICE
                and str(labels.get("com.docker.compose.oneoff", "")).lower() != "true"):
            return c
    return None


def running_job_kept(target: dict, nano, have_mb: float | None) -> dict | None:
    """T-3803 (17 Nov 2026 07:49 IST: Windows RAM use crossed its ceiling and the watchdog cut the jobs CPUs to the idle
    profile under backtest_stale_rebuild at 558 of 758; the rebuild stopped itself and started again a minute later): the
    target that keeps the container as it is, or None when the rule does not apply. It applies only when the heavy
    profile is held by the Windows RAM ceiling, a heavy job is RUNNING (``heavy_why`` 'running: ...', docker top) and
    the container has more than the idle profile now. Lowering the CPU limit under a running pool frees no memory (the
    workers keep theirs; the memory limit already waits for the use to drop), so keeping it costs Windows nothing and
    the job ends sooner. A job that is only due gets nothing new above the ceiling, as before. Pure."""
    why = str(target.get("heavy_why") or "")
    if target.get("held_by") != CEILING_HOLD or not why.startswith("running:") or not isinstance(nano, int):
        return None
    more_cpus = nano > round(target["cpus"] * NANO)
    more_memory = have_mb is not None and round(have_mb) > round(target["memory_mb"])
    if not more_cpus and not more_memory:
        return None
    cpus = max(nano / NANO, target["cpus"])
    memory = have_mb if more_memory else target["memory_mb"]
    line = (f"{target.get('ceiling_line', 'Windows memory use is above its ceiling')} while {why[len('running:'):].strip()} "
            f"is running: the jobs service keeps its {cpus:g} CPUs / {memory / 1024:.1f} GB so the job can finish. "
            "Nothing new gets the larger size until the memory use is back under the ceiling.")
    kept = {k: v for k, v in target.items() if k not in ("held", "held_plain")}
    return {**kept, "cpus": cpus, "memory_mb": memory, "profile": HEAVY_PROFILE, "phase": f"off-market, {why}",
            "kept": line}


def profile_hold_wait(target: dict, last: object, now: float, conf: dict) -> str:
    """T-3803: '' or why this change waits. Between OFF_IDLE and OFF_HEAVY only, and only for the Windows RAM ceiling:
    a lowering the ceiling asks for waits until JOBS_PROFILE_HOLD_MINUTES after the last raise, and a raise waits that
    long after a lowering the ceiling caused. ``last``: the state's ``jobs_profile`` ({profile, at, by_ceiling}; none =
    no wait). The SESSION profile, a job that ended and a first heavy job never wait. Pure."""
    if not isinstance(last, dict) or not isinstance(last.get("at"), (int, float)):
        return ""
    pair = (IDLE_PROFILE, HEAVY_PROFILE)
    if target.get("profile") not in pair or last.get("profile") not in pair or last["profile"] == target["profile"]:
        return ""
    by_ceiling = target.get("held_by") == CEILING_HOLD if target["profile"] == IDLE_PROFILE else bool(last.get("by_ceiling"))
    if not by_ceiling:
        return ""
    minutes = _conf_number(conf, "JOBS_PROFILE_HOLD_MINUTES") or JOBS_PROFILE_HOLD_MINUTES_DEFAULT
    left = minutes * 60 - (now - last["at"])
    if left <= 0:
        return ""
    since = datetime.fromtimestamp(last["at"], timezone.utc).astimezone(IST)
    return (f"waits: the profile changed to {last['profile']} at {since:%H:%M} IST and the Windows RAM ceiling turns it "
            f"back only {minutes:g} min after a change")


def jobs_cpu_step(inspect: list[dict] | None, state: dict, new_state: dict, conf: dict, now: float, *, blocked: str,
                  dry_run: bool, state_dir: Path, docker=None, schedule_fn=_load_schedule, heavy_fn=None,
                  windows_used_fn=None, memory_used_fn=None, vm_size_fn=None,
                  vm_switch: bool = False, live_used_fn=None) -> tuple[dict, list[dict]]:
    """One watchdog run: (note for the report, actions). Updates only when a running limit differs from the profile.
    ``heavy_fn`` () -> '' or why a heavy job runs or is due (None: never heavy); ``windows_used_fn`` () -> Windows RAM
    use in percent or None; ``memory_used_fn`` () -> the container's memory use in MB or None (a lower memory limit waits
    for it); ``vm_size_fn`` () -> the WSL VM's (MB, CPUs) or None (T-3804: the heavy profile needs the night size and
    is clamped to what the VM has); ``live_used_fn`` () -> the other containers' memory use in MB or None (T-3863: the
    heavy memory leaves it to the live services). A change writes one rest-log row; a failed update writes one row per failing streak
    (``new_state['jobs_cpu_failed']``) and is a report line on every run until it works, and nothing else happens to the
    container; a heavy profile held back by the Windows RAM ceiling writes one row per held streak."""
    for key in ("jobs_cpu_failed", "jobs_heavy_held", "jobs_heavy_kept", "jobs_profile"):
        if state.get(key) is not None:
            new_state[key] = state[key]
    failed = state.get("jobs_cpu_failed")
    if blocked:
        return {"action": "none", "reason": blocked}, []
    at = datetime.fromtimestamp(now, timezone.utc)
    target = jobs_cpu_target(at, conf, schedule_fn)
    if "error" in target:
        return {"action": "none", "reason": target["error"]}, []
    row = jobs_container(inspect)
    if row is None or (row.get("State") or {}).get("Status") != "running":
        return {"action": "none", "reason": "the jobs container is not running", "want": target["cpus"]}, []
    if target["profile"] == IDLE_PROFILE and heavy_fn is not None:
        why = heavy_fn() or ""
        if why:
            target = heavy_target(target, conf, why, windows_used_fn() if windows_used_fn is not None else None,
                                  vm_size_fn() if vm_size_fn is not None else None, night_hold=vm_switch,
                                  live_used_mb=live_used_fn() if live_used_fn is not None else None)
    host = row.get("HostConfig") or {}
    nano, memory = host.get("NanoCpus"), host.get("Memory")
    have_mb = memory / MIB if isinstance(memory, int) and memory > 0 else None
    kept = running_job_kept(target, nano, have_mb)
    if kept:   # T-3803: the ceiling holds nothing new, but never shrinks the container under its running heavy job
        target = kept
        if not new_state.get("jobs_heavy_kept"):
            new_state["jobs_heavy_kept"] = True
            if not dry_run:
                REST.log_row(state_dir, {"at": at.isoformat(), "event": "jobs_heavy_kept",
                                         "container": JOBS_CPU_CONTAINER, "reason": kept["kept"]})
    else:
        new_state.pop("jobs_heavy_kept", None)
    if not target.get("held"):
        new_state.pop("jobs_heavy_held", None)
    elif not new_state.get("jobs_heavy_held"):
        new_state["jobs_heavy_held"] = True
        if not dry_run:
            REST.log_row(state_dir, {"at": at.isoformat(), "event": "jobs_heavy_held", "container": JOBS_CPU_CONTAINER,
                                     "reason": target["held"]})
    if not isinstance(nano, int):
        return {"action": "none", "reason": "Docker did not report the CPU limit", "want": target["cpus"]}, []
    want_mb = target["memory_mb"]
    note = {"want": target["cpus"], "have": nano / NANO, "phase": target["phase"], "profile": target["profile"],
            "want_memory_mb": want_mb, "have_memory_mb": have_mb}
    if target.get("held"):
        note["held"] = target["held"]
    if target.get("held_plain"):   # T-3804: never a silent slow night (the report and System > Health say it)
        note["held_plain"] = target["held_plain"]
    if target.get("clamped"):
        note["clamped"] = target["clamped"]
    if target.get("kept"):   # T-3803: said on System > Health with the machine memory row (with_held_line)
        note["kept"] = note["held_plain"] = target["kept"]
    fit = heavy_fit_line(conf)
    if fit:   # T-3804 review: the ops.conf mismatch itself, one plain line in every report
        note["config"] = fit
    change_cpus = nano != round(target["cpus"] * NANO)
    # a row that reports no memory limit (Docker always does; a bare test row may not) keeps it: CPUs only
    change_memory = have_mb is not None and round(have_mb) != round(want_mb)
    waiting = ""
    if change_memory and want_mb < have_mb:
        used = memory_used_fn() if memory_used_fn is not None else None
        if used is None or used >= want_mb:
            change_memory = False
            waiting = (f"; memory stays at {have_mb:g} MB until its use "
                       f"({'unknown' if used is None else f'{used:.0f} MB'}) is under {want_mb:g} MB")
    label = f"{target['phase']}: {target['profile']} {target['cpus']:g} CPUs" + (f", {want_mb:g} MB" if change_memory else "")
    if not change_cpus and not change_memory:
        new_state.pop("jobs_cpu_failed", None)
        return {"action": "none", "reason": f"already {target['cpus']:g} CPUs ({target['phase']}, {target['profile']})"
                                            + waiting, **note}, []
    wait = profile_hold_wait(target, state.get("jobs_profile"), now, conf)
    if wait:   # T-3803: the RAM ceiling turns a profile back only after the hold time (no flip-flop); nothing changes
        return {"action": "none", "reason": f"{label}: {wait}", "waits": wait, **note}, []
    if dry_run:
        return {"action": "update", "reason": label + waiting, "skipped": "dry run", **note}, []
    run_docker = docker or _docker
    log = {"at": at.isoformat(), "event": "jobs_cpus", "container": JOBS_CPU_CONTAINER, "from": nano / NANO,
           "to": target["cpus"], "phase": target["phase"], "profile": target["profile"], "day_state": target["state"],
           **({"clamped": target["clamped"]} if target.get("clamped") else {})}
    args = ["update", "--cpus", f"{target['cpus']:g}"]
    if change_memory:
        log.update(memory_from_mb=have_mb, memory_to_mb=want_mb)
        args += ["--memory", f"{want_mb:g}m", "--memory-swap", f"{want_mb:g}m"]   # equal: no swap (owner brief 10 Nov)
    try:
        result = run_docker(*args, JOBS_CPU_CONTAINER, timeout=30)
        error = "" if result.returncode == 0 else redact(str(result.stderr or "").strip()[:200]) or f"exit {result.returncode}"
    except (OSError, subprocess.SubprocessError) as exc:
        error = type(exc).__name__
    if not error:
        new_state.pop("jobs_cpu_failed", None)
        if change_cpus:   # T-3803: the last profile change and whether the RAM ceiling caused it (profile_hold_wait)
            new_state["jobs_profile"] = {"profile": target["profile"], "at": now,
                                         "by_ceiling": target.get("held_by") == CEILING_HOLD}
        REST.log_row(state_dir, {**log, "result": "changed"})
        return {"action": "update", "reason": label + waiting, "result": "changed", **note}, []
    if failed != target["cpus"]:
        new_state["jobs_cpu_failed"] = target["cpus"]
        REST.log_row(state_dir, {**log, "result": "failed", "error": error})
    return ({"action": "update", "reason": label, "result": "failed", **note},
            [{"service": JOBS_CPU_SERVICE, "name": JOBS_CPU_CONTAINER, "action": "report",
              "reason": f"{JOBS_CPU_FAILED} ({note['have']:g} to {target['cpus']:g}, {target['phase']}): {error}; "
                        "the container keeps running as it is"}])


DEPLOY_REBUILD_WHY = "the deploy's backtest rebuild starts next"


def deploy_rebuild_reason(batches_path: Path | None = None) -> str:
    """T-4209 (owner 19 Nov 2026: a deploy must not start the backtest rebuild): the reason the heavy profile is granted
    right after a deploy, or '' when batches.yaml loop.stale_rebuild.on_deploy is false (nothing heavy starts, so the jobs
    container keeps the market-time target). An unreadable file or a missing key keeps the old behaviour (the reason)."""
    path = batches_path or Path(__file__).resolve().parents[2] / "core" / "config" / "batches.yaml"
    try:
        import yaml
        on_deploy = ((yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("loop") or {}).get("stale_rebuild", {}).get("on_deploy")
    except Exception:
        return DEPLOY_REBUILD_WHY
    return "" if on_deploy is False else DEPLOY_REBUILD_WHY


def jobs_cpus_now(now: float, *, inspect_fn=None, conf: dict | None = None, state_dir: Path = STATE_DIR, docker=None,
                  schedule_fn=_load_schedule, heavy_why: str = "", windows_used_fn=None,
                  memory_used_fn=None, vm_size_fn=None, vm_switch: bool = False,
                  live_used_fn=None) -> tuple[int, str]:
    """T-3522 (14 Nov 00:2x: a rebuild started right after an off-market deploy sized its pool on the in-session CPUs
    compose gives a recreated jobs container): the watchdog's jobs step, run once and at once by Run-Docker.ps1 after an
    up that recreated jobs and before it starts the stale-cache rebuild, which reads the limits when its pool starts.
    ``heavy_why``: the deploy's rebuild is a heavy job about to start, so off-market (and under the Windows RAM ceiling)
    it gets the heavy profile. The same target and `docker update` as every watchdog run, never blocked by the
    maintenance flag or the resting mark (the deploy itself calls it).
    Returns (exit, line): 0 when the limits are the target now, 1 when they could not be set (the caller says so)."""
    rows = (inspect_fn or inspect_project)()
    note, _ = jobs_cpu_step(rows, {}, {}, conf if conf is not None else POLICY.load_conf(), now, blocked="",
                            dry_run=False, state_dir=state_dir, docker=docker, schedule_fn=schedule_fn,
                            heavy_fn=(lambda: heavy_why) if heavy_why else None, windows_used_fn=windows_used_fn,
                            memory_used_fn=memory_used_fn, vm_size_fn=vm_size_fn, vm_switch=vm_switch,
                            live_used_fn=live_used_fn)
    reason = note.get("reason", note.get("error", ""))
    done = note.get("result") == "changed" or (note.get("action") == "none" and str(reason).startswith("already"))
    line = f"Jobs CPU: {reason}" + (f" -> {note['result']}" if note.get("result") else "")
    if note.get("clamped"):   # T-3804: one plain line when the heavy profile was cut to the VM's size
        line += f". {note['clamped']}"
    return (0 if done else 1), line


# ── owner, 11 Nov 2026: the shared heavy-work lock and the VM memory incident ─────────────────────────────────────────
# ("make the heavy processes lighter going forward so they do not break our system at run time"; 23:30 that night the
# Docker engine answered 500s: jobs at its limit with a ~10-worker backtest, ~1 GB free in the 12 GB WSL VM, swap 3 of
# 4 GB, agents' test copies in /dev/shm.) Every run writes <state>/heavy-work.json: is a backtest running in the jobs
# container (`docker top`, names only) and how much memory the VM has free (MemAvailable of Docker's distro, the VM every
# container and test run shares). Test runners in WSL read it (scripts/heavy-run.sh heavy_work_why, ops.conf
# HEAVY_WORK_FILE) and wait or refuse while a backtest runs. Below ops.conf VM_FREE_INCIDENT_MB (UNCALIBRATED) the run
# writes an incident row. Read-only towards Docker: it never stops or changes a container.
HEAVY_WORK_FILE = "heavy-work.json"
# T-3302 / T-3303: the raw retention job (reduces a whole raw day) and the after-close option band fetches (watch_band,
# near_atm_band: up to 40 minutes of Kite history) hold the same lock, so no test run starts beside them
BACKTEST_MODULES = ("backtest.core.cli", "backtest.core.run_wait", "backtest.core.stale_check",
                    "backtest.tools.raw_retention", "backtest.tools.fetch_watch_band")


def backtest_processes(top_text: str) -> list[str]:
    """`docker top <jobs> -eo pid,args` -> the backtest modules running in it ('pid module'), in order. Pure."""
    found = []
    for line in str(top_text or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2:
            continue
        for i, word in enumerate(parts[1:-1], start=1):
            if word == "-m" and parts[i + 1] in BACKTEST_MODULES:
                found.append(f"{parts[0]} {parts[i + 1]}")
    return found


def meminfo_mb(text: str | None) -> tuple[float | None, float | None]:
    """/proc/meminfo text -> (MemAvailable MB, MemTotal MB); None for a value it does not hold. Pure."""
    values = {}
    for line in str(text or "").splitlines():
        name, _, rest = line.partition(":")
        if name in ("MemAvailable", "MemTotal"):
            try:
                values[name] = int(rest.split()[0]) / 1024
            except (ValueError, IndexError):
                pass
    return values.get("MemAvailable"), values.get("MemTotal")


def vm_memory_state(free_mb: float | None, total_mb: float | None, conf: dict, expected: dict | None = None) -> dict:
    """{level: ok | low | unknown, free_mb, total_mb, incident_mb}. Pure; ops.conf VM_FREE_INCIDENT_MB (UNCALIBRATED)."""
    try:
        floor = float(str(conf.get("VM_FREE_INCIDENT_MB", 1024)).strip())
    except ValueError:
        floor = 1024.0
    if free_mb is None:
        return {"level": "unknown", "incident_mb": floor}
    state = {"level": "low" if free_mb < floor else "ok", "free_mb": round(free_mb), "incident_mb": floor,
             "total_mb": round(total_mb) if total_mb is not None else None}
    warning = vm_size_warning(total_mb, conf, expected)
    if warning:
        state["size_warning"] = warning   # a warning only: never the level, never an incident or a hold
    return state


def machine_memory(windows_free_mb: float | None, windows_total_mb: float | None, vm: dict, conf: dict) -> dict:
    """T-3202 (owner 7 Nov 2026: "PC at 80-90 % memory and heating ... keep 6 GB free"): the System > Health row.
    {level ok | high | unknown, line, windows_free_mb?, windows_used_pct?}: high while Windows uses more than
    JOBS_HEAVY_WINDOWS_RAM_MAX_PCT of its RAM, has less than WINDOWS_FREE_FLOOR_MB free, or the WSL VM (``vm``, the
    vm_memory_state read) has less than VM_FREE_HOLD_MB free. A warning row only: never a hold or an incident. Pure."""
    ceiling, floor = _conf_number(conf, "JOBS_HEAVY_WINDOWS_RAM_MAX_PCT"), _conf_number(conf, "WINDOWS_FREE_FLOOR_MB")
    vm_floor, vm_free = _conf_number(conf, "VM_FREE_HOLD_MB"), (vm or {}).get("free_mb")
    out: dict = {}
    reasons: list[str] = []
    seen: list[str] = []
    if windows_free_mb is not None and windows_total_mb:
        used = round(100.0 * (1 - windows_free_mb / windows_total_mb), 1)
        out.update(windows_free_mb=round(windows_free_mb), windows_used_pct=used)
        seen.append(f"Windows {windows_free_mb / 1024:.1f} GB free ({used:.0f}% used)")
        if ceiling is not None and used > ceiling:
            reasons.append(f"Windows uses {used:.0f}% of its RAM (above {ceiling:g}%)")
        if floor is not None and windows_free_mb < floor:
            reasons.append(f"Windows has {windows_free_mb / 1024:.1f} GB free (keep {floor / 1024:g} GB)")
    if isinstance(vm_free, (int, float)):
        seen.append(f"WSL VM {vm_free} MB free")
        if vm_floor is not None and vm_free < vm_floor:
            reasons.append(f"the WSL VM has {vm_free} MB free (below {vm_floor:g} MB)")
    if not seen:
        return {"level": "unknown", "line": "Machine memory: not measured on this machine."}
    if reasons:
        return {**out, "level": "high", "line": "Memory high: " + "; ".join(reasons)
                + ". New test runs wait and heavy jobs stay small until it recovers."}
    return {**out, "level": "ok", "line": "Machine memory fine: " + ", ".join(seen) + "."}


# T-3379: the kernel shows a little less than .wslconfig memory= (12 GB showed ~11.7 GB); below the budget by more than
# this the owner's .wslconfig step was missed or undone
VM_SIZE_SLACK_MB = 1024


def vm_size_warning(total_mb: float | None, conf: dict, expected: dict | None = None) -> str:
    """T-3379 / T-3804: '' when the VM holds the size of the part of the day (``expected``: rest_cycle.vm_expected,
    {"part", "memory_mb"}; None = the night size, ops.conf WSL_VM_NIGHT_MEMORY_MB), else one warning line: smaller (the
    container limits are budgeted for it) or larger (the session size leaves Windows its room). Unknown or unset = ''.
    ``expected["also_mb"]``: a second size that is right now (after the night's last rest time a stack started by a
    deploy is already on the session size). ``expected["advice"]`` (T-3804, 19 Nov 2026: the old line said only "did
    not happen or failed"): () -> what was tried and who acts next and when (rest_cycle.vm_advice), asked only when
    the size is wrong. Pure but for that call."""
    part = (expected or {}).get("part") or "night"
    try:
        budget = float(str((expected or {}).get("memory_mb") or conf.get("WSL_VM_NIGHT_MEMORY_MB", "")).strip())
    except ValueError:
        return ""

    def fits(size: float) -> bool:
        return size - VM_SIZE_SLACK_MB <= total_mb <= size + REST.VM_SIZE_OVER_MB
    also = (expected or {}).get("also_mb")
    if total_mb is None or budget <= 0 or fits(budget) or (isinstance(also, (int, float)) and fits(float(also))):
        return ""
    key = f"WSL_VM_{part.upper()}_MEMORY_MB"
    advice = (expected or {}).get("advice")
    try:
        said = advice() if callable(advice) else ""
    except Exception:   # noqa: BLE001 - a warning line never breaks a watchdog run
        said = ""
    return (f"WSL VM has {round(total_mb)} MB, the {part} size is {key}={round(budget)}. "
            + (said or "The automatic switch did not happen or failed (rest log, vm_size rows); off-market, with the "
                       "stack at rest: scripts\\mm.ps1 vm-size"))


def read_vm_meminfo(timeout: float = 15) -> str | None:   # pragma: no cover - a wsl.exe call on Windows
    """/proc/meminfo of the WSL VM, read in Docker's distro (it runs whenever Docker does; never started here)."""
    if DOCKER_DISTRO not in running_distros():
        return None
    out = hidden_run(["wsl.exe", "-d", DOCKER_DISTRO, "-u", "root", "--", "cat", "/proc/meminfo"],
                     capture_output=True, text=True, timeout=timeout)
    return out.stdout if out.returncode == 0 else None


def with_held_line(heavy_work: dict, jobs_note: dict) -> dict:
    """T-3804: a heavy profile held for the night size is said on System > Health (the machine memory row's line) as
    well as in the jobs note, so a slow night is never silent. Pure."""
    plain = (jobs_note or {}).get("held_plain")
    machine = (heavy_work or {}).get("machine")
    if not plain or not isinstance(machine, dict):
        return heavy_work
    return {**heavy_work, "machine": {**machine, "line": f"{machine.get('line', '')} {plain}".strip(),
                                      "jobs_held": plain}}


def vm_size_live() -> tuple[float, int] | None:   # pragma: no cover - docker info; parse_docker_info is tested
    """T-3804: the WSL VM's (MB, CPUs) as Docker reports them, for the heavy profile; None when Docker does not say."""
    return REST.vm_size_now(REST.Host())


def heavy_work_step(inspect: list[dict] | None, conf: dict, now: float, *, dry_run: bool, state_dir: Path,
                    docker=None, meminfo_fn=None, windows_fn=None, expected: dict | None = None) -> dict:
    """One run: the body of <state>/heavy-work.json (written unless dry_run) plus the VM memory level. ``docker`` /
    ``meminfo_fn`` / ``windows_fn`` None (tests, off Windows) = nothing is called: no backtest seen, memory unknown.
    T-3202: ``windows_free_mb`` (scripts/heavy-run.sh holds test runs below WINDOWS_FREE_FLOOR_MB) and ``machine``
    (the System > Health memory row, machine_memory)."""
    procs: list[str] = []
    row = jobs_container(inspect)
    if docker is not None and row is not None and (row.get("State") or {}).get("Status") == "running":
        try:
            out = docker("top", JOBS_CPU_CONTAINER, "-eo", "pid,args", timeout=20)
            if out.returncode == 0:
                procs = backtest_processes(out.stdout)
        except (OSError, subprocess.SubprocessError):
            procs = []
    try:
        text = meminfo_fn() if meminfo_fn is not None else None
    except (OSError, subprocess.SubprocessError):
        text = None
    vm = vm_memory_state(*meminfo_mb(text), conf, expected)
    try:
        win_free, win_total = windows_fn() if windows_fn is not None else (None, None)
    except OSError:
        win_free, win_total = None, None
    body = {"at": datetime.fromtimestamp(now, timezone.utc).isoformat(), "at_epoch": int(now),
            "backtest": bool(procs), "why": ", ".join(procs)[:200], "vm": vm,
            "windows_free_mb": round(win_free) if win_free is not None else None,
            "machine": machine_memory(win_free, win_total, vm, conf)}
    if not dry_run:
        _write_atomic(Path(state_dir) / HEAVY_WORK_FILE, body)
    return body


def run(dry_run: bool = False, data_root: Path = DATA_ROOT, ready_reader=None, stream_reader=None) -> dict:
    conf = POLICY.load_conf()   # T-1532: the one ops.conf parser (scripts/mm_policy.py)
    now = time.time()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    at_iso = datetime.fromtimestamp(now, timezone.utc).isoformat()
    freeze_held = bool(freeze_now(datetime.now(timezone.utc), conf)["held"])   # in session (G9): one answer per run
    state_dir = data_root / "watchdog"
    state_file = state_dir / "state.json"
    state, state_problem = load_state(state_file)   # T-3498: a torn file falls back to the .bak with an incident row
    # T-2442: a deploy / rollback / hotfix holds the one deploy lock for its whole run (also after its compose up, while
    # its post-deploy check runs): no morning start and no rest decides against it. Review 30 Oct: a lock whose process
    # is gone or that is older than DEPLOY_LOCK_MAX_MINUTES (deploy/ops.conf) is stale: not waited for, one incident row
    try:
        lock = REST.deploy_lock_state(data_root.parent / "deploy-smoke",
                                      max_minutes=_int(conf, "DEPLOY_LOCK_MAX_MINUTES", REST.DEPLOY_LOCK_MAX_MINUTES))
    except Exception as exc:   # noqa: BLE001 - never breaks a watchdog run
        lock = {"held": False, "stale": False, "holder": "", "reason": f"unreadable ({type(exc).__name__})"}
    deploying = lock["holder"] if lock["held"] and not lock["stale"] else ""
    paused, left_over = maintenance_state(state_dir / "maintenance", now, lock_held=bool(deploying),
                                          run_docker=run_docker_running if data_root == DATA_ROOT else lambda: None)
    raw = inspect_project()
    rows = containers(raw)
    ai_host = ai_host_mode(data_root)
    prev_ids = state.get("containers") or {}
    resting = REST.read_marker(state_dir, REST.RESTING_FILE)
    if resting and started_since_rest(resting, raw) and not dry_run:
        REST.clear_marker(state_dir, REST.RESTING_FILE)   # started again without mm start: it is not resting any more
        resting = None
    stalled = "" if resting else stall_reason(raw, prev_ids)
    memory_series: dict = {"due": [], "sampled": []}   # T-2603: sampled only while the stack is seen
    if resting:   # T-2063: down for the night on purpose (mm rest): one plain row, nothing healed, no incident
        actions, new_state = [resting_action(resting)], dict(state)
    elif stalled:   # T-1497: one Docker problem, not a missing/exited row per service; the last seen stack is kept
        actions = [{"service": "docker", "action": "report", "reason": stalled}]
        new_state = dict(state)
    else:
        actions, new_state = decide(rows, state, now, fail_limit=_int(conf, "READY_FAIL_LIMIT", 3),
                                    budget=_int(conf, "RESTART_BUDGET", 3), on_demand=on_demand_services(data_root))
        if paused:   # a deploy is recreating containers: a stopped or created one is that deploy, not a crash
            for a in actions:
                if a["action"] in ("report", STOPPED_ACTION) and a["reason"].startswith("container "):
                    a.update(action="deploying", reason=a["reason"].split(" (", 1)[0] + " during a deploy (maintenance flag)")
        if os.name == "nt":   # the forwarded ports are only seen from the Windows side
            already = {a.get("name") for a in actions}
            actions += [a for a in port_actions(rows, new_state, now, fail_limit=_int(conf, "READY_FAIL_LIMIT", 3),
                                                budget=_int(conf, "RESTART_BUDGET", 3))
                        if a["name"] not in already]
        ids = container_ids(raw)
        # P4: degraded loops become an incident row; T-1532: probed at most every READY_PROBE_EVERY_S while healthy
        actions += ready_actions(rows, cached_ready_reader(state, new_state, ids, now, ready_reader or read_ready))
        actions += lifecycle_actions(ids, prev_ids, _flag_text(state_dir / "maintenance") if paused else "",
                                     deploy_mark(state_dir))
        try:   # T-4096: a Docker engine / WSL restart is one incident row naming the Windows events before it
            actions += engine_restart_step(
                ids, prev_ids, state, new_state, deploy_note=_flag_text(state_dir / "maintenance") if paused else "",
                mark=deploy_mark(state_dir),
                events_fn=windows_events if os.name == "nt" and data_root == DATA_ROOT and not dry_run else None)
        except Exception as exc:   # noqa: BLE001 - never breaks a watchdog run
            actions.append({"service": "docker-engine", "action": "none",
                            "reason": f"the engine restart check could not run ({type(exc).__name__}: {exc})"[:200]})
        # T-2126: the collector's price stream, in session only (tests: another data root, only with a given reader)
        if freeze_held and not paused and (stream_reader or data_root == DATA_ROOT):
            actions += stream_actions(rows, stream_reader or read_stream)
        # a container a deploy has removed but not yet replaced keeps its last identity, so its recreation is still seen
        known = {s["name"] for s in SERVICES}
        new_state["containers"] = {k: v for k, v in {**prev_ids, **ids}.items() if k in known}
        try:   # T-2603: never breaks a watchdog run; tests (another data root) only decide, Docker is not called
            memory_series = memory_series_step(rows, ids, state, new_state, now, memory_series_conf(conf),
                                               state_dir=state_dir, dry_run=dry_run or bool(paused) or data_root != DATA_ROOT)
        except Exception as exc:   # noqa: BLE001
            memory_series = {"error": f"{type(exc).__name__}: {exc}"[:200]}
    try:   # T-3477: never breaks a watchdog run; also while resting or deploying (the copy only reads docker logs)
        day_logs = log_copy_step(None if stalled else raw, data_root, conf, now, dry_run=dry_run)
    except Exception as exc:   # noqa: BLE001
        day_logs = {"error": f"{type(exc).__name__}: {exc}"[:200]}
    actions += stale_lock_actions(lock)
    actions += session_wait_actions(data_root.parent / "deploy-smoke", freeze_held)   # T-3802 review S5
    actions += rollback_failed_actions(data_root.parent / "deploy-smoke")             # second review: at once
    try:   # T-4083 (2): the hourly disk-file sample; never breaks a watchdog run, tests (another data root) only judge
        disk_file_note = disk_file_step(state_dir, shutil.disk_usage(data_root if data_root.exists() else ROOT).free, now, conf,
                                        dry_run=dry_run or data_root != DATA_ROOT)
        actions += disk_file_actions(disk_file_note)
    except Exception as exc:   # noqa: BLE001
        disk_file_note = {"sampled": False, "error": f"{type(exc).__name__}: {exc}"[:160]}
    if state_problem:
        actions.append(state_problem)
    if left_over:
        actions.append({"service": "maintenance-flag", "action": "report", "reason": left_over})
    # T-2099 / T-2123 (owner 29 Oct 2026): the automatic morning start of both projects and the local AI, from the day's
    # MORNING_START (deploy/ops.conf, a schedule anchor) on a session day until the night rest; also the first run
    # after a PC restart. Never a decision of its own on the clock: the one hold rule answers the window.
    try:
        window = POLICY.hold_at(datetime.fromtimestamp(now, timezone.utc), conf.get("MORNING_START") or None,
                                conf.get("FREEZE_END") or None, conf)
        start_note = REST.start_step(state, new_state, now, window=window,
                                     rested=(state.get("rest") or {}).get("rested_session"), rows=rows,
                                     maintenance=bool(paused), dry_run=dry_run or data_root != DATA_ROOT,
                                     launch=REST.launch_hidden, state_dir=state_dir,
                                     collector_rested=(state.get("rest") or {}).get("collector_rested_session"),
                                     engine_down=bool(stalled), deploying=deploying,
                                     crashed_feed=freeze_held and collector_crashed(raw))
        actions += start_note.get("actions") or []
    except Exception as exc:   # noqa: BLE001 - never breaks a watchdog run
        start_note = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    # T-3598: a collector left stopped by a Docker / WSL restart (not a PC restart) is started like after a PC restart:
    # its existing image, once, never while resting or inside a deploy; a crash stays an incident (never started)
    try:
        start_note["vm_restart_collector"] = REST.vm_restart_feed_step(
            state, new_state, now, down_at=None if (resting or stalled) else collector_down_with_docker(raw),
            resting=bool(resting), maintenance=bool(paused), deploying=deploying,
            morning_start=start_note.get("action") == "start", dry_run=dry_run or data_root != DATA_ROOT,
            launch=REST.launch_hidden, state_dir=state_dir, smoke_dir=data_root.parent / "deploy-smoke")
    except Exception as exc:   # noqa: BLE001 - never breaks a watchdog run
        start_note["vm_restart_collector"] = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    # T-3642: a Docker Desktop / VM restart drops the ai host firewall (T-3533) while Docker starts ai again: apply it
    # again now, or stop ai (fail closed); tests (another data root) only decide
    try:
        live = not dry_run and data_root == DATA_ROOT
        ai_firewall = ai_firewall_step(
            raw, state_dir, resting=bool(resting), maintenance=bool(paused), deploying=deploying, dry_run=not live,
            run=lambda argv: hidden_run(argv, capture_output=True, timeout=180, check=False).returncode,
            stop=lambda name: _docker("stop", name, timeout=60))
    except Exception as exc:   # noqa: BLE001 - never breaks a watchdog run
        ai_firewall = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    paged, handles, _ = windows_kernel()
    kernel = kernel_state(paged, handles)
    if kernel["level"] == "warn":   # only then look for the holder (it opens every process)
        kernel = kernel_state(paged, handles, windows_kernel(find_top=True)[2])
    usage = shutil.disk_usage(data_root if data_root.exists() else ROOT)
    disk = disk_state(usage.free, warn_gb=float(conf.get("DISK_WARN_GB", 20)), fail_gb=float(conf.get("DISK_FAIL_GB", 10)))
    if not dry_run:   # 16 Nov 2026: the host drive's free space for the raw capture's floor (collector.raw_capture)
        disk = {**disk, **host_disk_facts_step(data_root / "archive-outbox", usage, now, conf)}
    done = []
    for a in actions:
        if a["action"] != "restart":
            continue
        if dry_run or paused:
            a["skipped"] = "dry run" if dry_run else "maintenance"
            continue
        if a.get("diagnose"):
            a["diagnostics"] = str(diagnose(a["name"], state_dir / "diagnostics", stamp))
        result = _docker("restart", a["name"], timeout=120)
        a["result"] = "restarted" if result.returncode == 0 else f"restart failed: {redact(result.stderr.strip()[:200])}"
        done.append(a)
    # T-1519: one owner restart request from System › Health, after the healing above (never the same service twice)
    blocked = (f"Docker is not answering ({stalled}); run the command by hand once it does" if stalled
               else "the stack is resting for the night: scripts\\mm.ps1 start" if resting
               else "a deploy is running (maintenance flag): ask again after it" if paused else "")
    owner = owner_restart_step(rows, actions, conf, now, dry_run=dry_run, blocked=blocked, data_root=data_root)
    if owner["action"]:
        actions.append(owner["action"])
    # T-2126: one incident per service problem for the one alert service (ideas reads service-alerts.json). A run
    # that cannot see the stack (Docker not answering, resting, a deploy) keeps the open incidents as they were.
    open_incidents = state.get("service_incidents") if isinstance(state.get("service_incidents"), dict) else {}
    if not (stalled or resting or paused):
        open_incidents = service_incidents(open_incidents, actions, rows, at_iso, in_session=freeze_held)
    # a silent engine is restarted (never in a test or a dry run); afterwards the app says so for an hour
    engine_note = {"action": "none", "reason": "not the production data root or a dry run"}
    if not dry_run and data_root == DATA_ROOT:
        try:
            engine_note = REST.engine_recover_step(
                state, new_state, now, silent=raw is None, resting=bool(resting),
                busy=(("a deploy is running" if (paused or deploying) else "")
                      or ("the morning start of this run starts Docker" if start_note.get("action") == "start" else "")),
                launch=REST.launch_hidden, state_dir=state_dir)
        except Exception as exc:   # noqa: BLE001 - never breaks a watchdog run
            engine_note = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    open_incidents = {k: v for k, v in open_incidents.items() if k != "docker"}
    if engine_note.get("alert"):
        open_incidents["docker"] = engine_note["alert"]
    new_state["service_incidents"] = open_incidents
    # T-810: one size sample per IST day, then the measured 7-day budget against the free space
    sizes_file = state_dir / "sizes.jsonl"
    try:
        samples = [json.loads(line) for line in sizes_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        samples = []
    today = datetime.now(IST).date().isoformat()
    if not dry_run and not any(x.get("day") == today for x in samples):
        per = folder_sizes(data_root)
        sample = {"day": today, "total": sum(per.values()), "folders": per}
        samples.append(sample)
        state_dir.mkdir(parents=True, exist_ok=True)
        with sizes_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(sample) + "\n")
    storage = storage_budget(samples, usage.free)
    model_load = warm_step(rows, state, new_state, conf, now, dry_run=dry_run or paused or bool(resting),
                           data_root=data_root)
    try:   # owner 17 Nov night configuration: no AI model held in memory while a heavy night job runs
        live_host = os.name == "nt" and data_root == DATA_ROOT
        model_unload = ai_unload_step(rows, conf, heavy_fn=(lambda: jobs_heavy_why(conf)) if live_host else None,
                                      dry_run=dry_run or paused or bool(resting))
    except Exception as exc:   # noqa: BLE001 - never breaks a watchdog run
        model_unload = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    try:   # T-1665: never breaks a watchdog run; WSL is only called by the real run on Windows
        real = os.name == "nt" and data_root == DATA_ROOT
        memory = memory_step(conf, state, new_state, now, dry_run=dry_run, runner=wsl_script if real else None,
                             vm_dropper=docker_vm_cache_drop if real else None)
    except Exception as exc:   # noqa: BLE001
        memory = {"line": "Memory guard could not run this time.", "error": f"{type(exc).__name__}: {exc}"[:200]}
    try:   # T-1516: the storage file never breaks a watchdog run; a deploy (paused) or a Docker stall skips the survey
        storage_note = storage_step(data_root, conf, datetime.now(timezone.utc), dry_run=dry_run,
                                    allow_survey=not (paused or stalled or resting) and data_root == DATA_ROOT,
                                    day_logs=None if day_logs.get("skipped") or day_logs.get("error")
                                    else LOGCOPY.storage_body(day_logs), sizes=samples)
    except Exception as exc:   # noqa: BLE001
        storage_note = {"surveyed": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
    try:   # T-3809: the deploy record for System > Daily reliability; never breaks a watchdog run
        deploys_note = deploys_step(state_dir, dry_run=dry_run or data_root != DATA_ROOT)
    except Exception as exc:   # noqa: BLE001
        deploys_note = {"written": False, "error": f"{type(exc).__name__}: {exc}"[:200]}
    try:   # T-1661: never breaks a watchdog run; tests (another data_root) only decide, nothing starts or is written
        perf_note = _perf().perf_step(conf, state_dir, data_root.parent / "perf-probe", ROOT, now,
                                      dry_run=dry_run or data_root != DATA_ROOT,
                                      paused=("a deploy is running (maintenance flag)" if paused
                                              else "Docker is not answering" if stalled
                                              else "the stack is resting for the night" if resting else ""),
                                      port=PUBLISHED["web"],
                                      # T-3743: a perf ticket closes after N session days within budget; "in session" is
                                      # the one hold rule (shared.session through scripts/mm_policy.py), not a clock here
                                      in_session=lambda moment: bool(freeze_now(moment, conf)["held"]))
    except Exception as exc:   # noqa: BLE001
        perf_note = {"error": f"{type(exc).__name__}: {exc}"[:200]}
    try:   # T-2685: never breaks a watchdog run; tests (another data root) only decide, nothing starts
        live_checks_note = live_checks_step(
            conf, state, new_state, now, dry_run=dry_run or data_root != DATA_ROOT,
            blocked=("the stack is resting for the night" if resting else f"Docker is not answering ({stalled})" if stalled
                     else "a deploy is running" if (paused or deploying) else ""))
    except Exception as exc:   # noqa: BLE001
        live_checks_note = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    try:   # T-3134: never breaks a watchdog run; tests (another data root) only decide, Docker is not called
        live = os.name == "nt" and data_root == DATA_ROOT   # owner 14 Nov: the heavy profile reads Docker and Windows
        jobs_cpu_note, jobs_cpu_actions = jobs_cpu_step(
            raw, state, new_state, conf, now, dry_run=dry_run or data_root != DATA_ROOT, state_dir=state_dir,
            blocked=("the stack is resting for the night" if resting else f"Docker is not answering ({stalled})" if stalled
                     else "a deploy is running" if (paused or deploying) else ""),
            heavy_fn=(lambda: jobs_heavy_why(conf)) if live else None,
            windows_used_fn=windows_used_pct if live else None,
            memory_used_fn=jobs_memory_used_mb if live else None,
            vm_size_fn=vm_size_live if live else None,   # T-3804: never more than the VM has ...
            vm_switch=REST.vm_switch_on(),                 # ... and, where the size switches, only on the night size
            live_used_fn=live_containers_used_mb if live else None)   # T-3863: room left for the live services
        actions += jobs_cpu_actions
    except Exception as exc:   # noqa: BLE001
        jobs_cpu_note = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    try:   # owner 11 Nov 2026: never breaks a watchdog run; tests (another data root) call neither Docker nor WSL
        real = os.name == "nt" and data_root == DATA_ROOT
        try:   # T-3804: the warning compares with the size of the part of the day
            at_utc = datetime.fromtimestamp(now, timezone.utc)
            expected = REST.vm_expected(at_utc, conf, _load_schedule(), state.get("rest"))
            if expected is not None:   # 19 Nov 2026: a wrong size says what was tried and who acts next, and when
                expected["advice"] = lambda: REST.vm_advice(at_utc, conf, _load_schedule(), state_dir)
        except Exception:   # noqa: BLE001 - an unreadable schedule: the night size, as before
            expected = None
        heavy_work = heavy_work_step(raw, conf, now, dry_run=dry_run, state_dir=state_dir,
                                     docker=_docker if real and not stalled else None,
                                     meminfo_fn=read_vm_meminfo if real else None,
                                     windows_fn=windows_memory_mb if real else None, expected=expected)
    except Exception as exc:   # noqa: BLE001
        heavy_work = {"error": f"{type(exc).__name__}: {exc}"[:200], "vm": {"level": "unknown"}}
    heavy_work = with_held_line(heavy_work, jobs_cpu_note)
    if resting or stalled or data_root != DATA_ROOT:   # tests: another data root, never Docker or a real rest
        rest_note = {"action": "none", "reason": "resting" if resting else "docker not answering" if stalled
                     else "not the production data root"}
    else:
        try:   # T-2063: never breaks a watchdog run
            rest_note = REST.rest_step(state, new_state, conf, now, dry_run=dry_run, maintenance=bool(paused or deploying),
                                       freeze_held=freeze_held,
                                       schedule=_load_schedule(), docker=_docker, launch=REST.launch_hidden,
                                       state_dir=state_dir, rebuild=REST.read_rebuild)
            # T-2344: the collector rests on its own once its after-close work is done (not when the whole stack does)
            if rest_note.get("result") != "rest started":
                rest_note["collector"] = REST.collector_rest_step(
                    state, new_state, conf, now, dry_run=dry_run, maintenance=bool(paused or deploying), freeze_held=freeze_held,
                    schedule=_load_schedule(), docker=_docker, launch=REST.launch_hidden, state_dir=state_dir)
        except Exception as exc:   # noqa: BLE001
            rest_note = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    if stalled:
        ai_demand = {"action": "none", "reason": "docker not answering"}
    else:
        try:   # T-3495: ai and Ollama start on use / for a news run while resting, stop when idle; never breaks a run
            ai_demand = REST.ai_demand_step(
                state, new_state, conf, now, ai_running=any(r.get("service") == "ai" and r.get("status") == "running"
                                                            for r in rows),
                resting=resting, freeze_held=freeze_held, maintenance=bool(paused or deploying),
                manual_off=manual_off_day(data_root) == datetime.fromtimestamp(now, IST).date().isoformat(),
                launch=REST.launch_hidden, dry_run=dry_run or data_root != DATA_ROOT, state_dir=state_dir,
                ai_on=ai_host["mode"] == "always")
        except Exception as exc:   # noqa: BLE001
            ai_demand = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    # T-3304: a rest that went ahead after its bounded wait on stuck jobs is one incident row naming them
    rest_incidents = rest_incident_actions(rest_note)
    if stalled or data_root != DATA_ROOT:   # tests: another data root, nothing starts
        vm_size_note = {"action": "none", "reason": "docker not answering" if stalled else "not the production data root"}
    else:
        try:   # T-3804: alerts only (a failed switch; the wrong size in the session); never switches, never breaks a run
            vm_size_note = REST.vm_size_step(state, new_state, conf, now, schedule=_load_schedule(),
                                             have_fn=vm_size_live, state_dir=state_dir, dry_run=dry_run)
        except Exception as exc:   # noqa: BLE001
            vm_size_note = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    rest_incidents += vm_size_note.get("incidents") or []   # the existing alert path (System > Health)
    if engine_note.get("incident"):
        rest_incidents.append(engine_note["incident"])
    if data_root == DATA_ROOT:
        try:   # T-3804 (19 Nov 2026): a stack that is up on another size before a session morning; never breaks a run
            vm_size_note["align"] = REST.align_step(
                state, new_state, conf, now, schedule=_load_schedule(), have_fn=vm_size_live, resting=bool(resting),
                busy=(f"Docker is not answering ({stalled})" if stalled else "a deploy is running (maintenance flag)"
                      if paused else f"a deploy holds the deploy lock ({deploying})" if deploying else ""),
                launch=REST.launch_hidden, state_dir=state_dir, dry_run=dry_run)
        except Exception as exc:   # noqa: BLE001
            vm_size_note["align"] = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    if data_root != DATA_ROOT:   # tests: another data root, nothing starts
        nightly_note = {"action": "none", "reason": "not the production data root"}
    else:
        try:   # T-3304: the nightly full suite no longer depends on the rest; never breaks a watchdog run
            nightly_note = REST.nightly_step(state, new_state, conf, now, dry_run=dry_run, schedule=_load_schedule(),
                                             launch=REST.launch_hidden, state_dir=state_dir)
        except Exception as exc:   # noqa: BLE001
            nightly_note = {"action": "none", "error": f"{type(exc).__name__}: {exc}"[:200]}
    if nightly_note.get("incident"):   # T-3486: a nightly launch that failed is its own incident row
        rest_incidents.append(nightly_note["incident"])
    report = {"at": stamp, "dry_run": dry_run, "perf": perf_note, "live_checks": live_checks_note, "jobs_cpu": jobs_cpu_note, "maintenance": paused, "containers": len(rows), "ai": ai_state(rows),
              "resting": bool(resting), "rest": rest_note, "nightly": nightly_note, "vm_size": vm_size_note, "start": start_note, "ai_firewall": ai_firewall,
              "deploying": deploying, "engine": engine_note,
              "ai_mode": ai_host["mode"], "ai_mode_error": ai_host["error"],
              "ai_warm": model_load, "ai_unload": model_unload, "actions": actions,
              "disk": disk, "disk_file_samples": disk_file_note, "storage": storage, "kernel": kernel,
              "storage_survey": storage_note, "deploy_record": deploys_note,
              "memory": memory, "memory_series": memory_series, "heavy_work": heavy_work,
              "day_logs": {k: v for k, v in day_logs.items() if k != "services"}, "ai_demand": ai_demand,
              "memory_series_limits": {k: v for k, v in memory_series_conf(conf).items() if k != "keep_days"}}
    if not dry_run:
        state_dir.mkdir(parents=True, exist_ok=True)
        if not paused:
            save_state(state_file, new_state, previous=state)   # T-3498: whole file or none, the last good kept as .bak
        # T-1276: every real run, paused or not, so the Watchdog card can tell a running watchdog from a missing one
        interval = 60 * max(1, _int(conf, "WIN_WATCHDOG_INTERVAL_MINUTES", 2))
        tmp = state_dir / "status.json.tmp"   # whole file or none: the reader never sees half a write
        tmp.write_text(json.dumps(status_body(report, interval_seconds=interval)), encoding="utf-8")
        os.replace(tmp, state_dir / "status.json")
        _write_atomic(state_dir / RESTARTS_FILE, owner["body"])   # T-1519: allow-list, rules and results for System
        _write_atomic(state_dir / SERVICE_ALERTS_FILE,                # T-2126: read by ideas' alert producer
                      service_alerts_body(open_incidents, at_iso, in_session=freeze_held))
        if rest_incidents:   # T-3304: its own row (not one of the run's container actions, so System stays as it is)
            write_incident(state_dir / "incidents.jsonl", {"at": stamp, "actions": rest_incidents, "rest": rest_note})
        if str(model_load.get("result", "")).startswith("load failed") or done or disk["level"] != "ok" or disk.get("host_facts_incident") or storage.get("state") == "warn" or kernel["level"] == "warn" or vm_low(report) or any(a["action"] in INCIDENT_ACTIONS + (OWNER_RESTART_ACTION,) for a in actions):
            write_incident(state_dir / "incidents.jsonl", report)   # T-1497: a repeat raises the last row's count
    return report


PLATFORM_WORDS = {0: "ok", 1: "warn", 2: "fail"}


def status_body(report: dict, *, interval_seconds: int) -> dict:
    """T-1276: the last run's summary for the ideas service's Watchdog card (orchestrator system_status
    watchdog_source reads <state>/status.json, mounted read-only). Pure; names services only, no log text."""
    at = datetime.strptime(report["at"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    # a service stopped on purpose is still not running: named here (System shows it down), but never an incident row
    failing = sorted({a["service"] for a in report.get("actions") or []
                      if a.get("action") in ("report", "handover", "restart", STOPPED_ACTION)})
    code = exit_code(report)
    level = "warn" if failing and code == 0 else PLATFORM_WORDS.get(code, "warn")   # a reported container is not ok
    return {"checked_at": at.isoformat(), "source": "docker", "interval_seconds": interval_seconds, "platform": level,
            "required_failing": " ".join(failing), "maintenance": bool(report.get("maintenance")),
            "disk": (report.get("disk") or {}).get("level"),
            "host_disk_facts": (report.get("disk") or {}).get("host_facts_error"),   # T-3788: None = written
            "resting": bool(report.get("resting")),   # T-2063: the stack is down for the night on purpose
            "memory": (report.get("memory") or {}).get("line"),   # T-1665: one plain line for System > Health
            "machine_memory": (report.get("heavy_work") or {}).get("machine"),   # T-3202: the Health memory row
            # T-2603: the UNCALIBRATED warn limits of the memory series (ideas holds no ops.conf)
            "memory_series_limits": report.get("memory_series_limits") or {}}


def exit_code(report: dict) -> int:
    if report["disk"]["level"] == "fail":
        return 2
    if report["disk"]["level"] == "warn" or report.get("storage", {}).get("state") == "warn"             or report.get("kernel", {}).get("level") == "warn" or any(a["action"] in ("restart", "handover") for a in report["actions"]):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--copy-logs", action="store_true",
                    help="T-3477: only copy every container's new log lines (Run-Docker.ps1 runs it before it recreates "
                         "or removes containers); exit 1 when a container could not be copied or the copy was skipped "
                         "(T-3537: the caller tries once more, then says so loudly)")
    ap.add_argument("--jobs-cpus", action="store_true",
                    help="T-3522: only set the jobs container's CPU and memory limits to the market-time target now "
                         "(Run-Docker.ps1 runs it after recreating jobs, before the backtest rebuild: off-market that "
                         "is the heavy profile); exit 1 when they could not be set")
    args = ap.parse_args(argv)
    if args.jobs_cpus:
        code, line = jobs_cpus_now(time.time(), heavy_why=deploy_rebuild_reason(),
                                   windows_used_fn=windows_used_pct, memory_used_fn=jobs_memory_used_mb,
                                   vm_size_fn=vm_size_live, vm_switch=REST.vm_switch_on(),
                                   live_used_fn=live_containers_used_mb)
        print(line)
        return code
    if args.copy_logs:
        note = log_copy_step(inspect_project(), DATA_ROOT, POLICY.load_conf(), time.time(), dry_run=args.dry_run)
        print(f"Whole-day logs: {note.get('skipped') or str(note.get('lines', 0)) + ' new lines copied'}"
              + (f"; not copied: {', '.join(note['errors'])}" if note.get("errors") else ""))
        failed = bool(note.get("errors")) or (bool(note.get("skipped")) and note.get("skipped") != "dry run")
        return 1 if failed else 0
    report = run(dry_run=args.dry_run)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        d = report["disk"]
        print(f"{report['at']} containers={report['containers']} ai={report.get('ai', '?')} disk={d['level']} ({d['free_gb']} GB free)"
              f"{' MAINTENANCE' if report['maintenance'] else ''}{' DRY-RUN' if report['dry_run'] else ''}")
        st = report.get("storage") or {}
        print(f"  storage: {st.get('state')} " + (f"(peak {st['peak_growth_mb_per_day']} MB/day, 7-day budget {st['budget_gb']} GB, free covers {st['covers_days']} days)"
                                                 if st.get('samples', 0) >= 2 and 'budget_gb' in st else f"({st.get('reason', '')})"))
        w = report.get("ai_warm") or {}
        print(f"  ai warm: {w.get('action')} - {w.get('reason')}{' -> ' + w.get('result', w.get('skipped', '')) if w.get('action') == 'warm' else ''}")
        pf = report.get("perf") or {}
        if pf.get("enabled") or pf.get("error"):   # T-1661
            print(f"  perf probe: {pf.get('probe', pf.get('error', ''))}{'; ' + '; '.join(pf['tickets']) if pf.get('tickets') else ''}")
        lc = report.get("live_checks") or {}   # T-2685
        print(f"  live checks: {lc.get('action')} - {lc.get('reason', lc.get('error', ''))}"
              f"{' -> ' + str(lc.get('result', lc.get('skipped', ''))) if lc.get('action') == 'run' else ''}")
        jc = report.get("jobs_cpu") or {}   # T-3134
        print(f"  jobs CPU: {jc.get('action')} - {jc.get('reason', jc.get('error', ''))}"
              f"{' -> ' + str(jc.get('result', jc.get('skipped', ''))) if jc.get('action') == 'update' else ''}")
        fw = report.get("ai_firewall") or {}   # T-3642
        if fw.get("action") == "apply" or fw.get("error"):
            print(f"  ai host firewall: {fw.get('reason', fw.get('error', ''))} -> {fw.get('result', fw.get('skipped', ''))}")
        for a in report["actions"]:
            print(f"  {a['service']}:{a['action']} -{a['reason']}{' -> ' + a.get('result', a.get('skipped', '')) if a['action'] == 'restart' else ''}")
    return exit_code(report)


if __name__ == "__main__":
    sys.exit(main())
