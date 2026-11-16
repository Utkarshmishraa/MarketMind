"""T-3277 / T-3278 (perf probe 11 Nov 05:05-07:07 IST: risk-day / risk-budget 2.5-3.0 s on every page before the Kite
login): a held margins failure past 10 s made the next reader call Kite under the lock while every other reader queued
behind it. Counting tests: how many readers waited on Kite. Mocked Kite, fixed clock, no network."""
import sys
import threading
from pathlib import Path

import httpx
import pytest

CORE_ROOT = Path(__file__).resolve().parents[2]
if str(CORE_ROOT) not in sys.path:
    sys.path.append(str(CORE_ROOT))

from src.services import broker_positions as bp  # noqa: E402
from src.services import margins_service as ms  # noqa: E402

GOOD = {"status": "success", "data": {"available": {"opening_balance": 1000.0, "live_balance": 900.0,
                                                    "collateral": 0.0}}}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    token = {"value": "token-a"}
    monkeypatch.setattr(bp.kite_auth_service, "_read_env",
                        lambda key: token["value"] if "ACCESS_TOKEN" in key else "key")
    monkeypatch.setattr(bp, "_kite_wait", lambda family: None)
    monkeypatch.setattr(ms, "_stale_seconds", lambda: float("inf"))   # off-market (before the login)
    monkeypatch.setattr(ms, "_off_market", lambda: False)   # the T-3277 retry; off-market no retry: test_t3641
    ms.clear_cache()
    yield token
    ms.clear_cache()


def kite(calls, status=200, gate=None):
    def respond(request):
        calls.append(request.url.path)
        if gate is not None:
            gate.wait(5)
        if status != 200:
            return httpx.Response(status, json={"status": "error", "error_type": "TokenException"})
        return httpx.Response(200, json=GOOD)
    return httpx.Client(transport=httpx.MockTransport(respond))


def test_a_held_failure_past_ten_seconds_never_makes_readers_wait_for_kite(monkeypatch):
    """Old: the reader 10 s after a failure called Kite while it waited (and every other reader queued on the lock)."""
    started, calls, clock = [], [], [0.0]
    monkeypatch.setattr(ms, "_spawn", started.append)
    with pytest.raises(ms.MarginsError):
        ms.margins(kite(calls, status=403), now=lambda: clock[0])
    assert len(calls) == 1
    clock[0] += 30
    for _ in range(5):
        with pytest.raises(ms.MarginsError) as error:
            ms.margins(kite(calls, status=403), now=lambda: clock[0])
        assert error.value.code == "SESSION_INVALID"
    assert len(calls) == 1          # no reader called Kite
    assert len(started) == 1        # ONE background retry, not one per reader


def test_a_slow_kite_never_blocks_a_reader_of_a_held_failure(monkeypatch):
    spawned = []

    def spawn(fn):
        spawned.append(threading.Thread(target=fn, daemon=True))
        spawned[-1].start()
    monkeypatch.setattr(ms, "_spawn", spawn)
    calls, clock, gate = [], [0.0], threading.Event()
    with pytest.raises(ms.MarginsError):
        ms.margins(kite(calls, status=403), now=lambda: clock[0])
    clock[0] += 30
    slow = kite(calls, status=403, gate=gate)
    done = []

    def reader():
        try:
            ms.margins(slow, now=lambda: clock[0])
        except ms.MarginsError:
            done.append(1)
    threads = [threading.Thread(target=reader) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(1)
    answered = len(done)
    gate.set()                      # Kite answers only now
    for t in threads:
        t.join(5)
    assert answered == 4            # every reader answered while Kite still hung
    # gate 14 Nov (eca443db): the background retry is the in-flight Kite read of token-a (broker_positions single
    # flight); left running, the next test's first token-a read joined it as a follower and never reached its own Kite
    for t in spawned:
        t.join(5)
    assert spawned and not any(t.is_alive() for t in spawned)


def test_a_login_drops_the_held_failure_at_once(isolated, monkeypatch):
    started, calls, clock = [], [], [0.0]
    monkeypatch.setattr(ms, "_spawn", started.append)
    with pytest.raises(ms.MarginsError):
        ms.margins(kite(calls, status=403), now=lambda: clock[0])
    isolated["value"] = "token-b"   # the owner logs in: a new access token
    assert ms.margins(kite(calls), now=lambda: clock[0])["opening_balance"] == 1000.0
    assert len(calls) == 2 and started == []
