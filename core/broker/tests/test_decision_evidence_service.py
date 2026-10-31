import json

from src.services import decision_evidence_service as evidence
from src.services.position_intelligence import build_position_intelligence


def test_sector_evidence_uses_only_cached_same_sector_returns(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence, "_CANDLE_DIR", tmp_path)
    target = [{"close": 100 + index} for index in range(21)]
    peer = [{"close": 100 + index * 0.5} for index in range(21)]
    (tmp_path / "candles_PEER_day.json").write_text(json.dumps(peer), encoding="utf-8")

    result = evidence.get_sector_evidence(
        target,
        [
            {"symbol": "PEER", "sector": "Banking"},
            {"symbol": "NIFTY50", "sector": "Benchmark"},
        ],
    )

    assert result["peerCount"] == 1
    assert result["completion"] == 50
    assert result["score"] > 50
    assert result["peerSymbols"] == ["PEER"]


def test_historical_evidence_is_not_presented_as_probability_calibration():
    result = evidence.get_historical_evidence([
        {"backtest": {"totalTrades": 8, "wins": 5}},
        {"backtest": {"totalTrades": 4, "wins": 2}},
    ])

    assert result["closedTrades"] == 12
    assert result["score"] == 58.3
    assert result["completion"] == 70
    assert result["sampleSize"] == 12
    assert result["reliability"]["label"] == "MEDIUM"
    assert result["isProbabilityCalibration"] is False


def test_news_evidence_marks_reviewed_corpus_without_symbol_events(monkeypatch):
    class _Connection:
        def execute(self, sql, _params=()):
            if "COUNT(1)" in sql:
                return type("_Cursor", (), {"fetchone": lambda self: (12,)})()
            return type("_Cursor", (), {"fetchall": lambda self: []})()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(evidence, "connect_db", lambda: _Connection())

    result = evidence.get_news_evidence("TEST")

    assert result["completion"] == 100
    assert result["score"] == 50
    assert result["eventCount"] == 0
    assert result["label"] == "No material news in 7 days"
    assert result["materialEventCount7d"] == 0
    assert result["corporateEvents"]["earnings"] == 0
    assert "12 events reviewed" in result["note"]


def test_position_readiness_promotes_only_supplied_evidence():
    result = build_position_intelligence(
        symbol="TEST",
        summary={"lastClose": 100, "supertrend": "bullish", "atr": 2},
        strategies=[],
        sr_levels=[],
        peers=[],
        candles=[{"close": 80 + index, "volume": 1000} for index in range(25)],
        position={"avgPrice": 90, "quantity": 10, "ltp": 100},
        decision_evidence={
            "market": {"score": 68, "label": "Trending Low", "note": "Measured", "completion": 100},
            "sector": None,
            "news": None,
            "historical": {"score": 60, "label": "60% win rate", "note": "10 trades", "completion": 70},
        },
    )

    coverage = {layer["layer"]: layer for layer in result["evidenceCoverage"]}
    assert coverage["Market context"]["displayStatus"] == "Complete"
    assert coverage["Sector strength"]["displayStatus"] == "Pending data"
    assert coverage["News"]["displayStatus"] == "Unavailable"
    assert coverage["Historical validation"]["displayStatus"] == "Partial"
    assert result["scenarioCalibration"]["status"] == "not_calibrated"
