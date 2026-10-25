"""T-1915: the Tracker answers for its own safety settings (GET /api/tracker/settings-effective), so the live policy
check can verify them. Old behaviour: no such read, so these rows were UNVERIFIED on every live check."""
from trade_tracker import api
from trade_tracker.storage import TradeRepository

NAMES = ("TRACKER_QUOTE_MAX_AGE_SECONDS", "PERSONAL_QUOTE_MAX_AGE_SECONDS", "PERSONAL_PLAN_EXIT_ALERTS")


def test_unset_environment_reports_the_code_defaults(monkeypatch):
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    got = api.effective_settings()["settings"]
    assert got["alerts.tracker_quote_age"] == {"name": "TRACKER_QUOTE_MAX_AGE_SECONDS", "value": "60",
                                               "origin": "code default (not set)"}
    assert got["alerts.personal_plan_exit"]["value"] == "true"
    assert got["alerts.personal_quote_age"]["value"] == "30"


def test_environment_values_are_the_ones_acted_on(monkeypatch):
    monkeypatch.setenv("TRACKER_QUOTE_MAX_AGE_SECONDS", "90")
    monkeypatch.setenv("PERSONAL_QUOTE_MAX_AGE_SECONDS", "180")
    monkeypatch.setenv("PERSONAL_PLAN_EXIT_ALERTS", "no")
    got = api.effective_settings()["settings"]
    assert got["alerts.tracker_quote_age"]["value"] == "90" and got["alerts.tracker_quote_age"]["origin"] == "environment"
    assert got["alerts.personal_quote_age"]["value"] == "180" and got["alerts.personal_plan_exit"]["value"] == "false"


def test_the_route_is_a_get(tmp_path):
    from fastapi.routing import iter_route_contexts
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    routes = {r.path: r.methods for r in iter_route_contexts(api.create_app(repo).routes) if hasattr(r, "methods")}
    assert routes["/api/tracker/settings-effective"] == {"GET"}
