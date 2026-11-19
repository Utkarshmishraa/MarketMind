"""T-4146 (19 Nov 2026 triage): charges, basket margin, cold chart history and mutual funds only pass a question on to Kite and
take Kite's own time (0.84-0.96 s median, cold history p95 1-5 s), so the 500 ms budget filed seven tickets for one cause.
They have their own measured budget in perf-budget.json ``kitePassThrough``; the in-app timing and the perf capture's rows
read it through page_timing.api_budget. Fixed SIMULATED samples and clock; the real budget file is read."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from shared.observability import page_timing as pt

NOW = datetime(2026, 11, 19, 6, 0, tzinfo=timezone.utc)


def _rows(service, route, ms, n=25):
    stamp = lambda i: (NOW - timedelta(minutes=1 + i % 10)).isoformat()   # noqa: E731
    return [(stamp(i), service, route, route, ms, None, "browser") for i in range(n)]


def _capture():
    return pt.load_capture(env={"PERF_CAPTURE_ENABLED": "1"})


def test_a_kite_pass_through_route_has_its_own_budget_and_every_other_route_keeps_the_service_budget():
    capture = _capture()
    assert pt.api_budget("INSIGHT_DATA", "/api/kite/charges/legs", capture) == 1500      # old: 500
    assert pt.api_budget("INSIGHT_DATA", "/api/kite/basket-margin", capture) == 1500
    assert pt.api_budget("SERVER", "/zerodha/candles/history", capture) == 3000
    assert pt.api_budget("INSIGHT_DATA", "/api/market/historical/{instrument_token}/{interval}", capture) == 3000
    assert pt.api_budget("SERVER", "/zerodha/holdings/mutual-funds", capture) == 1000
    assert pt.api_budget("SERVER", "/zerodha/chart/view", capture) == 3000                 # live 19 Nov: p95 1.6 s, 212 reads
    assert pt.api_budget("INSIGHT_DATA", "/api/market/indices", capture) == 500           # not a pass-through route
    assert pt.api_budget("ORCHESTRATOR", "/api/ideas/risk-day", capture) == 500


def test_the_budget_of_an_apiReads_entry_still_wins_over_a_pass_through_entry():
    capture = {"apiReads": [{"service": "market-data", "route": "/api/kite/charges/legs", "budgetMs": 700}],
               "kitePassThrough": [{"service": "market-data", "route": "/api/kite/charges/legs", "budgetMs": 1500}],
               "apiP95Ms": {"market-data": 500}, "defaults": {"readMs": 500}}
    assert pt.api_budget("INSIGHT_DATA", "/api/kite/charges/legs", capture) == 700


def test_kites_normal_answer_time_is_not_over_budget_but_a_slower_one_is():
    capture = _capture()
    normal = pt.slow_model([], capture, NOW, pt.api_samples(_rows("INSIGHT_DATA", "/api/kite/charges/legs", 960)))
    assert [i for i in normal["items"] if i["kind"] == "api"] == [], "old: 960 ms against 500 ms filed a ticket every day"
    slow = pt.slow_model([], capture, NOW, pt.api_samples(_rows("INSIGHT_DATA", "/api/kite/charges/legs", 2200)))
    item = next(i for i in slow["items"] if i["kind"] == "api")
    assert item["budget_ms"] == 1500 and item["recent"]["p95_ms"] == 2200
    plain = pt.slow_model([], capture, NOW, pt.api_samples(_rows("INSIGHT_DATA", "/api/market/indices", 960)))
    assert next(i for i in plain["items"] if i["kind"] == "api")["budget_ms"] == 500   # an ordinary route is still held to 500


def test_the_browser_reads_of_the_same_routes_are_named_in_the_one_reads_section():
    capture = _capture()
    assert pt.read_budget("/api/broker/zerodha/candles/history", capture) == 3000
    assert pt.read_budget("/api/broker/zerodha/holdings/mutual-funds", capture) == 1000
    assert pt.read_budget("/api/ideas/monitor", capture) == 500
