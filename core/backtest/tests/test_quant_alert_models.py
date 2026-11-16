"""Quant engine, per-alert research models (owner 16 Nov 2026): P(target before stop) on the option premium path, the
realised-volatility forecast against implied, and the per-instrument time-of-day profile. Fixed seeds, synthetic bars.
Research outputs only: none of these is imported by the live lane."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import numpy as np

from backtest.quant import first_passage as fp
from backtest.quant import seasonality as tod
from backtest.quant import volatility as vol


def _walk(n, sd, seed, start=100.0, intrabar=0.3):
    g = np.random.default_rng(seed)
    out, c = [], start
    for _ in range(n):
        nc = c * math.exp(g.normal(0, sd))
        wig = abs(g.normal(0, sd * intrabar))
        out.append({"open": c, "high": max(c, nc) * math.exp(wig), "low": min(c, nc) * math.exp(-wig), "close": nc})
        c = nc
    return out


def test_driftless_premium_with_symmetric_levels_is_near_even():
    bars = _walk(3000, 0.01, 1, intrabar=0.0)
    res = fp.target_before_stop(entry=100, stop=100 * math.exp(-0.05), target=100 * math.exp(0.05), hold_bars=400,
                                option_bars=bars, n_paths=8000, seed=2, scheme="iid", rule="stop_first")
    assert res["state"] == "OK" and res["basis"] == fp.OPTION_PREMIUM and res["label"] == "SIMULATED"
    assert abs(res["p_target_first"] - res["p_stop_first"]) < 0.1 and res["p_neither_in_hold"] < 0.05
    again = fp.target_before_stop(entry=100, stop=100 * math.exp(-0.05), target=100 * math.exp(0.05), hold_bars=400,
                                  option_bars=bars, n_paths=8000, seed=2, scheme="iid", rule="stop_first")
    assert again == res


def test_a_bar_touching_both_levels_follows_the_house_rule():
    assert fp.ambiguous_bar_rule() == "stop_first"
    wide = [{"open": 100, "high": 100 * 1.5, "low": 100 / 1.5, "close": 100.0}] * 400
    res = fp.target_before_stop(entry=100, stop=90, target=110, hold_bars=3, option_bars=wide, n_paths=500, seed=1)
    assert res["p_stop_first"] == 1.0 and res["share_ambiguous_bars"] == 1.0 and res["ambiguous_rule"] == "stop_first"


def test_thin_history_and_bad_levels():
    res = fp.target_before_stop(entry=100, stop=80, target=130, hold_bars=10, option_bars=_walk(50, 0.01, 3), seed=1)
    assert res["state"] == "NOT ENOUGH DATA" and res["history_bars"] == 49
    assert fp.target_before_stop(entry=100, stop=120, target=130, hold_bars=10, option_bars=[], seed=1)["state"] == "INVALID"
    nan_bars = _walk(400, 0.01, 4) + [{"high": float("nan"), "low": 1, "close": 1}]
    assert fp.target_before_stop(entry=100, stop=80, target=130, hold_bars=10, option_bars=nan_bars, seed=1)["state"] == "OK"


def test_underlying_fallback_is_labelled_with_what_it_misses():
    under = _walk(2000, 0.001, 5, start=24000)
    res = fp.target_before_stop_underlying(entry=100, stop=80, target=130, hold_bars=60, delta=-0.5,
                                           underlying_price=24000, underlying_bars=under, n_paths=4000, seed=6)
    assert res["basis"] == fp.UNDERLYING and res["note"] == "underlying-based approximation"
    assert any("theta" in m for m in res["missing_effects"]) and any("gamma" in m for m in res["missing_effects"])
    from backtest.quant.jump import MertonParams
    law = MertonParams.physical(mu=0.0, sigma=0.15, lam=10, m=-0.01, s=0.02)
    mj = fp.target_before_stop_underlying(entry=100, stop=80, target=130, hold_bars=60, delta=0.5, underlying_price=24000,
                                          merton=law, bar_years=1 / (252 * 375), n_paths=4000, seed=6)
    assert mj["state"] == "OK" and mj["model"].startswith("merton")


def test_har_forecast_tracks_a_persistent_rv_series_and_thin_data_is_refused():
    g = np.random.default_rng(7)
    lv = np.zeros(400)
    for t in range(1, 400):
        lv[t] = 0.95 * lv[t - 1] + 0.2 * g.standard_normal()
    rv = 1e-4 * np.exp(lv)
    f = vol.har_forecast(rv)
    assert f["state"] == "OK" and f["fit_rows"] > 300
    assert abs(math.log(f["variance"]) - math.log(rv[-5:].mean())) < 1.0
    assert vol.har_forecast(rv[:50])["state"] == "NOT ENOUGH DATA"
    ew = vol.ewma_variance(np.random.default_rng(1).normal(0, 0.01, 2000))
    assert abs(ew["variance"] / 1e-4 - 1) < 0.5
    assert vol.hold_forecast(rv[:10], hold_share=0.2)["state"] == "NOT ENOUGH DATA"


def test_daily_realized_sums_squared_intraday_returns():
    bars = [{"ts": f"2025-01-06T09:{15 + i:02d}:00+05:30", "close": c} for i, c in enumerate([100, 101, 100])]
    (day, rv, n), = vol.daily_realized(bars)
    assert day == "2025-01-06" and n == 2
    assert math.isclose(rv, math.log(1.01) ** 2 + math.log(100 / 101) ** 2)


def test_implied_against_forecast_compares_variance_over_the_hold_never_rupees():
    hold_years = 1 / 252 * 0.25
    forecast = {"state": "OK", "method": "har_rv", "variance": (0.10 ** 2) * hold_years, "variance_se": 1e-7}
    rich = vol.implied_vs_forecast(iv=0.20, hold_years=hold_years, forecast=forecast, spot=24000, strike=24000,
                                   years_to_expiry=5 / 365, rate=0.065, side="CE", bid=99, ask=101, atm_iv=0.19,
                                   event_in_hold=True)
    assert rich["state"] == "OK" and rich["read"].startswith("implied above forecast")
    assert rich["gamma_theta_rupees_per_unit"] < 0 and rich["spread_rupees_per_unit"] == 2
    assert any("event" in c for c in rich["caveats"]) and any("skew" in c for c in rich["caveats"])
    cheap = vol.implied_vs_forecast(iv=0.05, hold_years=hold_years, forecast=forecast, spot=24000, strike=24000,
                                    years_to_expiry=5 / 365, rate=0.065, side="PE", forward=24050)
    assert cheap["read"].startswith("implied below forecast") and cheap["gamma_theta_rupees_per_unit"] > 0
    assert vol.implied_vs_forecast(iv=0.2, hold_years=hold_years, forecast={"state": "NOT ENOUGH DATA"}, spot=1,
                                   strike=1, years_to_expiry=1, rate=0, side="CE")["state"] == "NOT ENOUGH DATA"


def _u_shaped_bars(sessions=45, seed=9):
    g = np.random.default_rng(seed)
    out = []
    day = date(2025, 1, 6)
    made = 0
    while made < sessions:
        if day.weekday() < 5:
            c = 100.0
            for k in range(75):                       # 5-minute bars 09:15 .. 15:25
                at = datetime(day.year, day.month, day.day, 9, 15) + timedelta(minutes=5 * k)
                sd = 0.004 if k < 3 or k > 71 else 0.001
                nc = c * math.exp(g.normal(0, sd))
                out.append({"ts": at.isoformat() + "+05:30", "open": c, "high": max(c, nc) * (1 + sd / 3),
                            "low": min(c, nc) * (1 - sd / 3), "close": nc})
                c = nc
            made += 1
        day += timedelta(days=1)
    return out


def test_time_of_day_profile_is_per_bucket_with_counts_and_confidence():
    prof = tod.profile(_u_shaped_bars(), minutes=5, min_obs=20, instrument="NIFTY 50")
    rows = prof["buckets"]
    assert prof["label"] == "MODEL" and prof["instrument"] == "NIFTY 50"
    ok = {k: r for k, r in rows.items() if "median_range" in r}
    assert "09:15" in ok and "12:00" in ok
    assert ok["09:15"]["median_range"] > 2 * ok["12:00"]["median_range"]
    assert ok["09:15"]["confidence"] in ("LOW", "MEDIUM", "HIGH") and ok["09:15"]["sessions"] >= 20
    assert abs(sum(r["variance_share"] for r in ok.values()) - 1.0) < 1e-9
    mid = ok["12:00"]["median_range"]
    first = tod.normalise(prof, "2025-03-03T12:00:00+05:30", high=100 * math.exp(3 * mid), low=100.0)
    assert first["state"] == "OK" and abs(first["ratio_to_bucket_median"] - 3.0) < 1e-9
    early = tod.normalise(prof, "2025-03-03T09:15:00+05:30", high=100 * math.exp(3 * mid), low=100.0)
    assert early["ratio_to_bucket_median"] < 1.5          # 3x the midday candle is ordinary at the open
    thin = tod.profile(_u_shaped_bars(sessions=5), minutes=5, min_obs=20)
    assert all(r["confidence"] == "NOT ENOUGH DATA" for r in thin["buckets"].values())
    assert tod.normalise(thin, "2025-03-03T12:00:00+05:30", 101, 100)["state"] == "NOT ENOUGH DATA"
    share = tod.hold_variance_share(prof, ["12:00", "12:05"])
    assert share["state"] == "OK" and 0 < share["share"] < 0.1
