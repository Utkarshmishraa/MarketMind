"""R11-23 (T-2718): the recommendation sheet and the holding analysis say their failed reads in the log (error type
only) instead of a silent pass; the outcome stays the same (no measured statistics = None)."""

from __future__ import annotations

import logging

from src.services import recommendation_service as rec


class _Boom(RuntimeError):
    pass


def _boom(*_args, **_kwargs):
    raise _Boom("raw body secret")


def test_live_price_read_failure_is_logged_and_reads_zero(monkeypatch, caplog):
    from src.services import data_fetcher
    monkeypatch.setattr(data_fetcher, "fetch_candles", _boom)
    caplog.set_level(logging.WARNING, logger=rec.__name__)
    assert rec._fetch_live_price_atr("TCS") == (0.0, 0.0)
    assert "recommendation: live price / ATR read failed: _Boom" in caplog.text
