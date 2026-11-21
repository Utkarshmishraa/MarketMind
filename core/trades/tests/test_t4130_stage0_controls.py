"""D-015 stage 0 (owner 21 Nov 2026: the order-layer design is approved, ONLY stage 0 is built): the dry-run order path gets its
pre-trade controls. Every would-be order is judged on the session (shared.session), the price band and tick, the freeze quantity,
the market-protection field, the tag, the rate rules, and a pure risk engine; the verdict is stored beside the request and a
failed check refuses the order. A pure reconciliation plan runs on the dry-run record. Nothing is ever sent.

Old code: none of these modules or checks exist, so every test here fails on it (an order outside the session, with no known
band, above the freeze quantity or past the risk budget was simply built and answered)."""
from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from trades import dry_run_book as book
from trades import dry_run_orders as dro
from trades import order_controls as oc
from trades import order_rate as rate
from trades import order_reconcile as rec
from trades import risk_engine as risk
from trades.storage import TradeRepository

IST = timezone(timedelta(hours=5, minutes=30))
CORE = Path(__file__).resolve().parents[2]
DAY = "2026-11-18"
CAPITAL_CFG = {"scenarios_rupees": [100000, 200000, 300000, 400000, 500000], "default_rupees": 100000,
               "risk_per_trade_pct": 0.5, "heat_cap_pct": 2.0, "daily_loss_limit_pct": 2.0}
PRE = {"kill_switch": False, "drawdown_halt_pct": 10.0, "max_open_lots": 2, "own_orders_per_minute": 30,
       "own_orders_per_day": 100, "max_modifications_per_order": 3}
CFG = dro.validate_config({"enabled": True, "dry_run_only": True, "min_seconds_between_orders": 1, "max_pacing_seconds": 60,
                           "max_entry_orders_per_day": 20, "max_entry_value_rupees_per_day": 5000000, "lots_per_order": 1,
                           "limit_buffer_pct": 0.5, "tick": 0.05, "poll_seconds": 300})
WIDE = risk.build_limits({**CAPITAL_CFG, "default_rupees": 1000000, "risk_per_trade_pct": 1.0, "heat_cap_pct": 50,
                          "daily_loss_limit_pct": 50}, {**PRE, "drawdown_halt_pct": 50, "max_open_lots": 10})
FREEZE = {"NIFTY": 3510}
BAND = {"lower": 0.05, "upper": 500.0, "as_of": DAY, "source": "TEST: a quote's circuit limits"}


def at(hh: int, mm: int = 0, ss: int = 0, day: str = DAY) -> datetime:
    y, m, d = (int(x) for x in day.split("-"))
    return datetime(y, m, d, hh, mm, ss, tzinfo=IST)


def row(**over) -> dict:
    base = {"idea_id": "I1", "session": DAY, "provenance": "LIVE", "kind": "OPTION", "side": "BUY", "symbol": "NIFTY",
            "tradingsymbol": "NIFTY25N2526000CE", "horizon": "INTRADAY", "lot_size": 65,
            "entry_at": f"{DAY}T10:15:00+05:30", "card_entry": 120.0, "stop": 100.0, "target_1": 150.0,
            "entry_fill": 120.4, "entry_fill_basis": "TAPE", "entry_quote_at": f"{DAY}T10:15:02+05:30", "status": "CLOSED",
            "exit_type": "TARGET_1_HIT", "exit_at": f"{DAY}T11:00:00+05:30", "exit_fill": 150.2,
            "exit_fill_basis": "TAPE_BID_TOUCH", "price_band": BAND}
    return {**base, **over}


def no_slip(price, intent, when):
    return {"per_unit": 0.5, "basis": "TEST"}


@pytest.fixture
def repo(tmp_path):
    r = TradeRepository(tmp_path / "tracker.sqlite3")
    r.initialize()
    return r


def run(repo, rows, *, limits=WIDE, freeze=FREEZE, cfg=CFG):
    return book.run_session(repo, DAY, rows, cfg, no_slip, limits=limits, freeze=freeze)


def stored(repo):
    return book.day_view(repo, DAY)["items"]


def failed(item) -> list[str]:
    return [c["check"] for c in item["pre_trade"]["checks"] if c["result"] == "FAIL"]


# -- 1. the session guard ---------------------------------------------------------------------------------------------
def test_an_order_is_sent_only_inside_a_verified_continuous_session():
    assert oc.session_check(at(10, 15), "NFO")["result"] == "PASS"
    pre = oc.session_check(at(9, 5), "NFO")
    assert (pre["result"], pre["code"]) == ("FAIL", oc.PRE_OPEN)                         # the pre-open: refused
    assert oc.session_check(at(16, 0), "NFO")["code"] == oc.SESSION_CLOSED               # after the close
    assert oc.session_check(at(10, 15, day="2026-11-21"), "NFO")["code"] == oc.SESSION_CLOSED   # a Saturday
    assert oc.session_check(at(10, 15, day="2031-01-02"), "NFO")["code"] == oc.SESSION_UNVERIFIED   # unverified: closed
    assert oc.session_check(datetime(2026, 11, 18, 10, 15), "NFO")["code"] == oc.SESSION_UNVERIFIED   # no zone: no answer
    assert oc.session_check(at(10, 15), "XYZ")["code"] == oc.SESSION_UNVERIFIED
    assert oc.session_check(at(3, 0), "BFO")["result"] == "FAIL"


# -- 2. the price band and the tick -----------------------------------------------------------------------------------
def _band_codes(request, band, when=None):
    return {c["check"]: c["code"] for c in oc.band_check(request, band, when or at(10, 15), 0.05)}


def test_a_band_that_is_not_known_or_dated_another_day_refuses_the_order():
    req = {"price": 120.6, "trigger_price": 0}
    assert _band_codes(req, None)["price_band"] == oc.BAND_UNKNOWN
    assert _band_codes(req, {**BAND, "as_of": "2026-11-17"})["price_band"] == oc.BAND_UNKNOWN      # a dated fact: not today's
    assert _band_codes(req, {"lower": 200.0, "upper": 100.0, "as_of": DAY})["price_band"] == oc.BAND_UNKNOWN
    assert _band_codes(req, BAND) == {"tick": None, "price_band": None}


def test_a_price_outside_the_band_or_off_the_tick_is_refused_for_an_order_and_for_every_gtt_leg():
    assert _band_codes({"price": 520.0, "trigger_price": 0}, BAND)["price_band"] == oc.OUTSIDE_BAND
    assert _band_codes({"price": 99.5, "trigger_price": 0.01}, BAND)["price_band"] == oc.OUTSIDE_BAND   # the trigger too
    assert _band_codes({"price": 120.07, "trigger_price": 0}, BAND)["tick"] == oc.OFF_TICK
    gtt = {"type": "two-leg", "condition": {"exchange": "NFO", "trigger_values": [100.0, 150.0], "last_price": 120.4},
           "orders": [{"price": 99.5}, {"price": 560.0}]}
    assert _band_codes(gtt, BAND)["price_band"] == oc.OUTSIDE_BAND


# -- 3. the freeze quantity ---------------------------------------------------------------------------------------------
def test_the_freeze_limit_comes_from_the_dated_index_table_and_a_split_plan_is_whole_lots():
    limits = oc.load_freeze_limits()
    assert limits["NIFTY"] == 3510 and limits["BANKNIFTY"] == 1440
    assert oc.freeze_check("NIFTY", 65, 65, limits)["result"] == "PASS"
    over = oc.freeze_check("NIFTY", 6500, 65, limits)
    assert (over["result"], over["code"]) == ("FAIL", oc.FREEZE_QTY)
    assert over["slices"] == [3510, 2990] and all(q % 65 == 0 for q in over["slices"]) and "2 orders" in over["detail"]
    assert oc.freeze_slices(100, 200, 150) == []                                           # one lot alone is above the limit
    assert oc.freeze_check("RELIANCE", 500, 500, limits)["code"] == oc.FREEZE_UNKNOWN      # stock F&O needs the MWPL
    assert oc.freeze_check("NIFTY", 65, 65, {})["code"] == oc.FREEZE_UNKNOWN               # no table: no guess


# -- 4. market protection and the tag -------------------------------------------------------------------------------------
def test_market_and_sl_m_orders_need_a_valid_market_protection_and_zero_is_rejected():
    assert oc.market_protection_error("MARKET", 0) and oc.market_protection_error("SL-M", 0)       # Kite rejects 0
    assert oc.market_protection_error("MARKET", None) and oc.market_protection_error("MARKET", 101)
    assert oc.market_protection_error("MARKET", True) and oc.market_protection_error("MARKET", -2)
    assert oc.market_protection_error("MARKET", -1) is None and oc.market_protection_error("SL-M", 20) is None
    assert oc.market_protection_error("LIMIT", None) is None and oc.market_protection_error("SL", None) is None
    assert oc.market_protection_error("LIMIT", 5)                                          # it has no effect there: not carried
    common = dict(exchange="NFO", tradingsymbol="NIFTY25N2526000CE", transaction_type="BUY", quantity=65, product="MIS",
                  price=0, trigger_price=0, tag=dro.order_tag("I1", dro.ENTRY))
    with pytest.raises(ValueError, match="market_protection"):
        dro.kite_order_request(order_type="MARKET", **common)
    with pytest.raises(ValueError, match="not accepted"):
        dro.kite_order_request(order_type="MARKET", market_protection=0, **common)
    ok = dro.kite_order_request(order_type="MARKET", market_protection=-1, **common)
    assert ok["market_protection"] == -1 and ok["price"] == 0 and ok["order_type"] == "MARKET"
    sl_m = dro.kite_order_request(order_type="SL-M", market_protection=15, **{**common, "trigger_price": 100.0})
    assert sl_m["trigger_price"] == 100.0 and sl_m["market_protection"] == 15
    with pytest.raises(ValueError):
        dro.kite_order_request(order_type="LIMIT", market_protection=5, **{**common, "price": 120.0})
    limit = dro.kite_order_request(order_type="LIMIT", **{**common, "price": 120.0})
    assert tuple(limit) == dro.REQUEST_FIELDS and "market_protection" not in limit
    # a hand-made request is judged the same way
    codes = {c["check"]: c["code"] for c in oc.request_checks({"order_type": "MARKET", "market_protection": 0, "tag": "X" * 21})}
    assert codes == {"market_protection": oc.MARKET_PROTECTION, "tag": oc.BAD_TAG}


def test_tags_are_alphanumeric_within_twenty_characters_and_the_same_intent_has_the_same_tag():
    tags = {dro.order_tag(f"idea-{n}-é/#", leg) for n in range(200) for leg in dro.LEGS}
    assert all(t.isalnum() and t.isascii() and len(t) <= 20 and t.startswith("MM") for t in tags) and len(tags) == 600
    assert dro.order_tag("I1", dro.ENTRY) == dro.order_tag("I1", dro.ENTRY) != dro.order_tag("I1", dro.EXIT)
    assert oc.tag_error("MM-bad") and oc.tag_error("") and oc.tag_error(None) and oc.tag_error("x" * 21)
    assert oc.tag_error("MME0123456789abcdef") is None


# -- 5. one request, one order ----------------------------------------------------------------------------------------------
def test_the_same_intent_never_makes_two_requests_and_an_identical_entry_is_one_request(repo):
    twin = row(idea_id="I2")                                  # another idea, the very same contract, side, quantity and prices
    result = run(repo, [row(), twin])
    refused = {(i["idea_id"], i["leg"]): i["refused"] for i in result["items"] if i.get("refused")}
    assert refused == {("I2", "ENTRY"): dro.DUPLICATE_REQUEST}
    again = run(repo, [row(), twin])
    entries = [r for r in stored(repo) if r["leg"] == "ENTRY" and r["outcome"] == "SIMULATED"]
    assert again["items"][0].get("refused") == dro.DUPLICATE_REQUEST and len(entries) == 1
    assert len([r for r in stored(repo) if r["idea_id"] == "I2"]) == 1                # one refusal row, not one per pass
    fp = dro.request_fingerprint
    assert fp({"a": 1, "tag": "X"}) == fp({"a": 1, "tag": "Y"}) != fp({"a": 2, "tag": "X"})


def test_a_stop_and_the_stop_hit_exit_at_the_same_level_are_one_order_seen_twice_not_a_duplicate(repo):
    stopped = row(exit_type="STOP_HIT", exit_level=100.0, exit_fill=99.8, exit_at=f"{DAY}T11:00:00+05:30")
    result = run(repo, [stopped])
    assert [(i["leg"], i.get("refused")) for i in result["items"]] == [("ENTRY", None), ("STOP", None), ("EXIT", None)]


# -- 6. the rate rules (a pure planner) ----------------------------------------------------------------------------------
def test_kites_rate_limits_are_the_documented_numbers():
    assert rate.KITE_LIMITS == {"per_second": 10, "per_minute": 400, "per_day": 5000, "modifications_per_order": 25}
    assert rate.KITE_RATE_DOC["url"].endswith("/exceptions/") and rate.KITE_RATE_DOC["retrieved"] == "2026-11-21"


def test_more_than_ten_in_a_second_four_hundred_in_a_minute_or_5000_in_a_day_is_refused():
    t0 = at(9, 20)
    burst = [t0 + timedelta(milliseconds=50 * i) for i in range(10)]                      # 10 within half a second
    assert rate.plan(burst, t0 + timedelta(milliseconds=500)) [0] == rate.RATE_SECOND
    assert rate.plan(burst[:9], t0 + timedelta(milliseconds=500)) is None                    # the tenth is allowed
    minute = [t0 + timedelta(seconds=0.147 * i) for i in range(400)]                         # 400 in 58.8 s, 6-7 a second
    assert rate.plan(minute, t0 + timedelta(seconds=59))[0] == rate.RATE_MINUTE
    assert rate.plan(minute, t0 + timedelta(seconds=61)) is None
    day = [at(2, 0) + timedelta(seconds=10 * i) for i in range(5000)]
    assert rate.plan(day, at(15, 0))[0] == rate.RATE_DAY
    assert rate.plan(day[:4999], at(15, 0)) is None
    assert rate.plan(day, at(15, 0, day="2026-11-19")) is None                                # another IST day starts at 0


def test_own_ceilings_bind_entries_only_and_never_a_risk_reducing_order():
    own = {"per_minute": 30, "per_day": 100}
    minute = [at(10, 0) + timedelta(seconds=2 * i) for i in range(30)]                       # 30 sends in 58 s
    assert rate.plan(minute, at(10, 0, 59), own=own, entry=True)[0] == rate.RATE_MINUTE
    assert rate.plan(minute, at(10, 0, 59), own=own, entry=False) is None                     # a stop or exit still goes
    day = [at(9, 15) + timedelta(seconds=60 * i) for i in range(100)]
    assert rate.plan(day, at(15, 0), own=own, entry=True)[0] == rate.RATE_DAY
    assert rate.plan(day, at(15, 0), own=own, entry=False) is None


def test_the_guard_applies_the_planner_after_the_spacing_and_changes_no_state_when_it_refuses():
    sent = [at(9, 15) + timedelta(seconds=60 * i) for i in range(100)]
    guard = dro.Guard(CFG, set(), 0, 0, sent, own_rate={"per_minute": 30, "per_day": 100})
    entry = {**dro.entry_intent(dro._base(row(), CFG)[0], CFG), "row": row()}
    assert guard.check(entry)[0] == rate.RATE_DAY and guard.entries == 0 and len(guard.pacer.sent) == 100
    assert entry["intent_key"] not in guard.done


def test_modifications_are_limited_to_the_own_ceiling_and_kites_25():
    assert rate.modification_allowed(2, 3) == (True, None)
    assert rate.modification_allowed(3, 3)[0] is False
    assert rate.modification_allowed(24)[0] is True and rate.modification_allowed(25)[0] is False
    assert rate.modification_allowed(10, 99)[0] is True and rate.modification_allowed(25, 99)[0] is False   # Kite's cap holds


# -- 7. what a broker answer means ------------------------------------------------------------------------------------------
def test_each_broker_answer_has_one_state_and_a_429_is_a_back_off_not_a_reject():
    assert rate.classify_reply(200)["state"] == rate.ACCEPTED
    limited = rate.classify_reply(429, None, "Too many requests")
    assert (limited["state"], limited["retry"], limited["halt"]) == (rate.RATE_LIMITED, "back-off", False)
    assert [rate.backoff_seconds(n) for n in (1, 2, 3, 4, 10)] == [1.0, 2.0, 4.0, 8.0, 30.0]
    for status, kind in ((None, None), (503, "NetworkException"), (502, "DataException"), (500, "GeneralException")):
        unknown = rate.classify_reply(status, kind)
        assert unknown["state"] == rate.SEND_UNKNOWN and "tag" in unknown["retry"] and unknown["halt"] is False
    for kind, text in (("InputException", "bad"), ("MarginException", "Insufficient funds"), ("OrderException", "x")):
        rejected = rate.classify_reply(400, kind, text)
        assert rejected["state"] == rate.REJECTED and rejected["retry"] is None        # never retried
    assert rate.classify_reply(403, "TokenException")["state"] == rate.HALT_TOKEN
    assert rate.classify_reply(403, None, "Order placement refused: IP is not allowed")["halt"] is True
    assert rate.classify_reply(400, "OrderException", "The market is closed right now")["state"] == rate.HALT_MARKET_CLOSED
    ip = rate.classify_reply(400, "OrderException", "Static IP not whitelisted")
    assert ip["state"] == rate.HALT_IP and ip["halt"] is True
    now = at(11, 0)
    assert rate.reject_halt([now - timedelta(minutes=m) for m in (1, 5, 9)], now) is True
    assert rate.reject_halt([now - timedelta(minutes=m) for m in (1, 5, 11)], now) is False     # one is too old


# -- 8. the risk engine (pure) ---------------------------------------------------------------------------------------------
def test_the_limits_of_the_one_lakh_start_and_every_capital_scenario_come_from_the_config_files():
    limits = risk.load_limits()
    assert limits is not None and limits["capital_rupees"] == 100000
    assert (limits["risk_budget_rupees"], limits["heat_cap_rupees"], limits["loss_limit_today_rupees"]) == (500.0, 2000.0, 2000.0)
    assert limits["drawdown_halt_rupees"] == 10000.0 and limits["kill_switch"] is False and "UNCALIBRATED" in limits["label"]
    for lakh in (1, 2, 3, 4, 5):
        scaled = risk.load_limits(capital=lakh * 100000)
        assert scaled["risk_budget_rupees"] == 500.0 * lakh and scaled["heat_cap_rupees"] == 2000.0 * lakh
        assert scaled["drawdown_halt_rupees"] == 10000.0 * lakh
    assert risk.load_limits(capital=0) is None


@pytest.mark.parametrize("cap,pre", [
    (None, PRE), (CAPITAL_CFG, None), (CAPITAL_CFG, {**PRE, "kill_switch": "no"}),
    ({**CAPITAL_CFG, "risk_per_trade_pct": 2.0}, PRE), ({**CAPITAL_CFG, "heat_cap_pct": 0}, PRE),
    ({**CAPITAL_CFG, "scenarios_rupees": []}, PRE), (CAPITAL_CFG, {**PRE, "max_open_lots": 1.5}),
    (CAPITAL_CFG, {**PRE, "drawdown_halt_pct": 100}), (CAPITAL_CFG, {k: v for k, v in PRE.items() if k != "own_orders_per_day"}),
])
def test_a_missing_or_invalid_limit_builds_nothing(cap, pre):
    assert risk.build_limits(cap, pre) is None


STATE = {"kill_switch": False, "loss_today_rupees": 0.0, "drawdown_rupees": 0.0, "open_risk_rupees": 0.0, "open_lots": 0.0}
LIMITS_1L = risk.build_limits(CAPITAL_CFG, PRE)


def entry(risk_rupees=400.0, lots=1):
    return {"leg": "ENTRY", "risk_rupees": risk_rupees, "lots": lots}


def blocked(order, state, limits=LIMITS_1L):
    verdict = risk.assess(order, state, limits)
    return None if verdict["allowed"] else verdict["refusal"]


def test_an_entry_inside_every_limit_passes_and_each_limit_blocks_alone():
    assert risk.assess(entry(), STATE, LIMITS_1L)["allowed"] is True
    assert blocked(entry(), {**STATE, "kill_switch": True}) == risk.KILL
    assert blocked(entry(), {**STATE, "drawdown_rupees": 10000.0}) == risk.DRAWDOWN          # at the halt: blocked
    assert risk.assess(entry(), {**STATE, "drawdown_rupees": 9999.99}, LIMITS_1L)["allowed"] is True
    assert blocked(entry(), {**STATE, "loss_today_rupees": 2000.0}) == risk.DAY_LOSS
    assert blocked(entry(501.0), STATE) == risk.PER_TRADE and risk.assess(entry(500.0), STATE, LIMITS_1L)["allowed"]
    assert blocked(entry(400.0), {**STATE, "open_risk_rupees": 1700.0}) == risk.HEAT          # 2,100 > 2,000
    assert blocked(entry(), {**STATE, "open_lots": 2.0}) == risk.OPEN_LOTS                   # 3 lots > 2
    assert risk.assess(entry(), {**STATE, "open_lots": 1.0}, LIMITS_1L)["allowed"] is True


def test_one_nifty_lot_of_the_dry_run_is_over_the_one_lakh_risk_budget():
    lot_risk = (120.0 - 100.0) * 65                                                         # stop distance x quantity
    verdict = risk.assess(entry(lot_risk), STATE, LIMITS_1L)
    assert verdict["refusal"] == risk.PER_TRADE and lot_risk == 1300.0 > LIMITS_1L["risk_budget_rupees"]
    two_lakh = risk.build_limits(CAPITAL_CFG, PRE, 200000)                                   # budget 1,000: still too small
    assert risk.assess(entry(lot_risk), STATE, two_lakh)["refusal"] == risk.PER_TRADE
    three_lakh = risk.build_limits(CAPITAL_CFG, PRE, 300000)                                 # budget 1,500: one lot fits
    assert risk.assess(entry(lot_risk), STATE, three_lakh)["refusal"] is None


def test_a_missing_input_fails_closed_for_an_entry_and_a_closing_order_is_exempt():
    for key in STATE:
        state = {k: v for k, v in STATE.items() if k != key}
        assert blocked(entry(), state) == risk.INPUT_MISSING, key
    assert blocked(entry(None), STATE) == risk.INPUT_MISSING and blocked(entry(0.0), STATE) == risk.INPUT_MISSING
    assert blocked(entry(lots=None), STATE) == risk.INPUT_MISSING and blocked(entry(), None) == risk.INPUT_MISSING
    assert blocked(entry(), STATE, None) == risk.INPUT_MISSING                                # no limits at all
    for leg in ("STOP", "EXIT"):
        verdict = risk.assess({"leg": leg}, {"kill_switch": True}, LIMITS_1L)
        assert verdict["allowed"] is True and verdict["exempt"] is True and verdict["checks"][0]["check"] == "risk_reducing"


# -- 9. the recorder runs everything and stores the verdict beside the request -------------------------------------------------
def test_an_allowed_order_stores_its_verdict_beside_the_request(repo):
    run(repo, [row()])
    items = stored(repo)
    assert [i["leg"] for i in items] == ["ENTRY", "STOP", "EXIT"] and all(i["outcome"] == "SIMULATED" for i in items)
    verdict = items[0]["pre_trade"]
    assert verdict["allowed"] is True and verdict["refusal"] is None and verdict["broker_state"] == rate.ACCEPTED
    names = {c["check"] for c in verdict["checks"]}
    assert names >= {"session", "tick", "price_band", "freeze_quantity", "market_protection", "tag", "kill_switch",
                     "drawdown_halt", "daily_loss", "per_trade_risk", "heat_cap", "max_open_lots"}
    assert verdict["risk"]["inputs"]["risk_rupees"] == 1300.0 and verdict["risk"]["inputs"]["lots"] == 1
    assert items[0]["request"]["tradingsymbol"] == "NIFTY25N2526000CE"
    assert items[1]["pre_trade"]["risk"]["exempt"] is True                                 # the stop reduces risk


def test_a_refused_order_keeps_its_request_and_lists_every_failed_check(repo):
    no_band = row(price_band=None, lot_size=4000)                                           # no band, over the freeze limit
    result = run(repo, [no_band])
    assert [(i["leg"], i["refused"]) for i in result["items"]] == [("ENTRY", oc.BAND_UNKNOWN)]
    refused = stored(repo)
    assert len(refused) == 1 and refused[0]["outcome"] == "REFUSED" and refused[0]["reason"] == oc.BAND_UNKNOWN
    assert refused[0]["request"]["quantity"] == 4000 and refused[0]["request"]["order_type"] == "LIMIT"   # the request is kept
    assert set(failed(refused[0])) == {"price_band", "freeze_quantity", "per_trade_risk"}      # all of them, not the first only
    assert "no whole-lot split fits" in next(c for c in refused[0]["pre_trade"]["checks"]
                                             if c["check"] == "freeze_quantity")["detail"]
    assert "band" in refused[0]["reason_text"] and refused[0]["pre_trade"]["allowed"] is False
    assert book.summary(repo, DAY)["refusals"] == {oc.BAND_UNKNOWN: 1}


def test_an_order_outside_the_session_is_refused_in_the_pre_open_and_after_the_close(repo):
    early = row(idea_id="E", entry_at=f"{DAY}T09:05:00+05:30", entry_quote_at=f"{DAY}T09:05:02+05:30")
    late = row(idea_id="L", entry_at=f"{DAY}T16:30:00+05:30", tradingsymbol="NIFTY25N2526100CE",
               entry_quote_at=f"{DAY}T16:30:02+05:30")
    result = run(repo, [early, late])
    assert {i["idea_id"]: i["refused"] for i in result["items"]} == {"E": oc.PRE_OPEN, "L": oc.SESSION_CLOSED}
    assert all(r["outcome"] == "REFUSED" for r in stored(repo))


def test_a_stock_underlying_with_no_known_freeze_limit_and_an_over_freeze_quantity_are_refused(repo):
    sixty = dro.validate_config({**{k: v for k, v in CFG.items()}, "lots_per_order": 60})   # 60 x 65 = 3,900 units
    result = run(repo, [row(idea_id="S", symbol="RELIANCE", tradingsymbol="RELIANCE25N1500CE")])
    result["items"] += run(repo, [row(idea_id="Q", tradingsymbol="NIFTY25N2526100CE")], cfg=sixty)["items"]
    assert {i["idea_id"]: i["refused"] for i in result["items"]} == {"S": oc.FREEZE_UNKNOWN, "Q": oc.FREEZE_QTY}
    over = next(i for i in stored(repo) if i["idea_id"] == "Q")
    assert next(c for c in over["pre_trade"]["checks"] if c["check"] == "freeze_quantity")["slices"] == [3510, 390]


def test_no_limits_means_nothing_is_let_through(repo):
    result = run(repo, [row()], limits=None)
    assert [(i["leg"], i["refused"]) for i in result["items"]] == [("ENTRY", risk.INPUT_MISSING)]
    assert run(repo, [row(idea_id="Z", tradingsymbol="NIFTY25N2526100CE")], freeze={})["items"][0]["refused"] == oc.FREEZE_UNKNOWN
    assert all(r["outcome"] == "REFUSED" for r in stored(repo))


def test_the_one_lakh_start_blocks_a_nifty_lot_and_records_why(repo):
    result = run(repo, [row()], limits=LIMITS_1L)
    assert [(i["leg"], i["refused"]) for i in result["items"]] == [("ENTRY", risk.PER_TRADE)]
    item = stored(repo)[0]
    check = next(c for c in item["pre_trade"]["checks"] if c["check"] == "per_trade_risk")
    assert (check["value"], check["limit"], check["label"]) == (1300.0, 500.0, "OWNER CHOICE (0.25-0.5 %)")
    assert item["pre_trade"]["risk"]["limits"]["capital_rupees"] == 100000 and "UNCALIBRATED" in item["pre_trade"]["risk"]["limits"]["label"]


def test_the_kill_switch_refuses_entries_and_the_halts_of_the_day_follow_the_order_of_events(repo):
    killed = risk.build_limits(CAPITAL_CFG | {"default_rupees": 1000000, "risk_per_trade_pct": 1.0, "heat_cap_pct": 50,
                                             "daily_loss_limit_pct": 50}, {**PRE, "kill_switch": True})
    assert run(repo, [row()], limits=killed)["items"][0]["refused"] == risk.KILL


def test_the_risk_state_is_read_as_of_the_send_time_not_as_the_book_was_built(repo):
    """The book is built idea by idea: when the second idea (10:30) is judged, the first idea's exit (11:00) is already stored.
    It must not count: at 10:30 that position is still open."""
    one_lot = risk.build_limits({**CAPITAL_CFG, "default_rupees": 1000000, "risk_per_trade_pct": 1.0, "heat_cap_pct": 50,
                                 "daily_loss_limit_pct": 50}, {**PRE, "drawdown_halt_pct": 50, "max_open_lots": 1})
    second = row(idea_id="I2", tradingsymbol="NIFTY25N2526100CE", entry_at=f"{DAY}T10:30:00+05:30",
                 entry_quote_at=f"{DAY}T10:30:02+05:30", exit_at=f"{DAY}T11:30:00+05:30")
    third = row(idea_id="I3", tradingsymbol="NIFTY25N2526200CE", entry_at=f"{DAY}T11:45:00+05:30",
                entry_quote_at=f"{DAY}T11:45:02+05:30", exit_at=f"{DAY}T12:30:00+05:30")
    result = run(repo, [row(), second, third], limits=one_lot)
    got = {(i["idea_id"], i["leg"]): i.get("refused") for i in result["items"]}
    assert got[("I1", "ENTRY")] is None and got[("I2", "ENTRY")] == risk.OPEN_LOTS         # I1 was still open at 10:30
    assert got[("I3", "ENTRY")] is None                                                    # both were closed by 11:45


def test_the_booked_day_loss_and_the_drawdown_are_computed_from_the_book_as_of_the_time(repo):
    loser = row(exit_type="TIME_EXIT", exit_fill=99.0, exit_at=f"{DAY}T11:00:00+05:30")
    winner = row(idea_id="W", tradingsymbol="NIFTY25N2526050CE", entry_at=f"{DAY}T09:30:00+05:30",
                 entry_quote_at=f"{DAY}T09:30:02+05:30", exit_at=f"{DAY}T10:00:00+05:30", target_1=130.0, exit_fill=130.0)
    run(repo, [winner, loser])
    with repo.connect() as conn:
        before = book.risk_state(conn, DAY, at(10, 30), WIDE)
        after = book.risk_state(conn, DAY, at(12, 0), WIDE)
        none_yet = book.risk_state(conn, DAY, at(9, 31), WIDE)
    gain = round((130.0 - 120.4) * 65, 2)
    loss = round((99.0 - 120.4) * 65, 2)
    assert before["loss_today_rupees"] == 0.0 and before["drawdown_rupees"] == 0.0 and before["open_lots"] == 1
    assert after["loss_today_rupees"] == round(max(0.0, -(gain + loss)), 2)               # the day is net negative
    assert after["drawdown_rupees"] == round(-loss, 2) and after["open_lots"] == 0     # from the winner's peak
    assert none_yet["open_lots"] == 1 and none_yet["open_risk_rupees"] == 1300.0
    day_limited = risk.build_limits({**CAPITAL_CFG, "default_rupees": 1000000, "risk_per_trade_pct": 1.0, "heat_cap_pct": 50,
                                     "daily_loss_limit_pct": 0.05}, {**PRE, "drawdown_halt_pct": 50})   # 500 rupees a day
    nxt = row(idea_id="N", tradingsymbol="NIFTY25N2526150CE", entry_at=f"{DAY}T12:00:00+05:30",
              entry_quote_at=f"{DAY}T12:00:02+05:30", exit_at=f"{DAY}T13:00:00+05:30")
    assert run(repo, [winner, loser, nxt], limits=day_limited)["items"][0]["refused"] == risk.DAY_LOSS


# -- 10. reconciliation (a plan, on the dry-run record only) --------------------------------------------------------------------
def rec_row(tag="MME1", **over):
    return {"tag": tag, "tradingsymbol": "NIFTY25N2526000CE", "transaction_type": "BUY", "quantity": 65, "price": 120.6,
            "status": "COMPLETE", "sent_at": at(10, 15), "order_id": "SIM1", **over}


def kinds(report):
    return sorted((f["kind"], f["tag"]) for f in report["findings"])


def test_reconciliation_names_every_class_of_difference_and_halts_on_each_unresolved_one():
    now = at(10, 20)
    assert rec.reconcile([rec_row()], [rec_row()], now)["clean"] is True
    orphan = rec.reconcile([], [rec_row("MMEX")], now)
    assert kinds(orphan) == [(rec.UNKNOWN_ORDER, "MMEX")] and orphan["halt"] is True
    assert rec.reconcile([], [rec_row("OTHERTAG"), rec_row("")], now)["clean"] is True      # an order placed by hand is not ours
    missing = rec.reconcile([rec_row()], [], now)
    assert kinds(missing) == [(rec.MISSING_ORDER, "MME1")] and missing["halt"] is True
    fresh = rec.reconcile([rec_row(sent_at=at(10, 19, 50))], [], now)                       # inside the 30 s grace period
    assert kinds(fresh) == [(rec.PENDING, "MME1")] and fresh["halt"] is False and fresh["clean"] is False
    dup = rec.reconcile([rec_row()], [rec_row(), rec_row(order_id="SIM2")], now)
    assert kinds(dup) == [(rec.DUPLICATE, "MME1")] and dup["halt"] is True
    assert kinds(rec.reconcile([rec_row(), rec_row()], [rec_row()], now)) == [(rec.DUPLICATE, "MME1")]
    for field, theirs in (("quantity", 130), ("price", 121.0), ("status", "OPEN"), ("transaction_type", "SELL"),
                          ("tradingsymbol", "NIFTY25N2526100CE")):
        diff = rec.reconcile([rec_row()], [rec_row(**{field: theirs})], now)
        assert kinds(diff) == [(rec.MISMATCH, "MME1")] and diff["findings"][0]["fields"] == [field] and diff["halt"], field
    assert rec.reconcile([rec_row(price=120.6)], [rec_row(price="120.60")], now)["clean"] is True


def test_the_reconciliation_runs_on_the_dry_run_record_and_a_drill_book_shows_the_differences(repo):
    run(repo, [row()])
    now = at(12, 0)
    clean = book.reconcile_day(repo, DAY, now)
    assert clean["clean"] is True and clean["records"] == 3 and clean["broker_orders"] == 3   # entry, stop-loss order, exit
    assert clean["label"] == "SIMULATED" and clean["orders_sent"] == 0
    drill = book.simulated_book(_rows(repo))
    drill[0] = {**drill[0], "quantity": 999}
    del drill[1]
    drill.append({**drill[0], "tag": "MMSTRANGER", "order_id": "9"})
    report = book.reconcile_day(repo, DAY, now, drill)
    assert {k for k, _ in kinds(report)} >= {rec.MISMATCH, rec.MISSING_ORDER, rec.UNKNOWN_ORDER} and report["halt"] is True


def _rows(repo):
    with repo.connect() as conn:
        return book.stored(conn, DAY)


# -- 11. the read API and the guards ------------------------------------------------------------------------------------------
def test_the_reconcile_route_reads_the_dry_run_record(repo, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from trades import dry_run_router as rt

    async def rows(client, session):
        return [row()]
    monkeypatch.setattr(rt, "ledger_rows", rows)
    feed = rt.DryRunFeed(repo, config_loader=lambda: CFG, costs_loader=lambda: {}, limits_loader=lambda: WIDE,
                         freeze_loader=lambda: FREEZE)
    app = FastAPI()
    app.include_router(rt.dry_run_router(feed))
    client = TestClient(app)
    assert client.post("/api/trades/dry-run/run", params={"session": DAY}).json()["built"] == 3
    body = client.get("/api/trades/dry-run/reconcile", params={"session": DAY}).json()
    assert body["clean"] is True and body["label"] == "SIMULATED" and body["orders_sent"] == 0
    orders = client.get("/api/trades/dry-run/orders", params={"session": DAY}).json()["items"]
    assert all(o["pre_trade"]["allowed"] for o in orders)
    assert client.get("/api/trades/dry-run/reconcile", params={"session": "x"}).status_code == 422


TRANSPORTS = {"httpx", "requests", "urllib", "urllib3", "aiohttp", "http", "socket", "websocket", "websockets",
              "kiteconnect", "ssl", "asyncio"}


@pytest.mark.parametrize("name", ["order_controls.py", "order_rate.py", "risk_engine.py", "order_reconcile.py"])
def test_the_new_modules_are_pure_no_transport_no_kite_call_and_no_order_builder(name):
    source = (CORE / "trades" / name).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & TRANSPORTS, imported & TRANSPORTS
    calls = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not {c for c in calls if c in {"post", "put", "patch", "delete", "send", "request", "connect_ex"}
                or c.endswith(("_order", "_gtt", "Order"))}, calls
    assert "kite_order_request" not in source and "REQUEST_FIELDS" not in source       # one owner of order intents
    import sys
    sys.path.insert(0, str(CORE.parent / "tests" / "ops"))
    from test_t2498_no_order_path import KITE_WRITE, MUTATION_NAMES
    assert not MUTATION_NAMES.search(source) and not KITE_WRITE.search(source)
    assert "orders" not in imported                                                         # no order package exists at stage 0
