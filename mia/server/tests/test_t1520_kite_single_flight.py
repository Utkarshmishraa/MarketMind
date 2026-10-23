"""T-1520: the server's identical Kite reads in flight at the same time share ONE Kite call; nothing is cached after
it ends (positions drive stop alerts). SIMULATED Kite only (a fake client, no network). Old code: one Kite call per
concurrent read, and holdings sync went to Kite with no shared rate budget."""
from __future__ import annotations

import threading
import time

import httpx

from src.services import broker_positions as bp


def _until(condition, seconds=5.0):
    """Wait for another thread to reach a state (bounded; fails the test instead of hanging)."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out waiting for the reader threads"
        threading.Event().wait(0.005)


class GatedClient:
    def __init__(self):
        self.calls = 0
        self.gate = threading.Event()
        self.entered = threading.Event()
        self.lock = threading.Lock()

    def get(self, url, headers=None):
        with self.lock:
            self.calls += 1
        self.entered.set()
        self.gate.wait(5)
        return httpx.Response(200, json={"status": "success", "data": {"net": [], "day": []}},
                              request=httpx.Request("GET", url))


def test_concurrent_identical_reads_make_one_kite_call_and_later_reads_ask_again(monkeypatch):
    waited: list[str] = []
    monkeypatch.setattr(bp, "_kite_wait", waited.append)
    headers = {"Authorization": "token SIMULATED:SIMULATED", "X-Kite-Version": "3"}
    client = GatedClient()
    before = bp.read_stats()
    results: list[dict] = []
    first = threading.Thread(target=lambda: results.append(bp._get_json(client, "/portfolio/positions", headers)))
    first.start()
    assert client.entered.wait(5)
    followers = [threading.Thread(target=lambda: results.append(bp._get_json(client, "/portfolio/positions", headers)))
                 for _ in range(3)]
    for t in followers:
        t.start()
    _until(lambda: bp.read_stats()["merged"] - before["merged"] >= 3)   # the followers are parked on the shared call
    client.gate.set()
    for t in [first, *followers]:
        t.join(5)
    assert client.calls == 1 and len(results) == 4 and all(r == {"net": [], "day": []} for r in results)
    assert waited == ["other"]                                   # one slot of the shared budget, its endpoint class
    bp._get_json(client, "/portfolio/positions", headers)        # after the shared call ended: a fresh Kite read
    assert client.calls == 2
    stats = bp.read_stats()
    assert stats["kite_calls"] - before["kite_calls"] == 2 and stats["in_flight"] == 0


def test_a_failed_shared_read_fails_every_waiter_with_its_own_error(monkeypatch):
    monkeypatch.setattr(bp, "_kite_wait", lambda _family: None)

    class Expired(GatedClient):
        def get(self, url, headers=None):
            super().get(url, headers)
            return httpx.Response(403, json={}, request=httpx.Request("GET", url))
    client = Expired()
    errors: list[Exception] = []

    def read():
        try:
            bp._get_json(client, "/portfolio/positions", {"Authorization": "token X:Y"})
        except Exception as exc:
            errors.append(exc)
    before = bp.read_stats()["merged"]
    threads = [threading.Thread(target=read) for _ in range(2)]
    threads[0].start()
    assert client.entered.wait(5)
    threads[1].start()
    _until(lambda: bp.read_stats()["merged"] > before)
    client.gate.set()
    for t in threads:
        t.join(5)
    assert client.calls == 1 and len(errors) == 2 and all(isinstance(e, bp.KiteSessionInvalid) for e in errors)
    assert errors[0] is not errors[1]


def test_holdings_sync_reads_through_the_shared_reader(monkeypatch):
    from src.services import holdings_sync_service as svc
    seen: list[str] = []
    monkeypatch.setattr(bp, "_headers", lambda: {"Authorization": "token X:Y"})
    monkeypatch.setattr(bp, "_get_json", lambda _client, path, _headers: seen.append(path) or [{"tradingsymbol": "A"}])
    assert svc._try_kite_api_direct() == ([{"tradingsymbol": "A"}], "kite_api")
    assert seen == ["/portfolio/holdings"]
