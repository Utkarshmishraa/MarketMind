"""T-3441: a Kite 429 the server's own reads get (broker_positions._get_once) rests that key in its shared slot file, so
market-data and every other process stop spending it. Old code: the server only counted the 429 (T-3408) and every
process kept sending on the resting key. Fake transport, slot files in the test's own folder; no network, no Kite."""
from __future__ import annotations

import time

import httpx
import pytest

import kite_limiter
from src.services import broker_positions as bp


class Client:
    def __init__(self, response: httpx.Response):
        self.response, self.calls = response, 0

    def get(self, url, headers=None):
        self.calls += 1
        return self.response


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(bp, "_kite_wait", lambda family, account=None: None)


def test_a_429_on_a_server_read_rests_the_primary_key_for_every_process():
    before = time.time()
    with pytest.raises(bp.KiteUnavailable):
        bp._get_once(Client(httpx.Response(429, headers={"Retry-After": "9"})), "/portfolio/positions", {})
    after = time.time()
    nxt = float(kite_limiter._state_file("other").read_text())
    assert before + 9.0 <= nxt <= after + 9.0
    assert kite_limiter.events_last_hour()["http_429"] == 1                    # still counted on the key (T-3408)


def test_a_429_on_the_second_accounts_read_rests_only_that_key():
    before = time.time()
    with pytest.raises(bp.KiteUnavailable):
        bp._get_once(Client(httpx.Response(429)), "/user/margins", {}, account="second")
    nxt = float(kite_limiter._state_file("other", "second").read_text())
    assert nxt >= before + kite_limiter.RATE_LIMIT_COOL_S
    assert kite_limiter.rest_left("other") == 0.0


def test_other_answers_leave_the_key_alone():
    with pytest.raises(bp.KiteUnavailable):
        bp._get_once(Client(httpx.Response(500)), "/portfolio/positions", {})
    assert not kite_limiter._state_file("other").exists()
