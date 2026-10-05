#!/usr/bin/env python3
"""One read-only status screen: `marketmind overview` (the "Status MarketMind" icon).

Role, freeze state, deployed commit, services and readiness, Kite state, signal engine mode and state, last night's
batch chain and session bundle, timers and disk. It reuses the checks of the morning go/no-go (scripts/go_no_go.py,
thresholds in deploy/ops.conf) and the engine mode logic (scripts/engine_mode.py); it changes nothing, logs in
nowhere and never reads credentials. Exit 0 = nothing blocking, 1 = something blocking (red), 2 = could not run.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import disk_guard  # noqa: E402
import engine_mode  # noqa: E402
import go_no_go  # noqa: E402
import mm_policy  # noqa: E402

TIMERS = ("mia-ban-list.timer", "marketmind-session-bundle.timer", "marketmind-watchdog.timer", "mia-insight-archive.timer",
          "mia-batches.timer", "mia-recorder.timer", "aiad-warm.timer")
GROUPS = [  # plain-English heading -> go/no-go result names (anything else lands under "Other")
    ("Release and services", ("Deployed commit", "Running code", "Services healthy and ready", "Orchestrator mode")),
    ("Kite", ("Kite session", "Contract facts (NIFTY)")),
    ("Last night", ("Last night's batch chain", "NSE-dependent batch job (advisory)", "Yesterday labelled and bundled", "Today's F&O ban list")),
    ("Machine", ("Disk space", "Clock and timezone", "Local AI model (advisory)", "Machine role")),
]


def timer_lines() -> list[str]:
    out = []
    for t in TIMERS:
        try:
            enabled = subprocess.run(["systemctl", "is-enabled", t], capture_output=True, text=True, timeout=15).stdout.strip() or "not installed"
            nxt = ""
            if enabled == "enabled":
                nxt = subprocess.run(["systemctl", "show", t, "-p", "NextElapseUSecRealtime", "--value"], capture_output=True,
                                     text=True, timeout=15).stdout.strip()
            out.append(f"  {'[OK]  ' if enabled == 'enabled' else '[WARN]'} {t:<34} {enabled}" + (f"   next: {nxt}" if nxt else ""))
        except (OSError, subprocess.TimeoutExpired):
            out.append(f"  [WARN] {t:<34} unknown")
    return out


def main() -> int:
    env = go_no_go.Env()
    conf = mm_policy.load_conf()
    now = env.now()
    color = sys.stdout.isatty() or os.environ.get("FORCE_COLOR") == "1"
    paint = (lambda s, c: f"\033[{c}m{s}\033[0m") if color else (lambda s, c: s)
    col = {go_no_go.PASS: "32", go_no_go.WARN: "33", go_no_go.FAIL: "31"}
    role = mm_policy.machine_role(conf=conf, hostname=env.hostname())
    freeze = mm_policy.freeze_state(now, conf)
    commit = env.git("rev-parse", "HEAD")
    print(f"MARKETMIND STATUS   {now.astimezone(go_no_go.ZoneInfo('Asia/Kolkata')):%a %d %b %Y %H:%M IST}")
    print(f"  Machine role: {role.upper()}    Deployed commit: {(commit or '?')[:8]}")
    print(f"  Change freeze: {freeze['state']} - {freeze['message']}")
    try:
        results = go_no_go.run_checks(env, conf)
    except Exception as exc:  # noqa: BLE001 - a status screen must still print something
        print(f"  Could not run the checks: {type(exc).__name__}: {exc}")
        print("MARKETMIND STATUS: UNKNOWN")
        return 2
    by_name = {r.name: r for r in results}
    shown: set[str] = set()
    for title, names in GROUPS:
        rows = [by_name[n] for n in names if n in by_name]
        if not rows:
            continue
        print(f"\n{title}")
        for r in rows:
            shown.add(r.name)
            print(f"  {paint('[' + r.status + ']', col[r.status])} {r.name:<32} {r.detail}")
            if r.action and r.status != go_no_go.PASS:
                print(f"         -> {r.action}")
    rest = [r for r in results if r.name not in shown]
    if rest:
        print("\nOther")
        for r in rest:
            print(f"  {paint('[' + r.status + ']', col[r.status])} {r.name:<32} {r.detail}")
    try:   # T-285: store sizes and growth per day; also records today's sample (one small history file)
        rep = disk_guard.collect(conf, vhdx=env.vhdx_location(), free=env.disk_free_gb)
        print("\nDisk guard (Windows drive of the WSL disk, store sizes, growth)")
        print("\n".join(disk_guard.lines(rep)))
        print(f"  history: {disk_guard.record(rep)}")
    except Exception as exc:  # noqa: BLE001 - a status screen must still print something
        print(f"\nDisk guard: unavailable ({type(exc).__name__})")
    print("\nSignal engine")
    for line in engine_mode.status_lines():
        print("  " + line)
    print("\nTimers (these run the nightly work by themselves)")
    for line in timer_lines():
        print(line)
    fails = [r.name for r in results if r.status == go_no_go.FAIL]
    warns = [r.name for r in results if r.status == go_no_go.WARN]
    print()
    if fails:
        print(f"MARKETMIND STATUS: ATTENTION - {len(fails)} blocking: {', '.join(fails)}")
        return 1
    print(f"MARKETMIND STATUS: OK - nothing blocking, {len(warns)} warning(s). This screen changed nothing.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
