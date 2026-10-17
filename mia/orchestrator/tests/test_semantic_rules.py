"""T-375 (audit N-003, list item 4): one rule-removal test per semantic mutation survivor of W2-N section 3.2.

Each test fails when its rule is deleted or inverted (the Agent N mutants R16 R08 G09 G10 G21 L07 A05 B02 OG03 OG08 OG12 P06
E08 I01 I03 I04 I06 I07 K03 K01). Expected values are written by hand from the rule or a closed form (comments show the
arithmetic), not read from the code. Simulated data only.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from orchestrator import alert_budget as ab
from orchestrator import indicators
from orchestrator import option_guide as og
from orchestrator import risk_budget as rb
from orchestrator.candles import Candle, CandleBuffer
from orchestrator.contracts import RiskDecision
from orchestrator.ideas import early_exit as ee
from orchestrator.ideas import liquidity, picks, risk_gate
from orchestrator.tests.test_alert_budget import alert as budget_alert
from orchestrator.tests.test_early_exit import bar as ee_bar, ctx as ee_ctx, row as ee_row
from orchestrator.tests.test_idea_risk_gate import by_name, CONFIG as GATE_CONFIG, ctx as gate_ctx, item as gate_item
from orchestrator.tests.test_option_guide import NOW as OG_NOW, cfg as og_cfg, chain_fixture, guide as og_guide
from orchestrator.tests.test_t220_index_risk import engine as risk_engine, plan as risk_plan

UTC = timezone.utc


# ── R16, R08: RiskEngine ──────────────────────────────────────────────────────────────────────────────────────────

def test_r16_weak_direction_strength_blocks_with_its_own_code():
    result = risk_engine().evaluate(replace(risk_plan(), direction_strength="WEAK"))
    assert result.decision is RiskDecision.BLOCKED and "WEAK_DIRECTION_SIGNAL" in result.blocks


@pytest.mark.parametrize("minutes,expected", [(14.9, "LAST_15_MINUTES"), (10, "LAST_15_MINUTES"), (1, "LAST_15_MINUTES"),
                                              (15, "TOO_CLOSE_TO_MARKET_CLOSE"), (20, "TOO_CLOSE_TO_MARKET_CLOSE"),
                                              (29.9, "TOO_CLOSE_TO_MARKET_CLOSE")])
def test_r08_last_fifteen_and_thirty_minute_rules(minutes, expected):
    blocks = risk_engine().evaluate(replace(risk_plan(), minutes_to_close=minutes)).blocks
    assert expected in blocks
    other = "TOO_CLOSE_TO_MARKET_CLOSE" if expected == "LAST_15_MINUTES" else "LAST_15_MINUTES"
    assert other not in blocks, "the two close-to-market rules are exclusive (15 minutes itself is the 30-minute rule)"


def test_r08_thirty_minutes_exactly_is_clear():
    blocks = risk_engine().evaluate(replace(risk_plan(), minutes_to_close=30)).blocks
    assert "LAST_15_MINUTES" not in blocks and "TOO_CLOSE_TO_MARKET_CLOSE" not in blocks


# ── G09, G10, G21: idea gate ─────────────────────────────────────────────────────────────────────────────────────

NOW = datetime.fromisoformat("2026-10-01T10:31:00+05:30")


def spread_check(bid, ask):
    quote = {"bid": bid, "ask": ask, "volume": 5000, "oi": 8000, "ltp": 10.0, "as_of": "2026-10-01T10:30:50+05:30"}
    context = gate_ctx(quote=quote, quote_required=True, now=NOW,
                       approval_quote={"max_entry_drift_percent": 10, "max_quote_age_seconds": 60})
    return by_name(risk_gate.evaluate(gate_item(price=10.0, stop=9.0, targets=(12.0, 13.0)), context, GATE_CONFIG))["bid_ask_spread"]


def test_g09_zero_bid_is_not_a_two_sided_quote():
    check = spread_check(0.0, 10.0)
    assert check["status"] == "UNAVAILABLE" and "two-sided" in check["reason"]


def test_g10_spread_is_over_the_mid_price():
    # (10 - 9) / ((10 + 9) / 2) * 100 = 10.526 -> 10.53 ; over the bid it would be 11.11
    check = spread_check(9.0, 10.0)
    assert check["value"] == 10.53 and check["status"] == "FAIL"


def test_g21_entry_equal_to_stop_has_no_rupee_risk_figure():
    # T-400: the per-trade gate helper is deleted (review M5); the sizing block keeps the rule: zero risk is unknown
    out = rb.idea_sizing({"one_r": 3000.0}, {"allowance": {}, "expectancy": {}}, entry=10.0, stop=10.0, lot_size=65)
    assert out["loss_per_lot_at_stop"] is None and out["fit"] == "UNAVAILABLE"   # never Rs 0 that "fits"


# ── L07: liquidity ───────────────────────────────────────────────────────────────────────────────────────────────

def test_l07_zero_bid_is_no_quote_not_a_wide_spread():
    limits = {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100, "min_option_oi": 500}
    contract = {"tradingsymbol": "X26OCT100CE", "option_type": "CE", "lot_size": 1000}
    leg = {"tradingsymbol": "X26OCT100CE", "bidprice": 0.0, "askPrice": 10.0, "lastPrice": 5.0,
           "totalTradedVolume": 200_000, "openInterest": 900_000}
    chain = {"symbol": "X", "source": "KITE_LIVE", "timestamp": "2026-10-06T04:59:30+00:00",
             "strikes": [{"strikePrice": 100.0, "CE": leg}]}
    quote = liquidity.build_quote(chain, contract, limits, datetime(2026, 10, 6, 5, 0, tzinfo=UTC))
    assert quote["verdict"] == "NO_QUOTE" and quote["spread_pct"] is None


# ── A05: CRITICAL alerts are never grouped ──────────────────────────────────────────────────────────────────────

def test_a05_two_critical_stop_alerts_inside_the_window_stay_two_rows():
    cfg = ab.load_config()
    stops = [budget_alert("STOP_HIT", "10:00", sec=0, eid="s1"), budget_alert("STOP_HIT", "10:00", sec=5, eid="s2")]
    groups = ab.group_alerts(stops, cfg)
    assert sorted(g["count"] for g in groups) == [1, 1] and all(g["tier"] == ab.CRITICAL for g in groups)
    actions = [budget_alert("TARGET_1_HIT", "10:00", sec=0, eid="t1"), budget_alert("TARGET_1_HIT", "10:00", sec=5, eid="t2")]
    assert [g["count"] for g in ab.group_alerts(actions, cfg)] == [2]       # the control: ACTION repeats do fold


# ── B02: lots are floored ────────────────────────────────────────────────────────────────────────────────────────

def test_b02_lots_that_fit_are_floored_not_rounded():
    # T-882: lots that fit come from the Kite live cash: Rs 10,000 / cash per lot (100 x 60 + buy charges, ~Rs 6,0xx)
    # = 1.66 lots -> 1 lot (round() would say 2)
    budget = {"one_r": None, "max_capital_per_trade_rupees": None, "live_cash": 10_000.0, "confirmed": False}
    cfg = {"allowance": {"include_costs": False, "include_slippage": False}, "expectancy": {}}
    out = rb.idea_sizing(budget, cfg, entry=100.0, stop=90.0, lot_size=60, kind="OPTION",
                         daily={"one_r_available": None, "unavailable": {}}, costs=rb.load_costs())
    assert 6000 < out["cash_per_lot"] < 6667 and round(10_000.0 / out["cash_per_lot"]) == 2
    assert out["lots_that_fit_by_cash"] == 1 and out["lots_that_fit"] == 1 and "lots_that_fit_by_risk" not in out


# ── OG03, OG08, OG12: option guide ──────────────────────────────────────────────────────────────────────────────

def _atm_row(chain=None, **kw):
    g = og_guide(chain=chain, **kw)
    return next(r for r in g["rows"] if r["position"] == "ATM"), g


def test_og03_reprice_risk_starts_from_the_ask_not_the_bid():
    row, g = _atm_row()
    cfg = og_cfg()
    exit_at = OG_NOW + timedelta(minutes=int(cfg["plan"]["default_exit_minutes"]))
    years_exit = og.years_between(exit_at, datetime(2026, 10, 13).date())
    at_stop = og.bs_price(22450.0, 22550.0, years_exit, 0.14, cfg["model"]["risk_free_rate"], "CE")
    expected = round(max(0.0, 189.5 - at_stop) * 65, 0)            # ask 189.5; the bid 188.5 would give 65 rupees less
    assert row["risk_parts"]["bs_reprice_at_exit_time"] == expected


def test_og08_open_risk_reduces_the_remaining_daily_budget():
    # T-400: the guide reads 1R available from the daily budget block (open risk included, review M1)
    from orchestrator import daily_budget
    open_leg = {"status": "OPEN", "name": "B", "side": "BUY", "kind": "OPTION", "realised_gross": 0.0,
                "entry_charges": 27.11, "partial_exit_charges": 0.0, "avg_entry": 120.0, "open_quantity": 65,
                "current_stop": 96.0}
    day = daily_budget.compute(3000.0, 1, [open_leg], og_cfg()["costs"])      # budget 3,000; open risk 1,653.90 (T-955 parts to paise)
    b = og.budget(day)
    assert b["remaining"] == 1346.10 and b["effective"] == 1346.10


def test_og12_exit_slippage_is_half_the_ask_minus_bid():
    chain = chain_fixture()
    atm = next(r for r in chain["strikes"] if r["strikePrice"] == 22550)
    atm["CE"]["bidprice"], atm["CE"]["askPrice"] = 180.0, 190.0           # spread 10 -> half = 5 per unit -> 5 x 65 = 325
    row, _ = _atm_row(chain=chain)
    assert row["risk_parts"]["exit_slippage"] == 325.0


# ── P06: the entry buffer goes beyond the level on the trade side ────────────────────────────────────────────────

def test_p06_trigger_level_is_beyond_the_entry_on_the_trade_side():
    assert picks.trigger_level(100.0, "BUY", 0.1) == 100.1
    assert picks.trigger_level(100.0, "SELL", 0.1) == 99.9


def test_p06_a_price_between_the_entry_and_the_buffered_level_does_not_trigger():
    from orchestrator.tests.test_picks import at, lv, make_cfg, scan_row
    cfg = make_cfg(confirm_on_close=False)
    src = picks.build_source(scan_row("AAA"), "BUY", None, [], cfg)
    state = picks.new_state("2026-10-06")
    row = picks.new_row(src, at(10, 0))
    state["rows"][row["key"]] = row
    live = lv(100.05, closed5=100.05)                  # above the entry 100 but below 100.1
    picks.refresh_row(row, live, None, cfg)
    picks.advance_row(state, row, live, at(10, 0), cfg)
    assert row["triggered_price"] is None and row["status"] != "TRIGGERED"


# ── E08: momentum rule needs n + 1 closed bars ───────────────────────────────────────────────────────────────────

def test_e08_momentum_needs_one_more_bar_than_the_streak():
    n = ee.load_config()["momentum"]["consecutive_bars"]
    assert n == 2
    # exactly n adverse expanding bars and nothing before them: the volume baseline is missing, so n bars are not enough
    bars = [ee_bar("10:05", 10.5, 10.55, 10.15, 10.2, 150.0), ee_bar("10:10", 10.2, 10.2, 9.6, 9.7, 200.0)]
    _, skipped = ee.evaluate_detailed(ee_row(9.7), bars, ee_ctx("10:15"))
    assert skipped[ee.MOMENTUM] == f"fewer than {n + 1} closed bars"


# ── indicators and the candle buffer (I01 I03 I04 I06 I07 K01 K03) ───────────────────────────────────────────

BASE = datetime(2026, 10, 6, 4, 0, tzinfo=UTC)


def candle(i, o, h, l, c, v=100, closed=True):
    start = BASE + timedelta(minutes=5 * i)
    return Candle(start, start + timedelta(minutes=5), o, h, l, c, v, closed, "5m")


def test_i01_scalar_ema_uses_two_over_period_plus_one():
    closes = [10.0, 20.0, 30.0, 40.0]
    candles = [candle(i, c, c, c, c) for i, c in enumerate(closes)]
    # period 3: seed SMA(10, 20, 30) = 20; alpha 2 / 4 = 0.5; EMA = 0.5 x 40 + 0.5 x 20 = 30
    assert indicators.ema(candles, 3) == pytest.approx(30.0)


def test_i03_vwap_uses_the_typical_price():
    # typical (12 + 6 + 12) / 3 = 10, not the close 12
    assert indicators.vwap([candle(0, 11, 12, 6, 12, v=100)]) == pytest.approx(10.0)


def test_i04_zero_volume_vwap_is_unknown():
    assert indicators.vwap([candle(0, 100, 101, 99, 100, v=0), candle(1, 100, 101, 99, 100, v=0)]) is None


def test_i06_true_range_counts_the_gap_down_to_the_low():
    candles = [candle(0, 100, 100, 100, 100), candle(1, 95, 96, 94, 95)]
    # H - L = 2, |H - prevC| = 4, |L - prevC| = 6 -> 6
    assert indicators.true_range(candles)[1] == 6.0


def test_i07_scalar_atr_is_wilder_smoothed():
    candles = [candle(0, 100, 102, 100, 100), candle(1, 95, 96, 94, 95), candle(2, 96, 97, 95, 96)]
    # TR = 2, 6, 2 ; period 2: seed (2 + 6) / 2 = 4 ; Wilder: (4 x 1 + 2) / 2 = 3
    assert indicators.atr(candles, 2) == pytest.approx(3.0)


def test_k03_closed_never_returns_the_forming_candle():
    buffer = CandleBuffer()
    buffer.add(candle(0, 100, 101, 99, 100))
    buffer.add(candle(1, 100, 102, 99, 101, closed=False))
    assert [c.open_time for c in buffer.closed(5)] == [BASE]
    assert buffer.latest(5)[-1].is_closed is False


def test_k01_the_buffer_keeps_enough_history_for_a_continuous_ema200():
    """C-001: the EMA200 seed must sit far behind the newest bar. 1300+ bars keeps the seed weight below 1e-5."""
    buffer = CandleBuffer()
    for i in range(1400):
        buffer.add(candle(i, 100, 101, 99, 100))
    assert buffer.count() == 1400 and CandleBuffer.MAX_SIZE >= 1300
