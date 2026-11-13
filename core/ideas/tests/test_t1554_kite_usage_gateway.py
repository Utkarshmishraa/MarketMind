"""T-1554: with MIA_KITE_GATEWAY_READS on, the System Kite-use card reads the shared limiter's usage from market-data's
/health (the gateway owns the limiter) instead of loading kite_limiter in the Orchestrator; off (the default) it reads
the limiter as before. SIMULATED answers only."""
from __future__ import annotations

import httpx

import kite_limiter
from shared.contracts import gateway_reads
from ideas import operations

USAGE = {"status": "OK", "families": {"quote": {"used": 3}}}


def test_switched_on_the_usage_comes_from_market_data_health(monkeypatch):
    monkeypatch.setenv(gateway_reads.SWITCH, "1")
    monkeypatch.setattr(kite_limiter, "usage", lambda: (_ for _ in ()).throw(AssertionError("limiter loaded here")))
    asked = []

    def get(url, timeout=None):
        asked.append(url)
        return httpx.Response(200, json={"kite_limiter_usage": USAGE})
    monkeypatch.setattr(operations.httpx, "get", get)
    assert operations._kite_usage("http://market-data:8004/") == USAGE
    assert asked == ["http://market-data:8004/health"]


def test_switched_on_an_unreachable_gateway_says_why(monkeypatch):
    monkeypatch.setenv(gateway_reads.SWITCH, "1")

    def down(url, timeout=None):
        raise httpx.ConnectError("SIMULATED")
    monkeypatch.setattr(operations.httpx, "get", down)
    assert operations._kite_usage("http://market-data:8004") == {"status": "UNREADABLE", "reason": "ConnectError",
                                                                 "families": {}}


def test_switched_off_the_limiter_is_read_here(monkeypatch):
    monkeypatch.delenv(gateway_reads.SWITCH, raising=False)
    # T-3408: the limiter's use of every account key (usage_by_key), still read here without a gateway call
    monkeypatch.setattr(kite_limiter, "usage_by_key", lambda: USAGE)
    monkeypatch.setattr(operations.httpx, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("gateway read")))
    assert operations._kite_usage("http://market-data:8004") == USAGE
