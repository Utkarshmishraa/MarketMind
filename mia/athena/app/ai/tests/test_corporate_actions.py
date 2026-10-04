import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.services import data_fetcher  # noqa: E402
from src.services.market_data.corporate_actions import (  # noqa: E402
    CorporateAction,
    extract_corporate_actions,
)


def _history(*, action: bool) -> pd.DataFrame:
    index = pd.to_datetime(["2026-07-30", "2026-07-31"])
    return pd.DataFrame(
        {
            "Open": [99.0, 50.0],
            "High": [101.0, 52.0],
            "Low": [98.0, 49.0],
            "Close": [100.0, 51.0],
            "Volume": [1000, 2100],
            "Dividends": [0.0, 1.5 if action else 0.0],
            "Stock Splits": [0.0, 2.0 if action else 0.0],
        },
        index=index,
    )


def test_extract_corporate_actions_normalizes_dividends_and_splits():
    assert extract_corporate_actions(_history(action=True)) == (
        CorporateAction(date(2026, 7, 31), "dividend", 1.5),
        CorporateAction(date(2026, 7, 31), "split", 2.0),
    )


def test_extract_corporate_actions_rejects_invalid_values():
    history = _history(action=False)
    history.loc[history.index[-1], "Stock Splits"] = -2.0

    with pytest.raises(ValueError, match="Invalid split value"):
        extract_corporate_actions(history)


def test_yahoo_incremental_action_triggers_full_rebase(monkeypatch):
    calls: list[str] = []
    incremental_start = date.today() - timedelta(days=5)

    class _Ticker:
        def history(self, **kwargs):
            calls.append(kwargs["start"])
            return _history(action=len(calls) == 1)

    class _YF:
        @staticmethod
        def Ticker(_symbol):
            return _Ticker()

    monkeypatch.setitem(sys.modules, "yfinance", _YF())
    candles = data_fetcher._fetch_yahoo(
        "RELIANCE",
        start=incremental_start,
        end=date.today(),
    )

    assert calls == [
        incremental_start.isoformat(),
        (date.today() - timedelta(days=data_fetcher._FETCH_PERIOD_DAYS)).isoformat(),
    ]
    assert len(candles) == 2


def test_yahoo_incremental_without_action_does_not_refetch(monkeypatch):
    calls: list[str] = []
    incremental_start = date.today() - timedelta(days=5)

    class _Ticker:
        def history(self, **kwargs):
            calls.append(kwargs["start"])
            return _history(action=False)

    class _YF:
        @staticmethod
        def Ticker(_symbol):
            return _Ticker()

    monkeypatch.setitem(sys.modules, "yfinance", _YF())
    candles = data_fetcher._fetch_yahoo(
        "RELIANCE",
        start=incremental_start,
        end=date.today(),
    )

    assert calls == [incremental_start.isoformat()]
    assert len(candles) == 2
