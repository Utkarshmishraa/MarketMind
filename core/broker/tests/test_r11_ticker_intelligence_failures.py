"""R11-21 (T-2716): the ticker intelligence service says its failed side steps in the log (error type only) instead of
a silent `except Exception: pass`; each step keeps its old outcome."""

from __future__ import annotations

import logging
import urllib.request

import pytest

from src.services import ticker_intelligence_service as tis


class _Boom(RuntimeError):
    pass


def test_universe_cache_write_failure_is_logged(monkeypatch, tmp_path, caplog):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(tis, "_UNIVERSE_CACHE_PATH", blocker / "config" / "nifty50_universe.json")
    caplog.set_level(logging.WARNING, logger=tis.__name__)
    assert tis._save_universe_cache([{"symbol": "TCS"}]) is None
    assert "ticker_intelligence: universe cache write failed:" in caplog.text


def test_bse_cookie_seed_failure_is_logged_and_the_read_still_runs(monkeypatch, caplog):
    calls = []

    class Opener:
        def open(self, req, timeout=None):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise _Boom("cookie body secret")
            raise _Boom("data read")

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_a: Opener())
    caplog.set_level(logging.WARNING, logger=tis.__name__)
    with pytest.raises(_Boom, match="data read"):
        tis._fetch_bse_equities()
    assert len(calls) == 2
    assert "ticker_intelligence: BSE cookie seed failed: _Boom" in caplog.text
    assert "secret" not in caplog.text

