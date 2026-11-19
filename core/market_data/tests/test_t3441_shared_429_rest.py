"""T-3441 (12 Nov 2026 09:15 open, HTTP 429): the rest after a 429 is the KEY's, shared by every process.

Old code: market-data kept the rest in its own memory (``KiteClient._cool_until``) and the server (broker_positions)
only counted the 429, so the server, the jobs and a second market-data worker kept spending the resting key. Now a 429
pushes that key's family slot file (kite_limiter ``<family>.next``) to max(next, now + rest): every process's next
grant on that key waits it out, and market-data refuses a read on a key another process saw rest. A read never moves to
the other key (committee review 13 Nov 2026). Fixed clocks, slot files in the test's own folder; no network, no Kite."""
from __future__ import annotations

import asyncio
import time

import pytest

import kite_limiter
from market_data import kite as kite_mod
from market_data.kite import KiteClient, KiteError
from shared.contracts import kite_session
from shared.contracts.kite_session import KiteAccount

CLOCK = 1_000_000.0
ROLES = (KiteAccount("primary", "Owner", "tracked"), KiteAccount("second", "Mother", "book"))


class Reply:
    def __init__(self, status: int, headers: dict | None = None):
        self.status_code, self.headers = status, headers or {}


def test_a_429_pushes_the_keys_slot_forward_and_never_back():
    rest = kite_limiter.rest_after_429("historical", Reply(429, {"Retry-After": "7"}), now=lambda: CLOCK)
    slot = kite_limiter._state_file("historical")
    assert rest == 7.0 and float(slot.read_text()) == CLOCK + 7.0
    # no Retry-After: the default rest; an earlier end never pulls a longer rest back
    assert kite_limiter.rest_after_429("historical", Reply(429), now=lambda: CLOCK) == kite_limiter.RATE_LIMIT_COOL_S
    assert float(slot.read_text()) == CLOCK + 7.0
    # a huge Retry-After is capped
    assert kite_limiter.rest_after_429("quote", Reply(429, {"Retry-After": "900"}), now=lambda: CLOCK) == 60.0
    assert kite_limiter.rest_left("quote", now=lambda: CLOCK + 10) == 50.0


def test_the_rest_is_per_key_and_per_family():
    kite_limiter.rest_after_429("quote", Reply(429, {"Retry-After": "20"}), account="second", now=lambda: CLOCK)
    assert kite_limiter._state_file("quote", "second").name == "second.quote.next"
    assert kite_limiter.rest_left("quote", "second", now=lambda: CLOCK) == 20.0
    assert kite_limiter.rest_left("quote", now=lambda: CLOCK) == 0.0            # the other key is not resting
    assert kite_limiter.rest_left("historical", "second", now=lambda: CLOCK) == 0.0


def test_another_process_waits_the_rest_out_on_that_key():
    """What every process does next on the key: its grant (acquire_sync, the server's and jobs' path) comes only after
    the rest. Old code: granted at once."""
    kite_limiter.rest_after_429("other", Reply(429, {"Retry-After": "5"}), now=lambda: CLOCK)
    clock, slept = [CLOCK + 1.0], []

    def sleep(seconds):
        slept.append(seconds)
        clock[0] += seconds
    granted = kite_limiter.acquire_sync("other", now=lambda: clock[0], sleep=sleep)
    assert granted == CLOCK + 5.0 and slept == [4.0]


@pytest.fixture
def two_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(kite_session, "ACCOUNTS", ROLES)
    held = {"primary": ("keyO", "tokO"), "second": ("keyM", "tokM")}
    monkeypatch.setattr(kite_mod, "read_session_credentials", lambda account=None: held.get(account or "primary",
                                                                                            (None, None)))

    async def acquire(family, account=None):
        return None
    monkeypatch.setattr(kite_limiter, "acquire", acquire)
    return tmp_path


class Kite:
    def __init__(self):
        self.seen = []

    async def get(self, url, params=None, headers=None):
        self.seen.append(headers["Authorization"].rsplit(":", 1)[1])
        return Reply(200)


def test_market_data_refuses_a_read_on_a_key_another_process_saw_rest(two_keys):
    """The server got the 429 (rest 30 s on the book's key): market-data's next read on that key is answered
    RATE_LIMITED at once, with no Kite call and never on the other key. Old code: market-data knew only its own 429s."""
    kite_limiter.rest_after_429("quote", Reply(429, {"Retry-After": "30"}), account="second")
    kite = Kite()
    client = KiteClient(two_keys, client=kite)
    client.read_spread = {**client.read_spread, "enabled": False}   # T-3857 (19 Nov 2026): the spread puts the read on
    with pytest.raises(KiteError) as refused:                       # the free key (test_t3857); off = the fixed routing
        asyncio.run(client._get("/quote"))
    assert refused.value.status == "RATE_LIMITED" and 25 < refused.value.retry_after <= 30
    assert kite.seen == []


def test_market_datas_own_429_rests_the_key_for_every_process(two_keys):
    class Busy(Kite):
        async def get(self, url, params=None, headers=None):
            self.seen.append(headers["Authorization"].rsplit(":", 1)[1])
            return Reply(429, {"Retry-After": "12"})
    client = KiteClient(two_keys, client=Busy())
    client.read_spread = {**client.read_spread, "enabled": False}   # T-3857: with the spread on, the read is retried once
    before = time.time()                                            # on the other key, which then rests too
    with pytest.raises(KiteError) as limited:
        asyncio.run(client._get("/quote"))
    after = time.time()
    assert limited.value.status == "RATE_LIMITED" and limited.value.retry_after == 12.0
    nxt = float(kite_limiter._state_file("quote", "second").read_text())
    assert before + 12.0 <= nxt <= after + 12.0
    assert kite_limiter.rest_left("quote") == 0.0                              # the primary key keeps its budget
