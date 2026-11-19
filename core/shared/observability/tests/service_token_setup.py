"""Test-process service token (T-1190), shared by core/conftest.py and core/broker/tests/conftest.py (the server suite
runs from core/broker, where core/conftest.py is not loaded).

Every write route of decisions, trades and server needs the machine's service token
(shared/observability/service_token.py). The test process gets a throwaway token file, and Starlette's TestClient sends
the header by default, the way the web proxy and the service-to-service writers do in production. Tests that check the
refusal remove the header from their own client (`client.headers.pop(HEADER)`); the guard itself is never switched off.
Imported before collection, so module-level clients get it too.
"""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

from shared.observability.service_token import ENV, HEADER, LOOPBACK_WRITE_HEADER

TEST_SERVICE_TOKEN = "test-service-token-t1190"
_token_dir = Path(tempfile.mkdtemp(prefix="mm-service-token-"))
TEST_SERVICE_TOKEN_FILE = _token_dir / "service-token"
TEST_SERVICE_TOKEN_FILE.write_text(TEST_SERVICE_TOKEN, encoding="utf-8")
# R11-35 (T-2640): the folder goes with the test process (it was left in /dev/shm by every run)
atexit.register(shutil.rmtree, _token_dir, ignore_errors=True)
os.environ[ENV] = str(TEST_SERVICE_TOKEN_FILE)

# T-3888 (17 Nov 2026: a test loop that lost its path variable started the whole core suite in market hours): this
# module is imported by both core suites' conftest before anything is collected, so the one rule is asked here:
# inside the session hold a pytest run of a whole suite is refused (scripts/session_run_guard.py: named test files and
# the runners that hold a heavy-run slot always run). A copy of core without the scripts folder has no such rule.
_run_guard = Path(__file__).resolve().parents[4] / "scripts" / "session_run_guard.py"
if _run_guard.is_file():
    import importlib.util as _importlib_util

    _spec = _importlib_util.spec_from_file_location("marketmind_session_run_guard", _run_guard)
    _session_run_guard = _importlib_util.module_from_spec(_spec)
    _spec.loader.exec_module(_session_run_guard)
    _session_run_guard.check()

try:
    from starlette.testclient import TestClient
except ImportError:   # a package whose tests do not use Starlette
    TestClient = None

if TestClient is not None and not getattr(TestClient, "_t1190_service_token", False):
    _original_init = TestClient.__init__

    def _init_with_service_token(self, *args, headers=None, **kwargs):
        # T-1768: and the web proxy's from-this-PC marker (approve / reject need it); refusal tests pop it
        _original_init(self, *args, headers={HEADER: TEST_SERVICE_TOKEN, LOOPBACK_WRITE_HEADER: "1",
                                             **dict(headers or {})}, **kwargs)

    TestClient.__init__ = _init_with_service_token
    TestClient._t1190_service_token = True
