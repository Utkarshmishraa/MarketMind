"""T-2519: the modules that now build their data paths from shared.data_dirs still reach the very same files.

Each value below is compared with the literal expression the module used before (an old service folder name joined
with its data folder, relative to core/), with every environment override removed. No data moves (owner, T-2508)."""
from __future__ import annotations

import importlib
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parents[2]
OVERRIDES = ("MIA_BACKTEST_DATA_DIR", "MIA_MINUTE_HISTORY_DIR", "MIA_USER_STRATEGIES_DB", "MARKET_EVENTS_DIR",
             "ORCHESTRATOR_DB_PATH", "MIA_SIGNAL_DATA_DIR", "INSIGHT_DATA_CACHE", "SERVER_KITE_ENV_FILE",
             "BATCH_SCHEDULER_STATE", "MIA_NIFTY50_FILE")


@pytest.fixture(autouse=True)
def _no_overrides(monkeypatch):
    for name in OVERRIDES:
        monkeypatch.delenv(name, raising=False)


def test_backtest_paths_unchanged():
    from backtest import alert_check
    from backtest.tools import fetch_session_options
    assert (CORE / "orchestrator" / "data" / "orchestrator.sqlite3").resolve() in alert_check._forbidden_paths()
    assert fetch_session_options.LIVE_DB == CORE / "orchestrator" / "data" / "orchestrator.sqlite3"


def test_module_level_env_defaults_unchanged():
    """Read at import: reloaded with the overrides removed."""
    from backtest.tools import kite_archive
    from data_quality import reconcile_day
    from market_data import settle_reconcile
    assert importlib.reload(kite_archive).DATA == Path("/opt/mia/replay_lab/data")
    assert importlib.reload(reconcile_day).DATA == CORE / "replay_lab" / "data"
    assert importlib.reload(settle_reconcile).DATA == CORE / "replay_lab" / "data"


def test_minute_history_paths_unchanged():
    from collector import replay_report
    from ideas import alert_review
    from market_data import archive
    from strategy_lab import user_replay
    history = CORE / "replay_lab" / "data" / "minute_history"
    assert alert_review.DEFAULT_MINUTE_DIR == history
    assert archive.minute_history_dir() == history
    assert user_replay.history_dir() == history / "minute"
    assert replay_report.DEFAULT_DATA_DIRS == (history / "minute",)


def test_collector_keeps_its_own_root(tmp_path):
    from shared.data_dirs import BACKTEST_DATA_DIR, under
    assert under(tmp_path, BACKTEST_DATA_DIR) / "minute_history" / "minute" == \
        tmp_path / "replay_lab" / "data" / "minute_history" / "minute"


def test_store_paths_unchanged(tmp_path):
    from ideas import config as ideas_config, strategy_register
    from market_events import repository as store
    from strategy_lab import user_store
    import index_constituents
    assert ideas_config.trading_db_path() == CORE / "orchestrator" / "data" / "orchestrator.sqlite3"
    assert user_store.default_path() == CORE / "replay_lab" / "data" / "strategy_lab" / "user_strategies.sqlite3"
    assert store.data_dir({}) == CORE / "orchestrator" / "data" / "market_events"
    assert store.cache_dir({}) == CORE / "orchestrator" / "data" / "market_events" / "cache"
    assert strategy_register.research_ledger_path(tmp_path) == \
        CORE / "replay_lab" / "data" / "market_minds" / "state" / "engine.sqlite3"
    assert CORE / "orchestrator" / "data" / "market_events" / index_constituents.RUNTIME_FILE_NAME in \
        index_constituents.candidate_paths()
