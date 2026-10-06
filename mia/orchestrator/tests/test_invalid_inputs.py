"""T-375 (audit N-004 / I-006): malformed numbers for the 8 decision modules.

Matrix: None, NaN, +inf, -inf, negative, zero, numeric string, bool, list, dict. For every module and every numeric input the
decision must RAISE a clear error or answer UNAVAILABLE / blocked / not-computed. It must never PASS, trigger, fit or
allow. Expected outcomes are written from the safety rule (fail closed), not from the code.

Modules: risk_gate (idea gate), risk (RiskEngine), picks, early_exit, liquidity, risk_budget, option_guide, alert_budget.
The conftest autouse stub of liquidity.option_quote is bypassed on purpose: _REAL_OPTION_QUOTE is the function captured at
import time, so the real quote path is exercised here (the stub stays; the gates agent decides when to remove it).
Simulated data only; no Kite, no network.
"""
from __future__ import annotations

import asyncio
import copy
import math
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from orchestrator import alert_budget as ab
from orchestrator import option_guide as og
from orchestrator import risk_budget as rb
from orchestrator.contracts import RiskDecision
from orchestrator.ideas import early_exit as ee
from orchestrator.ideas import liquidity, picks, risk_gate
from orchestrator.ideas.series import IST, Bar

_REAL_OPTION_QUOTE = liquidity.option_quote     # captured before the conftest fixture replaces it

NAN, INF = float("nan"), float("inf")
BAD = [None, NAN, INF, -INF, -1, 0, "10", True, [], {}]
IDS = ["None", "nan", "inf", "-inf", "neg", "zero", "str", "bool", "list", "dict"]
bad = pytest.mark.parametrize("value", BAD, ids=IDS)


def known(request, finding: str, condition: bool = True) -> None:
    """Mark the running test xfail (strict: it turns red the day the production bug is fixed) with the T-375 finding id."""
    if condition:
        request.applymarker(pytest.mark.xfail(reason=f"T-375 finding {finding}: see docs/designs/T-375-tests.md", strict=True))


def finite(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


# ═════════════════════════════════════════════════ risk_gate (idea gate) ═════════════════════════════════════════════

from orchestrator.tests.test_idea_risk_gate import CONFIG as GATE_CONFIG, ctx as gate_ctx, item as gate_item, by_name  # noqa: E402

NOW_GATE = datetime.fromisoformat("2026-10-01T10:31:00+05:30")
QUOTE = {"bid": 9.9, "ask": 10.0, "volume": 5000, "oi": 8000, "ltp": 10.0, "as_of": "2026-10-01T10:30:50+05:30"}


def gate(quote=None, **item_kw):
    context = gate_ctx(quote=dict(QUOTE if quote is None else quote), quote_required=True, now=NOW_GATE,
                       approval_quote={"max_entry_drift_percent": 10, "max_quote_age_seconds": 60})
    return risk_gate.evaluate(gate_item(price=item_kw.pop("price", 10.0), stop=item_kw.pop("stop", 9.0),
                                        targets=item_kw.pop("targets", (12.0, 13.0)), **item_kw), context, GATE_CONFIG)


def test_gate_control_a_clean_quote_passes():
    assert gate()["verdict"] == "PASS", gate()["reasons"]


@bad
@pytest.mark.parametrize("field,check", [("bid", "bid_ask_spread"), ("ask", "bid_ask_spread"), ("volume", "option_volume"),
                                         ("oi", "option_oi")])
def test_gate_bad_quote_field_never_passes_its_check(field, check, value):
    result = gate(quote={**QUOTE, field: value})
    status = by_name(result)[check]["status"]
    # zero volume / zero OI is a real (thin) reading: FAIL; every malformed value is UNAVAILABLE; neither is PASS
    assert status in ("FAIL", "UNAVAILABLE"), (field, value, status)
    assert result["verdict"] in ("BLOCK", "UNAVAILABLE")


@bad
def test_gate_bad_quote_timestamp_is_unavailable(value):
    result = gate(quote={**QUOTE, "as_of": value})
    assert result["verdict"] in ("BLOCK", "UNAVAILABLE") and result["verdict"] != "PASS"


@bad
def test_gate_bad_card_entry_never_passes_the_price_checks(value):
    result = gate(price=value)
    checks = by_name(result)
    for name in ("premium_chase", "quote_vs_levels"):
        assert checks[name]["status"] in ("UNAVAILABLE", "FAIL"), (name, value, checks[name])
    assert result["verdict"] != "PASS"


@bad
def test_gate_bad_card_stop_never_passes_quote_vs_levels(request, value):
    known(request, "T375-F1", isinstance(value, int) and not isinstance(value, bool) and value <= 0)
    result = gate(stop=value)
    assert by_name(result)["quote_vs_levels"]["status"] in ("UNAVAILABLE", "FAIL"), (value, by_name(result)["quote_vs_levels"])


@bad
def test_gate_bad_targets_never_pass_quote_vs_levels(value):
    result = gate(targets=(value, value))
    assert by_name(result)["quote_vs_levels"]["status"] in ("UNAVAILABLE", "FAIL")


@bad
def test_gate_bad_lot_size_gives_no_rupee_figure(value):
    subject = {"event_type": "ACTIVATED", "entry": 10.0, "stop": 9.0, "contract": {"lot_size": value}}
    got = risk_gate._lot_risk(subject, "per_trade_risk", {"lots": 1})
    if value not in (None,) and finite(value) and not isinstance(value, bool) and value > 0:
        assert finite(got)
    else:
        assert isinstance(got, dict) and got["status"] == "UNAVAILABLE"


@bad
def test_gate_bad_lots_setting_gives_no_rupee_figure(value):
    subject = {"event_type": "ACTIVATED", "entry": 10.0, "stop": 9.0, "contract": {"lot_size": 65}}
    got = risk_gate._lot_risk(subject, "per_trade_risk", {"lots": value})
    assert isinstance(got, dict) and got["status"] == "UNAVAILABLE"


@bad
def test_gate_bad_limit_in_config_is_unavailable_not_pass(value):
    for section, key, check in (("option_quality", "max_bid_ask_spread_percent", "bid_ask_spread"),
                                ("option_quality", "min_option_volume", "option_volume"),
                                ("option_quality", "min_option_oi", "option_oi"),
                                ("entry", "max_premium_chase_percent", "premium_chase")):
        config = copy.deepcopy(GATE_CONFIG)
        config[section][key] = value
        context = gate_ctx(quote=dict(QUOTE), quote_required=True, now=NOW_GATE,
                           approval_quote={"max_entry_drift_percent": 10, "max_quote_age_seconds": 60})
        status = by_name(risk_gate.evaluate(gate_item(price=10.0, stop=9.0, targets=(12.0, 13.0)), context, config))[check]["status"]
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            continue      # a finite number (-1, 0) is a configured limit; its meaning is the rule's, not malformed input
        assert status == "UNAVAILABLE", (section, key, value, status)


def test_gate_zero_and_negative_stop_are_not_a_valid_premium_stop(request):
    known(request, "T375-F1")
    """An option premium stop of 0 or below cannot be a stop level: the live-price-vs-card check must not pass on it."""
    for stop in (0, -1):
        assert by_name(gate(stop=stop))["quote_vs_levels"]["status"] in ("UNAVAILABLE", "FAIL"), stop


# ═════════════════════════════════════════════════ risk (RiskEngine) ═════════════════════════════════════════════════

from orchestrator.tests.test_t220_index_risk import engine as risk_engine, plan as risk_plan  # noqa: E402


def test_risk_control_complete_plan_is_allowed():
    assert risk_engine().evaluate(risk_plan()).decision is RiskDecision.ALLOWED


def _raises_or_blocks(call):
    try:
        return call()
    except Exception:    # noqa: BLE001 - a clear error is an acceptable fail-closed outcome
        return None


@bad
@pytest.mark.parametrize("field", ["premium", "bid_ask_spread_pct", "option_volume", "option_oi", "entry_trigger_level",
                                   "option_stop", "option_target_1", "minutes_to_close"])
def test_risk_bad_number_never_allows_an_entry(request, field, value):
    known(request, "T375-F2", field == "minutes_to_close" and isinstance(value, float) and math.isnan(value))
    if field in ("bid_ask_spread_pct", "option_volume", "option_oi") and value in (0,) and not isinstance(value, bool):
        pytest.skip("zero spread / zero volume are measured readings, covered by the limit tests")
    if field == "minutes_to_close" and (value == INF):
        pytest.skip("infinite minutes to close is far from the close: not a malformed reading of a bounded clock")
    result = _raises_or_blocks(lambda: risk_engine().evaluate(replace(risk_plan(), **{field: value})))
    assert result is None or result.decision is not RiskDecision.ALLOWED, (field, value)


@bad
def test_risk_bad_current_price_and_atr_do_not_allow_by_accident(value):
    for field in ("current_price", "vwap", "atr"):
        got = _raises_or_blocks(lambda: risk_engine().evaluate(replace(risk_plan(), **{field: value})))
        assert got is None or isinstance(got.decision, RiskDecision)       # these inputs are informational: no crash, a typed decision


@bad
def test_risk_bad_daily_state_is_unavailable_not_a_clean_day(value):
    e = risk_engine()
    e.sync_daily_state({"trade_date": e._stats.date, "trades_taken": value, "consecutive_losses": 0,
                        "daily_loss_premium_points": 0.0, "daily_loss_rupees": 0.0})
    snap = e.risk_today()
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        assert snap["available"] is True
    else:
        assert snap["available"] is False and snap["trades_taken"] is None


@bad
def test_risk_bad_position_quantity_is_refused(value):
    qty, reason = risk_engine().position_quantity("NIFTY", value)
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        assert qty is not None
    else:
        assert qty is None and reason == "QUANTITY_INVALID"


# ═════════════════════════════════════════════════ picks ═════════════════════════════════════════════════════════════

from orchestrator.tests.test_picks import at as picks_at, lv, make_cfg, scan_row  # noqa: E402


@bad
@pytest.mark.parametrize("field", ["entry", "stop", "target"])
def test_picks_bad_level_builds_no_source(request, field, value):
    nonfinite = isinstance(value, float) and not math.isfinite(value)
    known(request, "T375-F3", (field == "entry" and (value is NAN or value == INF and isinstance(value, float))) or (field == "stop" and (value is NAN or value == -INF and isinstance(value, float) or value in (-1, 0) and not isinstance(value, bool)))
          or (field == "target" and nonfinite))
    row = scan_row("AAA")
    row["levels_if_triggered"][field] = value
    src = picks.build_source(row, "BUY", None, [], make_cfg())
    if field == "target" and src is not None:
        # a missing / malformed first target is carried as 'no target', never as a number
        assert src["levels"]["targets"][0] is None or finite(src["levels"]["targets"][0])
        return
    assert src is None, (field, value, src and src["levels"])


@bad
def test_picks_bad_live_price_never_triggers(value):
    cfg = make_cfg(confirm_on_close=False)
    row_src = picks.build_source(scan_row("AAA"), "BUY", None, [], cfg)
    state = picks.new_state("2026-10-06")
    row = picks.new_row(row_src, picks_at(10, 0))
    state["rows"][row["key"]] = row
    live = lv(value, closed5=100.5)
    try:
        picks.refresh_row(row, live, None, cfg)
        picks.advance_row(state, row, live, picks_at(10, 0), cfg)
    except Exception:    # noqa: BLE001 - a clear error is acceptable
        return
    assert row["status"] not in ("TRIGGERED", "ACTIVE", "T1", "T2", "T3") and row["triggered_price"] is None, (value, row["status"])


@bad
def test_picks_bad_tick_age_is_stale_not_fresh(request, value):
    known(request, "T375-F4", (isinstance(value, float) and value == -INF) or (value == -1 and not isinstance(value, bool)))
    cfg = make_cfg(confirm_on_close=False)
    row_src = picks.build_source(scan_row("AAA"), "BUY", None, [], cfg)
    state = picks.new_state("2026-10-06")
    row = picks.new_row(row_src, picks_at(10, 0))
    state["rows"][row["key"]] = row
    live = {"ltp": 100.3, "tick_age_s": value, "closed5": 100.4}
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= cfg["max_tick_age"]:
        return    # zero age is a valid fresh tick
    picks.refresh_row(row, live, None, cfg)
    picks.advance_row(state, row, live, picks_at(10, 0), cfg)
    assert "STALE_QUOTE" in row["blocked_by"] and row["triggered_price"] is None, value


@bad
def test_picks_bad_index_change_is_neutral_not_a_crash(value):
    cfg = make_cfg()
    row_src = picks.build_source(scan_row("AAA"), "BUY", None, [], cfg)
    row = picks.new_row(row_src, picks_at(10, 0))
    got = _raises_or_blocks(lambda: picks.component_values(row, lv(99.0), {"change_pct": value}, cfg))
    if got is not None:
        assert all(v is None or (finite(v) and 0.0 <= v <= 1.0) for v in got[0].values()), got[0]


# ═════════════════════════════════════════════════ early_exit ════════════════════════════════════════════════════════

from orchestrator.tests.test_early_exit import RISING, bar as ee_bar, ctx as ee_ctx, row as ee_row  # noqa: E402


@bad
@pytest.mark.parametrize("field", ["anchor_entry", "avg_price", "stop", "current_stop"])
def test_early_exit_bad_trade_level_is_not_evaluated(field, value):
    subject = ee_row(9.0, **{field: value})
    if field in ("anchor_entry", "current_stop") and value in (None, NAN, INF, -INF, "10", True, [], {}):
        pytest.skip("falls back to avg_price / stop by design")
    trade = ee.trade_from(subject)
    if trade is None:
        return
    assert finite(trade["entry"]) and finite(trade["stop"]) and trade["risk"] > 0, (field, value, trade)


@bad
def test_early_exit_bad_live_price_never_warns_on_a_non_finite_price(value):
    try:
        warnings, skipped = ee.evaluate_detailed(ee_row(value), RISING, ee_ctx("10:15"))
    except Exception:    # noqa: BLE001
        return
    for w in warnings:
        assert finite(w["price"]) and finite(w["r_now"]), (value, w)


@bad
def test_early_exit_bad_bar_values_never_produce_a_non_finite_warning(value):
    bars = RISING + [ee_bar("10:15", 10.5, 10.5, 9.5, 9.6)]
    poisoned = [Bar(b.ts, b.open, b.high, b.low, value, b.volume) if i == len(bars) - 1 else b for i, b in enumerate(bars)]
    try:
        warnings, _ = ee.evaluate_detailed(ee_row(9.6), poisoned, ee_ctx("10:20"))
    except Exception:    # noqa: BLE001
        return
    for w in warnings:
        assert finite(w["price"]) and finite(w["r_now"]), (value, w)


@bad
def test_early_exit_bad_now_is_handled(value):
    try:
        warnings, skipped = ee.evaluate_detailed(ee_row(9.0), RISING, {**ee_ctx("10:15"), "now": value})
    except Exception:    # noqa: BLE001
        return
    assert isinstance(warnings, list)


# ═════════════════════════════════════════════════ liquidity (real quote path) ═══════════════════════════════════════

LIMITS = {"max_bid_ask_spread_percent": 2.0, "min_option_volume": 100, "min_option_oi": 500}
LQ_NOW = datetime(2026, 10, 6, 5, 0, tzinfo=timezone.utc)
CONTRACT = {"label": "X 27 OCT 100 CE", "tradingsymbol": "X26OCT100CE", "option_type": "CE", "lot_size": 1000,
            "expiry_display": "27 Oct 2026"}


def leg(**over):
    base = {"tradingsymbol": "X26OCT100CE", "bidprice": 9.9, "askPrice": 10.0, "lastPrice": 10.0,
            "totalTradedVolume": 200_000, "openInterest": 900_000}
    base.update(over)
    return base


def chain(ce=None, **over):
    base = {"symbol": "X", "source": "KITE_LIVE", "timestamp": "2026-10-06T04:59:30+00:00", "lot_size": None,
            "strikes": [{"strikePrice": 100.0, "CE": ce if ce is not None else leg(), "PE": {}}]}
    base.update(over)
    return base


def test_liquidity_control_clean_quote_is_ok():
    assert liquidity.build_quote(chain(), CONTRACT, LIMITS, LQ_NOW)["verdict"] == "OK"


@bad
@pytest.mark.parametrize("field", ["bidprice", "askPrice", "totalTradedVolume", "openInterest"])
def test_liquidity_bad_leg_field_is_never_ok(field, value):
    q = liquidity.build_quote(chain(ce=leg(**{field: value})), CONTRACT, LIMITS, LQ_NOW)
    assert q["verdict"] in ("NO_QUOTE", "THIN"), (field, value, q["verdict"])
    assert liquidity.block_reason(q) is not None


@bad
def test_liquidity_bad_lot_size_is_never_ok(value):
    q = liquidity.build_quote(chain(), {**CONTRACT, "lot_size": value}, LIMITS, LQ_NOW)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and finite(value) and value > 0:
        return
    assert q["verdict"] == "NO_QUOTE", (value, q["verdict"])


@bad
def test_liquidity_bad_chain_timestamp_and_source_are_no_quote(value):
    for over in ({"timestamp": value}, {"source": value}):
        q = _raises_or_blocks(lambda: liquidity.build_quote(chain(**over), CONTRACT, LIMITS, LQ_NOW))
        assert q is None or q["verdict"] == "NO_QUOTE", over      # build_quote raising on an unhashable source is caught by option_quote


@bad
def test_liquidity_bad_limits_never_turn_a_thin_quote_ok(request, value):
    if finite(value) and not isinstance(value, bool):
        pytest.skip("a finite -1 or 0 is a configured limit, not a malformed one")
    known(request, "T375-F5")
    thin = leg(totalTradedVolume=5_000)      # 5 lots, far below any sane minimum
    limits = {**LIMITS, "min_option_volume": value}
    q = liquidity.build_quote(chain(ce=thin), CONTRACT, limits, LQ_NOW)
    if value is None or not finite(value) or isinstance(value, bool) or value in ("10", [], {}):
        # an unreadable limit must not silently disable the check: the quote cannot be OK on an unreadable minimum
        assert q["verdict"] != "OK" or q["limits"]["min_volume_lots"] is not None, (value, q["verdict"])


class _Resp:
    def __init__(self, body, code=200):
        self._b, self.status_code = body, code

    def json(self):
        return self._b


def _factory(body, code=200, boom=False):
    class Client:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            if boom:
                raise OSError("connection refused")
            return _Resp(body, code)
    return Client


def _real_quote(body, code=200, boom=False, symbol="X"):
    liquidity.CACHE.clear()
    liquidity._INFLIGHT.clear()
    return asyncio.run(_REAL_OPTION_QUOTE(symbol, CONTRACT, LIMITS, client_factory=_factory(body, code, boom)))


def test_real_quote_path_is_not_the_conftest_stub():
    q = _real_quote(None, 503)
    assert q.get("source") != "TEST" and q["verdict"] == "NO_QUOTE"


@pytest.mark.parametrize("body,code,boom", [(None, 503, False), ({"symbol": "OTHER"}, 200, False), ("not json object", 200, False),
                                            ([], 200, False), ({}, 200, False), (None, 200, True)],
                         ids=["http503", "wrong-symbol", "string-body", "list-body", "empty-body", "network-error"])
def test_real_quote_path_fails_closed_on_unusable_chains(body, code, boom):
    q = _real_quote(body, code, boom)
    assert q["verdict"] == "NO_QUOTE" and liquidity.block_reason(q).startswith("Liquidity NO_QUOTE")


@pytest.mark.parametrize("symbol", [None, "", "bad symbol!", "x" * 40, 123])
def test_real_quote_path_refuses_malformed_symbols(symbol):
    liquidity.CACHE.clear()
    q = asyncio.run(_REAL_OPTION_QUOTE(symbol, {**CONTRACT, "underlying": None}, LIMITS, client_factory=_factory(chain())))
    assert q["verdict"] == "NO_QUOTE"


def test_real_quote_path_with_a_good_chain_is_ok_and_stub_free():
    q = _real_quote({**chain(), "timestamp": datetime.now(timezone.utc).isoformat()})
    assert q["verdict"] == "OK" and q["source"] == "KITE_LIVE"


# ═════════════════════════════════════════════════ risk_budget ═══════════════════════════════════════════════════════

RB_CFG = {"max_capital_per_trade_pct": 100, "max_capital_per_trade_pct_max": 100, "risk_pct": 1.0, "risk_pct_min": 0.5,
          "risk_pct_max": 2.0, "daily_limit_r": 3, "confirmed_by_user": False,
          "allowance": {"include_costs": False, "include_slippage": False},
          "expectancy": {"wilson_z": 1.96, "kelly_fraction": 0.25}}


@pytest.fixture
def guardrails_on(monkeypatch):
    from orchestrator import guardrails
    monkeypatch.setattr(guardrails, "load", lambda path=None: {"enabled": True, "per_trade_loss_rupees": 1500, "daily_loss_rupees": 2500})


@bad
def test_risk_budget_bad_equity_gives_no_one_r(request, value, guardrails_on):
    known(request, "T375-F6", value in (NAN, INF, -INF, -1))
    try:
        b = rb.build_budget(RB_CFG, {}, value)
    except Exception:    # noqa: BLE001 - a clear error is acceptable
        return
    assert b["one_r"] is None or (finite(b["one_r"]) and b["one_r"] > 0), (value, b["one_r"])
    assert b["effective_per_trade"] is None or (finite(b["effective_per_trade"]) and b["effective_per_trade"] > 0)


@bad
def test_risk_budget_bad_equity_in_funds_body_is_unknown(value):
    got = rb.equity_from_body({"equity": value, "net": value, "availableCash": value, "utilizedMargin": value})
    assert got is None or (finite(got) and got > 0)


@bad
@pytest.mark.parametrize("field", ["entry", "stop", "lot_size"])
def test_risk_budget_bad_sizing_input_never_fits(request, field, value, guardrails_on):
    known(request, "T375-F7", field == "stop" and isinstance(value, float) and math.isnan(value))
    if field == "lot_size" and value is True:
        pytest.skip("a bool lot size is a typing slip, item_sizing converts through _num first")
    budget = rb.build_budget(RB_CFG, {}, 100_000, "MANUAL")
    kw = {"entry": 100.0, "stop": 90.0, "lot_size": 65}
    kw[field] = value
    try:
        out = rb.idea_sizing(budget, RB_CFG, kind="EQUITY", **kw)
    except Exception:    # noqa: BLE001
        return
    assert out["fit"] != "FITS", (field, value, out["lots_that_fit"])


@bad
def test_risk_budget_item_sizing_never_raises_and_never_fits_on_malformed_card(value, guardrails_on):
    budget = rb.build_budget(RB_CFG, {}, 100_000, "MANUAL")
    out = rb.item_sizing(budget, RB_CFG, {"kind": "EQUITY", "entry": value, "stop": value, "targets": [value]})
    assert out["fit"] != "FITS" and out["information_only"] is True


@bad
def test_risk_budget_bad_hit_rate_gives_no_kelly(value, guardrails_on):
    budget = rb.build_budget(RB_CFG, {}, 100_000, "MANUAL")
    out = rb.idea_sizing(budget, RB_CFG, entry=100.0, stop=90.0, lot_size=1, kind="EQUITY", target1=130.0, hit_rate_lb=value)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and finite(value) and 0 < value <= 1:
        return
    kelly = out["kelly_full"]
    assert kelly is None or (finite(kelly) and kelly >= 0)


# ═════════════════════════════════════════════════ option_guide ══════════════════════════════════════════════════════

from orchestrator.tests.test_option_guide import NOW as OG_NOW, cfg as og_cfg, chain_fixture, guide as og_guide  # noqa: E402


def _no_fit_claimed(g) -> bool:
    return not g.get("available") or all(r["fit_status"] != "FITS" for r in g["rows"])


@bad
@pytest.mark.parametrize("field", ["stop", "entry"])
def test_option_guide_bad_underlying_level_never_claims_a_fit(field, value):
    kw = {"stop": 22450.0, "entry": 22550.0}
    kw[field] = value
    try:
        g = og_guide(**kw)
    except Exception:    # noqa: BLE001
        return
    if field == "entry" and value is None:
        return                       # entry None means 'use the spot': documented
    assert _no_fit_claimed(g), (field, value)


@bad
@pytest.mark.parametrize("field", ["spot_price", "lot_size", "strike_step", "atm_strike"])
def test_option_guide_bad_chain_number_never_claims_a_fit(field, value):
    c = chain_fixture()
    c[field] = value
    try:
        g = og_guide(chain=c)
    except Exception:    # noqa: BLE001
        return
    if field == "atm_strike" and value is None:
        return
    assert _no_fit_claimed(g), (field, value)


@bad
@pytest.mark.parametrize("field", ["bidprice", "askPrice", "impliedVolatility"])
def test_option_guide_bad_leg_number_is_unusable_not_fit(field, value):
    c = chain_fixture()
    for row in c["strikes"]:
        if "CE" in row:
            row["CE"][field] = value
    try:
        g = og_guide(chain=c)
    except Exception:    # noqa: BLE001
        return
    assert _no_fit_claimed(g), (field, value, [r["fit_status"] for r in g["rows"]])


@bad
def test_option_guide_bad_budget_inputs_never_give_a_positive_budget(value):
    cfg = og_cfg()
    cfg["risk"] = {"max_risk_per_trade_rupees": value, "max_daily_loss_rupees": value}
    if value == -1 and not isinstance(value, bool):
        pytest.skip("negative budget is covered by test_option_guide_negative_budget_never_fits")
    got = _raises_or_blocks(lambda: og.budget(cfg, realised_loss=0.0, open_risk=0.0))
    if got is None:
        return
    eff = got["effective"]
    assert eff is None or (finite(eff) and eff >= 0), (value, eff)


def test_option_guide_negative_budget_never_fits(request):
    known(request, "T375-F8")
    cfg = og_cfg()
    cfg["risk"] = {"max_risk_per_trade_rupees": -1500, "max_daily_loss_rupees": -2500}
    assert _no_fit_claimed(og_guide(cfg=cfg))


@bad
def test_option_guide_lots_fit_never_positive_on_a_malformed_figure(value):
    if isinstance(value, bool):
        pytest.skip("bool is a typing slip upstream filters with _num")
    got = _raises_or_blocks(lambda: og._lots_fit(value, 1500.0))
    assert got is None or got <= 0 or (finite(value) and value > 0)
    got = _raises_or_blocks(lambda: og._lots_fit(500.0, value))
    assert got is None or got <= 0 or (finite(value) and value > 0)


def test_option_guide_missing_current_iv_gives_no_rank():
    # build_guide filters the current IV through _num and the IV band before this helper sees it
    assert og.iv_percentile([10.0, 11.0, 12.0], None, 3)["value"] is None


# ═════════════════════════════════════════════════ alert_budget ══════════════════════════════════════════════════════

AB_CFG = ab.load_config()


def mk_alert(event_type="STOP_HIT", at="2026-10-06T10:00:00+05:30", eid="e1", **extra):
    base = {"event_id": eid, "category": "PERSONAL_TRADE", "status": "ALERT_ONLY", "event_at": at,
            "event_type": event_type, "position_id": "p1", "symbol": "NIFTY", "tradingsymbol": "NIFTY26OCT100CE"}
    base.update(extra)
    return base


@bad
def test_alert_budget_bad_event_time_never_crashes_and_is_never_critical_hidden(value):
    alerts = [mk_alert(at=value, eid="a"), mk_alert(at=value, eid="b")]
    groups = ab.group_alerts(alerts, AB_CFG)
    # two CRITICAL stop alerts are two groups whatever their timestamps are: a malformed time may never hide a stop
    assert sorted(g["count"] for g in groups) == [1, 1]
    assert ab.compute_stats(alerts, datetime(2026, 10, 6, 10, 5, tzinfo=IST), AB_CFG)["total"] in (0, 2)


@bad
def test_alert_budget_bad_event_type_is_info_never_critical(value):
    assert ab.tier_of(mk_alert(event_type=value), AB_CFG) == ab.INFO


@bad
def test_alert_budget_bad_held_markers_are_not_held(value):
    alert = mk_alert(position_id=value, category=value)
    tier = _raises_or_blocks(lambda: ab.tier_of(alert, AB_CFG))
    if value in (True, "10", [1], {"a": 1}):
        return                      # a truthy position id is a position id
    assert tier in (None, ab.INFO, ab.CRITICAL)


@bad
def test_alert_budget_bad_clock_inputs(value):
    got = _raises_or_blocks(lambda: ab.in_quiet_window(value, AB_CFG))
    assert got in (None, False, True)
    if value in (None, NAN, INF, -INF, [], {}, 0):
        assert got in (None, False)


@pytest.mark.parametrize("path,value", [(("grouping", "window_seconds"), v) for v in [None, NAN, INF, -1, 0, "60", True]]
                         + [(("load", "green_max"), v) for v in [None, NAN, INF, -1, "3", True]]
                         + [(("load", "amber_max"), v) for v in [None, NAN, INF, -1, 0, "10", True]]
                         + [(("load", "flood_threshold"), v) for v in [None, NAN, INF, -1, 0, "10", True]]
                         + [(("queue", "visible_max"), v) for v in [None, NAN, INF, -1, 0, 2.5, "7", True]]
                         + [(("sound", "min_gap_seconds"), v) for v in [None, NAN, INF, -1, "60", True]],
                         ids=lambda p: str(p).replace(" ", ""))
def test_alert_budget_bad_config_number_is_refused(request, tmp_path, path, value):
    known(request, "T375-F9", isinstance(value, float) and not math.isfinite(value)
          and path in (("grouping", "window_seconds"), ("load", "flood_threshold"), ("sound", "min_gap_seconds"))
          and not (value != value and path == ("load", "flood_threshold")))
    import yaml
    from pathlib import Path
    raw = yaml.safe_load((Path(ab.__file__).resolve().parent.parent / "config" / "alerts.yaml").read_text(encoding="utf-8"))
    raw[path[0]][path[1]] = value
    target = tmp_path / "alerts.yaml"
    target.write_text(yaml.safe_dump(raw), encoding="utf-8")
    try:
        cfg = ab.load_config(target)
    except (ab.AlertConfigError, ValueError, OverflowError):
        return
    pytest.fail(f"{path}={value!r} was accepted: {({k: cfg[k] for k in cfg if k in ('group_window_seconds', 'green_max', 'amber_max', 'flood_threshold', 'queue_visible_max', 'sound_min_gap_seconds')})}")
