"""T-1161 (audit 21 Oct 2026, owner KEEP 30 Oct): the regime classifier's mutable thresholds are versioned config
(core/config/regime_policy.yaml) with the SAME values as the constants they replace. Golden parity over a grid of
inputs, invalid units / ranges refused, a policy change changes the evidence's provenance, and the registry covers the
file. Old code: module constants RSI_BULL_BAND / ATR_PCT_* / VWAP_BAND, no policy() and no policy_version.
Fixed inputs and timestamps; no Kite, no network."""
from __future__ import annotations

import itertools
from datetime import datetime, timezone
from pathlib import Path

import pytest

from ideas.ideas import regime

TS = datetime(2026, 10, 23, 5, 0, tzinfo=timezone.utc)
POLICY = Path(regime.POLICY_FILE).read_bytes()
OLD = {"rsi_bull_band": 55, "rsi_bear_band": 45, "atr_pct_low": 0.3, "atr_pct_normal": 0.8, "atr_pct_high": 1.5,
       "vwap_band": 0.001}   # the T-875 constants


def _old_rsi_zone(rsi):
    if rsi is None:
        return "UNAVAILABLE"
    if rsi > 70:
        return "OVERBOUGHT"
    if rsi >= 55:
        return "BULLISH"
    if rsi >= 45:
        return "NEUTRAL"
    return "BEARISH" if rsi >= 30 else "OVERSOLD"


def _old_vol(atr_pct):
    if atr_pct is None:
        return "NORMAL"
    return "LOW" if atr_pct < 0.3 else "NORMAL" if atr_pct < 0.8 else "HIGH" if atr_pct < 1.5 else "EXTREME"


def _old_vwap(close, vwap):
    if vwap is None or vwap <= 0:
        return "UNAVAILABLE"
    return "ABOVE" if close > vwap * 1.001 else "BELOW" if close < vwap * 0.999 else "AT"


def test_the_committed_policy_has_the_old_values():
    pol = regime.policy()
    assert {k: getattr(pol, k) for k in OLD} == OLD
    assert pol.version.startswith("v1-") and not hasattr(regime, "RSI_BULL_BAND") and not hasattr(regime, "VWAP_BAND")


@pytest.mark.parametrize("rsi, atr_pct, close", list(itertools.product(
    [None, 25, 30, 44.9, 45, 54.9, 55, 70, 70.1], [None, 0.1, 0.3, 0.79, 0.8, 1.49, 1.5, 3.0], [99.85, 99.95, 100.0, 100.2])))
def test_golden_parity_with_the_old_constants(rsi, atr_pct, close):
    ev = regime.classify_regime(close, 101.0, 100.5, 99.0, 1, False, rsi, 100.0, 1.0, atr_pct, timestamp=TS)
    assert ev.rsi_zone == _old_rsi_zone(rsi) and ev.volatility_category == _old_vol(atr_pct)
    assert ev.price_vs_vwap == _old_vwap(close, 100.0)
    if rsi is not None and 55 <= rsi <= 70:
        assert f"({55}–{70}, UNCALIBRATED band)" in " ".join(ev.reasons)   # the same text as before


@pytest.mark.parametrize("edit, word", [
    (b"bull_band: 55", b"bull_band: 40"),          # bear >= bull
    (b"bull_band: 55", b"bull_band: 75"),          # outside Wilder's 30-70
    (b"low: 0.3 ", b"low: 0.9 "),                  # low > normal
    (b"high: 1.5", b"high: 150"),                  # a percent read as a fraction-times-100 mistake
    (b"vwap_band: 0.001", b"vwap_band: 0.1"),      # 10 %: a percent where a fraction belongs
    (b"vwap_band: 0.001", b"vwap_band: x"),        # not a number
    (b"version: 1", b"version: 0"),
])
def test_invalid_units_or_ranges_are_refused(tmp_path, edit, word):
    assert edit in POLICY
    bad = tmp_path / "regime_policy.yaml"
    bad.write_bytes(POLICY.replace(edit, word))
    with pytest.raises(regime.RegimePolicyError):
        regime.policy(bad)


def test_a_missing_file_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_REGIME_POLICY_FILE", str(tmp_path / "missing.yaml"))
    with pytest.raises(regime.RegimePolicyError):
        regime.classify_regime(100.0, None, None, None, None, None, 50.0, 100.0, 1.0, 0.5, timestamp=TS)


def test_a_policy_change_changes_the_evidence_provenance(tmp_path, monkeypatch):
    before = regime.classify_regime(100.0, None, None, None, None, None, 50.0, 100.0, 1.0, 0.5, timestamp=TS)
    assert before.policy_version == regime.policy().version
    edited = tmp_path / "regime_policy.yaml"
    edited.write_bytes(POLICY.replace(b"version: 1", b"version: 2"))
    monkeypatch.setenv("MIA_REGIME_POLICY_FILE", str(edited))
    after = regime.classify_regime(100.0, None, None, None, None, None, 50.0, 100.0, 1.0, 0.5, timestamp=TS)
    assert after.policy_version.startswith("v2-") and after.policy_version != before.policy_version
    assert (after.regime, after.trend_score) == (before.regime, before.trend_score)   # same thresholds, same result
