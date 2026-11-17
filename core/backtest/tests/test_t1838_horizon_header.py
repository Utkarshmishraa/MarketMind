"""T-1838: the backtest stats header names the stock layer's own holding periods, not only the 2-session option one."""
from backtest.core.run_report import report


def test_header_shows_option_and_stock_horizons():
    stats = {"horizon_sessions": 2, "equity_horizon_sessions": {"FLASH": 10, "SHORT_TERM": 63, "INTRADAY": 1},
             "layers": {}}
    header = report(stats).splitlines()[0]
    assert "option horizon 2 sessions" in header
    assert "stock horizon flash 10 / short_term 63 / intraday 1 sessions" in header


def test_header_without_stock_horizons_names_only_the_option_horizon():
    header = report({"horizon_sessions": 2, "layers": {}}).splitlines()[0]
    assert "option horizon 2 sessions" in header and "stock horizon" not in header
