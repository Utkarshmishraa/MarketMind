"""T-3497: market-data's account reads and Kite permission probe now need the service token (also on GET), so the
broker's gateway client (insight_data_client: account, kite_diagnostics; used by holdings, margins, the trade journal,
the shadow check and the Settings probe while MIA_KITE_GATEWAY_READS is on) sends it. Old code sent only the caller tag,
and the reads would now be refused. SIMULATED answers and a SIMULATED token in a temp file."""
from __future__ import annotations

import httpx

from shared.observability import service_token
from src.services import insight_data_client as gw

HOLDINGS = [{"tradingsymbol": "SIMINFY", "quantity": 10}]


class Client:
    def __init__(self):
        self.headers = []

    def get(self, url, headers=None, timeout=None):
        self.headers.append(dict(headers or {}))
        return httpx.Response(200, json={"provider": "KITE", "data": HOLDINGS, "checks": []})


def test_the_gateway_reads_carry_the_service_token(monkeypatch, tmp_path):
    path = tmp_path / "service-token"
    path.write_text("sim-service-token", encoding="utf-8")
    monkeypatch.setenv(service_token.ENV, str(path))
    client = Client()
    assert gw.account("holdings", client) == HOLDINGS
    assert gw.kite_diagnostics(client) == []
    assert len(client.headers) == 2
    for h in client.headers:
        assert h[service_token.HEADER] == "sim-service-token" and h["X-MarketMind-Caller"] == "server"
