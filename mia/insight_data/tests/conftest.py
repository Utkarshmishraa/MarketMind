"""Shared test setup for insight_data: no test reaches a real signal engine (T-1314). A test that exercises the engine
path replaces ``InsightData.engine_ticks`` itself; every other test gets an engine URL that engine_base() refuses."""
import pytest


@pytest.fixture(autouse=True)
def _no_real_signal_engine(monkeypatch):
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://engine.invalid:8005")
