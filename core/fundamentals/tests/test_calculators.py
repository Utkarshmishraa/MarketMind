"""Deterministic calculators: order metrics, margins, returns, leverage; units and periods never mixed; missing
stays null and lowers confidence."""
from __future__ import annotations

import math
from datetime import UTC, date, datetime

import pytest

from fundamentals import metrics as m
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

