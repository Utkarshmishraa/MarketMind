"""T-3143 / T-3253: DEMA (was backtest.alert_filter.dema) and the oscillators Stochastic, CCI, Williams %R, DMI and Fisher (was
backtest/oscillators.py, deleted) live only in shared.contracts.indicators, with numerically identical results.

The digest below is the sha256 of repr() of every output on one fixed, seeded series, taken from the OLD copies on develop 079240ac1
before the move (repr of a float is exact, so equal digests mean bit-for-bit equal values). Fails on the old code: the shared module had
none of these functions.
"""
from __future__ import annotations

import hashlib
import importlib
import random

import pytest

from shared.contracts import indicators as ind

OLD_DIGEST = "28f8f2a45babe9f7389008662eae8395cf7931dcdc4bc83800eeeed7ff40abab"


def _series():
    rng = random.Random(3143)
    c = [100.0]
    for _ in range(299):
        c.append(round(c[-1] + rng.gauss(0, 1.5), 2))
    h = [x + round(rng.uniform(0, 2), 2) for x in c]
    low = [x - round(rng.uniform(0, 2), 2) for x in c]
    h[50:60] = [h[50]] * 10   # a flat stretch: the undefined (None) paths
    low[50:60] = [h[50]] * 10
    c[50:60] = [h[50]] * 10
    return h, low, c


def test_moved_indicators_equal_the_old_copies_bit_for_bit():
    h, low, c = _series()
    out = [ind.dema(c, 10), ind.dema(c, 20), ind.stochastic(h, low, c, 14, 3, 3), ind.stochastic(h, low, c, 5, 2, 2), ind.cci(h, low, c, 20),
           ind.williams_r(h, low, c, 14), ind.dmi(h, low, c, 14), ind.fisher(h, low, 10)]
    assert hashlib.sha256(repr(out).encode()).hexdigest() == OLD_DIGEST


def test_the_old_copies_are_gone():
    from shared.contracts import setup_evaluator
    assert not hasattr(setup_evaluator, "dema")
    for gone in ("backtest.oscillators", "backtest.alert_filter", "ideas.ideas.rvol"):   # T-3503: moved to shared.contracts
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(gone)
