"""T-2391: /broker/kite/gtts (0.68 s in session) and the other server Kite REST reads built a new httpx.Client per read:
a CA-bundle load (~35 ms of CPU holding the GIL in the route thread pool) and a new TLS connection to Kite each time.
SIMULATED Kite answers and fake credentials only; no network, no orders."""
from __future__ import annotations

import httpx

from src.services import broker_positions as bp


def test_kite_reads_share_one_client(monkeypatch):
    """Old code: every gtts() / orders() read constructed (and closed) its own httpx.Client."""
    made = []
    real = httpx.Client

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/gtt/triggers":
            return httpx.Response(200, json={"status": "success", "data": []})
        return httpx.Response(200, json={"status": "success", "data": []})

    def factory(**kw):
        made.append(kw)
        return real(transport=httpx.MockTransport(handler), **kw)
    monkeypatch.setattr(bp.httpx, "Client", factory)
    monkeypatch.setattr(bp, "_kite_client", None)
    monkeypatch.setattr(bp, "_headers", lambda: {"Authorization": "token SIMULATED:SIMULATED", "X-Kite-Version": "3"})
    monkeypatch.setattr(bp, "_kite_wait", lambda family: None)
    for _ in range(3):
        assert bp.gtts()["status"] == "AVAILABLE"
        assert bp.orders()["status"] == "AVAILABLE"
    assert len(made) == 1, f"{len(made)} clients built for 6 Kite reads"
    assert bp.kite_client() is bp.kite_client() and not bp.kite_client().is_closed
