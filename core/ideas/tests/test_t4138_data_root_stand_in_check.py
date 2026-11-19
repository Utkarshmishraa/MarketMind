"""T-4138: the ideas tests are under the same check as the backtest's (T-4136): no stand-in ``backtest.core.data_root``
outlives its test. Old code: only backtest/tests had the check, and three ideas tests replaced the package attribute,
so a module first imported under one of them would have kept the test's folder for the rest of the process."""
from __future__ import annotations

import sys
import types

import pytest

from shared.observability.tests import data_root_stand_in_check as check


def _probe() -> types.ModuleType:
    probe = types.ModuleType("backtest._t4138_probe")
    probe.data_root = lambda config: "a test's folder"          # what `from backtest.core import data_root` copied
    return probe


def test_the_ideas_teardown_hook_fails_a_test_that_leaves_a_stand_in(request):
    import backtest.core as core
    from ideas.tests import conftest
    probe = _probe()
    hook = conftest.pytest_runtest_teardown(request.node, None)
    next(hook)                                                   # the test's own teardown runs here
    sys.modules[probe.__name__] = probe
    try:
        with pytest.raises(pytest.fail.Exception, match="outlived this test: set MIA_BACKTEST_DATA_DIR"):
            next(hook)
        assert probe.data_root is core.data_root                 # put right for the next test
    finally:
        del sys.modules[probe.__name__]


def test_a_copied_stand_in_is_named_and_put_right():
    import backtest.core as core
    real = core.data_root
    probe = _probe()
    sys.modules[probe.__name__] = probe
    try:
        assert check.stand_ins() == [probe.__name__]
        check.put_right([probe.__name__])
        assert probe.data_root is real and check.stand_ins() == []
    finally:
        del sys.modules[probe.__name__]


def test_the_environment_data_root_needs_no_stand_in(tmp_path, monkeypatch):
    import backtest.core as core
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))
    assert core.data_root({}) == tmp_path and check.stand_ins() == []
