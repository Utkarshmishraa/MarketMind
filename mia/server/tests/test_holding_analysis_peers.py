from src.services import holding_analysis_service as holding


def test_dynamic_peers_uses_industry_benchmarks_only(monkeypatch):
    monkeypatch.setattr(
        holding,
        "_SECTOR_BENCHMARKS",
        lambda: {
            "CONSUMER SERVICES": [
                {"symbol": "ZOMATO", "name": "Zomato", "sector": "CONSUMER SERVICES"},
                {"symbol": "ETERNAL", "name": "Eternal", "sector": "CONSUMER SERVICES"},
                {"symbol": "NYKAA", "name": "Nykaa", "sector": "CONSUMER SERVICES"},
            ]
        },
    )

    peers = holding._dynamic_peers(
        "URBAN",
        {
            "industry": "CONSUMER SERVICES",
            "sector": "CONSUMER SERVICES",
        },
    )

    assert peers[0]["symbol"] == "ZOMATO"
    assert all(peer["symbol"] != "URBAN" for peer in peers)
    assert "NIFTY50" in {peer["symbol"] for peer in peers}


def test_dynamic_peers_falls_back_without_industry(monkeypatch):
    monkeypatch.setattr(holding, "_SECTOR_BENCHMARKS", lambda: {})

    peers = holding._dynamic_peers("URBAN", fundamentals={})

    assert peers == holding._DEFAULT_PEERS
