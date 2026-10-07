from pathlib import Path
p = Path(r"C:\DONOTDELETE\MarketMind\mia\orchestrator\tests\test_invalid_inputs.py")
t = p.read_text(encoding="utf-8")


def rep(old, new, count=1):
    global t
    assert t.count(old) == count, (t.count(old), old[:120])
    t = t.replace(old, new)


start = t.index("RB_CFG = {")
end = t.index("@bad\ndef test_risk_budget_bad_hit_rate_gives_no_kelly")
t = t[:start] + '''RB_CFG = {"max_capital_per_trade_pct": 100, "risk_pct": 1.0, "daily_limit_r": 3, "confirmed_by_user": False,
          "allowance": {"include_costs": False, "include_slippage": False},
          "expectancy": {"wilson_z": 1.96, "kelly_fraction": 0.25}}


def _capital(base, live=100_000.0):
    """T-400: the capital block (capital_snapshot.capital) with a given base; no Kite call."""
    return {"base": base, "source": "KITE_MARGINS", "live_cash": live, "unavailable": {}, "notes": []}


def _daily(budget):
    """A clean-day daily budget block for sizing (one_r_available = 1R)."""
    from orchestrator import daily_budget
    return daily_budget.compute(budget.get("one_r"), budget.get("daily_limit_r"), [], {}, None)


@bad
def test_risk_budget_bad_equity_gives_no_one_r(value):
    try:
        b = rb.build_budget(RB_CFG, _capital(value))
    except Exception:    # noqa: BLE001 - a clear error is acceptable
        return
    assert b["one_r"] is None or (finite(b["one_r"]) and b["one_r"] > 0), (value, b["one_r"])
    assert "effective_per_trade" not in b and "ceilings" not in b


@bad
def test_risk_budget_bad_kite_margins_give_no_base(value):
    """T-400.2: a malformed Kite opening balance or collateral is unknown (never a base, never 0)."""
    from datetime import datetime, timezone
    from orchestrator import capital_snapshot
    capital_snapshot.bind(None)
    capital_snapshot.reset_memory()
    margins, _ = capital_snapshot.margins_from_body({"opening_balance": value, "live_balance": value,
                                                     "collateral": 0.0, "source": "KITE_MARGINS",
                                                     "fetched_at": "2026-10-08T09:05:00+05:30"})
    cap = capital_snapshot.capital({"equity": {"collateral_in_opening_balance": "UNVERIFIED"}}, margins, None,
                                   datetime(2026, 10, 8, 3, 40, tzinfo=timezone.utc))
    capital_snapshot.reset_memory()
    assert cap["base"] is None or (finite(cap["base"]) and cap["base"] > 0)
    assert cap["live_cash"] is None or (finite(cap["live_cash"]) and cap["live_cash"] >= 0)


@bad
@pytest.mark.parametrize("field", ["entry", "stop", "lot_size"])
def test_risk_budget_bad_sizing_input_never_fits(field, value):
    if field == "lot_size" and value is True:
        pytest.skip("a bool lot size is a typing slip, item_sizing converts through _num first")
    budget = rb.build_budget(RB_CFG, _capital(100_000.0))
    kw = {"entry": 100.0, "stop": 90.0, "lot_size": 65}
    kw[field] = value
    try:
        out = rb.idea_sizing(budget, RB_CFG, kind="EQUITY", daily=_daily(budget), **kw)
    except Exception:    # noqa: BLE001
        return
    assert out["fit"] != "FITS", (field, value, out["lots_that_fit"])


@bad
def test_risk_budget_item_sizing_never_raises_and_never_fits_on_malformed_card(value):
    budget = rb.build_budget(RB_CFG, _capital(100_000.0))
    out = rb.item_sizing(budget, RB_CFG, {"kind": "EQUITY", "entry": value, "stop": value, "targets": [value]},
                         daily=_daily(budget))
    assert out["fit"] != "FITS" and out["information_only"] is True


''' + t[end:]
rep('''def test_risk_budget_bad_hit_rate_gives_no_kelly(value, guardrails_on):
    budget = rb.build_budget(RB_CFG, {}, 100_000, "MANUAL")''', '''def test_risk_budget_bad_hit_rate_gives_no_kelly(value):
    budget = rb.build_budget(RB_CFG, _capital(100_000.0))''')
start = t.index("@bad\ndef test_option_guide_bad_budget_inputs_never_give_a_positive_budget(value):")
end = t.index("@bad\ndef test_option_guide_lots_fit_never_positive_on_a_malformed_figure(value):")
t = t[:start] + '''@bad
def test_option_guide_bad_budget_inputs_never_give_a_positive_budget(value):
    """T-400: the guide's budget is 1R available from the daily budget block; a malformed figure is no budget."""
    got = _raises_or_blocks(lambda: og.budget({"one_r_available": value, "one_r": value, "unavailable": {}}))
    if got is None:
        return
    eff = got["effective"]
    assert eff is None or (finite(eff) and eff >= 0), (value, eff)


def test_option_guide_negative_budget_never_fits():
    assert _no_fit_claimed(og_guide(day={"one_r_available": -3000.0, "one_r": 3000.0, "unavailable": {}}))


def test_option_guide_without_a_daily_budget_claims_no_fit():
    """Review M3: no daily budget block -> 1R available unknown -> no row FITS (never a clean day)."""
    g = og_guide(day=None)
    assert _no_fit_claimed(g) and g["budget"]["effective"] is None and g["budget"]["reason"]


''' + t[end:]
p.write_text(t, encoding="utf-8")
print("ok")
