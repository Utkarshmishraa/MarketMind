"""Deterministic calculators: order metrics, margins, returns, leverage, valuation, DCF arithmetic, scenarios,
re-rating split; units and periods never mixed; missing stays null and lowers confidence; EPS is diluted."""
from __future__ import annotations

import math
from datetime import UTC, date, datetime

import pytest

from fundamentals import metrics as m
from fundamentals import valuation as v
from fundamentals.records import Basis, Company, FinancialFact, PeriodType
from fundamentals.store import Store

FY26, FY25 = date(2026, 3, 31), date(2025, 3, 31)


def test_order_metrics_carry_their_parts():
    inflow = m.flow("order_inflow", 2_000.0, FY26, 3)
    revenue_q = m.flow("revenue", 1_600.0, FY26, 3)
    btb = m.book_to_bill(inflow, revenue_q)
    assert btb.value == pytest.approx(1.25) and btb.unit == "X" and btb.confidence == "HIGH"
    assert btb.numerator["name"] == "order_inflow" and btb.denominator["period"] == "2025-12-31..2026-03-31"
    cover = m.order_book_to_trailing_revenue(m.stock("order_book", 70_000.0, FY26), m.flow("revenue", 23_000.0, FY26, 12))
    assert cover.value == pytest.approx(70_000 / 23_000) and cover.unit == "YEARS"
    opening = m.stock("order_book", 64_000.0, date(2025, 12, 31))
    assert m.execution_rate(revenue_q, opening).value == pytest.approx(2.5)
    assert m.cancellation_rate(m.flow("cancellations", 64.0, FY26, 3), opening).value == pytest.approx(0.1)
    growth = m.inflow_growth(inflow, m.flow("order_inflow", 1_600.0, FY25, 3))
    assert growth.value == pytest.approx(25.0) and growth.unit == "PCT"


def test_units_and_periods_are_not_mixed():
    q = m.flow("order_inflow", 2_000.0, FY26, 3)
    with pytest.raises(m.MixedInputs, match="periods differ"):
        m.book_to_bill(q, m.flow("revenue", 23_000.0, FY26, 12))
    with pytest.raises(m.MixedInputs, match="bases differ"):
        m.book_to_bill(q, m.flow("revenue", 1_600.0, FY26, 3, basis="STANDALONE"))
    with pytest.raises(m.MixedInputs, match="units differ"):
        m.book_to_bill(q, m.flow("shares", 1_600.0, FY26, 3, unit="SHARES"))
    with pytest.raises(m.MixedInputs, match="START"):
        m.execution_rate(m.flow("revenue", 1_600.0, FY26, 3), m.stock("order_book", 64_000.0, FY26))
    with pytest.raises(m.MixedInputs, match="12 months"):
        m.order_book_to_trailing_revenue(m.stock("order_book", 1.0, FY26), m.flow("revenue", 1.0, FY26, 3))
    with pytest.raises(m.MixedInputs, match="twelve months"):
        m.roe(m.flow("pat", 10.0, FY26, 3), None, m.stock("net_worth", 100.0, FY26))


def test_margins_returns_leverage_cash():
    rev, ebitda = m.flow("revenue", 1_000.0, FY26, 12), m.flow("ebitda", 250.0, FY26, 12)
    assert m.gross_margin(rev, m.flow("cost_of_materials", 550.0, FY26, 12)).value == pytest.approx(45.0)
    assert m.ebitda_margin(ebitda, rev).value == pytest.approx(25.0)
    ebit = m.derive_ebit(m.flow("pbt", 180.0, FY26, 12), m.flow("finance_cost", 20.0, FY26, 12))
    assert ebit.value == 200.0 and ebit.quality == "DERIVED"
    em = m.ebit_margin(ebit, rev)
    assert em.value == pytest.approx(20.0) and em.confidence == "MEDIUM"
    assert m.net_margin(m.flow("pat", 150.0, FY26, 12), rev).value == pytest.approx(15.0)
    ce1 = m.capital_employed(m.stock("net_worth", 900.0, FY26), m.stock("total_debt", 300.0, FY26))
    ce0 = m.capital_employed(m.stock("net_worth", 700.0, FY25), m.stock("total_debt", 300.0, FY25))
    r = m.roce(ebit, ce0, ce1)
    assert r.value == pytest.approx(200.0 / 1_100.0 * 100.0) and "average" in r.notes[0]
    closing_only = m.roe(m.flow("pat", 150.0, FY26, 12), None, m.stock("net_worth", 900.0, FY26))
    assert closing_only.value == pytest.approx(150 / 900 * 100) and closing_only.confidence == "MEDIUM"
    nd = m.net_debt(m.stock("total_debt", 300.0, FY26), m.stock("cash", 120.0, FY26))
    assert nd.value == pytest.approx(180.0) and nd.confidence == "MEDIUM" and nd.notes
    assert m.interest_coverage(ebit, m.flow("finance_cost", 20.0, FY26, 12)).value == pytest.approx(10.0)
    assert m.cash_conversion(m.flow("cfo", 200.0, FY26, 12), ebitda).value == pytest.approx(80.0)


def test_missing_stays_null_and_confidence_drops():
    rev = m.flow("revenue", None, FY26, 12)
    out = m.ebitda_margin(m.flow("ebitda", 250.0, FY26, 12), rev)
    assert out.value is None and out.confidence == "NONE" and out.missing == ("revenue",)
    unaudited = m.ebitda_margin(m.flow("ebitda", 250.0, FY26, 12, audited=False), m.flow("revenue", 1_000.0, FY26, 12))
    assert unaudited.confidence == "MEDIUM"
    ev = v.enterprise_value(market_cap=None, total_debt=1.0, cash=1.0)
    assert ev.value is None and ev.missing == ("market_cap",)


def test_ttm_from_four_quarters_never_a_part_year(tmp_path):
    store = Store(tmp_path / "f.sqlite3")
    cid = store.upsert_company(Company(nse_symbol="ABC", name="Abc"), datetime(2026, 5, 1, tzinfo=UTC))
    at = datetime(2026, 5, 20, tzinfo=UTC)
    for end, value in ((date(2025, 6, 30), 10.0), (date(2025, 9, 30), 11.0), (date(2025, 12, 31), 12.0),
                       (FY26, 13.0)):
        store.add_fact(cid, FinancialFact(line_item="revenue", period_end=end, period_type=PeriodType.Q,
                                          basis=Basis.CONSOLIDATED, value=value, available_at=at))
    facts = m.FactSet(store.facts_as_of(cid, at))
    ttm = facts.ttm("revenue", FY26)
    assert ttm.value == pytest.approx(46.0) and ttm.quality == "DERIVED" and ttm.start == FY25
    assert facts.ttm("revenue", date(2026, 6, 30)).value is None
    assert facts.ttm("revenue", FY26, basis="STANDALONE").value is None


def test_eps_is_diluted():
    reported = v.diluted_eps(eps_diluted=9.5, pat_attributable_cr=None)
    assert reported.value == 9.5
    derived = v.diluted_eps(pat_attributable_cr=1_000.0, shares_diluted=1.05e9)
    assert derived.value == pytest.approx(1_000e7 / 1.05e9) and derived.confidence == "MEDIUM"
    assert v.diluted_eps(pat_attributable_cr=1_000.0).value is None   # basic shares alone are never used
    pe = v.trailing_pe(400.0, derived)
    assert pe.value == pytest.approx(400.0 / (1_000e7 / 1.05e9)) and pe.facts["shares_diluted"] == 1.05e9
    assert v.treasury_diluted_shares(1e9, 200.0, [(1e7, 100.0), (1e7, 300.0)]) == pytest.approx(1e9 + 5e6)
    assert v.trailing_pe(400.0, v.diluted_eps(eps_diluted=-2.0)).value is None


def test_multiples_and_ev():
    mcap = v.market_cap_cr(250.0, 7.31e9)
    assert mcap == pytest.approx(182_750.0)
    ev = v.enterprise_value(market_cap=mcap, total_debt=100.0, cash=10_000.0, liquid_investments=5_000.0,
                            minority_interest=50.0, preference_capital=0.0)
    assert ev.value == pytest.approx(182_750 + 100 - 10_000 - 5_000 + 50) and ev.confidence == "HIGH"
    partial = v.enterprise_value(market_cap=mcap, total_debt=100.0, cash=10_000.0)
    assert partial.confidence == "MEDIUM" and len(partial.notes) == 3
    assert v.ev_ebitda(ev, 6_000.0).value == pytest.approx(ev.value / 6_000.0)
    assert v.price_to_book(250.0, 18_275.0, 7.31e9).value == pytest.approx(10.0)
    fwd = v.forward_pe(250.0, 10.0, "owner estimate")
    assert fwd.value == 25.0 and fwd.label == "MODELLED" and fwd.assumptions["source"] == "owner estimate"


def test_dcf_arithmetic():
    flows = [100.0, 110.0, 121.0]
    out = v.dcf(fcff_forecast=flows, wacc_rate=0.10, terminal_growth=0.04, net_debt_cr=-50.0,
                minority_interest_cr=20.0, diluted_shares=1e8, non_operating_assets_cr=10.0)
    pv = 100 / 1.1 + 110 / 1.21 + 121 / 1.331
    tv = 121 * 1.04 / 0.06
    ev = pv + tv / 1.331
    assert out.parts["enterprise_value_cr"] == pytest.approx(ev)
    assert out.value == pytest.approx((ev + 50 - 20 + 10) * 1e7 / 1e8)
    assert out.label == "MODELLED" and out.assumptions["wacc"] == 0.10 and out.facts["net_debt_cr"] == -50.0
    # a constant flow for ever equals the perpetuity closed form C (1+g) / (W - g) when g = 0: C / W
    flat = v.dcf(fcff_forecast=[50.0] * 5, wacc_rate=0.08, terminal_growth=0.0, net_debt_cr=0.0,
                 minority_interest_cr=0.0, diluted_shares=1e7)
    assert flat.parts["enterprise_value_cr"] == pytest.approx(50.0 / 0.08)
    with pytest.raises(v.ValuationError, match="below WACC"):
        v.dcf(fcff_forecast=flows, wacc_rate=0.08, terminal_growth=0.08, net_debt_cr=0.0, minority_interest_cr=0.0,
              diluted_shares=1e8)
    missing = v.dcf(fcff_forecast=flows, wacc_rate=0.1, terminal_growth=0.03, net_debt_cr=None,
                    minority_interest_cr=None, diluted_shares=1e8)
    assert missing.value is None and missing.missing == ("net_debt_cr",)
    assert v.fcff(ebit=100.0, tax_rate=0.25, depreciation=20.0, capex=30.0, change_in_nwc=5.0) == pytest.approx(60.0)


def test_wacc():
    w = v.wacc(rf=0.0721, beta=1.1, erp=0.0708, kd_pre_tax=0.09, tax_rate=0.25, equity_value=800.0, debt_value=200.0,
               sources={"rf": "RBI weekly statistics, 6 Nov 2026"})
    ke = 0.0721 + 1.1 * 0.0708
    assert w.value == pytest.approx(0.8 * ke + 0.2 * 0.09 * 0.75) and w.label == "MODELLED"


def test_bear_base_bull():
    common = {"tax_rate": 0.25, "reinvestment_rate": 0.4, "years": 5, "wacc": 0.11}
    cases = {"bear": {**common, "growth": 0.05, "ebit_margin": 0.12, "terminal_growth": 0.03},
             "base": {**common, "growth": 0.12, "ebit_margin": 0.15, "terminal_growth": 0.04},
             "bull": {**common, "growth": 0.18, "ebit_margin": 0.18, "terminal_growth": 0.05}}
    out = v.scenarios(base_revenue_cr=10_000.0, net_debt_cr=-500.0, minority_interest_cr=0.0, diluted_shares=1e9,
                      cases=cases, price=150.0)
    assert out["ordered"] is True and all(out[n]["label"] == "MODELLED" for n in v.SCENARIOS)
    assert out["base"]["assumptions"]["growth"] == 0.12
    with pytest.raises(v.ValuationError, match="bull"):
        v.scenarios(base_revenue_cr=1.0, net_debt_cr=0.0, minority_interest_cr=0.0, diluted_shares=1.0,
                    cases={"bear": cases["bear"], "base": cases["base"]})


def test_band():
    out = v.band([10.0, 12.0, 14.0, 16.0, None], 14.0)
    assert out.value == pytest.approx(75.0) and out.facts["dropped"] == 1 and out.confidence == "LOW"
    assert out.parts["mean"] == pytest.approx(13.0)
    assert v.band([10.0], 12.0).value is None


def test_rerating_split():
    both = v.rerating_split(price_0=100.0, price_1=150.0, eps_0=5.0, eps_1=6.0)
    assert both.parts["earnings_log"] + both.parts["multiple_log"] == pytest.approx(math.log(1.5))
    assert both.parts["verdict"] == "BOTH"
    earn = v.rerating_split(price_0=100.0, price_1=150.0, eps_0=5.0, eps_1=7.5)
    assert earn.parts["verdict"] == "EARNINGS_UPGRADE" and earn.parts["multiple_log"] == pytest.approx(0.0)
    multiple = v.rerating_split(price_0=100.0, price_1=150.0, eps_0=5.0, eps_1=5.1)
    assert multiple.parts["verdict"] == "MULTIPLE_RERATING"
    assert v.rerating_split(price_0=100.0, price_1=90.0, eps_0=5.0, eps_1=4.0).parts["verdict"] == "EARNINGS_DOWNGRADE"
    assert v.rerating_split(price_0=100.0, price_1=150.0, eps_0=-1.0, eps_1=5.0).value is None
    assert v.rerating_split(price_0=100.0, price_1=150.0, eps_0=None, eps_1=5.0).missing == ("eps_0",)
