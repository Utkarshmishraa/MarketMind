import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.services import backtest_service  # noqa: E402
from src.services import ticker_intelligence_service as tis  # noqa: E402
from src.services import wealth_db  # noqa: E402


def _sample_candles(days: int = 90, start: date | None = None) -> list[dict]:
    start = start or date(2025, 1, 1)
    candles = []
    for i in range(days):
        close = 100 + i
        candles.append(
            {
                "date": (start + timedelta(days=i)).isoformat(),
                "open": close - 1,
                "high": close + 1,
                "low": close - 2,
                "close": close,
                "volume": 1000 + i * 10,
            }
        )
    return candles


def _sample_df(days: int = 90) -> "pd.DataFrame":
    return pd.DataFrame(_sample_candles(days=days)).rename(
        columns={"date": "Date", "open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"}
    )


def test_fetch_ohlcv_uses_cached_candles(monkeypatch):
    from src.services import data_fetcher

    monkeypatch.setattr(data_fetcher, "fetch_candles", lambda _symbol: _sample_candles(days=40))

    df = backtest_service._fetch_ohlcv("RELIANCE", "2025-01-01", "2025-02-28")

    assert df is not None
    assert len(df) == 40
    assert round(float(df["Close"].iloc[-1]), 2) == 139.0


def test_run_backtest_reports_calibration_metrics(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    wealth_db._migrated = False

    monkeypatch.setattr(backtest_service, "_fetch_ohlcv", lambda *_args, **_kwargs: _sample_df(days=90))

    def fake_signal(_df, _ind, i, params=None):
        if i == 60:
            return ("BREAKOUT", 0.79)
        if i == 66:
            return ("SELL", 0.84)
        return ("WATCH", 0.35)

    monkeypatch.setattr(backtest_service, "_signal_on_bar", fake_signal)
    monkeypatch.setattr(
        tis,
        "_evaluate_alert_gate",
        lambda signal, confidence, tech, prev_signal, params=None: {
            "gateStatus": "downgraded" if signal == "BREAKOUT" else ("passed" if signal == "SELL" else "skipped"),
            "reasonText": "volume_below_threshold" if signal == "BREAKOUT" else "",
        },
    )

    result = backtest_service.run_backtest(
        "RELIANCE",
        "2025-01-01",
        "2025-04-30",
        {"horizon_days": 5, "strategy_name": "composite"},
    )

    assert result is not None
    assert result["metrics"]["signal_samples"] >= 1
    assert result["metrics"]["actionable_signals"] >= 1
    assert "positive_outcome_rate" in result["metrics"]
    assert result["trades"][0]["gate_status"] == "downgraded"
    assert result["signal_samples"][0]["gate_status"] == "downgraded"
