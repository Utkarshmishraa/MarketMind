#!/usr/bin/env python3
"""Morning go / no-go (T-255, PMO 3.3): one screen, GO or NO-GO with reasons, before the open on the live machine.

Read-only: GET requests, `git rev-parse` / `git ls-remote`, `df`. It never logs in to Kite, restarts, starts or
changes anything. Exit 0 = GO, 1 = NO-GO, 2 = not armed (this is not the live machine).
Every threshold comes from deploy/ops.conf. WS-A/B/C fields that an older build lacks give WARN
("not available in this build"), never a false PASS and never a crash. AIAD and the optional signal collector are
reported but can never cause NO-GO.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard  # noqa: E402
import mm_policy  # noqa: E402

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
ORCH, SERVER, TRACKER = "http://127.0.0.1:8001", "http://127.0.0.1:8000", "http://127.0.0.1:8002"
# Advisory reminder (AI resource panel D6, 8 Oct): never a check, never part of the verdict. Windows' power mode is not
# readable reliably from WSL (powercfg shows the plan, not the Windows 11 power-mode slider), so it is only a reminder.
POWER_REMINDER = "Reminder: Windows on AC power and 'Best performance' power mode during market hours (not checked)."
VERIFY_DIR = Path(os.environ.get("MARKETMIND_VERIFY_DIR", "/var/log/marketmind/verify"))


@dataclass
class Result:
    name: str
    status: str
    detail: str = ""
    action: str = ""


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

    def git(self, *args: str) -> str | None:
        for repo in ("/opt/mia", str(mm_policy.ROOT)):
            try:
                out = subprocess.run(["git", "-c", "safe.directory=*", "-C", repo, *args], capture_output=True,
                                     text=True, timeout=25)
                if out.returncode == 0 and out.stdout.strip():
                    return out.stdout.strip()
            except (OSError, subprocess.TimeoutExpired):
                continue
        return None

    def bundle_status(self, day: str) -> dict | None:
        script = Path(__file__).resolve().parent / "session_bundle.py"
        if not script.exists():
            return None
        try:
            out = subprocess.run([sys.executable, str(script), "status", "--date", day], capture_output=True, text=True, timeout=30)
            return json.loads(out.stdout.strip().splitlines()[-1])
        except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
            return None

    def disk_free_gb(self, path: str) -> float | None:
        try:
            return shutil.disk_usage(path).free / 1e9
        except OSError:
            return None

    def vhdx_location(self) -> dict:
        return disk_guard.vhdx_location()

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


def run_checks(env: Env, conf: dict[str, str], root: Path = mm_policy.ROOT) -> list[Result]:
    out: list[Result] = []
    add = lambda *a, **k: out.append(Result(*a, **k))  # noqa: E731
    now = env.now()
    ist = ZoneInfo(conf["FREEZE_TZ"])
    today = now.astimezone(ist).date()

    # 1. deployed commit = the tip of the branch this checkout tracks on GitHub (main for a release checkout,
    #    develop or a review branch while the user tests a candidate: 6 Oct the live machine ran the review branch
    #    and the old main-only comparison produced a false NO-GO), and every service runs it
    deployed = env.git("rev-parse", "HEAD")
    branch = (env.git("rev-parse", "--abbrev-ref", "HEAD") or "main").strip() or "main"
    if branch == "HEAD":
        branch = "main"
    remote_line = env.git("ls-remote", "origin", f"refs/heads/{branch}")
    origin = remote_line.split()[0] if remote_line else None
    origin_src = f"origin/{branch}"
    if origin is None:
        origin = env.git("rev-parse", f"refs/remotes/origin/{branch}")
        origin_src = f"last fetched origin/{branch}"
    if not deployed:
        add("Deployed commit", FAIL, "cannot read the deployed commit", "double-click Status MarketMind")
    elif not origin:
        add("Deployed commit", WARN, f"{deployed[:8]} deployed; origin/{branch} unknown (offline?)", "check the network, then run this again")
    elif deployed == origin:
        add("Deployed commit", PASS, f"{deployed[:8]} = origin/{branch}" + ("" if not origin_src.startswith("last fetched") else " (offline: last fetched)"))
    else:
        add("Deployed commit", FAIL, f"deployed {deployed[:8]} but origin/{branch} is {origin[:8]}",
            "run the session on the deployed known-good release; update only in the evening window")
    stale = []
    for name, base in (("server", SERVER), ("orchestrator", ORCH), ("tracker", TRACKER)):
        code, body = env.http(f"{base}/version", 4)
        running = _get(body, "commit")
        if deployed and running and running != "unknown" and not deployed.startswith(running) and not running.startswith(deployed[:7]):
            stale.append(f"{name} runs {running[:8]}")
    if stale:
        add("Running code", FAIL, "; ".join(stale) + f" but {(deployed or '?')[:8]} is deployed", "restart after the close (a service predates the deploy)")
    else:
        add("Running code", PASS, "services run the deployed commit")

    # 2. services healthy AND ready (WS-A `ready`; an older build without it is tolerated)
    code, health = env.http(f"{ORCH}/health", 10)
    problems, notes = [], []
    if code != 200 or not isinstance(health, dict):
        problems.append(f"orchestrator /health HTTP {code or 'no answer'}")
    else:
        if "ready" in health:
            if health["ready"] is not True:
                problems.append(f"orchestrator NOT READY ({json.dumps(health.get('ready_detail'))[:160]})")
        else:
            notes.append("orchestrator has no `ready` field in this build")
        for key in ("orchestrator", "server", "tracker"):
            if health.get(key) != "healthy":
                problems.append(f"{key} is {health.get(key)}")
    for name, url in (("server", f"{SERVER}/health"), ("tracker", f"{TRACKER}/api/tracker/status"),
                      ("client :3000", "http://127.0.0.1:3000/dashboard"), ("insight-data :8004", "http://127.0.0.1:8004/health")):
        c, body = env.http(url, 10)
        if c != 200:
            problems.append(f"{name} HTTP {c or 'no answer'}")
        elif name == "tracker" and isinstance(body, dict) and body.get("ready") is False:
            problems.append("tracker NOT READY")
    if problems:
        add("Services healthy and ready", FAIL, "; ".join(problems), "double-click Status MarketMind; do not deploy, roll back if a release caused it")
    else:
        add("Services healthy and ready", PASS if not notes else WARN, "; ".join(notes) or "MarketMind server, Orchestrator, Tracker, web app, Insight data")

    # 3. Kite session (status endpoint only; never logs in)
    code, kite = env.http(f"{SERVER}/broker/kite/status", 10)
    if code == 200 and isinstance(kite, dict) and kite.get("tokenValid") is True:
        add("Kite session", PASS, "token valid")
    else:
        add("Kite session", FAIL, "no valid Kite token" if code == 200 else f"status HTTP {code or 'no answer'}",
            "MIA -> Settings -> Connect Zerodha (the user logs in; this tool never does)")

    # 4. contract facts
    code, facts = env.http(f"{ORCH}/api/orchestrator/contract-facts", 10)
    state = _get(facts, "symbols", "NIFTY", "state", default=None)
    if state == "FRESH":
        add("Contract facts (NIFTY)", PASS, "FRESH")
    else:
        add("Contract facts (NIFTY)", FAIL, f"state {state or f'HTTP {code}'}", "log in to Kite; facts reload within 2 minutes, then run this again")

    # 5/6/7. batch health: ban list, last night's chain, yesterday's label and bundle
    code, bh = env.http(f"{ORCH}/api/orchestrator/batch-health", 15)
    if code != 200 or not isinstance(bh, dict):
        for n in ("Today's F&O ban list", "Last night's batch chain", "Yesterday labelled and bundled"):
            add(n, FAIL if n != "Yesterday labelled and bundled" else WARN, f"batch-health HTTP {code or 'no answer'}", "open MIA -> Batch jobs")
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
                "today's list loads (index ideas unaffected)",
                "the retry timer keeps trying; or double-click Load F&O Ban List")
        elif "fallback" in ban:
            # user 9 Oct 2026: no list from the last 3 trading days -> NO-GO (the gates fail closed for stock F&O)
            add("Today's F&O ban list", FAIL, "NOT LOADED and no list from the last 3 trading days - stock F&O ideas blocked",
                "LOAD IT: double-click Load F&O Ban List (it tries NSE, otherwise you paste the list)")
        else:
            # A build without the previous-day fallback (no "fallback" field): WARN as before (lead decision 5 Oct:
            # the risk gate already fails closed for STOCK F&O ideas, indices are exempt).
            add("Today's F&O ban list", WARN, "NOT LOADED - stock F&O ideas stay blocked (index ideas unaffected)",
                "LOAD IT: double-click Load F&O Ban List (it tries NSE, otherwise you paste the list)")
        local = now.astimezone(ist)
        closed_today = mm_policy.is_trading_day(today, conf, root) and local.time() >= mm_policy.hm(conf["FREEZE_END"])
        prev = (today if closed_today else mm_policy.previous_trading_day(today, conf, root)).isoformat()   # last COMPLETED session
        bad, missing, advisory = [], [], []
        advisory_jobs = set(str(conf.get("ADVISORY_BATCH_JOBS", "")).replace(",", " ").split())
        for job in bh.get("jobs") or []:
            ok_session = job.get("last_success_session")
            if ok_session and ok_session >= prev:
                continue
            label = f"{job.get('job')} ({job.get('status')})"
            if job.get("job") in advisory_jobs:
                advisory.append(label)
            else:
                (bad if job.get("status") in ("FAILED", "TIMEOUT") else missing).append(label)
        if advisory and not bad:
            add("NSE-dependent batch job (advisory)", WARN, f"for {prev}: " + ", ".join(advisory),
                "stock F&O ideas stay blocked until the ban list is loaded; see MIA -> Batch jobs")
        if bad:
            add("Last night's batch chain", FAIL, f"for {prev}: " + ", ".join(bad), "evidence for the last session is incomplete; see MIA -> Batch jobs")
        elif missing:
            add("Last night's batch chain", WARN, f"not yet done for {prev}: " + ", ".join(missing), "check MIA -> Batch jobs")
        else:
            add("Last night's batch chain", PASS, f"all {len(bh.get('jobs') or [])} jobs succeeded for {prev}")
        bundle = env.bundle_status(prev)   # WS-B session_bundle.py status; None on a build without it
        if bundle is None:
            bundle = next((bh[k] for k in ("session_bundle", "bundle") if k in bh), None)
        labels = next((bh[k] for k in ("outcome_labels", "label_coverage", "labels") if k in bh), None)
        if bundle is None and labels is None:
            add("Yesterday labelled and bundled", WARN, "not available in this build", "")
        else:
            ok_bundle = bool(_get(bundle, "ok", default=_get(bundle, "complete", default=bool(bundle)))) if bundle is not None else None
            if _get(bundle, "exists") is False and labels is None:
                add("Yesterday labelled and bundled", WARN, f"no session bundle for {prev} yet (first night of this build?)", "the bundle is built by itself at 19:20 and 08:00; double-click Study MarketMind Session to retry")
            elif ok_bundle is False or labels in (False, 0):
                add("Yesterday labelled and bundled", FAIL, f"bundle={bundle} labels={labels}", "evidence loop incomplete for the last session")
            else:
                add("Yesterday labelled and bundled", PASS, f"bundle={'ok' if ok_bundle else 'n/a'} labels={labels if labels is not None else 'n/a'}")

    # 8. disk (T-285: the Windows drive that holds the WSL disk; WSL's own `df /` cannot see it fill up)
    rep = disk_guard.collect(conf, vhdx=env.vhdx_location(), free=env.disk_free_gb)
    st = {disk_guard.OK: PASS, disk_guard.WARN: WARN, disk_guard.FAIL: FAIL}[rep["level"]]
    add("Disk space", st, disk_guard.summary(rep),
        "free space on the Windows drive that holds the WSL disk before the open" if st != PASS else "")

    # 9. clock / timezone
    problems = []
    if now.year < 2026:
        problems.append(f"system year {now.year}")
    ref = env.http_date(conf["CLOCK_REFERENCE_URL"])
    if ref is None:
        add("Clock and timezone", WARN, f"IST now {now.astimezone(ist):%H:%M:%S}; offset UNAVAILABLE (could not compare with an external clock)",
            "") if not problems else add("Clock and timezone", FAIL, "; ".join(problems), "fix the Windows clock (sync time) and restart WSL after the close")
    else:
        offset = abs((now - ref.astimezone(timezone.utc)).total_seconds())
        st = FAIL if offset > float(conf["CLOCK_FAIL_SECONDS"]) or problems else WARN if offset > float(conf["CLOCK_WARN_SECONDS"]) else PASS
        add("Clock and timezone", st, f"IST now {now.astimezone(ist):%H:%M:%S}, offset {offset:.0f}s" + (f"; {'; '.join(problems)}" if problems else ""),
            "sync the Windows clock; WSL lags after sleep" if st != PASS else "")

    # 10. AI model (advisory only). T-1172 (owner 21 Oct): AIAD is on demand (compose profile 'ai', `mm ai on`); an AI
    # app that does not answer at all is "AI off", a normal state (PASS), and its link check below is skipped.
    code, adm = env.http("http://127.0.0.1:3100/api/aiad/admission", 10)
    loaded = _get(adm, "loaded", default=None)
    ai_off = not code
    if code == 200 and loaded:
        add("Local AI model (advisory)", PASS, "model loaded")
    elif ai_off:
        add("Local AI model (advisory)", PASS, "AI is off (on demand: scripts/mm.ps1 ai on) - never required for the session")
    else:
        add("Local AI model (advisory)", WARN, "AIAD answers but no model is loaded - never required for the session", "")

    # 10b. T-444 (data review S1c): MIA's own link to AIAD. A revoked or stale client token shows as "AIAD HTTP 401"
    # in Server /ai/status: the desk AI panel then says unavailable all day. WARN only (R-069: AI is advisory).
    code, ai = env.http("http://127.0.0.1:8000/ai/status", 8)
    detail = " ".join(str(_get(ai, k, default="") or "") for k in ("detail", "reason", "error", "message"))
    if ai_off:
        add("MIA -> AIAD link (advisory)", PASS, "not checked: AI is off (on demand)")
    elif code == 401 or "AIAD HTTP 401" in detail:   # ai_gateway.status() answers 200 with error "AIAD HTTP 401"
        add("MIA -> AIAD link (advisory)", WARN, "AIAD rejects MIA's client token (AIAD HTTP 401): the desk AI panel is unavailable",
            "after the close: marketmind update $(git -C /opt/mia rev-parse HEAD) re-registers the MIA client")
    elif code == 200 and _get(ai, "available", default=False):
        add("MIA -> AIAD link (advisory)", PASS, "MarketMind server reaches AIAD")
    else:
        add("MIA -> AIAD link (advisory)", WARN, f"MarketMind server /ai/status HTTP {code or 'no answer'}" + (f": {detail.strip()[:80]}" if detail.strip() else ""), "")

    # 10c. T-444 (AI resource panel): a model only partly in GPU memory runs several times slower on the CPU.
    code, ps = env.http("http://127.0.0.1:11434/api/ps", 8)
    models = _get(ps, "models", default=None)
    if code == 200 and isinstance(models, list) and models:
        split = [m for m in models if isinstance(m, dict) and isinstance(m.get("size"), (int, float))
                 and isinstance(m.get("size_vram"), (int, float)) and m["size"] > 0 and m["size_vram"] < m["size"]]
        if split:
            m = split[0]
            add("AI model on the GPU (advisory)", WARN,
                f"{m.get('name', 'model')} partly on CPU ({100 * m['size_vram'] / m['size']:.0f}% in GPU memory): answers are slower",
                "close other GPU apps (browser hardware acceleration, games), then reload the model after the close")
        else:
            add("AI model on the GPU (advisory)", PASS, "loaded fully in GPU memory")

    # 11. Orchestrator in Live mode
    code, tm = env.http(f"{ORCH}/api/orchestrator/test-mode", 8)
    code2, st = env.http(f"{ORCH}/api/orchestrator/status", 8)
    mode = _get(st, "mode")
    if code == 200 and isinstance(tm, dict) and not tm.get("active") and code2 == 200:
        add("Orchestrator mode", PASS, f"LIVE data, trading mode {mode}")
    elif (code == 200 and isinstance(tm, dict) and tm.get("active") and code2 == 200
          and tm.get("market_session") in ("CLOSED", "POST_MARKET", "HOLIDAY")):
        # replay_lab/settings.yaml ships test_mode.enabled with allow_during_market_hours false: the Orchestrator
        # turns replay off by itself from 09:00 IST (orchestrator/test_mode.py), so a closed-market read is expected.
        add("Orchestrator mode", PASS, f"replay mode is on while the market is {tm.get('market_session')}; it switches itself off "
            f"from 09:00 IST (trading mode {mode}). Re-check after 09:00: it must read LIVE")
    else:
        add("Orchestrator mode", FAIL, "TEST/REPLAY mode is active" if _get(tm, "active") else f"mode unreadable (HTTP {code}/{code2})",
            "switch off test mode in replay_lab/settings.yaml (after the close), then restart")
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
    verify_dir = verify_dir or VERIFY_DIR
    try:
        verify_dir.mkdir(parents=True, exist_ok=True)
        path = verify_dir / f"go-no-go-{now.astimezone(ZoneInfo('Asia/Kolkata')):%Y%m%d-%H%M%S}.md"
        plain = "\n".join(l for l in text.splitlines())
        path.write_text(f"# Morning go/no-go - {verdict}\n\n```\n{plain}\n```\n\n" + json.dumps(
            {"verdict": verdict, "results": [r.__dict__ for r in results]}, indent=1) + "\n", encoding="utf-8")
        return path
    except OSError:
        return None


def main(argv: list[str] | None = None, env: Env | None = None) -> int:
    ap = argparse.ArgumentParser(prog="marketmind go-no-go")
    ap.add_argument("--any-machine", action="store_true", help="run on a machine that is not listed as live")
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    env = env or Env()
    conf = mm_policy.load_conf()
    role = mm_policy.machine_role(conf=conf, hostname=env.hostname())
    now = env.now()
    if role != "live" and not a.any_machine:
        print(f"NOT ARMED: this machine ({env.hostname()}) is not listed in deploy/live-machines.txt (role {role}).\n"
              "The morning go/no-go only judges the live machine. Use --any-machine to run it anyway.")
        return 2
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
            text += "\n\n  (Your limits at a glance are unavailable here: run `marketmind settings`.)"
    print(json.dumps({"verdict": verdict, "results": [r.__dict__ for r in results]}) if a.json else text)
    if not a.no_log:
        path = write_log(text, results, verdict, now)
        if verdict == "NO-GO":
            try:
                mm_policy.INCIDENT_DIR.mkdir(parents=True, exist_ok=True)
                (mm_policy.INCIDENT_DIR / f"{now:%Y%m%d-%H%M%S}-go-no-go-no-go.md").write_text(
                    "# Incident: morning go/no-go NO-GO\n\n" + "\n".join(f"- {r.name}: {r.detail}" for r in results if r.status == FAIL) + "\n", encoding="utf-8")
            except OSError:
                pass
        if path and not a.json:
            print(f"  Logged: {path}")
    return 0 if verdict == "GO" else 1


if __name__ == "__main__":
    sys.exit(main())
