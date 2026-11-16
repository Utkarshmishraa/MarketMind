"""T-1661 dev perf capture: aggregation and the one over-budget / INCIDENT rule (shared.observability.page_timing).

Expected values are worked out here by hand from fixed SIMULATED samples and a fixed clock, never read from the code."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from shared.observability import page_timing as pt
from shared.observability.percentile import nearest_rank

NOW = datetime(2026, 10, 24, 6, 0, tzinfo=timezone.utc)          # 11:30 IST
CAPTURE = {"enabled": True, "windowMinutes": 15, "windowHours": 24, "minSamples": 3, "incidentMinSamples": 5,
           "apiMinSamples": 20, "apiIncidentMinSamples": 20,
           # the shared budget names (perf-budget.json; the live probe reads the same)
           "defaults": {"settledMs": 2000, "readMs": 500}, "pages": {"ideas": {"settledMs": 3000}, "news": {"settledMs": None}},
           "reads": {"chain": 800},
           "apiReads": [{"service": "market-data", "route": "/api/market/history/{symbol}", "budgetMs": 2000}],
           "apiP95Ms": {"ideas": 500, "market-data": 500},
           "routes": {"/option-chain": "option-chain", "/ideas": "ideas", "/home": "home", "/news": "news"}}


def ts(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).isoformat()


def view(minutes_ago, page, settled_ms, reads=()):
    return {"timestamp": ts(minutes_ago), "page": page, "settled_ms": settled_ms, "settled": True,
            "reads": [{"path": p, "duration_ms": d, "size_bytes": 100, "count": 1} for p, d in reads]}


def by_id(model, kind, key):
    return next((i for i in model["items"] if i["kind"] == kind and i["id"] == key), None)


def test_weighted_nearest_rank_is_the_plain_rank_with_unit_weights_and_honours_sampling():
    values = [10.0, 20, 30, 40, 50, 60, 70, 80, 90, 1000]
    assert nearest_rank(values, 0.95, [1] * 10) == nearest_rank(values, 0.95) == 1000
    # 9 fast rows kept at 1 in 4 stand for 36 requests; the one slow row is always kept: p95 of 37 requests is fast
    assert nearest_rank(values, 0.95, [4] * 9 + [1]) == 90
    assert nearest_rank([], 0.95, []) is None


def test_slow_page_names_its_slowest_read_and_opens_an_incident_with_enough_views():
    # Options: 5 views in the last 15 min settled at 6.5 s (budget 2 s), ATM signals read 1.5 s each
    rows = [view(m, "/option-chain", 6500, [("/api/market-insight/atm-signals", 1500), ("/api/market-insight/chain", 300)])
            for m in (1, 3, 5, 7, 9)]
    model = pt.slow_model(rows, CAPTURE, NOW)
    page = by_id(model, "page", "/option-chain")
    assert page["recent"] == {"n": 5, "requests": 5.0, "p50_ms": 6500.0, "p95_ms": 6500.0}
    assert page["over_recent"] and page["incident"] and page["budget_ms"] == 2000
    assert page["slowest_read"]["label"] == "ATM signals" and page["slowest_read"]["p95_ms"] == 1500
    assert page["text"].startswith("Option chain takes 6.5 s to finish (budget 2.0 s); slowest read: ATM signals 1.5 s")
    read = by_id(model, "read", "/api/market-insight/atm-signals")
    assert read["incident"] and read["label"] == "ATM signals (page read)"
    assert by_id(model, "read", "/api/market-insight/chain") is None      # 300 ms, own budget 800 ms
    assert model["incidents"] == 2 and model["items"][0]["kind"] == "page"   # worst ratio first: 3.25 vs 3.0


def test_few_samples_are_over_budget_but_no_incident_and_old_samples_only_count_for_the_day():
    rows = [view(m, "/home", 2600) for m in (2, 4, 6)]           # 3 views: over budget, below the 5 for an incident
    rows += [view(m, "/ideas", 5000) for m in (120, 180, 240)]  # Desk: 2-4 h ago, budget 3 s
    model = pt.slow_model(rows, CAPTURE, NOW)
    dash = by_id(model, "page", "/home")
    assert dash["over_recent"] and not dash["incident"]
    desk = by_id(model, "page", "/ideas")
    assert desk["recent"]["n"] == 0 and desk["day"]["n"] == 3 and desk["over_day"] and not desk["incident"]
    assert desk["budget_ms"] == 3000 and "last 24 h" in desk["text"]
    assert model["incidents"] == 0
    assert pt.slow_model([view(m, "/home", 2600) for m in (2, 4)], CAPTURE, NOW)["items"] == []   # 2 < minSamples


def test_within_budget_and_older_than_the_window_are_not_listed():
    rows = [view(m, "/home", 900) for m in range(1, 10)] + [view(60 * 25, "/home", 9000)] * 5
    assert pt.slow_model(rows, CAPTURE, NOW)["items"] == []


def test_paths_lose_query_and_ids_and_labels_are_plain_words():
    assert pt.normalise_path("/api/trades/123?token=x#y") == "/api/trades/:id"
    assert pt.normalise_path("https://evil/x") is None
    assert pt.read_label("/api/ideas/picks") == "Picks"
    assert pt.read_label("/api/market-insight/{symbol}") == "Market insight"
    assert pt.read_name("/api/ideas/monitor") == "monitor"
    assert pt.read_name("/api/market-insight/chain") == "chain" and pt.read_name("/api/trades/:id") == "trades"
    assert pt.read_budget("/api/market-insight/chain", CAPTURE) == 800
    assert pt.read_budget("/api/market-insight/atm-signals", CAPTURE) == 500
    assert pt.settled_budget("/news", CAPTURE) is None and pt.settled_budget("/charts", CAPTURE) == 2000


def test_service_routes_are_sample_weighted_per_caller_and_use_the_route_budget():
    def api(minutes_ago, service, route, ms, sampled=None, caller="browser"):
        return (ts(minutes_ago), service, route, route.replace("{symbol}", "NIFTY"), ms, sampled, caller)
    raw = [api(1 + i % 10, "INSIGHT_DATA", "/api/market/quotes", 1200, caller="service") for i in range(15)]
    raw += [api(1 + i % 10, "INSIGHT_DATA", "/api/market/quotes", 900) for i in range(10)]
    # fast ideas reads kept 1 in 4 (40 rows = 160 requests) + 8 slow always-kept rows: weighted p95 is fast
    raw += [api(2, "ORCHESTRATOR", "/api/ideas/picks", 40, 0.25) for _ in range(40)]
    raw += [api(2, "ORCHESTRATOR", "/api/ideas/picks", 3000) for _ in range(8)]
    raw += [api(3, "INSIGHT_DATA", "/api/market/history/{symbol}", 1500) for _ in range(30)]   # own 2 s budget
    raw += [api(3, "INSIGHT_DATA", "/health/live", 9000) for _ in range(30)]                   # probes never count
    model = pt.slow_model([], CAPTURE, NOW, pt.api_samples(raw))
    quotes = by_id(model, "api", "INSIGHT_DATA /api/market/quotes")
    assert quotes["recent"]["requests"] == 25 and quotes["recent"]["p95_ms"] == 1200 and quotes["incident"]
    assert quotes["service"] == "market-data" and quotes["budget_ms"] == 500
    assert quotes["name"] == "market-data /api/market/quotes" and quotes["over_s"] == 900
    assert list(quotes["callers"]) == ["service", "browser"] and quotes["callers"]["service"]["requests"] == 15
    assert quotes["text"].startswith("Market data: Quotes answers in 1.2 s (budget 500 ms)")
    assert by_id(model, "api", "ORCHESTRATOR /api/ideas/picks") is None
    assert by_id(model, "api", "INSIGHT_DATA /api/market/history/{symbol}") is None
    assert all("/health" not in i["id"] for i in model["items"])


def test_switch_is_ops_conf_perf_capture_enabled_and_a_missing_section_is_off(tmp_path):
    off = pt.disabled_model(NOW)
    assert off["enabled"] is False and off["items"] == [] and off["incidents"] == 0
    budget = tmp_path / "perf-budget.json"
    budget.write_text('{"apiP95Ms": {"ideas": 500}}', encoding="utf-8")
    assert pt.load_capture(budget, {"PERF_CAPTURE_ENABLED": "1"})["enabled"] is False     # no capture section
    budget.write_text('{"apiP95Ms": {"ideas": 500}, "capture": {"windowMinutes": 15}}', encoding="utf-8")
    assert pt.load_capture(budget, {})["enabled"] is False                                 # missing key = off
    assert pt.load_capture(budget, {"PERF_CAPTURE_ENABLED": "0"})["enabled"] is False
    on = pt.load_capture(budget, {"PERF_CAPTURE_ENABLED": "1"})
    assert on["enabled"] is True and on["apiP95Ms"] == {"ideas": 500} and on["windowMinutes"] == 15


def test_a_page_not_budgeted_is_never_listed():
    assert pt.slow_model([view(m, "/news", 9000) for m in range(1, 8)], CAPTURE, NOW)["items"] == []


def test_over_since_starts_with_the_incident_window_and_grows_while_it_lasts():
    rows = [view(m, "/home", 6000) for m in (1, 2, 3, 4, 5)]
    memory: dict = {}
    first = by_id(pt.slow_model(rows, CAPTURE, NOW, None, memory), "page", "/home")
    assert first["name"] == "/home" and first["ms"] == first["p95_ms"] == 6000
    assert first["over_since"] == (NOW - timedelta(minutes=15)).isoformat() and first["over_s"] == 900
    later = NOW + timedelta(minutes=10)
    rows += [{**view(0, "/home", 6000), "timestamp": (later - timedelta(minutes=m)).isoformat()} for m in range(5)]
    again = by_id(pt.slow_model(rows, CAPTURE, later, None, memory), "page", "/home")
    assert again["over_since"] == first["over_since"] and again["over_s"] == 1500
    pt.slow_model([], CAPTURE, later, None, memory)
    assert memory == {}                               # within budget (no samples): the incident ended


def test_the_real_budget_file_has_the_capture_section():
    capture = pt.load_capture(env={"PERF_CAPTURE_ENABLED": "1"})
    assert capture["enabled"] is True and capture["routes"]["/option-chain"] == "option-chain"
    assert capture["defaults"]["readMs"] > 0 and capture["defaults"]["settledMs"] > 0 and capture["apiReads"]
    assert capture["apiP95Ms"]["ideas"] > 0 and capture["windowHours"] <= pt.MAX_DAYS * 24


def test_t2110_a_stream_is_never_a_slow_read_and_is_reported_as_connection_health():
    # live 28 Oct: "Stream read takes 15.4 s (budget 500 ms)", "Charts takes ... slowest read: Stream 15.4 s". Rows the
    # old beacon logged carry the price stream as a read; the one rule (capture.streams, perf-budget.json) drops it.
    capture = {**CAPTURE, "streams": pt.load_capture()["streams"]}
    stream = "/api/broker/zerodha/prices/stream"
    rows = [view(m, "/charts", 2600, [(stream, 15400), ("/api/market-insight/market/indices", 900)]) for m in (1, 3, 5, 7, 9)]
    rows[0]["streams"] = [{"path": stream, "first_event_ms": 40, "errors": 0}]
    rows[1]["streams"] = [{"path": stream, "first_event_ms": None, "errors": 2}]
    model = pt.slow_model(rows, capture, NOW)
    assert by_id(model, "read", stream) is None
    assert by_id(model, "read", "/api/market-insight/market/indices")["p95_ms"] == 900
    assert by_id(model, "page", "/charts")["slowest_read"]["label"] == "Indices"
    assert all("Stream" not in i["text"] for i in model["items"])
    assert model["streams"] == [{"id": stream, "label": "Stream", "opened": 2, "no_event": 1, "errors": 2,
                                 "first_event_p50_ms": 40.0, "first_event_p95_ms": 40.0}]
    assert pt.is_stream_path("/api/ideas/events?x=1", capture)
    assert not pt.is_stream_path("/api/shell/stream", capture)


def test_t3710_slow_rows_name_the_page_never_a_bare_segment_and_tell_page_read_from_server():
    """T-3710 (System page, 16 Nov 2026). Old behaviour: '/zerodha/chart/view/mine' read as 'Mine' and its server row as
    'Broker connection: Mine'; '/zerodha/candles/history' as 'History'; the browser read and the server answer of one
    route were two rows with the same name."""
    assert pt.read_label("/api/broker/zerodha/chart/view/mine") == "Charts: chart view"
    assert pt.read_label("/zerodha/chart/view/mine") == "Charts: chart view"
    assert pt.read_label("/api/broker/zerodha/candles/history") == "Charts: candle history"
    assert pt.read_label("/api/trades/orders/latest") == "Orders latest"      # a vague last word keeps its parent
    mine = "/api/broker/zerodha/chart/view/mine"
    rows = [view(m, "/charts", 1000, [(mine, 4100)]) for m in (1, 3, 5, 7, 9)]
    raw = [(ts(1 + i % 10), "SERVER", "/zerodha/chart/view/mine", "/zerodha/chart/view/mine", 4087, None, "browser")
           for i in range(25)]
    model = pt.slow_model(rows, {**CAPTURE, "apiP95Ms": {**CAPTURE["apiP95Ms"], "broker": 500}}, NOW, pt.api_samples(raw))
    read = by_id(model, "read", mine)
    server = by_id(model, "api", "SERVER /zerodha/chart/view/mine")
    assert read["label"] == "Charts: chart view (page read)" and server["label"] == "Charts: chart view (server)"
    assert server["text"].startswith("Charts: chart view answers in 4.1 s")
    assert all("Mine" not in i["label"] and "ticket" not in i for i in model["items"])
