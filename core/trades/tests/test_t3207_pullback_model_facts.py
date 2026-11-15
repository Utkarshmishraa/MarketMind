"""T-3207: the trades side of the numeric model beside the pullback read. Old code: no model facts sent, no model numbers kept.
SIMULATED bars and positions on a real repository with mocked services; nothing here reaches an order, a gate or a size."""
from __future__ import annotations

import json
from datetime import timedelta

import httpx

from shared.contracts import pullback_features as pf
from trades import pullback_read as pr
from trades.tests.test_pullback_read import CFG, MON, S, Services, ce, hold, hit_of, near_leg, rows_of, serve, watch  # noqa: F401
from trades.tests.test_pullback_read import run as run_pass

MODEL_READ = {"label": "MODEL", "provider": "numeric model", "held_day": {"probability": 0.41, "range": [0.41, 0.42], "base_rate": 0.29}}


class WithDays(Services):
    """The same services, with 120 recorded day candles for every name, and ai/ answering the model's numbers."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/market/recorded":
            t0 = MON - timedelta(days=200)
            days = [[(t0 + timedelta(days=k)).isoformat(), 900 + k, 905 + k, 895 + k, 902 + k, 1000] for k in range(190)]
            return httpx.Response(200, json={"bars": {"day": days}})
        got = super().__call__(request)
        if request.url.path == "/v1/pullback/reads" and request.method == "POST" and self.ai == "up":
            return httpx.Response(202, json={**json.loads(got.content), "model_read": MODEL_READ, "model_record_line": "Model record: no record yet"})
        return got


def run_with(watch, cfg):
    import asyncio
    from datetime import timezone
    return asyncio.run(watch.pass_once(MON.astimezone(timezone.utc), cfg))


def test_a_stock_read_sends_the_numbers_the_model_reads(watch):  # noqa: F811
    services = serve(watch, WithDays())
    hold(watch, near_leg(services))
    assert run_with(watch, CFG) == 1
    numbers = services.posted[0]["context"]["model_facts"]
    assert numbers["lane"] == "stock" and numbers["features"] == list(pf.FEATURES) and len(numbers["values"]) == len(pf.FEATURES)
    values = dict(zip(numbers["features"], numbers["values"]))
    assert values["minutes_left"] is not None and values["daily_gap"] is not None and values["nifty_same"] in (0.0, 1.0)
    assert values["is_short"] == 0.0


def test_the_model_numbers_show_at_once_before_the_ai_words(watch):  # noqa: F811
    services = serve(watch, WithDays())
    hold(watch, near_leg(services))
    run_with(watch, CFG)
    row = rows_of(watch)[0]
    assert row["state"] == "PENDING" and json.loads(row["ai"])["model_read"] == MODEL_READ
    with watch.tracker.repo.connect() as conn:
        panel = pr.panel(conn, "p1", CFG)
    assert panel["reads"][0]["model_read"] == MODEL_READ


def test_switched_off_no_numbers_are_sent(watch):  # noqa: F811
    services = serve(watch, WithDays())
    hold(watch, near_leg(services))
    run_with(watch, {**CFG, "model_probability": False})
    assert "model_facts" not in services.posted[0]["context"]


def test_no_day_candles_means_no_number_and_the_read_goes_on(watch):  # noqa: F811
    services = serve(watch, Services())
    hold(watch, near_leg(services))
    assert run_pass(watch) == 1
    assert "model_facts" not in services.posted[0]["context"]


def test_an_index_gets_no_number():
    candles, hit = hit_of()
    frames = {"5m": candles, "15m": candles}
    got = pr.model_facts(ce(underlying="NIFTY"), "5m", hit, frames, [], [], frames, [], MON, 120)
    assert got is None


def test_the_answer_keeps_the_model_numbers_when_the_ai_words_arrive(watch):  # noqa: F811
    services = serve(watch, WithDays())
    hold(watch, near_leg(services))
    run_with(watch, CFG)
    read_id = rows_of(watch)[0]["read_id"]
    services.reads = [{"read_id": read_id, "state": "READY", "read": "HOLDING", "confidence": "low", "why": [], "provider": "local",
                       "trigger_at": MON.isoformat(), "model_read": MODEL_READ, "model_record_line": "Model record: no record yet"}]
    run_with(watch, CFG)
    ai = json.loads(rows_of(watch)[0]["ai"])
    assert ai["ai_read"] == "HOLDING" and ai["model_read"] == MODEL_READ and ai["model_record_line"].startswith("Model record")
