"""T-3006 (owner 6 Nov 2026: "44 ema is verified strategy, use only verified"): the stop check of a card needs its
family's setup timeframe (config/risk_budget.yaml stop_check.setup_timeframe_by_family, never defaulted). The signal
engine's 44 EMA family (INTRADAY_44EMA_PULLBACK) is read on 5-minute bars (collector/rules.py: 5m EMA44 touch, 5m
RSI, 5m ATR), so its cards get the check; unverified families stay UNAVAILABLE.

Old code: the 44 EMA family was not listed, so every one of its cards said stop check UNAVAILABLE.
Shipped config only; no clock, no Kite, no network, no orders."""
from __future__ import annotations

from shared.contracts import stop_check
from shared.contracts.risk_config import load_config


def test_the_44_ema_family_has_its_5_minute_setup_timeframe():
    cfg = load_config()
    assert stop_check.setup_timeframe({"family": "INTRADAY_44EMA_PULLBACK"}, cfg) == "5m"
    out = stop_check.check(path="UNDERLYING", distance=60.0, atr_setup=38.0,
                           timeframe=stop_check.setup_timeframe({"family": "INTRADAY_44EMA_PULLBACK"}, cfg),
                           atr_daily=230.0, underlying="RELIANCE", now=None, cfg=cfg)
    assert out["label"] == "OK"


def test_unverified_families_keep_no_timeframe():
    cfg = load_config()
    for family in ("STAGED_BREAKOUT", "STAGED_BREAKDOWN", "BREAKOUT", "PULLBACK", "INDEX_LEVELS",
                   "TRIAL_NIFTY_ORB60", "TRIAL_NIFTY_GAPDOWN_GO", "TRIAL_BANKNIFTY_ST30"):
        assert stop_check.setup_timeframe({"family": family}, cfg) is None, family
