"""Quant engine, pricing model (owner 16 Nov 2026): the Merton series price, its Q calibration, P / Q kept apart, the
implied-volatility surface, the pricer checks and the model-versus-market read. Fixed seeds, synthetic chains.
Fails on the old code: backtest.quant had no option price, no surface and no Q calibration."""
from __future__ import annotations

import math
from datetime import datetime

import pytest

from backtest.quant import entry, jump, pricing
from backtest.quant import pricing_check as pc
from backtest.quant import surface as sf
from shared.contracts import option_facts as of

R = 0.055
LAW = pricing.MertonQ(sigma=0.12, lam=3.0, m=-0.04, s=0.05)


# ── Merton series price ─────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("side", ["CE", "PE"])
@pytest.mark.parametrize("strike", [22000.0, 25000.0, 27500.0])
def test_lambda_zero_is_black76(side, strike):
    law = pricing.MertonQ(sigma=0.15, lam=0.0, m=-0.05, s=0.1)
    assert pricing.price(law, 25000.0, strike, 20 / 365, R, side) == pytest.approx(
        of.black76_price(25000.0, strike, 20 / 365, 0.15, R, side), abs=1e-9)


def test_the_series_converges():
    law = pricing.MertonQ(sigma=0.15, lam=40.0, m=-0.03, s=0.06)
    t = 0.5
    full = pricing.price(law, 100.0, 95.0, t, R, "PE")
    gaps = [abs(pricing.price(law, 100.0, 95.0, t, R, "PE", n_terms=n) - full) for n in (10, 25, 40, 60)]   # lam T = 20
    assert gaps == sorted(gaps, reverse=True) and gaps[-1] < 1e-6
    assert abs(pricing.price(law, 100.0, 95.0, t, R, "PE", n_terms=pricing.terms(law.lam * t) + 30) - full) < 1e-10


@pytest.mark.parametrize("strike", [80.0, 100.0, 125.0])
def test_put_call_parity_holds(strike):
    t = 45 / 365
    c = pricing.price(LAW, 100.0, strike, t, R, "CE")
    p = pricing.price(LAW, 100.0, strike, t, R, "PE")
    assert c - p == pytest.approx(math.exp(-R * t) * (100.0 - strike), abs=1e-9)


@pytest.mark.parametrize("side,strike", [("CE", 105.0), ("PE", 92.0)])
def test_monte_carlo_on_q_paths_matches_the_series(side, strike):
    t = 30 / 365
    series = pricing.price_on_spot(LAW, 100.0, strike, t, R, side)
    mc = pricing.monte_carlo(LAW, 100.0, strike, t, R, side, n_paths=200_000, seed=11)
    assert abs(mc["price"] - series) <= 4 * mc["se"]
    # the MC is the jump module's Q law: its martingale check passes too
    assert jump.martingale_check(LAW.law(R), s0=100.0, dt=t, steps=1, n_paths=50_000, seed=3)["passes"]


def test_jumps_fatten_the_put_wing():
    t = 30 / 365
    flat = of.black76_price(100.0, 85.0, t, math.sqrt(LAW.total_variance_rate()), R, "PE")
    assert pricing.price(LAW, 100.0, 85.0, t, R, "PE") > flat


def test_p_and_q_are_separate_types():
    p_law = jump.MertonParams.physical(mu=0.1, sigma=0.15, lam=5, m=-0.02, s=0.03)
    with pytest.raises(TypeError):
        pricing.price(p_law, 100.0, 100.0, 0.1, R, "CE")
    with pytest.raises(TypeError):
        pricing.price(jump.MertonParams.risk_neutral(r=R, sigma=0.15, lam=5, m=-0.02, s=0.03), 100.0, 100.0, 0.1, R, "CE")
    with pytest.raises(TypeError):
        pricing.p_q_gap(LAW, LAW)
    with pytest.raises(TypeError):
        pricing.p_q_gap(LAW.law(R), LAW)
    gap = pricing.p_q_gap(p_law, LAW)
    assert gap["lam"] == {"P": 5, "Q": 3.0} and gap["q_basis"].startswith("implied by option prices")
    assert gap["variance_ratio_q_over_p"] > 0


# ── Q calibration ───────────────────────────────────────────────────────────────────────────────────────────────
def _quotes(law, forward=100.0, t=30 / 365, strikes=(86, 89, 92, 95, 98, 100, 102, 105, 108, 111, 114), half=0.001):
    out = []
    for k in strikes:
        side = "CE" if k >= forward else "PE"
        p = pricing.price(law, forward, float(k), t, R, side)
        out.append({"strike": float(k), "side": side, "bid": p - half, "ask": p + half})
    return out


def test_calibration_recovers_the_prices_and_reports_its_fit():
    t = 30 / 365
    res = pricing.calibrate_q(_quotes(LAW), forward=100.0, years=t, rate=R, atm_iv=0.14)
    assert res["state"] == "OK" and res["quotes"] == 11 and res["basis"].startswith("implied by option prices")
    assert res["rmse_rupees"] < 0.01 and res["inside_spread"] == 1.0
    assert res["law"]["sigma"] == pytest.approx(LAW.sigma, abs=0.02)
    assert pricing.calibrate_q(_quotes(LAW)[:4], forward=100.0, years=t, rate=R, atm_iv=0.14)["state"] == "NOT ENOUGH DATA"


def test_stability_needs_three_fits():
    fit = {"state": "OK", "law": {"sigma": 0.1, "lam": 2.0, "m": -0.02, "s": 0.04}, "bounds_hit": [], "identified": True,
           "jump_share_of_variance": 0.2}
    assert pricing.stability([fit, fit])["state"] == "NOT ENOUGH DATA"
    st = pricing.stability([fit, {**fit, "law": {**fit["law"], "lam": 4.0}}, fit])
    assert st["fits"] == 3 and st["params"]["lam"]["max"] == 4.0 and st["params"]["sigma"]["sd"] == pytest.approx(0)


# ── surface ─────────────────────────────────────────────────────────────────────────────────────────────────────
SMILE = (0.14, -0.30, 1.5)          # a + b k + c k^2: a put skew


def _smile_iv(k):
    a, b, c = SMILE
    return a + b * k + c * k * k


def _chain(forward=25000.0, t=7 / 365, step=100.0, n=20, half=0.25, oi=10_000):
    rows = []
    for i in range(-n, n + 1):
        k_ = forward + i * step
        iv = _smile_iv(math.log(k_ / forward))
        for side in ("CE", "PE"):
            p = of.black76_price(forward, k_, t, iv, R, side)
            rows.append({"strike": k_, "side": side, "bid": round(p - half, 2), "ask": round(p + half, 2), "oi": oi})
    return rows


def test_parity_forward_and_smile_fit_recover_the_chain():
    t = 7 / 365
    e = sf.expiry_surface(_chain(t=t), years=t, rate=R, min_oi=0)
    assert e["state"] == "OK" and e["forward"]["basis"] == "PARITY"
    assert e["forward"]["forward"] == pytest.approx(25000.0, abs=1.0)
    assert e["atm_iv"] == pytest.approx(0.14, abs=0.002) and e["fit"]["b"] == pytest.approx(-0.30, abs=0.05)
    assert e["rr25"] < 0 and e["bf25"] > 0          # puts dearer than calls; wings above ATM
    kc = sf.delta_k(e["fit"], 0.25)
    assert sf._fwd_delta(kc, sf.smile_iv(e["fit"], kc), t) == pytest.approx(0.25, abs=1e-6)
    assert sf.smile_iv(e["fit"], e["fit"]["k_max"] + 0.01) is None      # never extrapolated


def test_quality_filter_and_thin_chain():
    rows = _chain()
    rows[40] = {**rows[40], "bid": None}
    rows[41] = {**rows[41], "bid": 1.0, "ask": 3.0}
    rows[42] = {**rows[42], "oi": 10}
    base, base_flags = sf.clean_quotes(_chain(), max_rel_spread=0.10, min_oi=500)
    good, flags = sf.clean_quotes(rows, max_rel_spread=0.10, min_oi=500)
    assert flags["NO_QUOTE"] == base_flags.get("NO_QUOTE", 0) + 1 and flags["LOW_OI"] == 1
    assert flags["WIDE_SPREAD"] == base_flags.get("WIDE_SPREAD", 0) + 1 and len(good) < len(base)
    thin = sf.expiry_surface(_chain(n=1), years=7 / 365, rate=R, min_oi=0)
    assert thin["state"] == "NOT ENOUGH DATA"


def test_term_structure_and_iv_rank():
    exps = {"a": {"state": "OK", "years": 10 / 365, "atm_iv": 0.12}, "b": {"state": "OK", "years": 40 / 365, "atm_iv": 0.15}}
    term = sf.term_structure(exps)
    assert term["slope_per_30d"] == pytest.approx(3.0)
    assert 0.12 < term["cm30_atm_iv"] < 0.15
    assert sf.iv_rank([0.1] * 30)["state"] == "NOT ENOUGH DATA"
    r = sf.iv_rank([0.10 + 0.001 * i for i in range(100)] + [0.15])
    assert r["state"] == "OK" and r["percentile"] == pytest.approx(0.5) and r["rank"] == pytest.approx(0.5, abs=0.01)


def test_cache_round_trip(tmp_path):
    p = sf.write_cache(tmp_path, "2026-10-23", "NIFTY", {"snapshots": {"x": {"atm": 0.1}}})
    assert p.name == "NIFTY.json.gz" and "quant_surface" in p.parts
    assert sf.read_cache(tmp_path, "2026-10-23", "NIFTY")["snapshots"] == {"x": {"atm": 0.1}}
    assert sf.read_cache(tmp_path, "2026-10-24", "NIFTY") is None


def test_archive_reader_groups_rows_by_snapshot(tmp_path):
    import json
    (tmp_path / "chain_snapshots.jsonl").write_text(
        json.dumps({"snapshot_id": 1, "symbol": "NIFTY", "expiry": "2026-10-27", "captured_at": "2026-10-23T10:00:00+05:30",
                    "spot": 25000, "source": "KITE_LIVE"}) + "\n" +
        json.dumps({"snapshot_id": 2, "symbol": "BANKNIFTY", "expiry": "2026-10-27",
                    "captured_at": "2026-10-23T10:00:00+05:30", "spot": 55000}) + "\n")
    (tmp_path / "chain_rows.jsonl").write_text("\n".join(json.dumps({"snapshot_id": s, "strike": 25000, "side": "CE",
                                                                     "bid": 10, "ask": 11, "oi": 5}) for s in (1, 2, 1)))
    day = sf.load_archive(tmp_path, "NIFTY")
    assert list(day) == ["2026-10-23T10:00:00+05:30"]
    assert len(day["2026-10-23T10:00:00+05:30"]["2026-10-27"]["quotes"]) == 2


# ── pricer checks ───────────────────────────────────────────────────────────────────────────────────────────────
def test_round_trip_solver_states_and_parity():
    t = 7 / 365
    good, _ = sf.clean_quotes(_chain(t=t), min_oi=0)
    rt = [r for r in pc.round_trip(good, 25000.0, t, R) if r.get("iv")]
    assert max(abs(r["err_rupees"]) for r in rt) < 1e-6
    assert pc.solver_state(1.0, 25000.0, 24000.0, t, R, "CE") == "BELOW_INTRINSIC"
    assert pc.solver_state(100.0, 25000.0, 25000.0, t, R, "CE") == "SOLVED"
    table = pc.solver_table(good, 25000.0, t, R, 0.14)
    assert ("ATM", "3-7 days") in table
    res = pc.parity_residuals(good, {"future": 25000.0, "spot_at_rate": 24900.0 * math.exp(R * t)}, t, R)
    assert max(abs(v) for v in res["future"]) < 0.6 and min(abs(v) for v in res["spot_at_rate"]) > 20


def test_greeks_match_finite_differences():
    worst = pc.greeks_check()
    assert worst["delta"]["abs"] < 1e-5 and worst["vega"]["rel"] < 1e-4 and worst["theta_per_day"]["rel"] < 1e-3
    assert worst["gamma"]["rel"] < 1e-2


def test_buckets():
    assert pc.tte_bucket(0.5 / 365) == "expiry day" and pc.tte_bucket(40 / 365) == "over 30 days"
    assert pc.moneyness_bucket(pc.moneyness_z(80.0, 100.0, 0.1, 0.2, "CE")) == "deep ITM"
    assert pc.moneyness_bucket(pc.moneyness_z(80.0, 100.0, 0.1, 0.2, "PE")) == "deep OTM"


def test_out_of_sample_errors_vanish_when_nothing_changed():
    t = 7 / 365
    chain = _chain(t=t)
    train = sf.expiry_surface(chain, years=t, rate=R, min_oi=0)
    good, _ = sf.clean_quotes(chain, min_oi=0)
    rows = pc.oos_errors(train, None, good, forward=train["forward"]["forward"], years=t, rate=R)
    summ = pc.summarise_oos(rows)
    assert summ["all"]["surface"]["median_half_spreads"] < 0.5
    assert summ["all"]["merton"] is None
    at_money = min(rows, key=lambda r: abs(r["strike"] - 25000.0))
    assert abs(at_money["flat"]) <= at_money["half"]


def test_model_vs_market_read():
    t = 7 / 365
    smile = sf.expiry_surface(_chain(t=t), years=t, rate=R, min_oi=0)
    fc = {"state": "OK", "method": "har_rv", "variance": 0.006 ** 2, "variance_se": 0.000005, "days": 120}
    p = of.black76_price(25000.0, 25300.0, t, _smile_iv(math.log(25300 / 25000)) + 0.01, R, "CE")
    read = pc.model_vs_market(side="CE", strike=25300.0, bid=p - 0.5, ask=p + 0.5, forward=25000.0, years=t, rate=R,
                              smile=smile, forecast=fc, hold_years=1 / 365)
    assert read["state"] == "OK" and read["label"] == "MODEL"
    assert read["vs_surface_vol_points"] == pytest.approx(1.0, abs=0.3)
    assert read["theta_over_hold_rupees"] < 0 and read["change_surface_rupees"] != read["change_flat_iv_rupees"]
    assert read["vs_forecast"]["state"] == "OK" and read["smile_points"] >= sf.MIN_POINTS
    thin = sf.expiry_surface(_chain(t=t, n=1), years=t, rate=R, min_oi=0)
    assert pc.model_vs_market(side="CE", strike=25300.0, bid=p - 0.5, ask=p + 0.5, forward=25000.0, years=t, rate=R,
                              smile=thin, forecast=fc, hold_years=1 / 365)["state"] == "NOT ENOUGH DATA"


def test_price_command_prints_both_models(capsys):
    assert entry.main(["price", "--forward", "25000", "--strike", "25200", "--days", "7", "--iv", "0.14", "--side", "CE",
                       "--rate", "0.055", "--jump-rate", "3", "--jump-mean", "-0.03", "--jump-sd", "0.04"]) == 0
    out = capsys.readouterr().out
    assert "Black-76" in out and "Merton" in out and "Never a gate" in out


def test_surface_command_on_an_archive_day(tmp_path, capsys):
    import json
    when = "2026-10-23T10:00:00+05:30"
    (tmp_path / "chain_snapshots.jsonl").write_text(json.dumps(
        {"snapshot_id": 1, "symbol": "NIFTY", "expiry": "2026-10-27", "captured_at": when, "spot": 25000}) + "\n")
    t = sf.years_to_expiry(datetime.fromisoformat(when), datetime(2026, 10, 27).date(), index=True)
    rows = [{**q, "snapshot_id": 1} for q in _chain(t=t)]
    (tmp_path / "chain_rows.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    assert entry.main(["surface", "--archive", str(tmp_path), "--symbol", "NIFTY", "--at", "09:59", "--min-oi", "0",
                       "--rate", "0.055", "--save", str(tmp_path / "root")]) == 0
    out = capsys.readouterr().out
    assert "2026-10-27: forward 2500" in out and "RR25" in out and "saved" in out


def test_anchored_models_follow_a_parallel_move_of_the_smile():
    t = 7 / 365
    train = sf.expiry_surface(_chain(t=t), years=t, rate=R, min_oi=0)
    shifted = []
    for i in range(-20, 21):
        k_ = 25000.0 + 100 * i
        iv = _smile_iv(math.log(k_ / 25000.0)) + 0.02
        for side in ("CE", "PE"):
            p = of.black76_price(25000.0, k_, t, iv, R, side)
            shifted.append({"strike": k_, "side": side, "bid": p - 0.25, "ask": p + 0.25, "mid": p})
    rows = pc.oos_errors(train, None, shifted, forward=25000.0, years=t, rate=R, test_atm=0.16)
    summ = pc.summarise_oos(rows)
    assert summ["all"]["anchored"]["median_half_spreads"] < 0.5 < summ["all"]["surface"]["median_half_spreads"]
    law = pricing.anchored(LAW, 25000.0, t, R, 0.20)
    assert pricing.price(law, 25000.0, 25000.0, t, R, "CE") == pytest.approx(
        of.black76_price(25000.0, 25000.0, t, 0.20, R, "CE"), rel=1e-6)
    assert (law.lam, law.m, law.s) == (LAW.lam, LAW.m, LAW.s)
    assert pricing.anchored(pricing.MertonQ(0.1, 50.0, -0.3, 0.4), 25000.0, t, R, 0.05) is None


def test_thin_smile_falls_back_to_the_quadratic():
    t = 7 / 365
    pts = sf.smile_points(sf.clean_quotes(_chain(t=t, n=4), min_oi=0)[0], 25000.0, t, R)
    assert sf.MIN_POINTS <= len(pts) < sf.RICH_POINTS and sf.fit_smile(pts, t)["degree"] == 2
    assert sf.expiry_surface(_chain(t=t), years=t, rate=R, min_oi=0)["fit"]["degree"] == sf.SMILE_DEGREE
