#!/usr/bin/env python3
"""Docker-aware watchdog and disk guard for the MarketMind Compose stack (T-765, C-07). Standard library only.

Runs on the HOST (Windows Task Scheduler via Install-DockerWatchdog.ps1, or by hand), never in a container, so no
container gets the Docker socket. Each run:

1. Reads every container of the Compose project (`docker inspect`). A container whose health check has said
   ``unhealthy`` for READY_FAIL_LIMIT consecutive runs is restarted, at most RESTART_BUDGET times per container per
   rolling hour; past the budget it is handed to a human (incident, no restart). Docker itself restarts a container
   that EXITED (restart: unless-stopped), so the watchdog only reports those.
2. Before restarting the Orchestrator it sends SIGUSR1 (all-thread stack dump, T-793) and saves the last minutes of
   its log to diagnostics/, so a hang's cause survives the restart that ends it.
3. Checks free space on the drive that holds the Docker data root (DISK_WARN_GB / DISK_FAIL_GB, deploy/ops.conf).

Never deletes data, never touches Kite, orders, credentials or trading rules. A maintenance flag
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
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "marketmind-prod"   # owner 20 Oct: stacks are prod and dev
DATA_ROOT = ROOT / "local-data" / "docker"
STATE_DIR = DATA_ROOT / "watchdog"
DIAG_SERVICES = {"decisions"}          # services that get a stack dump + log capture before a restart
# T-1172 (owner 21 Oct, tier 3 on demand): the AI services sit behind the compose profile 'ai'. Absent or stopped is a
# normal state ("AI off"): never an action, incident or warning. Running and unhealthy is healed like any other service.
ON_DEMAND = {"ai", "ai-web"}
MAINTENANCE_MAX_S = 7200
HOUR = 3600.0
GIB = 1024 ** 3
REDACT_MODULE = ROOT / "mia" / "market_observability" / "redact.py"
WITHHELD = "[log capture withheld: the shared redaction (mia/market_observability/redact.py) could not be loaded]\n"


def _load_redactor(path: Path = REDACT_MODULE):
    """T-490: the ONE redaction engine (market_observability), loaded by file so this host script stays free of the
    mia package; None when it cannot load (the caller then withholds the text instead of writing it raw)."""
    try:
        spec = importlib.util.spec_from_file_location("mm_redact", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.redact_text
    except Exception:   # noqa: BLE001 - any failure means "cannot redact": fail closed below
        return None


def redact(text: str, redactor=None) -> str:
    """Credential redaction for anything this watchdog writes to disk (incident rows, diagnostics logs)."""
    redactor = redactor or _load_redactor()
    return WITHHELD if redactor is None else redactor(text)


def ops_conf(path: Path = ROOT / "deploy" / "ops.conf") -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                out[key.strip()] = value.split("#", 1)[0].strip().strip('"')
    except OSError:
        pass
    return out


def _int(conf: dict, key: str, default: int) -> int:
    try:
        return int(conf.get(key, default))
    except (TypeError, ValueError):
        return default


# ── pure decisions (unit-tested) ─────────────────────────────────────────────────────────────────────────────────────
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
        rows.append({"name": str(c.get("Name", "")).lstrip("/"), "service": labels.get("com.docker.compose.service", ""),
                     "status": state.get("Status"), "health": (state.get("Health") or {}).get("Status")})
    return rows


def decide(rows: list[dict], state: dict, now: float, *, fail_limit: int = 3, budget: int = 3) -> tuple[list[dict], dict]:
    """Actions for this run and the new state. ``state``: {"fails": {svc: n}, "restarts": {svc: [epoch, ...]}}."""
    fails = dict(state.get("fails") or {})
    restarts = {k: [t for t in v if now - t < HOUR] for k, v in (state.get("restarts") or {}).items()}
    actions: list[dict] = []
    for row in rows:
        svc = row["service"] or row["name"]
        if row["status"] != "running":
            fails.pop(svc, None)
            if svc in ON_DEMAND:   # T-1172: stopped AI is "AI off" (mm ai off), not an incident
                continue
            actions.append({"service": svc, "action": "report", "reason": f"container {row['status']} (Docker restarts it)"})
            continue
        if row["health"] != "unhealthy":
            fails.pop(svc, None)
            continue
        fails[svc] = fails.get(svc, 0) + 1
        if fails[svc] < fail_limit:
            actions.append({"service": svc, "action": "wait", "reason": f"unhealthy {fails[svc]}/{fail_limit}"})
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


def ai_state(rows: list[dict]) -> str:
    """T-1172: 'on' when an AI container is running, else 'off' (a normal state)."""
    return "on" if any(r.get("service") in ON_DEMAND and r.get("status") == "running" for r in rows) else "off"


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
            "safety": safety, "budget_gb": round(budget / GIB, 2), "free_gb": round(free_bytes / GIB, 1), "covers_days": covers}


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


def windows_kernel(find_top: bool = False) -> tuple[int | None, int | None, dict | None]:
    """(paged pool bytes, total handles, {name, pid, handles} of the biggest holder when asked); Nones off Windows."""
    if os.name != "nt":
        return None, None, None
    import ctypes
    from ctypes import wintypes

    class PerfInfo(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("CommitTotal", ctypes.c_size_t), ("CommitLimit", ctypes.c_size_t),
                    ("CommitPeak", ctypes.c_size_t), ("PhysicalTotal", ctypes.c_size_t), ("PhysicalAvailable", ctypes.c_size_t),
                    ("SystemCache", ctypes.c_size_t), ("KernelTotal", ctypes.c_size_t), ("KernelPaged", ctypes.c_size_t),
                    ("KernelNonpaged", ctypes.c_size_t), ("PageSize", ctypes.c_size_t), ("HandleCount", wintypes.DWORD),
                    ("ProcessCount", wintypes.DWORD), ("ThreadCount", wintypes.DWORD)]
    info = PerfInfo(); info.cb = ctypes.sizeof(info)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info), info.cb):
        return None, None, None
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
PUBLISHED = {"web": 3300, "ai-web": 3100}   # compose service -> 127.0.0.1 port on Windows


def port_open(port: int, host: str = "127.0.0.1", timeout: float = 3.0) -> bool:
    import socket
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def port_actions(rows: list[dict], probe=port_open) -> list[dict]:
    """A running, healthy container whose published port refuses from Windows: restart it (re-registers the port)."""
    out = []
    for row in rows:
        port = PUBLISHED.get(row.get("service", ""))
        if port and row.get("status") == "running" and row.get("health") == "healthy" and not probe(port):
            out.append({"name": row["name"], "service": row["service"], "action": "restart", "diagnose": False,
                        "reason": f"published port {port} refuses connections from Windows while the container is healthy"})
    return out


def maintenance_active(flag: Path, now: float) -> bool:
    try:
        return now - flag.stat().st_mtime < MAINTENANCE_MAX_S
    except OSError:
        return False


# ── side effects ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _docker(*args: str, timeout: float = 60) -> subprocess.CompletedProcess:
    # T-1031: on Windows a console child (docker.exe) opens its own window unless told not to
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, check=False, creationflags=flags)


def inspect_project() -> list[dict]:
    ids = _docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={PROJECT}").stdout.split()
    if not ids:
        return []
    out = _docker("inspect", *ids)
    return json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else []


def diagnose(name: str, diag_dir: Path, stamp: str) -> Path:
    """SIGUSR1 (faulthandler dump of every thread, T-793), then the last 10 minutes of the log to a file."""
    _docker("kill", "-s", "USR1", name, timeout=15)
    time.sleep(3)
    logs = _docker("logs", "--since", "10m", name, timeout=60)
    diag_dir.mkdir(parents=True, exist_ok=True)
    path = diag_dir / f"{stamp}-{name}.log"
    path.write_text(redact(logs.stdout + logs.stderr), encoding="utf-8")   # T-490: never raw
    return path


def run(dry_run: bool = False, data_root: Path = DATA_ROOT) -> dict:
    conf = ops_conf()
    now = time.time()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    state_dir = data_root / "watchdog"
    state_file = state_dir / "state.json"
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    paused = maintenance_active(state_dir / "maintenance", now)
    rows = containers(inspect_project())
    actions, new_state = decide(rows, state, now, fail_limit=_int(conf, "READY_FAIL_LIMIT", 3),
                                budget=_int(conf, "RESTART_BUDGET", 3))
    if os.name == "nt":   # the forwarded ports are only seen from the Windows side
        already = {a.get("name") for a in actions}
        actions += [a for a in port_actions(rows) if a["name"] not in already]
    paged, handles, _ = windows_kernel()
    kernel = kernel_state(paged, handles)
    if kernel["level"] == "warn":   # only then look for the holder (it opens every process)
        kernel = kernel_state(paged, handles, windows_kernel(find_top=True)[2])
    usage = shutil.disk_usage(data_root if data_root.exists() else ROOT)
    disk = disk_state(usage.free, warn_gb=float(conf.get("DISK_WARN_GB", 20)), fail_gb=float(conf.get("DISK_FAIL_GB", 10)))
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
    # T-810: one size sample per IST day, then the measured 7-day budget against the free space
    sizes_file = state_dir / "sizes.jsonl"
    try:
        samples = [json.loads(line) for line in sizes_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        samples = []
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat()
    if not dry_run and not any(x.get("day") == today for x in samples):
        per = folder_sizes(data_root)
        sample = {"day": today, "total": sum(per.values()), "folders": per}
        samples.append(sample)
        state_dir.mkdir(parents=True, exist_ok=True)
        with sizes_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(sample) + "\n")
    storage = storage_budget(samples, usage.free)
    report = {"at": stamp, "dry_run": dry_run, "maintenance": paused, "containers": len(rows), "ai": ai_state(rows), "actions": actions,
              "disk": disk, "storage": storage, "kernel": kernel}
    if not dry_run:
        state_dir.mkdir(parents=True, exist_ok=True)
        if not paused:
            state_file.write_text(json.dumps(new_state), encoding="utf-8")
        if done or disk["level"] != "ok" or storage.get("state") == "warn" or kernel["level"] == "warn" or any(a["action"] in ("handover", "report") for a in actions):
            with (state_dir / "incidents.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(report) + "\n")
    return report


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
    args = ap.parse_args(argv)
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
        for a in report["actions"]:
            print(f"  {a['service']}: {a['action']} - {a['reason']}{' -> ' + a.get('result', a.get('skipped', '')) if a['action'] == 'restart' else ''}")
    return exit_code(report)


if __name__ == "__main__":
    sys.exit(main())
