"""What a batch job produced (T-252 / WS-C evidence loop).

A job that exits 0 having written nothing used to be recorded SUCCESS (``replay_universe`` with 0 files, a
scoreboard with 0 labelled ideas), so the evening's evidence silently went missing. Each job now reports a small
result file named by the runner (env ``BATCH_RESULT_FILE``); the runner marks a ``require_output`` job FAILED when
nothing is present, and DEFERRED (not final, not an incident) when the job could not run yet (Kite blackout).

``produced``: rows / files written by this run. ``present``: rows / files now covering the session (written plus
already complete); a resumed job that has nothing left to do is still a success. ``expected``: how many the
session should have (None when unknown); with ``expected == 0`` an empty result is not a failure.

T-3004: moved here from jobs/result.py. The file is the contract between a job (any service's batch code writes it) and the
jobs runner (reads and judges it); in shared, the ideas service's paper-ledger jobs write it without importing the jobs
package in-process (audit F15). Standard library only, no service package."""
from __future__ import annotations

import json
import os
from pathlib import Path

ENV = "BATCH_RESULT_FILE"


def report(produced: int, present: int | None = None, expected: int | None = None, detail: str = "",
           deferred: bool = False, **extra) -> None:
    """Write the result for the runner. A no-op outside the runner (manual runs just print)."""
    path = os.environ.get(ENV)
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps({"produced": int(produced), "present": int(produced if present is None else present),
                               "expected": expected, "detail": detail[:500], "deferred": deferred, **extra}),
                   encoding="utf-8")
    tmp.replace(target)


def read(path: Path) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def judge(data: dict | None, require_output: bool) -> tuple[str, str | None]:
    """(verdict, reason) for a job that exited 0: OK, FAILED or DEFERRED."""
    if data is None:
        return ("FAILED", "job exited 0 but reported no result (it may have produced nothing)") \
            if require_output else ("OK", None)
    detail = data.get("detail") or ""
    if data.get("deferred"):
        return "DEFERRED", detail or "job deferred itself (cannot run yet)"
    if require_output and not data.get("present") and data.get("expected") != 0:
        return "FAILED", f"produced nothing: {detail or 'no rows or files present for the session'}"
    return "OK", detail or None
