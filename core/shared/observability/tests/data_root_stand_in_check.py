"""Test setup for the packages whose tests point the backtest at a temporary data root (T-4136, T-4138): no stand-in
``backtest.core.data_root`` outlives its test.

19 Nov 2026 (T-4136): test_13 of test_brief_1110 replaced ``backtest.core.data_root``; its rebuild_running check
imported ``backtest.core.cli`` for the first time under it, so cli kept the test's ``lambda: test_13 tmp_path`` for the
rest of the process (``from backtest.core import data_root`` copies the name, and monkeypatch never undoes that copy)
and three later tests replayed test_13's folder. A test sets ``MIA_BACKTEST_DATA_DIR`` instead (the real function reads
it), or imports the module before it replaces the name.

The hook runs after the test's fixtures are torn down (every monkeypatch undone; the suite-wide autouse
``one_kite_account`` already holds monkeypatch, so a fixture here would run before the undo): a stand-in still bound in
a loaded backtest module is a leak, named here, and put right so no later test inherits it. Used by the conftest of
each such package (backtest/tests imports the hook; ideas/tests calls ``fail_on_stand_in`` from its own teardown hook);
it imports nothing of the backtest itself.
"""
from __future__ import annotations

import sys

import pytest

REAL_HOMES = ("backtest.core", "backtest.selection")   # the two modules that define a data_root of their own


def _real(fn) -> bool:
    return getattr(fn, "__module__", None) in REAL_HOMES and getattr(fn, "__qualname__", None) == "data_root"


def stand_ins() -> list[str]:
    """Loaded backtest modules whose ``data_root`` name is not a real one (backtest.core's or backtest.selection's)."""
    left = []
    for name, module in list(sys.modules.items()):
        if not name.startswith("backtest") or module is None:
            continue
        fn = module.__dict__.get("data_root")
        if fn is not None and not _real(fn):
            left.append(name)
    return sorted(left)


_KNOWN: dict[str, object] = {}   # home module -> its real data_root, as last seen after a clean test


def _remember() -> None:
    for home in REAL_HOMES:
        fn = getattr(sys.modules.get(home), "__dict__", {}).get("data_root")
        if fn is not None and _real(fn):
            _KNOWN[home] = fn


def put_right(names: list[str]) -> None:
    """Bind the real ``data_root`` again in each named module: a home module gets its own back, any other module
    backtest.core's (the one every ``from backtest.core import data_root`` copies)."""
    _remember()
    for name in names:
        real = _KNOWN.get(name if name in REAL_HOMES else "backtest.core")
        if real is not None:
            sys.modules[name].data_root = real


def fail_on_stand_in() -> None:
    """After a test's teardown: fail it when a stand-in is still bound, and put the real function back."""
    left = stand_ins()
    if not left:
        _remember()
        return
    put_right(left)
    pytest.fail("a stand-in backtest.core.data_root was copied into " + ", ".join(left) + " and outlived this "
                "test: set MIA_BACKTEST_DATA_DIR, or import the module before replacing data_root", pytrace=False)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    """The hook for a conftest with no teardown hook of its own (a conftest that has one calls ``fail_on_stand_in``)."""
    result = yield
    fail_on_stand_in()
    return result
