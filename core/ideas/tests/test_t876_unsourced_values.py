"""T-876 (industry-standard audit 16 Oct 2026): unsourced trading values are config keys labelled UNCALIBRATED, the
breakout and long-high levels are wired to what their labels say, prices use the instrument's own tick, the index strike
chooser follows its config key, and option relative volume is time-of-day (unknown fails closed)."""
from __future__ import annotations

import copy
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest

from ideas.ideas import equity as eq
from ideas.ideas import rvol, staged
from ideas.ideas.equity import DailyContext, EquitySetup, daily_contexts, find_setups, find_trigger, flash_levels
from ideas.ideas.options import Contract, find_intraday_signal, premium_levels, round_premium
from ideas.ideas.params import DEFAULT_PATH, load_params
from ideas.ideas.series import IST, Bar
from ideas.watch_market import parse_instruments

PARAMS = load_params()
RAW = DEFAULT_PATH.read_text(encoding="utf-8")
UNCAL = "UNCALIBRATED (T-876): no primary source; change only through a recorded replay study"


def ctx(**overrides) -> DailyContext:
    base = dict(symbol="TEST", session=date(2026, 9, 30), open=100, high=102, low=98, close=101, volume=1000,
                ema9=101.5, ema20=100, ema50=95, ema200=80, rsi=60, atr=4, macd_hist=-1, volume_ratio=2.0,
                avg_volume20=1000, turnover_cr=50, hh20=103, hh50=110, hh252=120, ll20=90, ll50=85, low3=97,
                high3=103, ret20=0.05, sessions=300)
    base.update(overrides)
    return DailyContext(**base)


def with_(params: dict, path: str, value) -> dict:
    out = copy.deepcopy(params)
    node = out
    *head, last = path.split(".")
    for key in head:
        node = node[key]
    node[last] = value
    return out


def daily(n: int, start=date(2025, 1, 1)) -> list[Bar]:
    """n weekday daily bars, rising highs with a dip so different lookbacks give different highs."""
    out, day, i = [], start, 0
    while len(out) < n:
        if day.weekday() < 5:
            high = 100 + (i % 37) + i * 0.01
            out.append(Bar(datetime.combine(day, time(9, 15), IST), high - 2, high, high - 4, high - 1, 1e6))
            i += 1
        day += timedelta(days=1)
    return out


# --- 1. setup score, volume pace and universe filters: config keys labelled UNCALIBRATED -------------------------------
def test_score_weights_and_pace_exponent_live_in_config_labelled_uncalibrated():
    score = PARAMS["equity"]["setup_score"]
    assert (score["volume_points"], score["stacked_points"], score["unstacked_points"], score["rsi_points"],
            score["proximity_points"], score["extreme_points"], score["rsi_centre_buy"], score["rsi_centre_sell"]) \
        == (30, 25, 12, 15, 20, 10, 63, 37)   # values unchanged (no behaviour change without the replay study)
    # T-3010 (owner decision 6 Nov 2026): the pace exponent left UNCALIBRATED: 0.87, VALIDATED_BY_FIT (T-1023 fit)
    assert PARAMS["equity"]["volume_pace_exponent"] == 0.87
    line = next(i for i, l in enumerate(RAW.splitlines()) if "volume_pace_exponent" in l and not l.lstrip().startswith("#"))
    assert "VALIDATED_BY_FIT" in "\n".join(RAW.splitlines()[max(0, line - 2):line + 1])
    for key in ("min_price: 50", "min_avg_turnover_cr: 5", "min_equity_score: 60"):
        line = next(i for i, l in enumerate(RAW.splitlines()) if key in l and not l.lstrip().startswith("#"))
        window = "\n".join(RAW.splitlines()[max(0, line - 2):line + 1])
        assert UNCAL in window, key
    assert UNCAL in RAW[RAW.index("setup_score:") - 600:RAW.index("setup_score:")]


def test_the_score_is_read_from_config():
    base = find_setups(ctx(), PARAMS)[0]
    heavier = find_setups(ctx(), with_(PARAMS, "equity.setup_score.stacked_points", 40))[0]
    assert heavier.score == pytest.approx(base.score + 15)   # old code ignored the config (literal 25)


def test_the_score_reason_says_uncalibrated():
    reasons = " | ".join(find_setups(ctx(), PARAMS)[0].reasons)
    assert "UNCALIBRATED weights" in reasons and "inbox minimum 60 (UNCALIBRATED)" in reasons


def bar15(i: int, o, h, l, c, v) -> Bar:
    return Bar(datetime.combine(date(2026, 10, 1), time(9, 15), IST) + timedelta(minutes=15 * i), o, h, l, c, v)


def test_volume_pace_exponent_is_read_from_config():
    setup = EquitySetup("TEST", "BUY", "BREAKOUT", date(2026, 9, 30), 103.0, 0.5, 70.0, ("r",), ctx())
    bars = [bar15(0, 101, 104, 100, 103.8, 400)]
    pace_default = find_trigger(setup, bars, PARAMS, 15).volume_pace
    pace_linear = find_trigger(setup, bars, with_(PARAMS, "equity.volume_pace_exponent", 1.0), 15).volume_pace
    # T-906 (SSOT-08): 1 Oct 2026 is in the closing-auction era, so the F&O stock session is 09:15-15:15 = 360 minutes
    # (config/session_schedule.yaml CM_CAS), not the old literal 375
    assert pace_default == pytest.approx(round(400 / (1000 * (15 / 360) ** 0.87), 2))   # T-3010: the fitted 0.87
    assert pace_linear == pytest.approx(round(400 / (1000 * (15 / 360)), 2)) and pace_linear != pace_default


def test_volume_pace_session_length_is_read_from_the_schedule(monkeypatch):
    from ideas.ideas import equity
    assert equity.session_minutes(date(2026, 10, 1)) == 360 and equity.session_minutes(date(2026, 7, 1)) == 375
    assert not hasattr(equity, "SESSION_MINUTES")
    setup = EquitySetup("TEST", "BUY", "BREAKOUT", date(2026, 9, 30), 103.0, 0.5, 70.0, ("r",), ctx())
    monkeypatch.setattr(equity, "session_minutes", lambda day: None)   # no schedule era: no pace, no trigger (fails closed)
    assert find_trigger(setup, [bar15(0, 101, 104, 100, 103.8, 400)], PARAMS, 15) is None


# --- 2. tick: the instrument's own tick_size, 0.05 only as a labelled fallback -------------------------------------
def test_stock_levels_use_the_instrument_tick_and_label_the_fallback():
    target, stop = flash_levels("BUY", 1000.03, ctx(atr=13.37, tick_size=0.1), PARAMS)
    assert (target, stop) == (1025.0, 980.0)                                  # raw 1025.03 / 979.975 on the 0.1 tick
    # T-1548: no catalogue tick -> NSE's price-band tick of the close (NSE/CMTR/67133), not a flat 0.05
    assert flash_levels("BUY", 1000.03, ctx(atr=13.37, close=999.0), PARAMS) == (1025.05, 980.0)     # 250-1,000: 0.05
    assert flash_levels("BUY", 1000.03, ctx(atr=13.37, close=1200.0), PARAMS) == (1025.0, 980.0)     # >1,000: 0.10
    assert any("fallback" in r for r in find_setups(ctx(), PARAMS)[0].reasons)
    assert not any("fallback" in r for r in find_setups(ctx(tick_size=0.05), PARAMS)[0].reasons)


def test_the_tick_fallback_follows_the_nse_cm_price_bands():
    """T-1548: NSE/CMTR/67133 (13 Mar 2025, effective 15 Apr 2025). The old flat 0.05 put a Rs 1,200 stock's levels
    off its 0.10 tick (e.g. 1025.05)."""
    bands = [(249.99, 0.01), (250.0, 0.05), (1000.0, 0.05), (1000.05, 0.10), (5000.0, 0.10), (5000.5, 0.50),
             (10000.0, 0.50), (10001.0, 1.00), (20000.0, 1.00), (20005.0, 5.00)]
    assert [(p, eq.nse_equity_tick(p)) for p, _ in bands] == bands
    assert eq.round_level(1025.03, ctx(close=1200.0)) == 1025.0
    assert eq.round_level(1025.03, ctx(close=1200.0, tick_size=0.05)) == 1025.05   # the catalogue tick always wins
    assert eq.round_level(101.234, ctx(close=101.0)) == 101.23


def test_catalogue_tick_reaches_the_daily_context():
    eq.set_instrument_ticks({"TICKY": 0.1})
    try:
        assert daily_contexts("TICKY", daily(30))[-1].tick_size == 0.1
        assert daily_contexts("OTHER", daily(30))[-1].tick_size is None
    finally:
        eq.set_instrument_ticks({})


def test_watch_market_rows_carry_the_kite_tick_size():
    header = "instrument_token,tradingsymbol,name,expiry,strike,lot_size,instrument_type,segment,exchange,tick_size\n"
    rows = parse_instruments(header + "123,ABC,ABC,,0,1,EQ,NSE,NSE,0.01\n", date(2026, 10, 1))
    assert rows[0]["tick_size"] == 0.01


def test_option_premiums_use_the_contract_tick():
    assert round_premium(42.37, round_down=True, tick=0.1) == 42.3 and round_premium(42.37, round_down=True) == 42.35
    contract = Contract("APLAPOLLO26OCT2140PE", 1, "APLAPOLLO", date(2026, 10, 27), 2140.0, "PE", 350, tick_size=1.0)
    levels = premium_levels(51.0, 2159.9, 2181.6, contract, datetime(2026, 10, 1, 10, 50, tzinfo=IST), PARAMS)
    assert all(v == int(v) for v in (levels.stop, *levels.targets))
    inputs = {"entry": 51.0, "spot": 2159.9, "atr": 30.0, "strike": 2140.0, "years": 26 / 365,
              "risk_free_rate": 0.052, "option_type": "PE", "stop_atr": 0.44, "target_atr": [0.28, 0.52, 0.76],
              "min_risk_pct": 12.0}
    coarse = staged.levels_from_inputs({**inputs, "tick_size": 1.0})
    assert coarse is not None and all(v == int(v) for v in (coarse[0], *coarse[1]))
    assert staged.levels_from_inputs(inputs) != coarse   # stored inputs without a tick keep the 0.05 fallback


# --- 3. index strike chooser follows staged.index_strike_rule ------------------------------------------------------
def chain(expiry=date(2026, 10, 20)) -> list[Contract]:
    return [Contract(f"NIFTY{k}{t}", k, "NIFTY", expiry, float(k), t, 75)
            for k in range(22500, 23001, 100) for t in ("CE", "PE")]


def test_index_strike_config_and_code_agree():
    assert PARAMS["staged"]["index_strike_rule"] == "first_itm"
    pick = lambda side, rule: staged.choose_staged_contract(  # noqa: E731
        chain(), 22757, side, date(2026, 10, 14), 100, {**PARAMS["staged"], "index_strike_rule": rule}, True).strike
    assert (pick("CE", "first_itm"), pick("PE", "first_itm")) == (22700, 22800)
    # the old code ignored the config and always picked in the money
    assert (pick("CE", "first_otm"), pick("PE", "first_otm")) == (22800, 22700)
    with pytest.raises(ValueError):
        pick("CE", "atm")


# --- 4. hh20 / ll20: the configured breakout lookback -------------------------------------------------------------
def test_breakout_level_and_reason_follow_lookback_sessions():
    bars = daily(90)
    highs = [b.high for b in bars]
    c10 = daily_contexts("T", bars, lookback=10)[-1]
    assert c10.breakout_high == max(highs[-10:]) and c10.breakout_high != c10.hh20
    params10 = with_(PARAMS, "equity.breakout.lookback_sessions", 10)
    probe = ctx(breakout_high=c10.breakout_high, breakout_low=50.0, breakout_lookback=10,
                close=c10.breakout_high - 1, atr=4)
    breakout = next(s for s in find_setups(probe, params10) if s.family == "BREAKOUT")
    assert breakout.trigger == round(c10.breakout_high, 2) and "10-session high" in breakout.reasons[0]
    with pytest.raises(ValueError):   # a context built for another lookback is never used silently
        find_setups(probe, PARAMS)


# --- 5. the long high is a 52-week high only with 252 sessions ------------------------------------------------------
def test_long_high_is_named_by_the_sessions_used():
    short = daily_contexts("T", daily(60))[-1]
    assert short.hh252_sessions == 60 and short.long_high_label == "60-session high"
    assert daily_contexts("T", daily(260))[-1].long_high_label == "52-week high"
    probe = ctx(hh252_sessions=60, sessions=60)
    text = " | ".join(find_setups(probe, PARAMS)[0].reasons)
    assert "60-session high" in text and "52-week" not in text


# --- 6. option relative volume: time of day, unknown fails closed --------------------------------------------------
def five(day: date, i: int, o, h, l, c, v) -> Bar:
    return Bar(datetime.combine(day, time(9, 15), IST) + timedelta(minutes=5 * i), o, h, l, c, v)


def history(volume_at_slot7: float, days=(date(2026, 9, 25), date(2026, 9, 28), date(2026, 9, 29),
                                          date(2026, 9, 30))) -> list[Bar]:
    return [five(d, i, 2170, 2171, 2169, 2170, volume_at_slot7 if i == 7 else 5000) for d in days for i in range(12)]


def pe_session() -> tuple[DailyContext, list[Bar]]:
    prev = ctx(close=2190, ema9=2191, macd_hist=-7, low=2181.6, high=2224)
    day = date(2026, 10, 1)
    bars = [five(day, 0, 2187, 2196, 2180, 2194, 20000)] + [five(day, i, 2178, 2180, 2163, 2172, 5000) for i in range(1, 6)]
    bars += [five(day, 6, 2172, 2175, 2168, 2170, 4000), five(day, 7, 2170, 2171, 2154, 2159, 20000),
             five(day, 8, 2159, 2160, 2150, 2152, 9000)]
    return prev, bars


def test_intraday_volume_surge_is_time_of_day_and_unknown_fails_closed():
    prev, bars = pe_session()
    day = bars[0].session
    assert find_intraday_signal(prev, bars, PARAMS) is None          # no profile: the old session mean never used
    quiet = rvol.profile_for(history(5000), day, PARAMS)
    signal = find_intraday_signal(prev, bars, PARAMS, profile=quiet)
    assert signal.bar == bars[7] and signal.volume_ratio == 4.0 and "09:50 average of the last 4 sessions" in \
        " ".join(signal.reasons)
    # 20000 is 4.6x the session mean (the old rule fired) but normal for that time of day: no signal now
    busy = rvol.profile_for(history(20000), day, PARAMS)
    assert find_intraday_signal(prev, bars, PARAMS, profile=busy) is None


def test_profile_needs_min_sessions():
    day = date(2026, 10, 1)
    assert rvol.profile_for(history(5000, days=(date(2026, 9, 30), date(2026, 9, 29))), day, PARAMS) is None
    assert rvol.relative_volume(1.0, time(9, 50), None)[0] is None


def test_staged_immediate_entry_needs_a_volume_profile():
    import ideas.tests.test_t361_closed_bar_staged as t361
    bars = t361.f013_session()   # the old session-mean rule took an immediate entry at 09:55 here
    assert staged.find_breakout_at(t361.PREV, bars, "CE", t361.STAGED, profile=None) is None   # unknown: fails closed
    flat = rvol.build_slot_profile([Bar(b.ts - timedelta(days=d), b.open, b.high, b.low, b.close, 1000)
                                    for d in (1, 2, 3) for b in bars], bars[0].session, 5, 5, 3)
    assert staged.find_breakout_at(t361.PREV, bars, "CE", t361.STAGED, profile=flat) == (t361.minute(40), 101.78)


def test_unknown_profile_never_withdraws_a_stored_staged_idea():
    from ideas.ideas.service import IdeasService
    stored = [{"symbol": "XYZ", "family": "STAGED_BREAKOUT", "status": "PENDING", "idea_id": "i1"}]
    assert IdeasService._vanished_triggers("XYZ", "XYZ", ctx(), [], PARAMS["staged"],
                                          datetime(2026, 10, 1, 11, 0, tzinfo=IST), stored, None) == []
