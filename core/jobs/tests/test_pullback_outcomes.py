"""After the close: what happened after each pullback read (owner 7 Nov 2026). Old code: no job, so no read could ever have
a record. Mocked ai/ and market-data, fixed dates, SIMULATED bars."""
from __future__ import annotations

import asyncio
import json
from datetime import date

import httpx
import yaml

from jobs import jobs, pullback_outcomes as job


READ = {"read_id": "read-0001", "trigger_at": "2026-11-09T05:00:00+00:00", "facts": {"scoring": {
    "failure_level": 100.0, "direction": 1, "underlying_token": 5, "instrument_token": 77, "price_at_read": 12.0,
    "lot_size": 50, "gains_when_price": "rises"}}}


def bar(day, hm, close):
    return [f"{day}T{hm}:00+05:30", close, close, close, close, 10]


class Services:
    def __init__(self, reads, under, leg, ai_up=True):
        self.reads, self.under, self.leg, self.ai_up, self.saved, self.history = reads, under, leg, ai_up, None, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/pullback/due":
            if not self.ai_up:
                raise httpx.ConnectError("refused")
            return httpx.Response(200, json={"reads": self.reads})
        if path == "/v1/pullback/outcomes":
            self.saved = json.loads(request.content)["outcomes"]
            return httpx.Response(200, json={"saved": len(self.saved)})
        if path.startswith("/api/market/historical/"):
            self.history.append(path)
            token = int(path.split("/")[4])
            return httpx.Response(200, json={"provider": "KITE", "candles": self.under if token == 5 else self.leg})
        return httpx.Response(404)


def run(services, session="2026-11-09", monkeypatch=None):
    return asyncio.run(job.run(date.fromisoformat(session), transport=httpx.MockTransport(services)))


def test_a_read_gets_its_same_day_outcome_and_price_and_stays_due(monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    services = Services([READ], [bar("2026-11-09", "11:00", 101), bar("2026-11-09", "15:25", 99)],
                        [bar("2026-11-09", "15:25", 8)])
    out = run(services)
    assert out == {"status": "OK", "scored": 1, "due": 1}
    saved = services.saved[0]["outcome"]
    assert saved["held_day"] is False and saved["price_day_close"] == 8.0 and saved["price_at_read"] == 12.0
    assert saved["held_next"] is None and saved["complete"] is False


def test_candles_before_the_read_do_not_count(monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    services = Services([READ], [bar("2026-11-09", "09:30", 50), bar("2026-11-09", "15:25", 101)], [])
    run(services)
    assert services.saved[0]["outcome"]["held_day"] is True


def test_each_instrument_is_read_once_per_run(monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    second = {**READ, "read_id": "read-0002"}
    services = Services([READ, second], [bar("2026-11-09", "15:25", 101)], [bar("2026-11-09", "15:25", 8)])
    run(services)
    assert len(services.history) == 2 and len(services.saved) == 2


def test_ai_off_is_not_a_failure_and_writes_nothing(monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    services = Services([READ], [], [], ai_up=False)
    assert run(services) == {"status": "AI_OFF", "scored": 0} and services.saved is None
    monkeypatch.delenv("AIAD_CLIENT_TOKEN")
    monkeypatch.delenv("SCHEDULER_AIAD_TOKEN_FILE", raising=False)
    assert run(services)["status"] == "AI_OFF"


def test_a_read_without_scoring_facts_is_left_out(monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "t")
    services = Services([{**READ, "facts": {}}], [], [])
    assert run(services)["scored"] == 0 and services.saved == []


def test_the_job_is_in_the_after_close_chain_before_the_summary():
    names = [row["name"] for row in yaml.safe_load(jobs.CONFIG_PATH.read_text(encoding="utf-8"))["jobs"]]
    assert names.index("pullback_outcomes") < names.index("chain_summary")
