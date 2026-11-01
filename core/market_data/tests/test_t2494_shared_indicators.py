"""T-2494 / T-2495: market-data's Insight analytics read RSI, EMA and ADX from the one shared module
(shared.contracts.indicators); the local copies in market_data.signals are deleted (owner: no duplicates). Checked on
the T-2495 parity fixture (core/tests/fixtures/indicator_parity.json: the shared module's values on fixed candles),
including the case of exactly 2n bars that the deleted ADX copy answered None."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from market_data import signals as sg
from shared.contracts import indicators as MI
from market_data.atm_api import spot_adx

FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "indicator_parity.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


def _bars(case):
    return [[t, h, low, c] for t, h, low, c in zip(case["time"], case["high"], case["low"], case["close"])]


def test_the_local_indicator_copies_are_gone():
    for gone in ("rsi_series", "ema_series", "adx_value"):
        assert not hasattr(sg, gone), f"market_data.signals.{gone} is a retired copy (T-2494)"
    assert hasattr(sg, "atr_series")                     # AlphaTrend's own SMA ATR is not the Wilder ATR: kept


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_spot_adx_is_the_fixtures_adx(case):
    want = case["expected"]["adx14"][-1]
    got = spot_adx(_bars(case), 14)
    assert got == (None if want is None else round(want, 2))


def test_exactly_2n_bars_have_an_adx():
    case = next(c for c in CASES if c["name"] == "adx_exactly_2n")
    assert len(case["close"]) == 28 and spot_adx(_bars(case), 14) is not None   # the deleted copy: None (2n+1 bars)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_alphatrend_reads_the_fixtures_rsi(case):
    bars, rsi = _bars(case), case["expected"]["rsi14"]
    atr = sg.atr_series(bars, 14)
    line = sg.alphatrend_line(bars, 14, 1.0)
    prev = None
    for i, (_t, h, low, _c) in enumerate(bars):          # the AlphaTrend rule, driven by the fixture's RSI
        if atr[i] is None or rsi[i] is None:
            assert line[i] is None
            continue
        up, down = low - atr[i], h + atr[i]
        want = (prev if prev is not None and up < prev else up) if rsi[i] >= 50 else \
            (prev if prev is not None and down > prev else down)
        assert line[i] == pytest.approx(want)
        prev = line[i]


def test_trend_strength_reads_the_fixtures_ema():
    case = CASES[0]
    bars = _bars(case)
    ema20 = case["expected"]["ema20"][-1]
    atr = MI.atr([b[1] for b in bars], [b[2] for b in bars], [b[3] for b in bars], 14)[-1]   # T-880: Wilder
    assert sg.trend_strength(bars, 20, 14)["strength"] == round(math.tanh((bars[-1][3] - ema20) / atr), 3)
