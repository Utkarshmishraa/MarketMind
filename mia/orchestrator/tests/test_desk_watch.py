"""Desk watch (user 9 Oct 2026): stable NIFTY bias with hysteresis, the staged rule's contract with hysteresis, the
Market Insight cross-check, fail-closed truth checks, the morning watchlist instructions and the config. SIMULATED inputs
only (no Kite, no orders); expected values are worked out by hand in the comments."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import desk_watch as dw
from orchestrator.ideas.options import Contract
from orchestrator.ideas.simulate import contract_payload
from orchestrator.ideas.staged import choose_staged_contract

IST = dw.IST
DAY = date(2026, 10, 9)
T0 = datetime(2026, 10, 9, 9, 20, tzinfo=IST)


def ctx(minute: int, bias: str, close: float, atr: float = 10.0, status: str = "PASS", second: int = 30) -> dict:
    at = T0 + timedelta(minutes=minute, seconds=second)
    return {"as_of": at.isoformat(), "summary": {"bias": bias, "close": close}, "levels": {"atr_5m": atr},
            "integrity": {"status": status}}


def readings(*rows) -> list[dw.Reading]:
    return dw.bucket_readings(rows, 5, DAY)


# ── hysteresis ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_one_reading_per_five_minute_bucket_the_newest_wins():
    rs = readings(ctx(0, "BULLISH", 100, second=10), ctx(0, "BEARISH", 99, second=50), ctx(5, "NEUTRAL", 99))
    assert len(rs) == 2 and rs[0].side == dw.PUTS and rs[0].close == 99


def test_noise_never_flips_alternating_or_short_runs():
    # bull, bear, bull, bear ... and runs of 2 (< confirm_bars 3): the shown side stays "no clear side"
    seq = ["BULLISH", "BEARISH", "BULLISH", "BULLISH", "NEUTRAL", "BEARISH", "BEARISH", "BULLISH"]
    rs = readings(*[ctx(i * 5, b, 100 + (i % 2) * 30) for i, b in enumerate(seq)])
    st = dw.stable_bias(rs, 3, 1.0)
    assert st["side"] == dw.NONE and st["changes"] == 0


def test_three_bars_without_the_atr_move_do_not_flip():
    # anchor 100 (first reading); 3 bullish bars closing 105, 106, 109: moved 9 < 1.0 x ATR 10 -> no flip, pending says so
    rs = readings(ctx(0, "NEUTRAL", 100), ctx(5, "BULLISH", 105), ctx(10, "BULLISH", 106), ctx(15, "BULLISH", 109))
    st = dw.stable_bias(rs, 3, 1.0)
    assert st["side"] == dw.NONE
    assert st["pending"] == {"side": dw.CALLS, "bars": 3, "needed": 3, "band_ok": False, "moved_points": 9.0,
                             "needed_points": 10.0, "atr_missing": False}


def test_confirmed_move_flips_and_since_is_the_confirming_bar_end():
    # the 3rd bullish bar closes 111 >= 100 + 10 -> calls side since the end of the 09:35 bucket = 09:40
    rs = readings(ctx(0, "NEUTRAL", 100), ctx(5, "BULLISH", 105), ctx(10, "BULLISH", 106), ctx(15, "BULLISH", 111))
    st = dw.stable_bias(rs, 3, 1.0)
    assert st["side"] == dw.CALLS and st["anchor"] == 111 and st["since"].astimezone(IST).strftime("%H:%M") == "09:40"
    # a single bearish bar afterwards changes nothing; reversing to puts needs 3 bars AND a close <= 111 - 10
    more = rs + readings(ctx(20, "BEARISH", 104), ctx(25, "BEARISH", 103), ctx(30, "BEARISH", 102))
    assert dw.stable_bias(more, 3, 1.0)["side"] == dw.CALLS          # 102 > 101: not far enough
    more += readings(ctx(35, "BEARISH", 100))
    st = dw.stable_bias(more, 3, 1.0)
    assert st["side"] == dw.PUTS and st["changes"] == 2


def test_a_failed_integrity_bar_breaks_the_confirmation_run():
    rs = readings(ctx(0, "NEUTRAL", 100), ctx(5, "BULLISH", 115), ctx(10, "BULLISH", 116, status="FAIL"),
                  ctx(15, "BULLISH", 117), ctx(20, "BULLISH", 118))
    assert dw.stable_bias(rs, 3, 1.0)["side"] == dw.NONE              # only 2 good bars after the failed one
    rs += readings(ctx(25, "BULLISH", 119))
    assert dw.stable_bias(rs, 3, 1.0)["side"] == dw.CALLS


def test_missing_atr_never_confirms_a_side_but_no_clear_side_needs_bars_only():
    rs = readings(ctx(0, "NEUTRAL", 100, atr=None), *[ctx(5 * i, "BULLISH", 150, atr=None) for i in range(1, 5)])
    st = dw.stable_bias(rs, 3, 1.0)
    assert st["side"] == dw.NONE and st["pending"]["atr_missing"] is True


def test_bias_block_states_and_text():
    cfg = {"valid": True, "confirm_bars": 3, "band_atr": 1.0, "bar_minutes": 5, "source": "test"}
    rs = readings(ctx(0, "NEUTRAL", 100), ctx(5, "BULLISH", 105), ctx(10, "BULLISH", 106), ctx(15, "BULLISH", 111))
    now = rs[-1].as_of + timedelta(seconds=20)
    b = dw.bias_block(rs, cfg, now, 60)
    assert b["state"] == "OK" and b["text"] == "NIFTY bias: calls side since 09:40" and "staged ideas" in b["why"]
    assert dw.bias_block(rs, cfg, now + timedelta(seconds=120), 60)["state"] == "STALE"
    assert dw.bias_block([], cfg, now, 60)["state"] == dw.UNAVAILABLE
    assert dw.bias_block(rs, {"valid": False, "reason": "x"}, now, 60)["state"] == dw.UNAVAILABLE


# ── the rule's contract (the staged chooser itself) with hysteresis ──────────────────────────────────────────────────

def nifty_chain(expiries=(date(2026, 10, 13), date(2026, 10, 20), date(2026, 10, 27))) -> list[Contract]:
    out, token = [], 1000
    for e in expiries:
        for k in range(24800, 25600, 50):
            for t in ("CE", "PE"):
                token += 1
                out.append(Contract(f"NIFTY{e:%y%b}{k}{t}".upper(), token, "NIFTY", e, float(k), t, 75))
    return out


STAGED = {"index_min_sessions_to_expiry": 2, "min_days_to_expiry": 6, "strike_rule": "first_otm", "strike_atr": 0.6}


def test_rule_contract_uses_the_staged_chooser_and_holds_through_a_strike_wiggle():
    chain = nifty_chain()
    pick = lambda close: choose_staged_contract(chain, close, "CE", DAY, 200.0, STAGED, True)  # noqa: E731
    # CE index rule: highest 100-strike <= spot. 25,150 -> 25100; one bucket at 25,210 (25200) then back: stays 25100
    rs = readings(ctx(0, "BULLISH", 25150), ctx(5, "BULLISH", 25210), ctx(10, "BULLISH", 25160), ctx(15, "BULLISH", 25205),
                  ctx(20, "BULLISH", 25220))
    c = dw.contract_with_hysteresis(rs, None, pick, 3)
    assert c.strike == 25100 and c.expiry == date(2026, 10, 13)      # 13 Oct is 4 days away (>= 2)
    rs += readings(ctx(25, "BULLISH", 25230))                          # third consecutive 25200 bucket -> moves
    assert dw.contract_with_hysteresis(rs, None, pick, 3).strike == 25200


def test_expiry_kind_from_the_listed_expiries():
    exps = [date(2026, 10, 13), date(2026, 10, 20), date(2026, 10, 27), date(2026, 11, 3)]
    assert dw.expiry_kind(date(2026, 10, 13), exps) == "weekly"
    assert dw.expiry_kind(date(2026, 10, 27), exps) == "monthly"


# ── truth checks: each failure turns the contract unverified and removes the R figure ────────────────────────────────

NOW = datetime(2026, 10, 9, 10, 0, tzinfo=timezone.utc)
GOOD_CONTRACT = contract_payload(Contract("NIFTY26OCT25100CE", 1001, "NIFTY", date(2026, 10, 13), 25100.0, "CE", 75))
GOOD_QUOTE = {"source": "KITE_LIVE", "as_of": (NOW - timedelta(seconds=3)).isoformat(), "ltp": 118.0, "bid": 117.5,
              "ask": 118.5, "lot_size": 75}


def truth(**over):
    args = dict(contract=GOOD_CONTRACT, listed={"state": "VALID", "reason": "listed in today's Kite instrument list"},
                today=DAY, min_days=2, quote=GOOD_QUOTE, quote_stale_seconds=120, spot_age_seconds=4,
                spot_limit_seconds=60, now=NOW)
    args.update(over)
    return dw.truth_checks(**args)


def test_all_truth_checks_pass_on_good_inputs():
    t = truth()
    assert t["verified"] and [c["status"] for c in t["checks"]] == ["PASS"] * 6 and t["spread_pct"] == 0.85


@pytest.mark.parametrize("over,failed", [
    ({"listed": {"state": "UNVERIFIED", "reason": "Kite instrument list unavailable; contract not verified"}}, "CONTRACT_LISTED"),
    ({"listed": {"state": "INVALID_CONTRACT", "reason": "not in today's list"}}, "CONTRACT_LISTED"),
    ({"contract": {**GOOD_CONTRACT, "expiry": "2026-10-10"}}, "EXPIRY_VALID"),           # 1 day < 2
    ({"contract": {**GOOD_CONTRACT, "lot_size": None}}, "LOT_SIZE_KITE"),
    ({"quote": {**GOOD_QUOTE, "lot_size": 65}}, "LOT_SIZE_KITE"),                         # quote disagrees with Kite
    ({"quote": {**GOOD_QUOTE, "as_of": (NOW - timedelta(seconds=400)).isoformat()}}, "QUOTE_FRESH"),
    ({"quote": {**GOOD_QUOTE, "source": "NSE_DELAYED"}}, "QUOTE_FRESH"),
    ({"quote": None}, "QUOTE_FRESH"),
    ({"quote": {**GOOD_QUOTE, "bid": 119.0, "ask": 118.0}}, "BID_ASK_SANE"),             # crossed
    ({"quote": {**GOOD_QUOTE, "bid": None}}, "BID_ASK_SANE"),
    ({"spot_age_seconds": 300}, "SPOT_FRESH"),
    ({"spot_age_seconds": None}, "SPOT_FRESH"),
])
def test_each_failing_truth_check_fails_closed(over, failed):
    t = truth(**over)
    assert not t["verified"]
    assert failed in [c["name"] for c in t["checks"] if c["status"] == "FAIL"]
    assert failed in t["reason"]
    assert dw.risk_block(t["verified"], 118.0, 90.0, 75, 6000)["available"] is False


def test_risk_in_r_only_for_a_verified_contract():
    r = dw.risk_block(True, 118.0, 90.0, 75, 6000.0)
    assert r["risk_per_lot"] == 2100.0 and r["r"] == 0.35            # (118 - 90) x 75 = 2100; 2100 / 6000
    assert dw.risk_block(True, 118.0, 90.0, 75, None)["r"] is None


# ── Market Insight cross-check ───────────────────────────────────────────────────────────────────────────────────────

INSIGHT = {"available": True, "live": True, "stale": False, "source": "KITE_LIVE", "age_seconds": 5, "spot": 25150.0,
           "pcr": {"value": 0.67, "band": "CALL_HEAVY", "bias": "BEARISH"},
           "writer_pressure": {"call_pct": 40, "put_pct": 60, "dominant": "PUT_WRITERS", "bias": "BULLISH"},
           "buildup": {"ce": {"class": "LONG_BUILDUP", "label": "Long build-up", "oi_change": 12000, "bias": "BULLISH"},
                       "pe": {"class": None}},
           "max_pain": {"strike": 25000.0},
           "walls": {"resistance": {"strike": 25300.0, "distance_pct": 0.596}, "support": {"strike": 25000.0, "distance_pct": -0.596}},
           "confluence": None}


def test_insight_agrees_disagrees_and_labels_kite_derived():
    out = dw.insight_checks(dw.CALLS, INSIGHT, 25100.0, 0.3)
    by = {i["name"]: i for i in out["items"]}
    assert by["PCR"]["status"] == dw.DISAGREES and by["PCR"]["value"] == "PCR 0.67 call-heavy"
    assert by["PCR"]["why"] == "disagrees with calls side"
    assert by["WRITERS"]["status"] == dw.AGREES and by["OI_BUILDUP"]["status"] == dw.AGREES
    assert by["MAX_PAIN"]["status"] == dw.DISAGREES                     # max pain 25,000 below spot 25,150
    assert by["WALL"]["status"] == dw.AGREES                           # 0.60% room > 0.3%
    assert "not independent" in out["label"]
    near = dw.insight_checks(dw.CALLS, {**INSIGHT, "walls": {"resistance": {"strike": 25170.0, "distance_pct": 0.08}}}, 25100.0, 0.3)
    assert {i["name"]: i["status"] for i in near["items"]}["WALL"] == dw.DISAGREES
    beyond = dw.insight_checks(dw.CALLS, INSIGHT, 25400.0, 0.3)       # the strike sits beyond the call wall
    assert {i["name"]: i["status"] for i in beyond["items"]}["WALL"] == dw.DISAGREES
    puts = {i["name"]: i["status"] for i in dw.insight_checks(dw.PUTS, INSIGHT, 25200.0, 0.3)["items"]}
    assert puts["PCR"] == dw.AGREES and puts["OI_BUILDUP"] == dw.UNAVAILABLE


@pytest.mark.parametrize("ins", [None, {"available": False, "reason": "INSIGHT_UNREACHABLE"}, {**INSIGHT, "stale": True},
                                 {**INSIGHT, "live": False}])
def test_insight_unavailable_or_stale_is_never_used(ins):
    out = dw.insight_checks(dw.CALLS, ins, 25100.0, 0.3)
    assert out["items"] == [] and out["summary"] == dw.UNAVAILABLE and out["reason"]


# ── morning watchlist instructions ───────────────────────────────────────────────────────────────────────────────────

STAGED_W = {"earliest": "09:45", "latest_watch": "14:30", "idea_expiry": "15:00", "watch_hold_minutes": 15}


def idea(status, **over):
    base = {"idea_id": f"i-{status}", "family": "STAGED_BREAKOUT", "symbol": "NIFTY", "status": status, "entry": 120.0,
            "contract": {"tradingsymbol": "NIFTY26OCT25100CE", "label": "NIFTY 13 OCT 25100 CE", "option_type": "CE"},
            "events": [{"type": "APPROACHING", "at": "x", "detail": {"level": 25200.0}}]}
    base.update(over)
    return base


def test_watchlist_instruction_before_the_window_opens():
    now = datetime(2026, 10, 9, 9, 20, tzinfo=IST)
    rows = dw.watch_rows([idea("APPROACHING")], {"und:NIFTY": {"value": 25049.0, "age_seconds": 3}}, now, STAGED_W, 12, 120)
    r = rows[0]
    # 25,200 - 25,049 = 151 = 0.60 % of 25,200
    assert r["distance"] == {"rupees": 151.0, "pct": 0.6, "reached": False}
    assert r["instruction"] == "Check: price is 0.60% (₹151.00) from the level and the entry window opens at 09:45."


def test_pending_idea_buy_above_open_window_reached_and_stale_and_unavailable():
    now = datetime(2026, 10, 9, 10, 30, tzinfo=IST)
    r = dw.watch_rows([idea("PENDING")], {"opt:NIFTY26OCT25100CE": {"value": 117.0, "age_seconds": 2}}, now, STAGED_W, 12, 120)[0]
    assert r["trigger_text"] == "BUY NIFTY 13 OCT 25100 CE above ₹120.00"
    assert r["instruction"] == ("Check: price is 2.50% (₹3.00) from the trigger and the entry window is open until 15:00 "
                                "(the idea expires 15:00).")
    hit = dw.watch_rows([idea("PENDING")], {"opt:NIFTY26OCT25100CE": {"value": 123.0, "age_seconds": 200}}, now, STAGED_W, 12, 120)[0]
    assert hit["instruction"].startswith("Check now: price is 2.50% (₹3.00) beyond the trigger")
    assert "do not chase" in hit["instruction"] and "stale, check it in Kite" in hit["instruction"]
    none = dw.watch_rows([idea("PENDING")], {}, now, STAGED_W, 12, 120)[0]
    assert none["instruction"].startswith("Check the price yourself in Kite: live price UNAVAILABLE")


def test_closed_window_and_plan_rows_and_order():
    now = datetime(2026, 10, 9, 14, 40, tzinfo=IST)
    plan = {"bullish_above": 25230.5, "bearish_below": 25010.25, "contracts": {"CE": {"label": "NIFTY 13 OCT 25200 CE"}}}
    rows = dw.watch_rows([idea("WATCH", events=[{"type": "WATCHLIST", "detail": {"level": 25200.0}}])],
                         {"und:NIFTY": {"value": 25210.0, "age_seconds": 1}}, now, STAGED_W, 12, 120, plan=plan,
                         nifty_spot={"value": 25210.0, "age_seconds": 1})
    assert all(r["window"]["state"] == "CLOSED" for r in rows)            # 14:40 is after latest_watch 14:30
    watch = next(r for r in rows if r["key"] == "wl:i-WATCH")
    assert watch["instruction"].endswith("the entry window closed at 14:30: no new entry from this row.")
    open_rows = dw.watch_rows([idea("PENDING")], {}, now, STAGED_W, 12, 120, plan=plan, nifty_spot={"value": 25210.0})
    assert open_rows[0]["key"] == "wl:i-PENDING"                          # still open (to 15:00): sorts before closed rows
    assert any(r["key"] == "plan:CE" and "09:30 index plan" in r["trigger_text"] for r in rows)
    assert all(r["stage"] != "ACTIVE" for r in rows)


def test_rows_carry_stop_and_target1_or_none_with_reason():
    # T-525 (user 9 Oct): cards show Current / Stop / Target 1; a watch-stage idea has no premium levels yet (stop 0, [])
    now = datetime(2026, 10, 9, 10, 30, tzinfo=IST)
    pend = dw.watch_rows([idea("PENDING", stop=96.5, targets=[150.0, 171.0])], {}, now, STAGED_W, 12, 120)[0]
    assert {k: pend["levels"][k] for k in ("stop", "target1", "unit", "reason")} == {"stop": 96.5, "target1": 150.0, "unit": "premium", "reason": None}
    watch = dw.watch_rows([idea("APPROACHING", stop=0.0, targets=[])], {}, now, STAGED_W, 12, 120)[0]
    assert watch["levels"]["stop"] is None and watch["levels"]["target1"] is None and watch["levels"]["reason"]
    plan = {"bullish_above": 25230.5, "bearish_below": 25010.25, "upside": [25270, 25310], "downside": [24970, 24930]}
    rows = {r["key"]: r for r in dw.watch_rows([], {}, now, STAGED_W, 12, 120, plan=plan, nifty_spot={"value": 25100.0})}
    assert rows["plan:CE"]["levels"]["target1"] == 25270 and rows["plan:PE"]["levels"]["target1"] == 24970
    assert rows["plan:CE"]["levels"]["unit"] == "points" and rows["plan:CE"]["levels"]["stop"] is None


def test_rows_carry_t2_t3_and_invalidation_or_none_with_reason():
    # T-531 (user 9 Oct: "targets on the other side"): Stop, T1, T2, T3 and the underlying invalidation on every card
    now = datetime(2026, 10, 9, 10, 30, tzinfo=IST)
    pend = dw.watch_rows([idea("PENDING", stop=96.5, targets=[150.0, 171.0], underlying_invalidation=25080.0)], {}, now, STAGED_W, 12, 120)[0]
    lv = pend["levels"]
    assert (lv["target1"], lv["target2"], lv["target3"]) == (150.0, 171.0, None)
    assert lv["reasons"]["target3"] == "the rule sets 2 targets"
    assert lv["invalidation"] == 25080.0 and lv["invalidation_unit"] == "index"
    assert "invalidation" not in lv["reasons"] and "stop" not in lv["reasons"]
    three = dw.watch_rows([idea("PENDING", stop=96.5, targets=[150.0, 171.0, 199.5])], {}, now, STAGED_W, 12, 120)[0]["levels"]
    assert three["target3"] == 199.5 and three["invalidation"] is None
    assert three["reasons"]["invalidation"] == "no underlying invalidation on this idea yet"
    stock = dw.watch_rows([idea("APPROACHING", symbol="MAZDOCK", stop=0.0, targets=[], underlying_invalidation=2010.0)], {}, now, STAGED_W, 12, 120)[0]["levels"]
    assert stock["invalidation"] == 2010.0 and stock["invalidation_unit"] == "stock"
    assert stock["target2"] is None and stock["reasons"]["target2"] == "set when the engine posts the entry"
    assert stock["reasons"]["stop"] == "set when the engine posts the entry"
    plan = {"bullish_above": 25230.5, "bearish_below": 25010.25, "upside": [25270, 25310, 25400], "downside": [24970, 24930, 24840]}
    rows = {r["key"]: r for r in dw.watch_rows([], {}, now, STAGED_W, 12, 120, plan=plan, nifty_spot={"value": 25100.0})}
    ce, pe = rows["plan:CE"]["levels"], rows["plan:PE"]["levels"]
    assert (ce["target1"], ce["target2"], ce["target3"]) == (25270, 25310, 25400)
    assert (pe["target1"], pe["target2"], pe["target3"]) == (24970, 24930, 24840)
    assert ce["invalidation"] is None and ce["reasons"]["invalidation"] == "the index plan sets no invalidation level"
    assert ce["reasons"]["stop"] == "the index plan sets no stop"


def test_card_carries_underlying_and_premium_separately():
    # T-525 (user 9 Oct 11:20, MAZDOCK 1980 PE at ~Rs 53 shown with the stock's Rs 1,995.60): two labelled prices
    now = datetime(2026, 10, 9, 11, 20, tzinfo=IST)
    mz = idea("APPROACHING", symbol="MAZDOCK", family="STAGED_BREAKDOWN",
              contract={"tradingsymbol": "MAZDOCK25OCT1980PE", "label": "MAZDOCK OCT 1980 PE", "option_type": "PE"},
              events=[{"type": "APPROACHING", "detail": {"level": 1990.0}}])
    if "STAGED_BREAKDOWN" not in dw.STAGED_FAMILIES:
        mz["family"] = "STAGED_BREAKOUT"
    r = dw.watch_rows([mz], {"und:MAZDOCK": {"value": 1995.6, "age_seconds": 0}, "opt:MAZDOCK25OCT1980PE": {"value": 53.1, "age_seconds": 4}},
                      now, STAGED_W, 12, 120)[0]
    assert r["price"]["value"] == 1995.6 and r["price"]["basis"] == "underlying (live)"
    assert r["underlying"] == {"symbol": "MAZDOCK", "kind": "stock", "value": 1995.6, "age_seconds": 0, "reason": None}
    assert r["premium"]["value"] == 53.1 and r["premium"]["label"] == "MAZDOCK OCT 1980 PE"
    none = dw.watch_rows([mz], {"und:MAZDOCK": {"value": 1995.6, "age_seconds": 0}}, now, STAGED_W, 12, 120)[0]
    assert none["premium"]["value"] is None and none["premium"]["reason"]          # never the underlying's number
    assert dw.watch_rows([idea("PENDING")], {}, now, STAGED_W, 12, 120)[0]["underlying"]["kind"] == "index"


def test_rows_ignore_non_staged_and_closed_ideas():
    now = datetime(2026, 10, 9, 10, 0, tzinfo=IST)
    rows = dw.watch_rows([idea("ACTIVE"), idea("PENDING", family="BREAKOUT_15M"), idea("EXPIRED")], {}, now, STAGED_W, 12, 120)
    assert rows == []


# ── config ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_repo_config_is_valid_and_uncalibrated():
    cfg = dw.load_config()
    assert cfg["valid"], cfg["reason"]
    assert (cfg["confirm_bars"], cfg["band_atr"], cfg["bar_minutes"], cfg["contract_confirm_bars"]) == (3, 1.0, 5, 3)
    assert "UNCALIBRATED" in cfg["source"]


def test_invalid_config_is_reported_not_guessed(tmp_path):
    p = tmp_path / "alerts.yaml"
    p.write_text(yaml.safe_dump({"desk_watch": {"nifty_bias": {"confirm_bars": 0, "band_atr": -1, "bar_minutes": 5},
                                                "rule_contract": {"confirm_bars": 3},
                                                "watchlist": {"show_from": "8am", "max_rows": 12}}}), encoding="utf-8")
    cfg = dw.load_config(p)
    assert not cfg["valid"] and "confirm_bars" in cfg["reason"] and "band_atr" in cfg["reason"] and "show_from" in cfg["reason"]
    p.write_text("other: 1\n", encoding="utf-8")
    assert "missing" in dw.load_config(p)["reason"]


def test_approaching_notices_are_on_by_user_decision():
    from orchestrator.ideas.params import load_params
    params = load_params()
    assert params["entry_timing"]["approaching"]["enabled"] is True
    assert params["staged"]["entry_timing"]["approaching"]["enabled"] is True   # copied into the staged block
    assert params["notifications"]["fno_count_limits"] is False


# ── the route: read-only, honest when nothing is loaded ──────────────────────────────────────────────────────────────

def test_route_answers_unavailable_without_data_and_names_no_contract():
    from orchestrator.desk_watch_router import build_router

    class Repo:
        def latest_decision(self):
            return None

    class Insight:
        async def get(self, symbol):
            return {"available": False, "reason": "INSIGHT_UNREACHABLE"}

    class Settings:
        freshness_seconds = 60

    app = FastAPI()
    app.include_router(build_router(Repo(), None, Settings(), None, Insight()))
    body = TestClient(app).get("/api/orchestrator/desk/watch").json()
    assert body["information_only"] is True and body["entry_alerts"] is False
    assert body["bias"]["state"] == dw.UNAVAILABLE
    assert body["rule_contract"]["available"] is False
    assert "watchlist" in body


# ── T-540: why there is no index idea today (the staged rule's own previous-day levels) ──────────────────────────────

def _prev(high=22599.05, low=22187.05):
    from types import SimpleNamespace
    return SimpleNamespace(high=high, low=low, session=date(2026, 10, 8))


def _bars(*hlc, start=datetime(2026, 10, 9, 9, 15, tzinfo=IST)):
    from orchestrator.ideas.series import Bar
    return [Bar(start + timedelta(minutes=i), c, h, l, c, 0.0) for i, (h, l, c) in enumerate(hlc)]


NOW_1215 = datetime(2026, 10, 9, 12, 15, tzinfo=IST)


def test_t540_inside_day_names_both_levels():
    # 9 Oct (T-538): session 22,302-22,531 against PDH 22,599.05 / PDL 22,187.05 -> inside day
    out = dw.index_why_none(_prev(), _bars((22400, 22302, 22350), (22531.3, 22450, 22500)), NOW_1215)
    assert out["state"] == "INSIDE"
    assert out["text"] == ("No index idea today: NIFTY inside yesterday's range "
                           "(high 22,531 vs trigger 22,599; low 22,302 vs 22,187)")
    assert out["trigger_high"] == 22599.05 and out["trigger_low"] == 22187.05


def test_t540_breakout_day_or_existing_index_idea_renders_nothing():
    broke = dw.index_why_none(_prev(), _bars((22500, 22400, 22450), (22660, 22580, 22640)), NOW_1215)
    assert broke["state"] == "BROKEN" and broke["text"] is None
    down = dw.index_why_none(_prev(), _bars((22300, 22150, 22160)), NOW_1215)
    assert down["state"] == "BROKEN" and down["text"] is None
    idea = dw.index_why_none(_prev(), _bars((22400, 22302, 22350)), NOW_1215, index_ideas=1)
    assert idea["state"] == "IDEA" and idea["text"] is None


def test_t540_wick_beyond_without_a_close_says_so_and_unknowns_say_nothing():
    wick = dw.index_why_none(_prev(), _bars((22620, 22400, 22550)), NOW_1215)
    assert wick["state"] == "NO_CLOSE_BEYOND"
    assert wick["text"].startswith("No index idea today: NIFTY no 1-minute close beyond yesterday's range (high 22,620")
    assert dw.index_why_none(None, _bars((22400, 22302, 22350)), NOW_1215)["text"] is None
    assert dw.index_why_none(_prev(), [], NOW_1215)["state"] == dw.UNAVAILABLE
    # a forming bar (opened at 12:15, not closed at 12:15) is not read
    forming = _bars((22700, 22500, 22650), start=datetime(2026, 10, 9, 12, 15, tzinfo=IST))
    assert dw.index_why_none(_prev(), forming, NOW_1215)["state"] == dw.UNAVAILABLE


def test_t540_route_adds_index_why_none_from_the_rule_levels(monkeypatch):
    from orchestrator.desk_watch_router import build_router
    from orchestrator.ideas import params as idea_params

    # T-540's acceptance is the original NIFTY-only case. T-591 separately tests the
    # configured multi-index route; don't let today's global ideas.yaml change this fixture.
    params = idea_params.load_params()
    monkeypatch.setattr(idea_params, "load_params", lambda: {
        **params, "staged": {**params.get("staged", {}), "index_targets": ["NIFTY"]},
    })

    class Repo:
        def latest_decision(self):
            return None

    class Insight:
        async def get(self, symbol):
            return {"available": False, "reason": "INSIGHT_UNREACHABLE"}

    class Settings:
        freshness_seconds = 60

    class Inbox:
        def get(self, key):
            return None

    class Store:
        inbox = Inbox()

        def __init__(self, ideas):
            self._ideas = ideas

        def ideas(self, *a):
            return self._ideas

    class Cache:
        def bars(self, token, interval, start):
            assert token == dw.NIFTY_TOKEN and interval == "1m"
            now = datetime.now(timezone.utc)
            return _bars((22400, 22302, 22350), start=now - timedelta(minutes=5))

    class Service:
        cache = Cache()
        watch_market = None

        def _prev_context(self, symbol, today):
            assert symbol == "NIFTY 50"
            return _prev()

    def body(ideas):
        app = FastAPI()
        app.include_router(build_router(Repo(), Store(ideas), Settings(), Service(), Insight()))
        return TestClient(app).get("/api/orchestrator/desk/watch").json()["index_why_none"]

    inside = body([])
    assert inside["state"] == "INSIDE" and "high 22,400 vs trigger 22,599; low 22,302 vs 22,187" in inside["text"]
    assert body([{"symbol": "NIFTY", "status": "WATCH"}])["text"] is None
    assert body([{"symbol": "NIFTY", "status": "WITHDRAWN"}])["state"] == "INSIDE"
