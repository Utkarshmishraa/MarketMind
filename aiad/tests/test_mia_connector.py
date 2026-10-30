import json

import httpx
import pytest

from aiad.analytics.trades import analyze_trades
from aiad.intelligence.connectors.mia import (
    MAX_RESPONSE_BYTES,
    ConnectorError,
    MiaConnector,
    normalize_trade,
    validate_base_url,
)
from tests.test_intelligence_market import FIXTURE

NIFTY_CONTEXT = {
    "kind": "NIFTY_MARKET_CONTEXT", "as_of": "2026-10-30T04:30:00+00:00", "information_only": True,
    "entry_alerts": False, "stale": False, "market_closed": False,
    "source": {"state": "SINGLE_SOURCE", "keys": ["ZERODHA"], "label": "Kite only"},
    "summary": {"bias": "BULLISH", "text": "Trend up, next resistance 24,600.00", "close": 24512.35,
                "regime": "TREND_UP", "regime_confidence": "MEDIUM",
                "not_available": {"strength": "not available", "forecast": "not available",
                                  "regime_15m": "not available", "trend_60m": "not available",
                                  "breadth": "not available"}},
    "levels": {"nearest_resistance": 24600.0, "nearest_support": 24400.0},
    "notes": [],
}


def connector(handler):
    return MiaConnector("http://127.0.0.1:8001", transport=httpx.MockTransport(handler))


def ok(body, status=200):
    return httpx.Response(status, content=json.dumps(body).encode(), headers={"content-type": "application/json"})


# ---- the URL is operator configuration, but still constrained ----

@pytest.mark.parametrize("url", ["http://127.0.0.1:8001", "http://localhost:8001", "http://[::1]:8001",
                                 "http://10.0.0.5:8001", "http://172.20.0.2:8001", "http://192.168.1.10:8001",
                                 "https://127.0.0.1:8001", "http://decisions:8001"])
def test_loopback_and_private_urls_are_accepted(url):
    assert validate_base_url(url) == url


@pytest.mark.parametrize("url", ["http://8.8.8.8:8001", "http://example.com", "http://mia.internal:8001",
                                 "http://decisions.example.com:8001", "http://Decisions_1:8001",
                                 "ftp://127.0.0.1", "file:///etc/passwd", "http://user:pw@127.0.0.1:8001",
                                 "http://127.0.0.1:8001/admin", "http://127.0.0.1:8001?x=1", "http://", "127.0.0.1"])
def test_public_hosts_dns_names_credentials_paths_and_other_schemes_are_refused(url):
    with pytest.raises(ConnectorError):
        validate_base_url(url)


def test_the_url_can_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("AIAD_MIA_URL", "http://10.1.2.3:9000")
    assert MiaConnector().base_url == "http://10.1.2.3:9000"
    monkeypatch.setenv("AIAD_MIA_URL", "http://evil.example")
    with pytest.raises(ConnectorError):
        MiaConnector()


# ---- it can only GET a fixed allowlist ----

def test_only_get_and_only_allowlisted_paths():
    methods = []

    def handler(request):
        methods.append((request.method, request.url.path))
        return ok({"items": []})

    c = connector(handler)
    for path in ("/api/orchestrator/refresh", "/api/orchestrator/replay/day", "/api/orchestrator/ban-list", "/../etc", "/"):
        with pytest.raises(ConnectorError):
            c._get(path)
    c.decision_history(5)
    assert methods == [("GET", "/api/orchestrator/history")]  # nothing else ever left the process


def test_no_credentials_or_cookies_are_sent():
    seen = {}

    def handler(request):
        seen.update(dict(request.headers))
        return ok(NIFTY_CONTEXT)

    connector(handler).latest_nifty_context()
    assert not {"authorization", "cookie", "x-aiad-token"} & set(seen)


# ---- hostile or broken upstream behavior ----

def test_failures_become_short_safe_messages():
    secret_body = "traceback token=abc123abc123abc123 C:/secret/path"

    def make(h):
        return connector(h).latest_nifty_context

    with pytest.raises(ConnectorError) as e:
        make(lambda r: httpx.Response(500, text=secret_body))()
    assert str(e.value) == "MIA returned HTTP 500" and "abc123" not in str(e.value)
    with pytest.raises(ConnectorError, match="not JSON"):
        make(lambda r: httpx.Response(200, text=secret_body))()

    def refuse(request):
        raise httpx.ConnectError("boom: token=abc123abc123abc123")

    with pytest.raises(ConnectorError) as e2:
        make(refuse)()
    assert str(e2.value) == "MIA is not reachable" and "abc123" not in str(e2.value)

    def slow(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ConnectorError, match="in time"):
        make(slow)()


def test_redirects_are_not_followed():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})

    with pytest.raises(ConnectorError, match="HTTP 302"):
        connector(handler).latest_nifty_context()
    assert calls == ["http://127.0.0.1:8001/api/orchestrator/nifty-context"]


def test_oversized_responses_are_cut_off():
    big = b"[" + b"1," * (MAX_RESPONSE_BYTES // 2 + 10) + b"1]"
    with pytest.raises(ConnectorError, match="larger"):
        connector(lambda r: httpx.Response(200, content=big)).latest_nifty_context()


def test_health_reports_unreachable_instead_of_raising():
    def refuse(request):
        raise httpx.ConnectError("no")

    assert connector(refuse).health() == {"reachable": False, "detail": "MIA is not reachable"}
    assert connector(lambda r: ok({"status": "ok"})).health() == {"reachable": True, "status": "ok"}


# ---- everything pulled is validated ----

def test_the_latest_context_is_read_from_nifty_context_and_returned_unchanged():
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return ok(NIFTY_CONTEXT)

    assert connector(handler).latest_nifty_context() == NIFTY_CONTEXT
    assert seen == ["/api/orchestrator/nifty-context"]


def test_the_retired_decision_route_is_no_longer_allowed():
    with pytest.raises(ConnectorError):
        connector(lambda r: ok(FIXTURE))._get("/api/orchestrator/decision")
    assert not hasattr(MiaConnector, "latest_decision")


def test_no_context_yet_is_a_valid_answer():
    none_yet = {"kind": "NIFTY_MARKET_CONTEXT", "available": False, "reason": "NO_CONTEXT_YET"}
    assert connector(lambda r: ok(none_yet)).latest_nifty_context() == none_yet


def test_credentials_inside_mia_data_are_refused_not_forwarded():
    dirty = {**NIFTY_CONTEXT, "source": {"keys": ["ZERODHA"], "access_token": "abc123"}}
    with pytest.raises(ConnectorError) as e:
        connector(lambda r: ok(dirty)).latest_nifty_context()
    assert "refused" in str(e.value) and "abc123" not in str(e.value)


@pytest.mark.parametrize("bad", [[1, 2], "text", {"hello": "world"}, {"kind": "SOMETHING_ELSE"}])
def test_data_that_is_not_a_nifty_context_is_rejected(bad):
    with pytest.raises(ConnectorError):
        connector(lambda r: ok(bad)).latest_nifty_context()


def test_history_skips_malformed_records_but_keeps_the_good_ones():
    items = [FIXTURE, {"nonsense": True}, {**FIXTURE, "decision_id": "second"}]
    got = connector(lambda r: ok({"items": items})).decision_history(10)
    assert [d.get("decision_id") for d in got] == [FIXTURE["decision_id"], "second"]
    with pytest.raises(ConnectorError, match="unexpected shape"):
        connector(lambda r: ok({"items": "nope"})).decision_history(10)


def test_history_limit_is_bounded():
    seen = []

    def handler(request):
        seen.append(request.url.params["limit"])
        return ok({"items": []})

    connector(handler).decision_history(10_000)
    connector(handler).decision_history(-5)
    assert seen == ["200", "1"]


# ---- trades ----

def test_tracker_rows_are_normalized_using_only_fields_that_exist():
    row = {"trade_id": "t1", "state": "STOP_HIT", "direction": "CE", "entry_price": 100.0, "exit_price": 85.0,
           "pnl_points": -15.0, "lot_size": 75,
           "payload_json": json.dumps({"stop": 90.0, "regime": "TRENDING_BULLISH", "setup_state": "ARMED"})}
    t = normalize_trade(row)
    assert (t.trade_id, t.direction, t.state, t.stop, t.regime, t.setup_state, t.lot_size) == (
        "t1", "CE", "STOP_HIT", 90.0, "TRENDING_BULLISH", "ARMED", 75)
    assert normalize_trade({"id": 7, "option_type": "PE", "state": "OPEN"}).trade_id == "7"
    assert normalize_trade({"state": "OPEN"}, 3).trade_id == "row-3"  # missing id is labelled, not invented
    assert normalize_trade({"trade_id": "x", "direction": "SIDEWAYS"}).direction is None  # unknown value dropped
    assert normalize_trade("garbage") is None and normalize_trade({"trade_id": "x", "lot_size": 0}) is None
    assert normalize_trade({"trade_id": "x", "payload_json": "{not json"}).trade_id == "x"


def test_paper_trades_paginate_and_count_what_could_not_be_understood():
    pages = {0: [{"trade_id": f"a{i}", "state": "CLOSED", "pnl_points": 1.0} for i in range(200)],
             200: [{"trade_id": "b1", "state": "CLOSED", "pnl_points": -1.0}, "junk", {"trade_id": "b2", "lot_size": 0}]}

    def handler(request):
        return ok({"items": pages[int(request.url.params["offset"])]})

    trades, skipped = connector(handler).paper_trades()
    assert len(trades) == 201 and skipped == 2


def test_a_tracker_that_is_down_surfaces_as_a_connector_error():
    with pytest.raises(ConnectorError, match="unexpected shape"):
        connector(lambda r: ok({"status": "TRADE_TRACKER_UNAVAILABLE"})).paper_trades()


# ---- analytics understands MIA's terminal states ----

def test_target_and_stop_hits_count_as_closed_trades():
    rows = [{"trade_id": "a", "state": "TARGET_HIT", "pnl_points": 20.0},
            {"trade_id": "b", "state": "STOP_HIT", "pnl_points": -10.0},
            {"trade_id": "c", "state": "TARGET_2_HIT", "pnl_points": 30.0},
            {"trade_id": "d", "state": "TRACKING", "pnl_points": 1.0},
            {"trade_id": "e", "state": "EXPIRED"}]
    a = analyze_trades(rows)
    assert a.overall.n_closed == 3 and a.overall.total_points == 40.0 and a.excluded["not_closed"] == 2


# ---- T-473 (review S9d): knowledge-intake rows pass check_context ----

def test_raw_items_drop_credential_like_rows_and_keep_the_rest():
    rows = [{"decision_id": "ok1", "mode": "SHADOW"},
            {"decision_id": "leak", "mode": "SHADOW", "api_key": "abcdefghijklmnopqrstuvwx"},
            {"decision_id": "ok2", "mode": "SHADOW", "opened_session": "2026-10-08"},
            "not a row"]
    out = connector(lambda r: ok({"items": rows})).raw_items("/api/orchestrator/history", {"limit": 5})
    assert [r["decision_id"] for r in out] == ["ok1", "ok2"]
