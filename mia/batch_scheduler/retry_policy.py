"""T-930: how often a failed batch job is tried again for one session.

Before T-930 every scheduler pass (4 timer slots plus one on-start run after every container restart) re-ran every
FAILED job for the same session with its full in-run retries, so a job failing for a permanent reason (read-only
folder, missing module, bad config) piled up 18 attempts for one session (live state, 16-17 Oct 2026).

Rules (per job and session, one "round"):
- the first pass runs the job up to ``max_retries + 1`` times (unchanged);
- a TRANSIENT failure (timeout, Kite/network error, anything not clearly permanent) is tried again by at most
  ``len(retry_backoff_minutes)`` later passes, one attempt each, not before the back-off has passed
  (default 15 min, then 60 min); after the last one the round is STOPPED;
- a PERMANENT failure (stderr shows a read-only file system / PermissionError / ModuleNotFoundError / ImportError /
  a config error, or the job exits with one of its declared ``config_error_exit_codes``) stops the round at once,
  with no in-run retry either;
- a stopped round starts again only when a newer session of that job is due ("next session"); a `catch_up: latest`
  job simply moves to the new session's own fresh record. ``--force-session`` always runs.
The failure stays FAILED in the state and stays an INCIDENT on the Operations page; only the re-running stops.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from batch_scheduler.jobs import IST

PERMANENT, TRANSIENT = "PERMANENT", "TRANSIENT"

# (pattern on the job's stderr tail, plain-language class). First match wins.
PERMANENT_PATTERNS: tuple[tuple[re.Pattern, str], ...] = tuple((re.compile(p), why) for p, why in (
    (r"Read-only file system|\[Errno 30\]", "read-only file system"),
    (r"\bPermissionError\b|\[Errno 13\] Permission denied", "permission denied"),
    (r"\bModuleNotFoundError\b", "module not found"),
    (r"\bImportError\b", "import error"),
    (r"\bConfigError\b|\bValidationError\b|\byaml\.\w*Error\b|config(uration)? error", "configuration error"),
    (r"(?m)^usage: [\s\S]*?^\S+: error: ", "invalid command-line arguments"),
))

_EXCEPTION_LINE = re.compile(r"^[A-Za-z_][\w.]*(Error|Exception|Exit|Interrupt)\b.*$", re.M)
_SECRET_KV = re.compile(r"(?i)\b(\w*(token|secret|password|passwd|api[_-]?key|authorization|cookie)\w*)(\s*[=:]\s*)\S+")
_LONG_TOKEN = re.compile(r"\b[A-Za-z0-9_\-]{32,}\b")


def redact(text: str) -> str:
    """Never let a credential-looking value from a job's stderr reach the state file or telemetry."""
    text = _SECRET_KV.sub(lambda m: f"{m.group(1)}{m.group(3)}[redacted]", text)
    return _LONG_TOKEN.sub("[redacted]", text)


def last_error_line(stderr_tail: str | None) -> str | None:
    """The last 'SomethingError: message' line of a traceback (or the last non-empty line), redacted, <= 200 chars."""
    if not stderr_tail:
        return None
    lines = [m.group(0) for m in _EXCEPTION_LINE.finditer(stderr_tail)]
    line = lines[-1] if lines else next((ln for ln in reversed(stderr_tail.splitlines()) if ln.strip()), "")
    line = redact(line.strip())
    return line[:200] or None


def classify(exit_code: int | None, stderr_tail: str | None, config_error_exit_codes: tuple[int, ...] = ()
             ) -> tuple[str, str | None]:
    """(PERMANENT|TRANSIENT, plain-language reason of a permanent class or None)."""
    if exit_code is not None and exit_code != 0 and exit_code in config_error_exit_codes:
        return PERMANENT, f"configuration error (exit code {exit_code})"
    if exit_code is not None and exit_code != 0 and stderr_tail:
        for pattern, why in PERMANENT_PATTERNS:
            if pattern.search(stderr_tail):
                return PERMANENT, why
    return TRANSIENT, None


def ist_hhmm(moment: datetime) -> str:
    local = moment.astimezone(IST)
    return f"{local:%d %b %H:%M} IST"


def next_attempt(finished: datetime, passes: int, backoff_minutes: tuple[float, ...]) -> datetime | None:
    """After the ``passes``-th failed pass of a round: when the next pass may run, or None (round stopped)."""
    if passes <= len(backoff_minutes):
        return finished + timedelta(minutes=float(backoff_minutes[passes - 1]))
    return None


def stop_text(attempts: int, failure_class: str, permanent_why: str | None, retry_at: datetime | None) -> str:
    """The status suffix the Operations page shows after the job's own reason."""
    if retry_at is not None:
        return f"attempt {attempts} failed; will try again at about {ist_hhmm(retry_at)}"
    if failure_class == PERMANENT:
        return (f"stopped after {attempts} attempt(s): permanent failure ({permanent_why}), a retry cannot fix it; "
                "will try again next session (or fix it and re-run with --force-session)")
    return f"stopped after {attempts} attempt(s): retry limit reached; will try again next session"
