"""The quiet wrapper of the one remaining yfinance read: company fundamentals (``ticker.info``).

yfinance emits "possibly delisted" / HTTP 404 messages both through its own logger *and* directly to stdout/stderr
for every suffix tried, which is legitimate when a stock is unlisted/delisted but pollutes the application log.
Candles and prices never come from Yahoo (T-3745: Kite only); this module serves only
``holding_analysis_service._load_fundamentals``, which Kite cannot replace.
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


def quiet_info(ticker) -> dict:
    """Fetch ``ticker.info`` with yfinance output suppressed. Returns {} on falsy."""
    with suppress_yf_output():
        return ticker.info or {}
