"""T-2508 R2: trades' former /api/tracker/* routes (personal trades, the journal, analytics) moved under /api/trades, the
prefix whose request and answer bodies the request log samples. Only the tracked-setup routes that were sampled before
the rename (/api/trades, /api/trades/active, /api/trades/<id>/observations) and /api/notifications are sampled now."""
from shared.observability.client import _CAPTURED_PATH


def test_only_the_tracked_setup_routes_are_sampled():
    for path in ("/api/trades", "/api/trades/active", "/api/trades/t-1/observations", "/api/notifications",
                 "/api/notifications/x"):
        assert _CAPTURED_PATH.match(path), path
    for path in ("/api/trades/personal/positions", "/api/trades/personal/closed/7", "/api/trades/manual-trades",
                 "/api/trades/analytics", "/api/trades/risk-day", "/api/trades/paper-log", "/api/ideas/inbox"):
        assert not _CAPTURED_PATH.match(path), path
