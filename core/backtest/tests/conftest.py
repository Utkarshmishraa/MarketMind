"""Backtest tests never write the committed holdout ledger (T-2968): each test reads a copy of it.

Set and restored by hand (no ``monkeypatch``), so this autouse fixture never changes the teardown order of a module's
own fixtures and monkeypatches."""
import shutil

import pytest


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


def _stand_in_data_roots() -> list[str]:
    """Loaded backtest modules whose ``data_root`` name is not the real function (backtest.core's or
    backtest.selection's): a module imported for the first time while a test had replaced ``backtest.core.data_root``
    copied the stand-in with its ``from backtest.core import data_root``, and monkeypatch never undoes that copy."""
    import sys
    left = []
    for name, module in list(sys.modules.items()):
        if not name.startswith("backtest") or module is None:
            continue
        fn = module.__dict__.get("data_root")
        if fn is None:
            continue
        real = (getattr(fn, "__module__", None) in ("backtest.core", "backtest.selection")
                and getattr(fn, "__qualname__", None) == "data_root")
        if not real:
            left.append(name)
    return sorted(left)


@pytest.fixture(autouse=True)
def _no_stand_in_data_root_left_behind():
    """T-4136 (19 Nov 2026): test_13 of test_brief_1110 replaced backtest.core.data_root; its rebuild_running check
    imported backtest.core.cli for the first time, so cli kept the test's ``lambda: test_13 tmp_path`` for the rest of
    the process and three later test_p0_input_consistency tests replayed (and looked for files in) test_13's folder.
    Declared before any monkeypatch, so this check runs after every monkeypatch of the test is undone: a stand-in still
    bound in a module is a leak, named here, and restored so no later test inherits it."""
    yield
    left = _stand_in_data_roots()
    if left:
        import sys

        import backtest.core
        for name in left:
            sys.modules[name].data_root = backtest.core.data_root
        pytest.fail("a stand-in backtest.core.data_root was copied into " + ", ".join(left) + " and outlived this "
                    "test: set MIA_BACKTEST_DATA_DIR, or import the module before replacing data_root", pytrace=False)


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
