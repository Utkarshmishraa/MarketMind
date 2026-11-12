"""R-089 / T-314: GET /api/ideas/market-context condenses the Insight analytics, information only."""
from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import clock as clk
from ideas import market_context as mc

CFG = mc.load_config()
NOW = datetime(2026, 10, 6, 5, 0, tzinfo=timezone.utc)   # 10:30 IST


def leg(oi, chg, ltp_change, strike):
    return {"strikePrice": strike, "openInterest": oi, "changeinOpenInterest": chg, "change": ltp_change}


def chain_fixture(spot=22555.75):
    strikes = []
    for k, ce_oi, pe_oi in [(22400, 100, 900), (22450, 200, 800), (22500, 400, 600), (22550, 500, 500), (22600, 600, 400),
                            (22650, 800, 200), (22700, 900, 100)]:
        strikes.append({"strikePrice": k, "CE": leg(ce_oi, 50, 3.0, k), "PE": leg(pe_oi, 50, -2.0, k)})
    return {"symbol": "NIFTY", "spot_price": spot, "atm_strike": 22550.0, "expiry": "2026-10-06", "strikes": strikes,
            "source": "KITE_LIVE", "timestamp": "2026-10-06T10:29:30+05:30"}


def analytics_fixture(**over):
    base = {"symbol": "NIFTY", "spot_price": 22555.75, "atm_strike": 22550.0, "pcr": 1.35, "pcr_atm_5": 1.1, "max_pain": 22550.0,
            "walls": {"support_strike": 22400.0, "support_oi": 900, "resistance_strike": 22700.0, "resistance_oi": 900},
            "pressure": {"call_writer_pressure_pct": 40.0, "put_writer_pressure_pct": 60.0, "dominant_side": "PUT"},
            "expiry": "2026-10-06", "source": "KITE_LIVE", "provider": "KITE", "timestamp": "2026-10-06T10:29:30+05:30"}
    base.update(over)
    return base


INDICES = {"indices": [{"symbol": "NIFTY", "last": 22555.75, "previous_close": 22421.95}]}


def build(analytics=None, chain=None, conf=None, atr=None, **kw):
    return mc.build_context("NIFTY", analytics if analytics is not None else analytics_fixture(), chain if chain is not None else chain_fixture(),
                            INDICES["indices"][0], conf, atr, CFG, now=NOW)


# ---------------------------------------------------------------- bands
# T-906 (SSOT-05): one PCR band 1.2 / 0.8, inclusive, UNCALIBRATED (Market Insight's). The old copy was 1.2 / 0.7 strict:
# 1.2 and 0.75 read BALANCED here while Market Insight said bullish / call-heavy.
@pytest.mark.parametrize("pcr,band,bias", [(1.35, "PUT_HEAVY", "BULLISH"), (1.2, "PUT_HEAVY", "BULLISH"), (1.19, "BALANCED", "NEUTRAL"),
                                           (0.9, "BALANCED", "NEUTRAL"), (0.81, "BALANCED", "NEUTRAL"), (0.8, "CALL_HEAVY", "BEARISH"),
                                           (0.75, "CALL_HEAVY", "BEARISH"), (0.55, "CALL_HEAVY", "BEARISH")])
def test_pcr_bands(pcr, band, bias):
    out = mc.pcr_band(pcr, CFG)
    assert (out["band"], out["bias"]) == (band, bias)
    assert (out["bullish_above"], out["bearish_below"], out["status"], out["inclusive"]) == (1.2, 0.8, "UNCALIBRATED", True)


def test_pcr_band_is_the_market_insight_band(tmp_path, monkeypatch):
    from shared.contracts import pcr_band as band   # T-3004: the one band Market Insight's votes also use
    for x in (0.69, 0.7, 0.75, 0.8, 0.81, 1.19, 1.2, 1.21):
        vote = band.vote_band(x, band.PCR_BAND["bullish_above"], band.PCR_BAND["bearish_below"])
        assert mc.pcr_band(x)["bias"] == {1: "BULLISH", -1: "BEARISH", 0: "NEUTRAL"}[vote], x
    # the Insight config file decides for both families (no second copy in market_context.yaml)
    cfg = tmp_path / "insight_signals.yaml"
    cfg.write_text("votes:\n  pcr_bullish_above: 1.0\n  pcr_bearish_below: 0.9\n", encoding="utf-8")
    monkeypatch.setattr(band, "CONFIG_PATH", cfg)
    assert mc.pcr_band(1.0)["band"] == "PUT_HEAVY" and mc.pcr_band(0.9)["band"] == "CALL_HEAVY"
    assert mc.pcr_band(None, CFG) is None and mc.pcr_band(True, CFG) is None


def test_market_context_config_has_no_second_pcr_band():
    import yaml
    raw = yaml.safe_load(mc.CONFIG_PATH.read_text(encoding="utf-8"))
    assert "pcr" not in raw and "pcr" not in mc.DEFAULTS


def test_writer_pressure_dominance():
    assert mc.writer_pressure({"call_writer_pressure_pct": 60, "put_writer_pressure_pct": 40}, CFG)["dominant"] == "CALL_WRITERS"
    assert mc.writer_pressure({"call_writer_pressure_pct": 40, "put_writer_pressure_pct": 60}, CFG)["bias"] == "BULLISH"
    assert mc.writer_pressure({"call_writer_pressure_pct": 50, "put_writer_pressure_pct": 50}, CFG)["dominant"] == "BALANCED"
    assert mc.writer_pressure({"dominant_side": "PUT"}, CFG) is None


# ---------------------------------------------------------------- walls, max pain, build-up
def test_walls_distance_in_percent_and_atr_only_when_atr_known():
    out = build(atr=50.0)["walls"]
    assert out["resistance"]["strike"] == 22700.0 and out["resistance"]["distance_pct"] == pytest.approx(0.64, abs=0.01)
    assert out["support"]["distance_pct"] < 0 and out["support"]["distance_atr"] == pytest.approx(-3.115, abs=0.02)
    assert "distance_atr" not in build(atr=None)["walls"]["support"]


def test_max_pain_from_insight_else_computed_from_the_chain():
    assert build()["max_pain"] == {"strike": 22550.0, "source": "Insight", "distance_pct": pytest.approx(-0.025, abs=0.001)}
    computed = build(analytics=analytics_fixture(max_pain=None))["max_pain"]
    assert computed["source"] == "computed from the chain"
    assert computed["strike"] == mc.max_pain(chain_fixture()) == 22550
    assert mc.max_pain({"strikes": []}) is None and mc.max_pain(None) is None


@pytest.mark.parametrize("price,oi,cls", [(2, 5, "LONG_BUILDUP"), (-2, 5, "SHORT_BUILDUP"), (-2, -5, "LONG_UNWINDING"),
                                          (2, -5, "SHORT_COVERING"), (0, 5, None), (2, 0, None), (None, 5, None)])
def test_buildup_classification(price, oi, cls):
    assert mc.classify_buildup(price, oi) == cls


def test_atm_buildup_window_and_reading():
    out = mc.atm_buildup(chain_fixture(), 22550.0, CFG)
    assert out["strikes"] == [22450, 22500, 22550, 22600, 22650]          # ATM +/- 2
    assert out["ce"]["class"] == "LONG_BUILDUP" and out["ce"]["bias"] == "BULLISH"   # CE premium up, OI up
    assert out["pe"]["class"] == "SHORT_BUILDUP" and out["pe"]["bias"] == "BULLISH"  # PE premium down, OI up = put writing
    assert mc.atm_buildup({"strikes": [{"strikePrice": 1, "CE": {}, "PE": {}}]}, 1, CFG) is None
    assert mc.atm_buildup(None, 22550, CFG) is None


# ---------------------------------------------------------------- confluence (optional)
def test_confluence_parsed_when_usable_and_omitted_otherwise():
    got = mc.confluence({"bias": "Bullish", "score": 62.5, "components": [{"name": "PCR", "score": 10, "bias": "BULLISH"}, {"name": "OI walls", "value": -3}]})
    assert got["bias"] == "BULLISH" and got["score"] == 62.5 and got["components"][0] == {"name": "PCR", "value": 10, "bias": "BULLISH"}
    assert mc.confluence({"overall_bias": "BEARISH", "factors": {"vwap": 4}})["components"] == [{"name": "vwap", "value": 4, "bias": None}]
    for bad in (None, [], "x", {}, {"status": "INSUFFICIENT_DATA", "score": 3}, {"detail": "NOT_IMPLEMENTED"}):
        assert mc.confluence(bad) is None
    assert build(conf={"status": "NOT_IMPLEMENTED"})["confluence"] is None
    assert build(conf={"bias": "BULLISH", "score": 3})["confluence"]["bias"] == "BULLISH"


# ---------------------------------------------------------------- source, age, stale
def test_live_fresh_is_not_stale_and_closed_source_is_stale():
    live = build()
    assert live["live"] is True and live["stale"] is False and live["age_seconds"] == 30 and live["source"] == "KITE_LIVE"
    assert live["spot_change_pct"] == pytest.approx(0.6, abs=0.01)
    closed = build(analytics=analytics_fixture(source="KITE_CLOSED", timestamp="2026-10-05T16:54:42+05:30"))
    assert closed["live"] is False and closed["stale"] is True and closed["source"] == "KITE_CLOSED"
    old = build(analytics=analytics_fixture(timestamp="2026-10-06T10:00:00+05:30"))
    assert old["stale"] is True
    assert build(analytics=analytics_fixture(timestamp=None), chain={})["stale"] is True


def test_missing_fields_degrade_to_missing_blocks_never_invented_values():
    thin = {"symbol": "NIFTY", "spot_price": 100.0, "source": "KITE_LIVE", "timestamp": "2026-10-06T10:29:30+05:30"}
    out = mc.build_context("NIFTY", thin, None, None, None, None, CFG, now=NOW)
    assert out["available"] and out["pcr"] is None and out["writer_pressure"] is None and out["buildup"] is None
    assert out["walls"] == {"support": None, "resistance": None} and out["max_pain"] is None and "spot_change_pct" not in out
    assert mc.build_context("X", {}, None, None, None, None, CFG)["available"] is False


# ---------------------------------------------------------------- position hint
def ctx(**over):
    return build(**over)


def test_long_ce_pcr_bullish_and_above_put_wall_is_aligned():
    hint = mc.position_hint(ctx(), "CE", "BUY", 22550, CFG)
    assert hint["status"] == "ALIGNED" and hint["direction"] == "BULLISH" and not hint["wall_veto"]
    text = " ".join(hint["reasons"])
    assert "PCR 1.35" in text and "above the put wall at 22400" in text


def test_spot_within_03pct_under_call_wall_is_conflicting_for_a_long_ce():
    base = analytics_fixture(spot_price=22650.0, walls={"support_strike": 22400.0, "support_oi": 1, "resistance_strike": 22700.0, "resistance_oi": 1})
    hint = mc.position_hint(ctx(analytics=base), "CE", "BUY", 22600, CFG)       # 0.22% under the call wall
    assert hint["status"] == "CONFLICTING" and hint["wall_veto"]
    assert any("within 0.22% of the call wall" in r for r in hint["reasons"])


def test_wall_distance_limit_is_config_not_code():
    base = analytics_fixture(spot_price=22650.0)
    cfg = copy.deepcopy(CFG)
    cfg["walls"]["near_wall_pct"] = 0.1
    c = mc.build_context("NIFTY", base, chain_fixture(), None, None, None, cfg, now=NOW)
    assert mc.position_hint(c, "CE", "BUY", None, cfg)["status"] == "ALIGNED"


def test_long_pe_against_put_heavy_pcr_is_conflicting_by_score():
    hint = mc.position_hint(ctx(), "PE", "BUY", None, CFG)
    assert hint["direction"] == "BEARISH" and hint["status"] == "CONFLICTING"


def test_short_pe_is_bullish_and_short_ce_bearish():
    assert mc.position_direction("PE", "SELL") == "BULLISH" and mc.position_direction("CE", "SELL") == "BEARISH"
    assert mc.position_hint(ctx(), "PE", "SELL", 22400, CFG)["status"] == "ALIGNED"


def test_balanced_evidence_is_neutral_and_no_evidence_is_neutral_with_a_reason():
    flat = analytics_fixture(pcr=0.9, pressure={"call_writer_pressure_pct": 50.0, "put_writer_pressure_pct": 50.0},
                             walls={"support_strike": 20000.0, "support_oi": 1, "resistance_strike": 25000.0, "resistance_oi": 1})
    c = ctx(analytics=flat)
    # support wall far below is intact (+1) and the call wall is far (0): one weak vote -> aligned_min_score decides
    assert mc.position_hint(c, "CE", "BUY", None, CFG)["status"] in {"ALIGNED", "NEUTRAL"}
    empty = mc.build_context("NIFTY", {"spot_price": 100.0, "source": "KITE_LIVE"}, None, None, None, None, CFG, now=NOW)
    hint = mc.position_hint(empty, "CE", "BUY", None, CFG)
    assert hint["status"] == "NEUTRAL" and hint["reasons"] == ["No evidence available to weigh"]


def test_strike_beyond_call_wall_counts_against_a_bought_ce():
    hint = mc.position_hint(ctx(), "CE", "BUY", 22800, CFG)
    assert any("beyond the call wall" in r for r in hint["reasons"])


def test_confluence_votes_in_the_hint():
    c = ctx(conf={"bias": "BEARISH", "score": -40})
    assert any("confluence reads bearish" in r and "works against" in r for r in mc.position_hint(c, "CE", "BUY", None, CFG)["reasons"])


# ---------------------------------------------------------------- endpoint (Insight mocked at the HTTP layer)
def service(handler, cfg=None):
    return mc.MarketContext(cfg or CFG, client_factory=lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=timeout))


def option_context(sym, conf=None, chain=None, analytics=None):
    """market-data's T-1955 option-context answer for a served symbol (SIMULATED fixtures)."""
    row = next((r for r in INDICES["indices"] if r["symbol"] == sym), None)
    return {"symbol": sym, "provider": "KITE", "chain": chain or chain_fixture(), "analytics": analytics or analytics_fixture(),
            "confluence": conf, "confluence_error": None if conf else "SIMULATED: no confluence", "index": row,
            "index_error": None}


def insight(requests=None, conf=None, chain=None, analytics=None, engine=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(str(request.url))
        path = request.url.path
        if request.url.port == 8005:
            return httpx.Response(200, json=engine) if engine else httpx.Response(404)
        if path.startswith("/api/market/option-context/"):
            sym = path.rsplit("/", 1)[1]
            if sym != "NIFTY":
                return httpx.Response(400, json={"detail": f"Unknown symbol {sym}", "status": "INVALID"})
            return httpx.Response(200, json=option_context(sym, conf, chain, analytics))
        return httpx.Response(404)
    return handler


def client(svc):
    app = FastAPI()
    app.include_router(mc.router(svc))
    return TestClient(app)


def test_endpoint_returns_condensed_context_with_hint_and_omits_501_confluence():
    c = client(service(insight()))
    body = c.get("/api/ideas/market-context", params={"symbol": "nifty", "side": "CE", "action": "BUY", "strike": 22550}).json()
    assert body["available"] and body["symbol"] == "NIFTY" and body["information_only"] is True
    assert body["pcr"]["band"] == "PUT_HEAVY" and body["confluence"] is None and body["source"] == "KITE_LIVE"
    assert body["position_hint"]["status"] == "ALIGNED"
    assert "position_hint" not in c.get("/api/ideas/market-context?symbol=NIFTY").json()


def test_endpoint_with_confluence_and_engine_atr():
    svc = service(insight(conf={"bias": "BULLISH", "score": 55}, engine={"tf": {"15m": {"atr14": 40.0}}}))
    body = client(svc).get("/api/ideas/market-context?symbol=NIFTY").json()
    assert body["confluence"]["score"] == 55 and body["atr"] == 40.0 and body["walls"]["resistance"]["distance_atr"] == pytest.approx(3.6, abs=0.1)


def test_symbol_without_options_and_invalid_symbol_answer_available_false():
    c = client(service(insight()))
    body = c.get("/api/ideas/market-context?symbol=RELIANCE").json()
    assert body == NOT_SERVED_RELIANCE   # Insight refused it ("Unknown symbol"): the chain is not built (T-2231)
    assert c.get("/api/ideas/market-context?symbol=bad%20sym").json()["reason"] == "INVALID_SYMBOL"
    assert c.get("/api/ideas/market-context?symbol=NIFTY&side=XX").status_code == 422


# T-2231: a stock market-data builds no chain for is said as that (old code: NO_OPTION_DATA, "no option data")
NOT_SERVED_RELIANCE = {"symbol": "RELIANCE", "available": False, "reason": "CHAIN_NOT_SERVED",
                       "detail": "market-data builds option chains for index underlyings only; RELIANCE has no chain",
                       "information_only": True}


def served_insight(requests, served=("BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTY")):
    """T-1566: Insight as it answers live: the served list route, and a 400 "Unknown symbol" chain for a stock."""
    base = insight(requests)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/market/option-chain-symbols":
            requests.append(str(request.url))
            return httpx.Response(200, json={"symbols": list(served)}) if served else httpx.Response(404)
        per_symbol = path.startswith("/api/market/option-context/")
        if per_symbol and path.rsplit("/", 1)[1] not in (served or ()):   # T-1573: refused for the same symbols
            requests.append(str(request.url))
            sym = path.rsplit("/", 1)[1]
            return httpx.Response(400, json={"detail": f"Unknown symbol {sym}", "status": "INVALID"})
        return base(request)
    return handler


def test_t1566_a_stock_chain_is_never_requested_over_n_loads_and_the_answer_is_unchanged(monkeypatch):
    import asyncio

    from ideas import chain_symbols
    old_requests, new_requests = [], []
    old_svc = service(served_insight(old_requests))
    with monkeypatch.context() as m:                                    # the old code: the chain is always asked
        m.setattr(chain_symbols, "may_ask", lambda *a: True)
        old = client(old_svc).get("/api/ideas/market-context?symbol=RELIANCE").json()
    assert sum("/option-context/RELIANCE" in u for u in old_requests) == 1 and old["reason"] == "NO_OPTION_DATA"
    monkeypatch.setenv("CHAIN_SYMBOLS_READ_ENABLED", "true")
    svc = service(served_insight(new_requests))
    asyncio.run(chain_symbols.refresh("http://127.0.0.1:8004", svc._client))
    c = client(svc)
    for _ in range(20):
        svc._cache.clear()                                               # every load past cache_seconds
        assert c.get("/api/ideas/market-context?symbol=RELIANCE").json() == NOT_SERVED_RELIANCE   # T-2231
    assert [u for u in new_requests if "/option-context/" in u] == []
    svc._cache.clear()
    assert c.get("/api/ideas/market-context?symbol=NIFTY").json()["available"] is True   # served: unchanged
    assert sum("/option-context/NIFTY" in u for u in new_requests) == 1


def test_t1573_an_unserved_stock_gets_no_oi_analytics_or_confluence_request_and_the_same_answer(monkeypatch):
    """23 Oct: ~1,500 analytics + confluence 400s a session for stocks market-data does not serve (T-1566 had stopped
    only the chain read). The served list now gates every per-symbol read; the answer is unchanged."""
    import asyncio

    from ideas import chain_symbols
    old_requests, new_requests = [], []
    with monkeypatch.context() as m:                                    # the old behaviour: every read is asked
        m.setattr(chain_symbols, "may_ask", lambda *a: True)
        old = client(service(served_insight(old_requests))).get("/api/ideas/market-context?symbol=RELIANCE").json()
    assert any("/option-context/RELIANCE" in u for u in old_requests)
    monkeypatch.setenv("CHAIN_SYMBOLS_READ_ENABLED", "true")
    svc = service(served_insight(new_requests))
    asyncio.run(chain_symbols.refresh("http://127.0.0.1:8004", svc._client))
    c = client(svc)
    for _ in range(5):
        svc._cache.clear()
        assert c.get("/api/ideas/market-context?symbol=RELIANCE").json() == NOT_SERVED_RELIANCE   # T-2231
    assert [u for u in new_requests if "RELIANCE" in u] == []
    svc._cache.clear()
    assert c.get("/api/ideas/market-context?symbol=NIFTY").json()["available"] is True   # served: still asked
    assert any("/option-context/NIFTY" in u for u in new_requests)


def test_t1573_while_the_served_list_is_unknown_an_analytics_refusal_is_asked_once_a_day():
    """market-data without the list route (or not read yet): the first load asks, the 400s are remembered for the IST day."""
    requests: list[str] = []
    svc = service(served_insight(requests, served=()))                # the list route answers 404: unknown
    c = client(svc)
    for _ in range(3):
        svc._cache.clear()
        # T-2231: the 400 "Unknown symbol" refusal is said as "chain not built", from the first load on
        assert c.get("/api/ideas/market-context?symbol=RELIANCE").json() == NOT_SERVED_RELIANCE
    assert sum("/option-context/RELIANCE" in u for u in requests) == 1


def test_insight_down_never_raises():
    def down(request):
        raise httpx.ConnectError("refused")
    body = client(service(down)).get("/api/ideas/market-context?symbol=NIFTY&side=CE").json()
    assert body["available"] is False and body["reason"] == "INSIGHT_UNREACHABLE" and "position_hint" not in body


def test_answers_are_cached_for_the_configured_seconds_and_age_keeps_moving():
    seen: list[str] = []
    svc = service(insight(requests=seen))
    c = client(svc)
    first = c.get("/api/ideas/market-context?symbol=NIFTY").json()
    count = len(seen)
    second = c.get("/api/ideas/market-context?symbol=NIFTY&side=PE").json()
    assert len(seen) == count and second["position_hint"]["direction"] == "BEARISH"
    assert second["age_seconds"] >= first["age_seconds"]
    cfg = copy.deepcopy(CFG)
    cfg["cache_seconds"] = 0
    cfg["serve_while_refreshing_seconds"] = 0   # the blocking refetch path (T-966 serve-while-refreshing tested below)
    svc2 = service(insight(requests=seen), cfg)
    client(svc2).get("/api/ideas/market-context?symbol=NIFTY")
    before = len(seen)
    client(svc2).get("/api/ideas/market-context?symbol=NIFTY")
    assert len(seen) > before


def test_slow_insight_falls_back_to_last_good_value_with_its_age():
    mode = {"down": False}
    good_handler = insight()

    def handler(request):
        if mode["down"]:
            return httpx.Response(503)
        return good_handler(request)

    cfg = copy.deepcopy(CFG)
    cfg["cache_seconds"] = 0
    cfg["serve_while_refreshing_seconds"] = 0   # the blocking refetch path (T-966 serve-while-refreshing tested below)
    svc = service(handler, cfg)
    good = client(svc).get("/api/ideas/market-context?symbol=NIFTY").json()
    assert good["available"] is True

    mode["down"] = True
    # T-3246: the route now serves a held answer without waiting; the blocking refetch is the service's wait read
    fallback = asyncio.run(svc.get("NIFTY"))

    assert fallback["available"] is True
    assert fallback["pcr"] == good["pcr"]
    assert fallback["cached"] is True and fallback["cache_age_seconds"] >= 0
    assert isinstance(fallback.get("age_seconds"), int)


def test_config_file_loads_and_missing_file_falls_back_to_defaults(tmp_path):
    cfg = mc.load_config()
    assert cfg["walls"]["near_wall_pct"] == 0.3
    assert mc.load_config(tmp_path / "nope.yaml") == mc.DEFAULTS
    (tmp_path / "x.yaml").write_text("walls:\n  near_wall_pct: 0.5\n", encoding="utf-8")
    merged = mc.load_config(tmp_path / "x.yaml")
    assert merged["walls"] == {"near_wall_pct": 0.5, "atr_timeframe": "15m"}


def test_module_has_no_order_calls_and_no_secrets():
    import inspect
    text = inspect.getsource(mc)
    assert not any(word in text for word in ("place_order", "modify_order", "cancel_order", "access_token", "api_secret"))


def test_t774_an_expired_kite_session_is_named_not_reported_as_insight_down():
    """T-774 (15 Oct 04:55): Insight answered TOKEN_EXPIRED and the plan read 'Insight data service not answering'."""
    def expired(request: httpx.Request) -> httpx.Response:
        if request.url.port == 8005:
            return httpx.Response(404)
        return httpx.Response(403, json={"status": "error", "error_type": "TokenException", "detail": "TOKEN_EXPIRED"})
    body = client(service(expired)).get("/api/ideas/market-context?symbol=NIFTY").json()
    assert body["available"] is False and body["reason"] == "KITE_SESSION_EXPIRED"
    from ideas import premarket_plan
    assert "Kite session has expired" in premarket_plan.CONTEXT_REASONS[body["reason"]]


def test_t836_stale_says_why_and_names_the_failed_refresh():
    """T-836 (16 Oct live): the panel showed a bare STALE in session. Insight answered in 3-9 s while the per-call
    timeout was 3 s, so every refresh failed and the last good answer aged past the limit. STALE now carries its
    reason, including the failed refresh; the configured timeout covers Insight's measured latency."""
    assert mc.load_config()["timeout_seconds"] >= 10
    mode = {"down": False}
    good_handler = insight()

    def handler(request):
        return httpx.Response(503) if mode["down"] else good_handler(request)

    cfg = copy.deepcopy(CFG)
    cfg["cache_seconds"] = 0
    cfg["serve_while_refreshing_seconds"] = 0   # the blocking refetch path (T-966 serve-while-refreshing tested below)
    svc = service(handler, cfg)
    good = client(svc).get("/api/ideas/market-context?symbol=NIFTY").json()
    assert good["available"] is True and (good["stale_reason"] is None) == (good["stale"] is False)
    mode["down"] = True
    cfg["stale_after_seconds"] = -1   # the last good answer is now past the limit
    old = asyncio.run(svc.get("NIFTY"))   # T-3246: the service's wait read (the route serves a held answer at once)
    assert old["cached"] is True and old["stale"] is True
    assert "s old (limit -1 s)" in old["stale_reason"]
    assert "last refresh failed: " in old["stale_reason"] and old["refresh_failed"]
    assert mc.stale_reason(False, "KITE_CLOSED", 5, CFG) == "source KITE_CLOSED is not live"
    assert mc.stale_reason(True, "KITE_LIVE", None, CFG) == "no timestamp"


def test_t966_one_shared_instance_and_serve_while_refreshing():
    """T-966 (17 Oct live: a cold Insight read of NIFTY + BANKNIFTY took 5.85 s; the plan, the NIFTY card, the watch panel
    and /market-context each held their own MarketContext, so a Desk open made four cold NIFTY reads and each waited).
    One shared instance: concurrent reads of a symbol make ONE fetch. Past cache_seconds a good answer younger than
    serve_while_refreshing_seconds is returned at once (age from its own as_of, marked refreshing) while ONE background
    read refreshes it; older than that the read waits again."""
    import asyncio
    import inspect
    from ideas import premarket_plan_router
    assert mc.shared_context() is mc.shared_context()
    for module in (premarket_plan_router,):   # T-3266: the Desk watch and NIFTY card routes went with the old Desk
        assert "shared_context()" in inspect.getsource(module) and "MarketContext()" not in inspect.getsource(module), module.__name__
    assert "service or shared_context()" in inspect.getsource(mc.router)

    seen: list[str] = []
    plain = insight(requests=seen)
    # R11-36: no wall time. The cache ages on the service's own clock (ideas.clock, a ManualClock moved by the test) and
    # Insight answers only when the test opens the gate, so "returned at once" means "returned while Insight is held".
    gate = {"open": None}

    async def handler(request):
        if gate["open"] is not None:
            await gate["open"].wait()
        return plain(request)

    def hold():
        gate["open"] = asyncio.Event()

    def release():
        gate["open"].set()
        gate["open"] = None

    analytics = lambda: sum("/api/market/option-context/" in u for u in seen)   # noqa: E731
    cfg = copy.deepcopy(CFG)
    cfg.update(cache_seconds=0.3, serve_while_refreshing_seconds=1.0)
    clock = clk.ManualClock(datetime.now(timezone.utc))

    async def scenario():
        svc = service(handler, cfg)
        hold()
        reads = asyncio.gather(svc.get("NIFTY"), svc.get("NIFTY"), svc.get("NIFTY"))
        await asyncio.sleep(0)
        release()
        first = await reads
        assert analytics() == 1 and all(f["available"] for f in first), "concurrent reads share one fetch"
        clock.advance(0.35)                            # past cache_seconds, inside the window
        hold()                                         # Insight now answers only when released
        quick = await asyncio.wait_for(asyncio.gather(svc.get("NIFTY"), svc.get("NIFTY")), timeout=10)   # hang guard only
        assert all(q["refreshing"] is True and q["pcr"] == first[0]["pcr"] and isinstance(q["age_seconds"], int) for q in quick), \
            "an expired good answer is returned at once, while the refresh is still held"
        refresh = svc._refreshing["NIFTY"]
        assert not refresh.done()
        release()
        await refresh                                  # the background refresh lands
        assert analytics() == 2, "ONE background refresh for both reads"
        fresh = await svc.get("NIFTY")
        assert "refreshing" not in fresh
        clock.advance(1.1)                             # past the window: the read waits for the fetch
        hold()
        late_read = asyncio.ensure_future(svc.get("NIFTY"))
        for _ in range(5):
            await asyncio.sleep(0)
        assert not late_read.done(), "past the window the read waits for Insight"
        release()
        late = await late_read
        assert "refreshing" not in late and analytics() == 3

    with clk.use(clock):
        asyncio.run(scenario())
