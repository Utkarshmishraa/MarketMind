"""T-2813: the at-open estimate moves each underlying by its measured gap beta (config/gap_beta.yaml, RESEARCH) and
widens the leg's range by its residual band; an underlying the file does not hold keeps beta 1 with the assumption
said; a low r2 says NIFTY's gap explains little. Old code: every non-NIFTY leg at beta 1 with the beta-1 label.
Fixed clock, no network."""
from __future__ import annotations

from datetime import datetime

from shared.contracts.session_date import IST
from trades import at_open

NOW = datetime(2026, 11, 4, 20, 0, tzinfo=IST)
EST = {"status": "OK", "label": "RESEARCH", "implied_gap_pct": 0.6, "range_pct": [0.3, 0.9]}


def eq(name, **kw):
    return {"id": name, "status": "OPEN", "kind": "EQUITY", "side": "BUY", "quantity": 10, "ltp": 1000.0,
            "tradingsymbol": name, **kw}


def test_the_file_holds_indices_as_measured_and_stocks_shrunk_halfway_to_one():
    rows = at_open.gap_betas()["underlyings"]
    assert rows["BANKNIFTY"]["beta"] == 1.03                       # 2y measured 1.029, rounded
    assert abs(rows["M&M"]["beta"] - (0.5 * 1.27 + 0.5)) < 0.02    # measured ~1.27, shrunk to ~1.14
    assert at_open.gap_betas()["label"] == "RESEARCH" and len(rows) > 200


def test_a_stock_in_the_file_moves_by_its_beta_and_its_band_widens_the_range():
    row = at_open.gap_betas()["underlyings"]["M&M"]
    item = eq("M&M")
    block = at_open.attach([item], EST, NOW)
    out = item["at_open"]
    assert out["rupees"] == round(10 * 1000.0 * row["beta"] * 0.6 / 100, 2) != 60.0     # beta 1 gave 60.0
    lo, hi = row["band_pct"]
    assert out["range_rupees"] == [round(10 * 1000.0 * (row["beta"] * 0.3 + lo) / 100, 2),
                                   round(10 * 1000.0 * (row["beta"] * 0.9 + hi) / 100, 2)]
    assert out["beta"] == row["beta"] and out["band_pct"] == [lo, hi]
    assert "assumption" not in out and block["legs_assumed_beta"] == 0


def test_bank_index_future_uses_the_index_beta():
    fut = {"id": "bf", "status": "OPEN", "kind": "FUTURE", "side": "BUY", "quantity": 30, "ltp": 55000.0,
           "underlying": "BANKNIFTY"}
    at_open.attach([fut], EST, NOW)
    assert fut["at_open"]["rupees"] == round(30 * 55000.0 * 1.03 * 0.6 / 100, 2)


def test_an_underlying_missing_from_the_file_keeps_beta_one_and_says_so():
    item = eq("NOTINFILE")
    block = at_open.attach([item], EST, NOW)
    out = item["at_open"]
    assert out["rupees"] == 60.0 and out["range_rupees"] == [30.0, 90.0]
    assert out["assumption"] == at_open.BETA_ASSUMPTION and block["legs_assumed_beta"] == 1
    assert "beta" not in out


def test_a_low_r2_stock_says_nifty_explains_little_of_its_open():
    rows = at_open.gap_betas()["underlyings"]
    assert rows["OIL"]["r2"] < at_open.gap_betas()["low_r2_below"]
    item = eq("OIL")
    block = at_open.attach([item], EST, NOW)
    assert item["at_open"]["assumption"] == "NIFTY's gap explains little of this stock's open"
    assert block["legs_assumed_beta"] == 0


def test_nifty_itself_is_unchanged():
    fut = {"id": "nf", "status": "OPEN", "kind": "FUTURE", "side": "BUY", "quantity": 75, "ltp": 25000.0,
           "underlying": "NIFTY"}
    at_open.attach([fut], EST, NOW)
    assert fut["at_open"]["rupees"] == round(75 * 25000.0 * 0.006, 2)
    assert "assumption" not in fut["at_open"] and "beta" not in fut["at_open"]
