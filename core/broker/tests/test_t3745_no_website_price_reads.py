"""T-3745 guard: the broker asks no NSE / BSE website API, Stooq or Yahoo for a price or a candle; yfinance is imported
only by the company-fundamentals read of the holding analysis (Kite serves no fundamentals). Fails on the code before
18 Nov 2026 (data_fetcher's NSE / BSE / Stooq / Yahoo fetchers and Yahoo search, analyze_ticker's and the
recommendation sheet's yfinance reads)."""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_no_website_price_api_and_yfinance_only_for_fundamentals():
    retired = ("nseindia.com/api/", "nseindia.com/get-quotes", "api.bseindia.com", "stooq.com", "yf.Search",
               "yfinance.Search")
    offenders, yf_importers = [], []
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        offenders += [f"{path.relative_to(SRC)}: {needle}" for needle in retired if needle in text]
        if "yfinance" in _imports(path):
            yf_importers.append(str(path.relative_to(SRC)).replace("\\", "/"))
    assert offenders == []
    assert yf_importers == ["services/holding_analysis_service.py"]
