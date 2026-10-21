"""T-1190: every server write route needs the machine's service token (broker config, holdings, news, settings)."""
from __future__ import annotations

from market_observability.tests.service_token_sweep import assert_every_write_needs_the_token
from src.app_factory import create_app


def test_every_server_write_route_needs_the_service_token():
    app = create_app()
    assert app.state.service_token_guard is True
    assert_every_write_needs_the_token(app, minimum=10)
