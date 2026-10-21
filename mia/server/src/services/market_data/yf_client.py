"""Unified yfinance access — quiet wrappers + logger suppression.

Single owner of the yfinance noise-suppression logic that was previously copy
-pasted into ``data_fetcher``, ``holding_analysis_service`` and
``news_controller`` (DEBT-01). yfinance emits "possibly delisted" / HTTP 404
messages both through its own logger *and* directly to stdout/stderr for every
suffix tried, which is legitimate when a stock is unlisted/delisted but pollutes
the application log. Every yfinance call in the app should go through here.
"""

from __future__ import annotations

import contextlib
import io
import logging


@contextlib.contextmanager
def suppress_yf_output():
    """Silence yfinance's stdout/stderr chatter and expected lookup-error logs.

    Restores the previous logger level on exit. Use around any yfinance call
    that may hit an unlisted/delisted symbol.
    """
    yf_logger = logging.getLogger("yfinance")
    prev_level = yf_logger.level
    yf_logger.setLevel(logging.CRITICAL + 1)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            yield
    finally:
        yf_logger.setLevel(prev_level)


def quiet_history(ticker, *, start: str, end: str, interval: str = "1d", auto_adjust: bool = True):
    """Fetch ``ticker.history(...)`` with yfinance output suppressed."""
    with suppress_yf_output():
        return ticker.history(
            start=start,
            end=end,
            interval=interval,
            auto_adjust=auto_adjust,
            actions=True,
        )


def quiet_info(ticker) -> dict:
    """Fetch ``ticker.info`` with yfinance output suppressed. Returns {} on falsy."""
    with suppress_yf_output():
        return ticker.info or {}
