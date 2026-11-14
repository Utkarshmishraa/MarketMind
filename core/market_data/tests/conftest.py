"""Shared test setup for market_data: no test reaches a real signal engine (T-1314). A test that exercises the engine
path replaces ``InsightData.engine_ticks`` itself; every other test gets an engine URL that engine_base() refuses."""
import pytest


@pytest.fixture(autouse=True)
def _no_real_signal_engine(monkeypatch):
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://engine.invalid:8005")


@pytest.fixture(autouse=True)
def _own_kite_limiter_dir(monkeypatch, tmp_path):
    """T-3441: a Kite 429 now rests the key in its shared slot file; each test keeps its slots (and any rest it causes)
    in its own folder, never the temp folder another test or a running service shares."""
    monkeypatch.setenv("MIA_KITE_LIMITER_DIR", str(tmp_path / "kite-limiter"))
