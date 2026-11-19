"""Backtest tests never write the committed holdout ledger (T-2968): each test reads a copy of it.

Set and restored by hand (no ``monkeypatch``), so this autouse fixture never changes the teardown order of a module's
own fixtures and monkeypatches."""
import shutil

import pytest

# T-4136: no stand-in backtest.core.data_root outlives its test (the hook and its reason: that module)
from shared.observability.tests.data_root_stand_in_check import pytest_runtest_teardown  # noqa: F401


@pytest.fixture(autouse=True)
def _holdout_ledger_copy(tmp_path_factory):
    from backtest.core import holdout_once
    real = holdout_once.LEDGER
    copy = tmp_path_factory.mktemp("holdout-ledger") / "holdout_spent.jsonl"
    if real.is_file():
        shutil.copyfile(real, copy)
    holdout_once.LEDGER = copy
    try:
        yield
    finally:
        holdout_once.LEDGER = real


@pytest.fixture(autouse=True)
def _neutral_replay_clock():
    """P0 (18 Nov 2026): a replay's start check (backtest.core.input_guard.replay_wait) reads the hour; every backtest
    test runs at a fixed midday of a session day, away from the morning settled-close re-read, unless it sets its own."""
    from datetime import datetime

    import shared.session
    from backtest.core import input_guard
    real = input_guard.wall_now
    input_guard.wall_now = lambda: datetime(2026, 11, 18, 12, 0, tzinfo=shared.session.IST)
    try:
        yield
    finally:
        input_guard.wall_now = real
