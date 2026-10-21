"""T-1190: every trades write route needs the machine's service token (audit R-002: forged tracker events)."""
from __future__ import annotations

from market_observability.tests.service_token_sweep import assert_every_write_needs_the_token
from trade_tracker.api import create_app
from trade_tracker.storage import TradeRepository


def test_every_trades_write_route_needs_the_service_token(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    app = create_app(repo)   # no `with`: lifespan workers are not started
    assert app.state.service_token_guard is True
    assert_every_write_needs_the_token(app, minimum=5)
