"""T-3745 / T-4085 guard: the broker asks no NSE / BSE website API, Stooq or Yahoo for a price, a candle or a company
figure, and imports yfinance nowhere (company figures come from the research store). Fails on the code before 18 Nov
2026 (data_fetcher's NSE / BSE / Stooq / Yahoo fetchers and Yahoo search, analyze_ticker's and the recommendation
sheet's yfinance reads) and before 19 Nov 2026 (the holding analysis's yfinance fundamentals read)."""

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


def test_no_website_price_api_and_no_yfinance():
    retired = ("nseindia.com/api/", "nseindia.com/get-quotes", "api.bseindia.com", "stooq.com", "yf.Search",
               "yfinance.Search")
    offenders, yf_importers = [], []
    for path in sorted(SRC.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        offenders += [f"{path.relative_to(SRC)}: {needle}" for needle in retired if needle in text]
        if "yfinance" in _imports(path):
            yf_importers.append(str(path.relative_to(SRC)).replace("\\", "/"))
    assert offenders == []
    assert yf_importers == []
    assert "yfinance" not in (SRC.parent / "requirements.txt").read_text(encoding="utf-8")
