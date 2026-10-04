from src.services import holding_analysis_service as holding


def test_backtest_exposes_extended_validation_metrics():
    signals = [
        {"date": "2026-01-01", "signal": "BUY", "price": 100.0},
        {"date": "2026-01-10", "signal": "SELL", "price": 110.0},
        {"date": "2026-01-15", "signal": "BUY", "price": 120.0},
        {"date": "2026-01-25", "signal": "SELL", "price": 114.0},
        {"date": "2026-01-28", "signal": "BUY", "price": 118.0},
    ]

    result = holding._backtest(signals, last_close=121.0)

    assert result["totalTrades"] == 2
    assert result["wins"] == 1
    assert result["losses"] == 1
    assert result["totalReturnPct"] == 5.0
    assert result["profitFactor"] == 1.67
    assert result["avgWinnerPct"] == 10.0
    assert result["avgLoserPct"] == -5.0
    assert result["expectancyPct"] == 2.5
    assert result["maxDrawdownPct"] >= 0.0
    assert result["sharpe"] is not None
    assert result["openTradePnlPct"] == 2.54
