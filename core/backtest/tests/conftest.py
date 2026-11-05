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
