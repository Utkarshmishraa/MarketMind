"""T-3569: a layer whose sessions all fall after the calendar holdout start (the EQUITY layer: its point-in-time stock
universe starts 2025-10-01, the holdout 2024-08-27) printed "development None..None (0 sessions)", so its trades read as
holdout trades with a missing development period. The report now says the layer has no development span and why.
T-3805 (owner 17 Nov: "it says unknown alot"): said once, in the layer line, never again on every family row."""
from backtest.core.run_report import holdout_only_layers, report

SPLIT = {"holdout": {"from": "2024-08-27", "to": "2026-11-13", "sessions": 546}}
NONE = {"from": None, "to": None, "sessions": 0}


def _stats() -> dict:
    return {"horizon_sessions": 2, "split": SPLIT, "layers": {
        "EQUITY|15minute": {"trades": 3, "development": NONE, "embargo": NONE,
                            "holdout": {"from": "2025-10-01", "to": "2026-11-13", "sessions": 272}},
        "MODELLED|5minute": {"trades": 5, "development": {"from": "2018-01-01", "to": "2024-08-22", "sessions": 1636},
                             "holdout": {"from": "2024-08-27", "to": "2026-11-13", "sessions": 543}}},
        "universe": {"BREAKOUT|BUY": {"EQUITY|15minute": {"development": {"n": 0}, "holdout": {"n": 0}}},
                     "INTRADAY_44EMA_PULLBACK|CE": {"MODELLED|5minute": {"development": {"n": 0}, "holdout": {"n": 0}}}}}


def test_layer_without_development_says_why_not_none():
    text = report(_stats())
    equity = next(line for line in text.splitlines() if "layer EQUITY|15minute" in line)
    assert "None" not in equity
    assert "no development span" in equity and "2025-10-01 is after the holdout start 2024-08-27" in equity


def test_layer_with_development_keeps_its_span():
    line = next(x for x in report(_stats()).splitlines() if "layer MODELLED|5minute" in x)
    assert "development 2018-01-01..2024-08-22 (1636 sessions)" in line


def test_no_development_span_is_said_once_per_layer_not_per_row():
    text = report(_stats())
    assert text.count("no development span") == 1                       # the EQUITY layer line only
    assert all("holdout only" not in x for x in text.splitlines() if "DEV" in x)
    assert holdout_only_layers(_stats()) == ["EQUITY|15minute"]
