"""T-3508 follow-up (coordinator 13 Nov 2026): every trades start-up warm read is REQUIRED (all are answered from the
trades database, no Kite call), so a normal weekend deploy must still pass the post-deploy check, which reads
/api/trades/health/ready and needs 200. Fixed clock Saturday 14 Nov 2026 12:00 IST (shared.session's one clock); no
Kite session (the Kite readers stubbed as in test_t3020_startup_warm, no credential, the ideas service a closed port).
The check runs with its own logic and the deployed key reads of deploy/docker/services.json."""
from __future__ import annotations

import asyncio
import importlib.util
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

import shared.session
from trades.startup_reads import trades_reads
from trades.tests.test_t3020_startup_warm import WAIT_S, _app

ROOT = Path(__file__).resolve().parents[3]
SATURDAY = datetime(2026, 11, 14, 12, 0, tzinfo=shared.session.IST)


def test_a_weekend_deploy_passes_the_post_deploy_check_with_no_kite_session(tmp_path, monkeypatch):
    monkeypatch.setattr(shared.session.SystemClock, "now", lambda self: SATURDAY)
    for name in ("ZERODHA_API_KEY", "ZERODHA_ACCESS_TOKEN", "KITE_API_KEY", "KITE_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STARTUP_WARM_ENABLED", "true")
    assert shared.session.load().is_trading_day(SATURDAY.date()) is False
    spec = importlib.util.spec_from_file_location("post_deploy_check", ROOT / "scripts" / "post_deploy_check.py")
    pdc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pdc)
    rows = pdc.services_rows(ROOT)
    assert rows["trades"]["health_reads"] == ["/api/trades/health/ready"]
    app = _app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        warm = app.state.startup_warm

        async def finished():
            await asyncio.wait_for(asyncio.shield(warm.task), WAIT_S)
        client.portal.call(finished)
        assert set(warm.required) == {n for n, _ in trades_reads()}
        assert warm.snapshot()["state"] == "warm", warm.snapshot()["reads"]

        def get(url):
            response = client.get(url.removeprefix("http://front-door"))
            return response.status_code, response.json()
        result = pdc.check(["trades"], "http://front-door", "marketmind-prod", "none", 0, rows, get=get,
                           health=lambda name: "healthy", clock=lambda: 0.0, sleep=lambda s: None)
        assert result["ok"] is True, result["problems"]
