"""T-4049 (17 Nov 2026: a broker chart test hung for 16 minutes and the gate said nothing until its job ended): one time
limit per test for the gate's and the precheck's pytest runs, so a hung test FAILS BY NAME instead of holding the gate.

Loaded with `-p mm_test_timeout` (PYTHONPATH holds scripts/pytest_plugins); the limit in seconds is MM_TEST_TIMEOUT_S
(scripts/heavy-run.sh heavy_test_timeout: deploy/ops.conf GATE_TEST_TIMEOUT_S, default 300; 0 or unset = no limit).
pytest-timeout is not installed in the WSL venvs, so this is the standard library's way:
  1. at the limit, SIGALRM fails the running test (setup, call or teardown) with "TIMEOUT: <test> ran over <n> s";
  2. if the test cannot be interrupted (a C call holding the process), GRACE_S later one line names it on stderr and
     faulthandler dumps every thread's stack and ends the process (exit 1), so the job fails and its log names the test.
"""
from __future__ import annotations

import faulthandler
import os
import signal
import sys
import threading

import pytest

GRACE_S = float(os.environ.get("MM_TEST_TIMEOUT_GRACE_S", "30") or 30)   # tests set it short
TIMER_NAME = "mm-test-timeout"
# the real stderr, taken when `-p` imports this module (before pytest's output capture starts): the last-resort line and
# stacks must reach the job log although the process ends inside a captured test
try:
    _REAL_STDERR = os.fdopen(os.dup(2), "w", buffering=1)
except OSError:
    _REAL_STDERR = sys.__stderr__


def limit_seconds() -> float:
    try:
        return max(0.0, float(os.environ.get("MM_TEST_TIMEOUT_S", "0") or 0))
    except ValueError:
        return 0.0


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    limit = limit_seconds()
    usable = (limit > 0 and hasattr(signal, "setitimer")
              and threading.current_thread() is threading.main_thread())
    if not usable:
        yield
        return
    name = item.nodeid

    def on_alarm(signum, frame):
        raise pytest.fail.Exception(f"TIMEOUT: {name} ran over {limit:g} s (MM_TEST_TIMEOUT_S)", pytrace=True)

    def last_resort():
        _REAL_STDERR.write(f"\nTIMEOUT: {name} did not stop {GRACE_S:g} s after its {limit:g} s limit; "
                           "every thread's stack follows and the process ends\n")
        _REAL_STDERR.flush()

    previous = signal.signal(signal.SIGALRM, on_alarm)
    signal.setitimer(signal.ITIMER_REAL, limit)
    namer = threading.Timer(limit + GRACE_S, last_resort)
    namer.name = TIMER_NAME   # T-4058: tests that check "no other thread" (fork safety) can tell this one apart
    namer.daemon = True
    namer.start()
    faulthandler.dump_traceback_later(limit + GRACE_S + 1, exit=True, file=_REAL_STDERR)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        faulthandler.cancel_dump_traceback_later()
        namer.cancel()
