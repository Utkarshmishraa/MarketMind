"""T-3785: 'strike against its smile' as a labelled read on the check before you trade: a quadratic fitted through the expiry's
chain (out-of-the-money IV of each strike), the contract's own IV set against the curve and against the fit's own scatter.
Fixed numbers. Old behaviour: no smile read anywhere (0 hits on the desk view, option chain page or positions)."""
from __future__ import annotations

from ideas import pretrade

FORWARD = 24000.0
EXP = 2.718281828


def _points(shift=lambda i: 0.0):
    ks = (-0.04, -0.02, -0.01, 0.0, 0.01, 0.02, 0.04)
    return [[FORWARD * EXP ** k, 12.0 + 8.0 * k + 40.0 * k * k + shift(i)] for i, k in enumerate(ks)]


ROW = {"symbol": "NIFTY26NOV24000CE", "underlying": "NIFTY", "option_type": "CE", "strike": FORWARD * EXP ** 0.02,
       "expiry": "2026-11-24"}
CURVE_AT_ROW = 12.0 + 8.0 * 0.02 + 40.0 * 0.02 ** 2


def test_the_fit_recovers_a_known_smile_exactly_and_needs_five_strikes():
    fit = pretrade.fit_smile([tuple(p) for p in _points()], FORWARD)
    assert abs(fit["a"] - 12.0) < 1e-6 and abs(fit["b"] - 8.0) < 1e-6 and abs(fit["c"] - 40.0) < 1e-6 and fit["rms"] < 1e-6
    assert pretrade.fit_smile([tuple(p) for p in _points()[:4]], FORWARD) is None


def test_a_strike_on_the_curve_is_inside_its_scatter_and_a_rich_one_is_said_above_it():
    vol = {"spot": FORWARD, "smile": _points(), "as_of": "t"}
    on = pretrade.smile_line(ROW, {"values": {"iv_pct": CURVE_AT_ROW + 0.001}}, vol)
    assert on["state"] == "READ" and abs(on["values"]["diff_vol_points"]) < 0.01 and "inside its own scatter" in on["text"]
    noisy = {**vol, "smile": _points(lambda i: 0.3 if i % 2 else -0.3)}
    rich = pretrade.smile_line(ROW, {"values": {"iv_pct": CURVE_AT_ROW + 1.5}}, noisy)
    assert "above the curve" in rich["text"] and rich["values"]["diff_vol_points"] > 1.0 and "market-implied" in rich["text"]
    cheap = pretrade.smile_line(ROW, {"values": {"iv_pct": CURVE_AT_ROW - 1.5}}, noisy)
    assert "below the curve" in cheap["text"]


def test_no_iv_or_no_chain_is_not_read_never_a_guess():
    vol = {"spot": FORWARD, "smile": _points(), "as_of": "t"}
    assert pretrade.smile_line(ROW, None, vol)["state"] == "NOT_READ"
    assert pretrade.smile_line(ROW, {"values": {"iv_pct": 12.0}}, None)["state"] == "NOT_READ"
    assert "fewer than five strikes" in pretrade.smile_line(ROW, {"values": {"iv_pct": 12.0}}, {**vol, "smile": vol["smile"][:3]})["text"]
