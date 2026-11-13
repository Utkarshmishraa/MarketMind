"""T-3508 follow-up (coordinator 13 Nov 2026): readiness now needs the REQUIRED start-up warm reads (the Desk's four) to
succeed. A normal weekend deploy must still pass the post-deploy check (scripts/post_deploy_check.py reads
/api/ideas/health/ready and needs 200): off-market the Desk's reads serve their last good data labelled (CLAUDE.md
"Every process is time-aware"), so none of them may need a Kite session or a live market-data answer.

Fixed clock: Saturday 14 Nov 2026 12:00 IST (shared.session's one clock). No Kite session: the market-data service is
a closed local port (every market read fails at once) and no Kite credential exists. The check runs with its own logic
(check / read_problem) and the deployed key reads of deploy/docker/services.json, answered by the service in process."""
from __future__ import annotations

import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import shared.session
from ideas import startup_warm
from ideas.tests.test_t2198_startup_warm import _app, _wait_warm, warm_on  # noqa: F401 - warm_on: the warm switched on

ROOT = Path(__file__).resolve().parents[3]
SATURDAY = datetime(2026, 11, 14, 12, 0, tzinfo=shared.session.IST)


def post_deploy_check():
    spec = importlib.util.spec_from_file_location("post_deploy_check", ROOT / "scripts" / "post_deploy_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def saturday_no_kite(monkeypatch):
    monkeypatch.setattr(shared.session.SystemClock, "now", lambda self: SATURDAY)
    for name in ("ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    assert shared.session.load().is_trading_day(SATURDAY.date()) is False   # really off-market


def test_a_weekend_deploy_passes_the_post_deploy_check_with_no_kite_session(warm_on, saturday_no_kite, tmp_path):
    pdc = post_deploy_check()
    rows = pdc.services_rows(ROOT)
    assert rows["ideas"]["health_reads"] == ["/api/ideas/health/ready"]
    with TestClient(_app(tmp_path / "o.sqlite3")) as c:
        _wait_warm(c)
        warm = c.app.state.startup_warm
        snap = warm.snapshot()
        assert set(warm.required) == {n for n, _ in startup_warm.DESK_READS}
        assert all(snap["reads"][n]["outcome"] == "ok" for n in warm.required), snap["reads"]

        def get(url):
            response = c.get(url.removeprefix("http://front-door"))
            return response.status_code, response.json()
        result = pdc.check(["ideas"], "http://front-door", "marketmind-prod", "none", 0, rows, get=get,
                           health=lambda name: "healthy", clock=lambda: 0.0, sleep=lambda s: None)
        assert result["ok"] is True, result["problems"]
