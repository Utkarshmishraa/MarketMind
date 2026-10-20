import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from signal_engine import config as C
from signal_engine.gateway import Gateway, signal_to_payload
from signal_engine.types import Bar, Condition, Signal

IST = timezone(timedelta(hours=5, minutes=30))
OPEN = datetime(2026, 10, 6, 10, 20, tzinfo=IST)


def make_signal(**over):
    bar = Bar("NIFTY_50", "5m", OPEN, 24512.4, 24561.0, 24508.8, 24557.3, 1820400, "TICKS", 120)
    fields = dict(signal_id="9f3c1a77b2d04e11", symbol="NIFTY_50", token=256265, side="CE", session="2026-10-06",
                  trigger_bar=bar, trigger_close=24557.3, invalidation=24488.1, pdc=24471.0,
                  conditions=(Condition("macro_ema200_15m", "5m close above 15m EMA200", True, 24557.3, 24390.2),
                              Condition("volume", "volume unknown", None, None, None)),
                  config_hash="c41d0000c41d0000", data_quality={"gap_open": False, "warm": True})
    fields.update(over)
    return Signal(**fields)


class MemStore:
    def __init__(self):
        self.rows = []

    def save_signal(self, sig, delivery, response):
        self.rows.append((sig.signal_id, delivery, response))
        return True


def cfg(mode="observe", url=None, retries=2):
    c = C.load_config()
    raw = c.as_dict()
    raw["gateway"]["mode"] = mode
    raw["gateway"]["retries"] = retries
    if url:
        raw["gateway"]["url"] = url
    return C.parse_config(raw)


def run(coro):
    return asyncio.run(coro)


def gateway_with(handler, config, now=OPEN + timedelta(minutes=5, seconds=10), store=None):
    sleeps = []

    async def sleep(s):
        sleeps.append(s)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Gateway(config, client=client, store=store, clock=lambda: now, sleep=sleep), sleeps


def test_payload_matches_the_contract():
    p = signal_to_payload(make_signal(), cfg("submit"))
    assert p["schema_version"] == 1 and p["source"] == "SIGNAL_ENGINE" and p["mode"] == "LIVE"
    assert p["family"] == "INTRADAY_44EMA_PULLBACK" and p["family_status"] == "UNPROVEN" and p["calibrated"] is False
    assert p["gateway_mode"] == "submit" and p["underlying_label"] == "NIFTY 50"
    assert p["trigger_bar"]["ts_open"] == "2026-10-06T10:20:00+05:30"
    assert p["conditions"][1] == {"id": "volume", "ok": None, "value": None, "threshold": None, "label": "volume unknown"}
    json.dumps(p, allow_nan=False)


def test_non_finite_values_never_reach_the_wire():
    p = signal_to_payload(make_signal(pdc=float("nan")), cfg())
    assert p["pdc"] is None
    json.dumps(p, allow_nan=False)


@pytest.mark.parametrize("status,delivery", [("observed", "OBSERVED"), ("accepted", "ACCEPTED"),
                                              ("duplicate", "DUPLICATE"), ("blocked", "BLOCKED")])
def test_maps_orchestrator_answers_and_stores_once(status, delivery):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"status": status, "idea_id": "abc", "reason": "r"})

    store = MemStore()
    gw, _ = gateway_with(handler, cfg("submit"), store=store)
    out = run(gw.deliver(make_signal()))
    assert out["delivery"] == delivery and out["attempts"] == 1
    assert len(seen) == 1 and seen[0]["gateway_mode"] == "submit"
    assert store.rows == [("9f3c1a77b2d04e11", delivery, out["response"])]


def test_observe_mode_still_delivers_flagged_observe():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["gateway_mode"])
        return httpx.Response(200, json={"status": "observed"})

    gw, _ = gateway_with(handler, cfg("observe"))
    assert run(gw.deliver(make_signal()))["delivery"] == "OBSERVED" and seen == ["observe"]


def test_retries_5xx_and_network_errors_then_fails_without_raising():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("down")
        return httpx.Response(503)

    store = MemStore()
    gw, sleeps = gateway_with(handler, cfg(retries=2), store=store)
    out = run(gw.deliver(make_signal()))
    assert out["delivery"] == "FAILED" and out["attempts"] == 3 and len(calls) == 3 and sleeps == [2.0, 2.0]
    assert store.rows[0][1] == "FAILED"


def test_recovers_on_a_later_attempt():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(500) if len(calls) < 3 else httpx.Response(200, json={"status": "accepted", "idea_id": "i"})

    gw, _ = gateway_with(handler, cfg("submit", retries=3))
    assert run(gw.deliver(make_signal()))["delivery"] == "ACCEPTED" and len(calls) == 3


def test_client_errors_are_not_retried():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(422, json={"status": "refused", "reason": "bad"})

    gw, _ = gateway_with(handler, cfg(retries=3))
    out = run(gw.deliver(make_signal()))
    assert out["delivery"] == "REFUSED" and len(calls) == 1


def test_stale_signal_is_never_sent():
    calls = []
    gw, _ = gateway_with(lambda r: calls.append(1) or httpx.Response(200, json={"status": "accepted"}), cfg("submit"),
                         now=OPEN + timedelta(minutes=12), store=MemStore())
    out = run(gw.deliver(make_signal()))
    assert out["delivery"] == "STALE" and calls == []


def test_stops_retrying_when_the_signal_goes_stale():
    clock = {"now": OPEN + timedelta(minutes=9)}
    calls = []

    def handler(request):
        calls.append(1)
        clock["now"] += timedelta(minutes=3)
        return httpx.Response(503)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def sleep(_):
        return None

    gw = Gateway(cfg(retries=5), client=client, clock=lambda: clock["now"], sleep=sleep)
    out = run(gw.deliver(make_signal()))
    assert out["delivery"] == "STALE" and len(calls) == 1


def test_non_loopback_url_is_refused_without_a_request():
    calls = []
    c = cfg("submit", url="http://example.com/api/orchestrator/signals")
    gw, _ = gateway_with(lambda r: calls.append(1) or httpx.Response(200), c)
    assert run(gw.deliver(make_signal()))["delivery"] == "REFUSED" and calls == []


def test_compose_orchestrator_url_is_allowed():
    calls = []
    c = cfg("observe", url="http://orchestrator:8001/api/orchestrator/signals/intraday")
    gw, _ = gateway_with(lambda r: calls.append(r.url.host) or httpx.Response(200, json={"status": "observed"}), c)
    result = run(gw.deliver(make_signal()))
    assert result["delivery"] == "OBSERVED" and calls == ["orchestrator"]


def test_default_gateway_url_uses_compose_orchestrator_service():
    assert C.load_config().gateway.url.startswith("http://orchestrator:8001/")


@pytest.mark.parametrize("host", ["orchestrator.example.com", "orchestrator.evil", "not-orchestrator"])
def test_gateway_host_allowlist_does_not_accept_lookalikes(host):
    calls = []
    c = cfg("observe", url=f"http://{host}:8001/api/orchestrator/signals/intraday")
    gw, _ = gateway_with(lambda r: calls.append(r.url.host) or httpx.Response(200), c)
    assert run(gw.deliver(make_signal()))["delivery"] == "REFUSED" and calls == []


def test_store_failure_does_not_raise():
    class Broken:
        def save_signal(self, *a):
            raise RuntimeError("disk full")

    gw, _ = gateway_with(lambda r: httpx.Response(200, json={"status": "observed"}), cfg(), store=Broken())
    assert run(gw.deliver(make_signal()))["delivery"] == "OBSERVED"
    assert gw.stats["last_error"].startswith("store")


def test_package_has_no_order_or_notifier_code():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    for path in root.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for word in ("place_order", "modify_order", "cancel_order", "api.telegram", "/api/telegram", "import orchestrator",
                     "from orchestrator", "import athena", "import insight_data", "import replay_lab"):
            assert word not in text.lower(), (path.name, word)


def test_research_family_is_always_observe_and_labelled_research():
    """strategy_lab S01-S03 (master prompt 6.4/9): never submitted, whatever gateway.mode says."""
    from dataclasses import replace
    p = signal_to_payload(replace(make_signal(), family="S01_ORB"), cfg("submit"))
    assert p["family"] == "S01_ORB" and p["family_status"] == "RESEARCH" and p["gateway_mode"] == "observe"
