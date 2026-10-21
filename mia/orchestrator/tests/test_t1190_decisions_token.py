"""T-1190: every decisions write route needs the machine's service token (audit R-001: a forged approval or a wiped
ban list from any process on the backend network)."""
from __future__ import annotations

from market_observability.tests.service_token_sweep import assert_every_write_needs_the_token
from orchestrator import api
from orchestrator.tests.test_runtime import make_settings


def test_every_decisions_write_route_needs_the_service_token(tmp_path):
    app = api.create_app(make_settings(tmp_path / "o.sqlite3"))
    assert app.state.service_token_guard is True
    assert_every_write_needs_the_token(app, minimum=30)
