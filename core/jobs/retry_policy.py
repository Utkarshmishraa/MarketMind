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
  a config error, a traceback ending in a code fault such as KeyError, T-3878, or the job exits with one of its
  declared ``config_error_exit_codes``) stops the round at once,
  with no in-run retry either;
- a stopped round starts again only when a newer session of that job is due ("next session"); a `catch_up: latest`
  job simply moves to the new session's own fresh record. ``--force-session`` always runs.
- T-4393: after ``MAX_ROUNDS`` stopped rounds for one session the job gives up on it (11 Dec: a `catch_up: each` job
  started every old failed day again each day, though what it reads for that day could no longer change). A dead
  Kite login does not count towards giving up.
The failure stays FAILED in the state and stays an INCIDENT on the Operations page; only the re-running stops.

T-1659 (owner, 24 Oct 2026: "Backtest Fetch: failed with exit code 1" at 02:46 while market-data was stopped on purpose):
- a DEPENDENCY_DOWN failure (the job's last error is a connection failure - name not resolved, connection refused - to
  an internal service the job depends on, ``depends_on`` in config/batches.yaml) is not the job's fault. The runner
  waits for the service to come back and then tries again without using up the job's attempts; while the job's
  window is still open it is a WARNING, an INCIDENT only once it misses that window.

T-1746 (24 Oct: Fri 23 Oct's night fetch would only have run again on Tue 27 Oct): a LOGIN_NEEDED failure (exit 77,
dead Kite login) uses no back-off pass and records no ``next_attempt_at`` (no timer); every later batch pass inside the
job's window (``retry_until``; a night job until the next market-day hold, so a whole weekend) runs it again.

T-3568 (14 Nov 2026: near_atm_band for 5 sessions reached 3 attempts each before the owner's login, then needed manual
reruns): a LOGIN_NEEDED record is HELD while the Kite session is not verified (``login_verified``: market-data's
/health ``kite_token_state``, the one Kite state read; no Kite call of its own): the pass does not run it and counts no
attempt. An exit 77 counts no attempt either. The loop starts a pass once the session IS verified (not on a file
change, which came before the verification and was spent while a long pass still ran).
"""
from __future__ import annotations

import os
import re
import socket
from datetime import datetime, timedelta
from typing import Mapping
from urllib.parse import urlparse

from jobs.jobs import IST

PERMANENT, TRANSIENT, DEPENDENCY_DOWN = "PERMANENT", "TRANSIENT", "DEPENDENCY_DOWN"
# T-1746: the job stopped on a dead Kite login (exit 77). Not the job's fault and not healed by a timer: it runs again
# at the next batch pass inside its window (weekend night passes included) without using a back-off pass, so it
# succeeds at the first pass after the owner logs in. market-data skips a token it already knows is rejected, so a
# pass before the login costs no Kite call; there is no extra login check here.
LOGIN_NEEDED = "LOGIN_NEEDED"
# T-3407: the job could not start, or was killed (SIGKILL: the container's memory cap), while a backtest run computed in
# the same container. Not the job's fault: DEFERRED (no back-off pass used, no incident) with a ``next_attempt_at`` every
# ``dependency_retry_minutes``; the loop wakes for it and the job runs once that backtest run has ended.
HEAVY_BUSY = "HEAVY_BUSY"
MAX_ROUNDS = 3   # rounds (each started on a newer session) before one session's failure is given up (T-4393)
# exit codes of a process ended by SIGKILL: -9 from subprocess (Python), 137 from a shell wrapper (128 + 9)
KILLED_EXIT_CODES = (-9, 137)

# (pattern on the job's stderr tail, plain-language class). First match wins.
PERMANENT_PATTERNS: tuple[tuple[re.Pattern, str], ...] = tuple((re.compile(p), why) for p, why in (
    (r"Read-only file system|\[Errno 30\]", "read-only file system"),
    (r"\bPermissionError\b|\[Errno 13\] Permission denied", "permission denied"),
    (r"\bModuleNotFoundError\b", "module not found"),
    (r"\bImportError\b", "import error"),
    (r"\bConfigError\b|\bValidationError\b|\byaml\.\w*Error\b|config(uration)? error", "configuration error"),
    (r"(?m)^usage: [\s\S]*?^\S+: error: ", "invalid command-line arguments"),
))

# T-3878 (mood_history failed three times a night on "KeyError: 'id'", each classed TRANSIENT): a traceback that ENDS in
# a programming error is a fault in the job's code; the same code on the same input fails the same way, so it is
# PERMANENT. Matched on the job's LAST error line only, so a logged warning that mentions one never re-labels a failure
# that had another cause (a connection failure is checked before this).
_CODE_FAULT = re.compile(r"^(KeyError|TypeError|AttributeError|NameError|UnboundLocalError|IndexError|AssertionError|"
                         r"SyntaxError|ZeroDivisionError)\b")

# T-1659: the job could not reach a service at all (Docker DNS has no name for a stopped container; a restarting one
# refuses the connection). Matched on the job's LAST error line only, so a logged warning about an optional service
# never re-labels a failure that had another cause.
_NOT_RESOLVED = re.compile(r"Name or service not known|Temporary failure in name resolution|\[Errno -[23]\]|"
                           r"getaddrinfo failed|nodename nor servname")
_REFUSED = re.compile(r"Connection refused|\[Errno 111\]|\bConnectionRefusedError\b")
_CONNECT = re.compile(r"\bConnectError\b|\bConnectionError\b|\bConnectTimeout\b")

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


def internal_services(env: Mapping[str, str] | None = None) -> dict[str, tuple[str, int]]:
    """Host name -> (host, port) of every service URL in the environment (compose sets e.g.
    INSIGHT_DATA_BASE_URL=http://market-data:8004 in the jobs container). Only single-label names (Docker service
    names) count: loopback, IP addresses and outside sites (a dotted name) are no internal service."""
    found: dict[str, tuple[str, int]] = {}
    for key, value in (os.environ if env is None else env).items():
        if not key.endswith("_URL") or not str(value).startswith(("http://", "https://")):
            continue
        try:
            url = urlparse(str(value))
            host, port = url.hostname, url.port or (443 if url.scheme == "https" else 80)
        except ValueError:
            continue
        if host and "." not in host and ":" not in host and host != "localhost":
            found.setdefault(host, (host, port))
    return found


def dependency_service(stderr_tail: str | None, depends_on: tuple[str, ...] = (),
                       env: Mapping[str, str] | None = None) -> str | None:
    """The internal service a connection failure was about: one named in the stderr (``market-data:8004``), else the
    job's only declared dependency, else None (not a dependency failure: e.g. an outside site was unreachable)."""
    line = last_error_line(stderr_tail) or ""
    if not (_NOT_RESOLVED.search(line) or _REFUSED.search(line) or _CONNECT.search(line)):
        return None
    tail = stderr_tail or ""
    for name in (*depends_on, *internal_services(env)):
        named = re.escape(name)   # as an address only (//market-data, market-data:8004, 'market-data'), never a plain word
        if re.search(rf"//{named}(?![\w.-])|(?<![\w.-]){named}:\d+|['\"]{named}['\"]", tail):
            return name
    return depends_on[0] if len(depends_on) == 1 else None


def dependency_text(service: str, stderr_tail: str | None) -> str:
    """Plain words for a DEPENDENCY_DOWN failure."""
    line = last_error_line(stderr_tail) or ""
    how = ("its address could not be found" if _NOT_RESOLVED.search(line)
           else "it refused the connection" if _REFUSED.search(line)
           else "it could not be reached")
    return f"{service} was not running (stopped or restarting): {how}"


def probe(service: str, env: Mapping[str, str] | None = None, timeout: float = 3.0) -> bool | None:
    """Is the service reachable now (a TCP connect to its address from the environment)? None = its address is not
    known here, so there is nothing to wait for."""
    address = internal_services(env).get(service)
    if address is None:
        return None
    try:
        with socket.create_connection(address, timeout=timeout):
            return True
    except OSError:
        return False


LOGIN_READ_TIMEOUT_S = 3.0     # one market-data /health read (technical bound)


def login_verified(timeout: float = LOGIN_READ_TIMEOUT_S, transport=None) -> bool | None:
    """T-3568: is the Kite session verified now? market-data's /health ``kite_token_state`` (VALID = Kite accepted the
    token since today's 06:00 IST reset; market-data checks a new token with one read-only call, at most once a day).
    True / False; None when market-data cannot be read (the caller then lets the job decide, as before). Never reads a
    credential."""
    import httpx

    from shared.contracts import market_data_client
    try:
        with httpx.Client(transport=transport, timeout=httpx.Timeout(timeout, connect=timeout)) as client:
            response = client.get(f"{market_data_client.base_url()}/health",
                                  headers={"X-MarketMind-Caller": "jobs-login-wait"})
        body = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(body, dict) or not body.get("kite_token_state"):
        return None
    return body.get("kite_token_state") == "VALID"


def login_hold_text(window_end: datetime | None) -> str:
    """T-3568: the Operations line of a LOGIN_NEEDED record held (not run) because the Kite session is not verified."""
    window = f" (its window lasts until about {ist_hhmm(window_end)})" if window_end else ""
    return ("waits for the Kite login: not run and not counted against the job; it runs once the login is verified"
            f"{window}")


def classify(exit_code: int | None, stderr_tail: str | None, config_error_exit_codes: tuple[int, ...] = (),
             depends_on: tuple[str, ...] = (), env: Mapping[str, str] | None = None) -> tuple[str, str | None]:
    """(PERMANENT|DEPENDENCY_DOWN|TRANSIENT, plain-language reason of that class or None for TRANSIENT)."""
    if exit_code is not None and exit_code != 0 and exit_code in config_error_exit_codes:
        return PERMANENT, f"configuration error (exit code {exit_code})"
    if exit_code is not None and exit_code != 0:
        service = dependency_service(stderr_tail, depends_on, env)
        if service:
            return DEPENDENCY_DOWN, dependency_text(service, stderr_tail)
    if exit_code is not None and exit_code != 0 and stderr_tail:
        for pattern, why in PERMANENT_PATTERNS:
            if pattern.search(stderr_tail):
                return PERMANENT, why
        fault = _CODE_FAULT.match(last_error_line(stderr_tail) or "")
        if fault:
            return PERMANENT, f"a fault in the job's code ({fault.group(1)})"
    return TRANSIENT, None


def ist_hhmm(moment: datetime) -> str:
    local = moment.astimezone(IST)
    return f"{local:%d %b %H:%M} IST"


def next_attempt(finished: datetime, passes: int, backoff_minutes: tuple[float, ...]) -> datetime | None:
    """After the ``passes``-th failed pass of a round: when the next pass may run, or None (round stopped)."""
    if passes <= len(backoff_minutes):
        return finished + timedelta(minutes=float(backoff_minutes[passes - 1]))
    return None


def gave_up(record: dict) -> bool:
    """T-4393: this session's failure used all its rounds: it stays FAILED and no later session runs it again."""
    return bool(record.get("stopped")) and int(record.get("rounds") or 1) >= MAX_ROUNDS \
        and record.get("failure_class") != LOGIN_NEEDED


def heavy_busy_text(retry_at: datetime) -> str:
    """T-3407: the Operations line of a HEAVY_BUSY record."""
    return (f"waits for the backtest run to end (one heavy job at a time); not counted against the job, checked again "
            f"at about {ist_hhmm(retry_at)}")


def stop_text(attempts: int, failure_class: str, permanent_why: str | None, retry_at: datetime | None,
              window_end: datetime | None = None) -> str:
    """The status suffix the Operations page shows after the job's own reason."""
    if failure_class == LOGIN_NEEDED:
        window = f" (its window lasts until about {ist_hhmm(window_end)})" if window_end else ""
        if window_end is not None:
            return (f"the Kite login is not valid; not counted against the job ({attempts} counted attempt(s)), it runs "
                    f"again once the login is verified{window}")
        return (f"stopped after {attempts} attempt(s): no valid Kite login before the job's window ended; "
                "will try again next session")
    if failure_class == DEPENDENCY_DOWN:
        window = f" (its window lasts until about {ist_hhmm(window_end)})" if window_end else ""
        if retry_at is not None:
            return (f"attempt {attempts} could not reach it; not counted against the job, will try again at about "
                    f"{ist_hhmm(retry_at)}{window}")
        return (f"stopped after {attempts} attempt(s): the service was still down when the job's window ended{window}; "
                "will try again next session")
    if retry_at is not None:
        return f"attempt {attempts} failed; will try again at about {ist_hhmm(retry_at)}"
    if failure_class == PERMANENT:
        return (f"stopped after {attempts} attempt(s): permanent failure ({permanent_why}), a retry cannot fix it; "
                "will try again next session (or fix it and re-run with --force-session)")
    return f"stopped after {attempts} attempt(s): retry limit reached; will try again next session"
