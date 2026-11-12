#!/usr/bin/env python3
"""T-2123: the nightly full-suite REPORT (owner 28-29 Oct 2026: the full suite, Playwright included, runs nightly
off-market and is never a release blocker; failures become tickets). `scripts/mm.ps1 nightly` runs the full gate
(scripts/run-gate.sh on develop) and then this, on the Windows host. Standard library only.

* Reads the gate log (local-data/gate-logs/nightly-<sha8>/gate-<sha8>.log, T-3322): every `[FAIL] <suite>` line, or the gate's own
  failure when it ended without a verdict.
* Writes local-data/nightly/<UTC date>-<sha8>.txt (the verdict and the failed suites) and latest.txt naming it.
* One board ticket per failed suite, found by its stable title "[nightly] <suite> failed": created once
  (`tasks.py add --owner Claude`), later nights add a note. Never closes a ticket (the lead does, after a fix).

    python -X utf8 scripts/nightly_report.py --root <repo> --sha <full sha> --gate-exit <code> --log <gate log>
"""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

FAIL_LINE = re.compile(r"^\[FAIL\]\s+(.+?)(?:\s+—.*|\s+\(exit .*)?$")


def _board_tickets():
    spec = importlib.util.spec_from_file_location("mm_board_tickets", Path(__file__).resolve().with_name("board_tickets.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def failed_suites(log_text: str, gate_exit: int) -> list[str]:
    """The failed suites named by the log's [FAIL] lines (order kept, once each); a failed gate with no [FAIL] line and
    no PASSED verdict is one 'gate run' failure, so a crash is never a silent green night."""
    out: list[str] = []
    for line in log_text.splitlines():
        m = FAIL_LINE.match(line.strip())
        if m and m.group(1) not in out:
            out.append(m.group(1).strip())
    if gate_exit != 0 and not out:
        out.append("gate run (no verdict line; see the gate log)")
    if gate_exit == 0 and "RELEASE GATE PASSED" in log_text:
        return []
    return out


def key_of(suite: str) -> str:
    return f"[nightly] {suite} failed"


def report(root: Path, sha: str, gate_exit: int, log: Path, now: datetime | None = None, tasks=None, open_ticket=None) -> dict:
    bt = None
    if tasks is None or open_ticket is None:
        bt = _board_tickets()
    tasks = tasks or bt.run_tasks
    open_ticket = open_ticket or bt.open_ticket
    now = now or datetime.now(timezone.utc)
    try:
        text = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    failed = failed_suites(text, gate_exit if text else (gate_exit or 1))
    sha8 = sha[:8]
    out_dir = root / "local-data" / "nightly"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{now.strftime('%Y%m%d')}-{sha8}.txt"
    verdict = "PASSED" if not failed else f"FAILED ({len(failed)} suite(s))"
    lines = [f"nightly full suite on develop {sha8}: {verdict}", f"gate exit {gate_exit}; log {log}"]
    lines += [f"FAIL {s}" for s in failed]
    tickets = []
    day = now.strftime("%d %b %Y")
    for suite in failed:
        key = key_of(suite)
        tid = open_ticket(root, key)
        if tid is None:
            details = (f"Auto-created by the nightly full-suite report (scripts/nightly_report.py): {suite} failed on "
                       f"develop {sha8} ({day}; log {log}). Not a release blocker: find the root cause, fix with a "
                       "regression test; the lead closes after the next green night.")
            code, msg = tasks(root, ["add", "--owner", "Claude", "--title", key, "--details", details])
            m = re.search(r"added (T-\d+)", msg)
            tickets.append(m.group(1) if code == 0 and m else f"add failed: {msg[-120:]}")
        else:
            code, msg = tasks(root, ["update", tid, "--note", f"Failed again {day} on develop {sha8} (log {log})."])
            tickets.append(tid if code == 0 else f"update {tid} failed: {msg[-120:]}")
    lines += [f"TICKET {t}" for t in tickets]
    (out_dir / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / "latest.txt").write_text(str(out_dir / name) + "\n", encoding="utf-8")
    return {"failed": failed, "tickets": tickets, "file": str(out_dir / name)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="nightly_report")
    ap.add_argument("--root", required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--gate-exit", type=int, required=True)
    ap.add_argument("--log", required=True)
    a = ap.parse_args(argv)
    r = report(Path(a.root), a.sha, a.gate_exit, Path(a.log))
    print(f"[mm] nightly full suite: {'PASSED' if not r['failed'] else 'FAILED: ' + '; '.join(r['failed'])}"
          f"{' (tickets ' + ', '.join(r['tickets']) + ')' if r['tickets'] else ''}; report {r['file']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
