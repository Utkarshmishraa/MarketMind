#!/usr/bin/env python3
"""Signal engine mode on THIS machine: `marketmind engine mode observe|submit|status` (the "Signal Engine Mode" icon).

The mode is a per-machine operating decision, so it lives in a file OUTSIDE the git tree
(/etc/mia/signal_engine.override.yaml, mia/signal_mode.py resolves it for both the engine and the Orchestrator router)
and survives updates. The override wins over mia/config/signal_engine.yaml; a damaged file means observe.

  observe  records and shows signals only (default; safe at any time).
  submit   each signal becomes an UNPROVEN idea you approve. Needs --confirm SUBMIT (the typed word) and prints the
           replay evidence warning first (docs/reviews/2026-10/08-signal-engine-replay.md).
Change freeze (deploy/ops.conf): refused 08:30-15:45 IST on a trading day (a collector restart loses the warm-up)
unless --force-reason-b64 (typed reason, logged as an incident). Only mia-collector is restarted. Run as root.
Exit: 0 ok / unchanged, 2 usage or not confirmed, 3 refused by the freeze, 4 write failed.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "mia"))
import mm_policy  # noqa: E402
import signal_mode  # noqa: E402

CONFIRM_WORD = "SUBMIT"
ENGINE_HEALTH = "http://127.0.0.1:8005/health"
WARNING = [
    "WARNING - read before switching the signal engine to SUBMIT:",
    "  Replay of the 44/200 EMA pullback rules (docs/reviews/2026-10/08-signal-engine-replay.md): about 28 signals a day",
    "  across the universe, 27.8% reached 1R before the stop, mean -0.07R gross. No evidence of an edge, and far more",
    "  alerts than a 'no alert is better than a false alarm' policy allows. In submit mode every signal becomes an",
    "  UNPROVEN idea waiting for YOUR approval. Nothing is ordered and nothing is sent to Telegram.",
]


def repo_mode() -> str:
    import yaml
    try:
        raw = yaml.safe_load((HERE.parent / "mia" / "config" / "signal_engine.yaml").read_text(encoding="utf-8"))
        mode = raw["gateway"]["mode"]
        return mode if mode in signal_mode.MODES else "observe"
    except Exception:  # noqa: BLE001 - unreadable repo yaml: the engine would not start; report observe
        return "observe"


def effective(path: Path | None = None) -> dict:
    yaml_mode = repo_mode()
    override, error = signal_mode.read_override(path)
    return {"repo_yaml": yaml_mode, "override": override, "override_error": error,
            "effective": signal_mode.resolve_mode(yaml_mode, path), "file": str(path or signal_mode.override_path())}


def engine_state() -> str:
    try:
        with urllib.request.urlopen(ENGINE_HEALTH, timeout=5) as r:
            body = json.loads(r.read())
        return f"{body.get('status', '?')} ({body.get('reason', '')}), running mode {body.get('mode', '?')}"
    except Exception:  # noqa: BLE001
        return "not answering on :8005 (not installed, disabled or restarting)"


def write_override(mode: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = ("# Written by `marketmind engine mode` (scripts/engine_mode.py). Outside git on purpose; survives updates.\n"
            "# Wins over mia/config/signal_engine.yaml. Anything unreadable here means observe.\n"
            f"gateway:\n  mode: {mode}\n")
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".override-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.chmod(tmp, 0o644)   # the service user reads it
    os.replace(tmp, path)


def restart_collector() -> str:
    try:
        known = subprocess.run(["systemctl", "list-unit-files", "mia-collector.service"], capture_output=True, text=True, timeout=20)
        if "mia-collector" not in known.stdout:
            return "mia-collector is not installed on this machine: nothing to restart."
        r = subprocess.run(["systemctl", "restart", "mia-collector"], capture_output=True, text=True, timeout=120)
        return "mia-collector restarted (only the signal engine)." if r.returncode == 0 else f"mia-collector restart failed: {r.stderr.strip()[:200]}"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"mia-collector restart failed: {exc}"


def status_lines(path: Path | None = None) -> list[str]:
    e = effective(path)
    lines = [f"Signal engine mode on this machine: {e['effective'].upper()}",
             f"  repo default (git): {e['repo_yaml']}   override file: {e['override'] or ('INVALID -> observe' if e['override_error'] else 'none')}"]
    if e["override_error"]:
        lines.append(f"  override problem: {e['override_error']}")
    lines.append(f"  engine now: {engine_state()}")
    lines.append("  observe = signals are recorded and shown only; submit = each becomes an UNPROVEN idea you approve.")
    return lines


def set_mode(mode: str, *, path: Path | None = None, confirm: str = "", dry_run: bool = False,
             force_reason_b64: str | None = None, now: datetime | None = None, restart=restart_collector,
             print_fn=print) -> int:
    path = path or signal_mode.override_path()
    now = now or datetime.now().astimezone()
    current = effective(path)["effective"]
    if mode == "submit":
        for line in WARNING:
            print_fn(line)
        if confirm != CONFIRM_WORD and dry_run:
            print_fn("(preview only: nothing was changed)")
            return 0
        if confirm != CONFIRM_WORD:
            print_fn(f"NOT CHANGED: submit needs the word {CONFIRM_WORD} typed to confirm (--confirm {CONFIRM_WORD}).")
            return 2
    if mode == current and signal_mode.read_override(path)[0] == mode:
        print_fn(f"Already {mode.upper()} on this machine: nothing to do.")
        return 0
    state = mm_policy.freeze_state(now)
    if state["state"] == "FROZEN":
        reason = mm_policy.decode_reason(force_reason_b64)
        if force_reason_b64 is None:
            print_fn("REFUSED: " + state["message"])
            return 3
        if len(reason) < mm_policy.MIN_REASON_CHARS:
            print_fn(f"REFUSED: a forced change needs a typed reason of at least {mm_policy.MIN_REASON_CHARS} characters.")
            return 4
        if not dry_run:
            mm_policy.record_forced(f"engine mode {mode}", reason, state)
    if dry_run:
        print_fn(f"DRY RUN: would write {path} (gateway.mode: {mode}) and restart only mia-collector.")
        return 0
    try:
        write_override(mode, path)
    except OSError as exc:
        print_fn(f"FAILED: could not write {path}: {exc}")
        return 4
    print_fn(f"Wrote {path}: gateway.mode {mode}. The Orchestrator reads it on the next signal; the engine on restart.")
    print_fn(restart())
    print_fn(f"SIGNAL ENGINE MODE: {mode.upper()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="marketmind engine mode")
    ap.add_argument("mode", nargs="?", default="status", choices=["observe", "submit", "status"])
    ap.add_argument("--confirm", default="", help=f"the word {CONFIRM_WORD}, required for submit")
    ap.add_argument("--force-reason-b64", default=os.environ.get("MARKETMIND_FORCE_REASON_B64"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--file", help="override file path (tests)")
    a = ap.parse_args(argv)
    path = Path(a.file) if a.file else None
    if a.mode == "status":
        print("\n".join(status_lines(path)))
        return 0
    if os.geteuid() != 0 and not a.dry_run and not a.file:
        print("Run as root: marketmind engine mode ... (the Windows icon does this for you).")
        return 2
    return set_mode(a.mode, path=path, confirm=a.confirm, dry_run=a.dry_run, force_reason_b64=a.force_reason_b64)


if __name__ == "__main__":
    sys.exit(main())
