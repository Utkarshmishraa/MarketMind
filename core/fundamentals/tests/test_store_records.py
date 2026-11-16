"""Company research store and records: identity, restatements kept, as-of reads, units, missing stays null, order
dedupe, backlog reconciliation."""
from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from pydantic import ValidationError

from fundamentals import backlog
from fundamentals.records import (BacklogPoint, Basis, Company, FinancialFact, Method, OrderEvent, OrderStatus,
                                  PeriodType, UnitError, normalise)
from fundamentals.store import Store

T0 = datetime(2026, 5, 10, 12, 0, tzinfo=UTC)
T1 = datetime(2026, 8, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "fundamentals.sqlite3")


def _company(store):
    return store.upsert_company(Company(nse_symbol="bel", bse_code="500049", isin="INE263A01024",
                                        name="Bharat Electronics"), T0)


def _fact(value, *, at=T0, unit="CRORE", item="revenue", period_type=PeriodType.FY, basis=Basis.CONSOLIDATED):
    return FinancialFact(line_item=item, period_end=date(2026, 3, 31), period_type=period_type, basis=basis,
                         value=value, unit=unit, available_at=at, method=Method.TABLE)


def test_identity_matches_any_id_and_refuses_conflicts(store):
    cid = _company(store)
    assert store.upsert_company(Company(isin="INE263A01024", name="Bharat Electronics Ltd"), T1) == cid
    assert store.company(nse_symbol="BEL")["bse_code"] == "500049"
    with pytest.raises(ValueError, match="identity conflict"):
        store.upsert_company(Company(nse_symbol="BEL", bse_code="999999", name="x"), T1)
    with pytest.raises(ValidationError):
        Company(name="no id")


def test_restatement_is_kept_and_as_of_never_sees_it_early(store):
    cid = _company(store)
    first, s1 = store.add_fact(cid, _fact(23000.0))
    again, s2 = store.add_fact(cid, _fact(23000.0, at=T1))
    restated, s3 = store.add_fact(cid, _fact(23150.0, at=T1))
    assert (s1, s2, s3) == ("NEW", "SAME", "RESTATED") and again == first
    rows = store.fact_history(cid, "revenue", date(2026, 3, 31), "FY", "CONSOLIDATED")
    assert [r["value"] for r in rows] == [23000.0, 23150.0]
    assert rows[1]["restates_fact_id"] == first
    before = store.facts_as_of(cid, datetime(2026, 6, 1, tzinfo=UTC))
    after = store.facts_as_of(cid, datetime(2026, 9, 1, tzinfo=UTC))
    assert [f["value"] for f in before] == [23000.0] and [f["value"] for f in after] == [23150.0]
    assert restated != first


def test_bases_and_periods_are_separate_keys(store):
    cid = _company(store)
    store.add_fact(cid, _fact(100.0))
    store.add_fact(cid, _fact(80.0, basis=Basis.STANDALONE))
    store.add_fact(cid, _fact(30.0, period_type=PeriodType.Q))
    assert len(store.facts_as_of(cid, T1)) == 3
    assert [f["value"] for f in store.facts_as_of(cid, T1, basis="STANDALONE")] == [80.0]
    assert [f["value"] for f in store.facts_as_of(cid, T1, period_type="Q")] == [30.0]


def test_units_normalise_and_unknown_currency_stays_null(store):
    assert normalise("MONEY", 2_345.6, "LAKH") == pytest.approx(23.456)
    assert normalise("MONEY", 1_000.0, "MILLION") == pytest.approx(100.0)
    assert normalise("SHARES", 731.0, "CRORE") == pytest.approx(7.31e9)
    with pytest.raises(UnitError):
        normalise("MONEY", 10.0, "MILLION", currency="USD")
    with pytest.raises(UnitError):
        normalise("PER_SHARE", 5.0, "CRORE")
    cid = _company(store)
    store.add_fact(cid, _fact(150.0, unit="MILLION").model_copy(update={"currency": "USD"}))
    row = store.facts_as_of(cid, T1)[0]
    assert row["value"] == 150.0 and row["unit"] == "MILLION" and row["currency"] == "USD"
    assert row["value_norm"] is None and row["norm_unit"] is None


def test_missing_stays_null(store):
    cid = _company(store)
    store.add_fact(cid, _fact(None, item="ebitda"))
    row = store.facts_as_of(cid, T1)[0]
    assert row["value"] is None and row["value_norm"] is None
    with pytest.raises(ValidationError):
        _fact(1.0, item="made_up_item")


def test_naive_times_are_refused(store):
    cid = _company(store)
    with pytest.raises(ValueError, match="zone"):
        store.add_fact(cid, _fact(1.0, at=datetime(2026, 5, 1)))


def test_order_events_dedupe_and_firm_class(store):
    cid = _company(store)
    win = OrderEvent(announced_at=T0, status=OrderStatus.CONFIRMED_AWARD, value=569.0, unit="CRORE",
                     customer="Ministry of Defence", available_at=T0, source_url="https://example.invalid/a.pdf")
    loi = OrderEvent(announced_at=T0, status=OrderStatus.LOI, value=1_200.0, available_at=T0)
    assert store.add_order_event(cid, win) is not None
    assert store.add_order_event(cid, win.model_copy(update={"source_url": "https://example.invalid/copy.pdf"})) is None
    assert store.add_order_event(cid, loi) is not None
    rows = store.order_events(cid, datetime(2026, 1, 1, tzinfo=UTC), T1, T1)
    assert [(r["status"], r["firm"]) for r in rows] == [("CONFIRMED_AWARD", 1), ("LOI", 0)]


def test_backlog_reconciles():
    ok = backlog.reconcile(10_000.0, 10_500.0, inflow=2_000.0, revenue=1_400.0, cancellations=100.0, adjustments=0.0)
    assert ok.state == backlog.RECONCILED and ok.residual_cr == pytest.approx(0.0)
    off = backlog.reconcile(10_000.0, 11_500.0, inflow=2_000.0, revenue=1_400.0, cancellations=100.0, adjustments=0.0)
    assert off.state == backlog.UNEXPLAINED and off.residual_cr == pytest.approx(1_000.0)
    assumed = backlog.reconcile(10_000.0, 10_600.0, inflow=2_000.0, revenue=1_400.0)
    assert assumed.state == backlog.ASSUMING_ZERO and assumed.assumed == ("cancellations", "adjustments")
    derived = backlog.reconcile(10_000.0, 10_600.0, inflow=None, revenue=1_400.0, cancellations=50.0)
    assert derived.state == backlog.DERIVED and derived.inflow_cr == pytest.approx(2_050.0)
    gap = backlog.reconcile(None, 10_600.0, inflow=2_000.0, revenue=1_400.0)
    assert gap.state == backlog.INCOMPLETE and gap.residual_cr is None and gap.missing == ("opening",)
    assert backlog.announced_coverage(2_500.0, 2_000.0)["flag"] == "ABOVE_100_PCT"


def test_backlog_series_from_the_store(store):
    cid = _company(store)
    for d, ob, oi, rev in ((date(2025, 12, 31), 9_000.0, None, None), (date(2026, 3, 31), 9_500.0, 2_000.0, 1_500.0),
                           (date(2026, 6, 30), 8_700.0, 1_000.0, 1_400.0)):
        store.add_backlog(cid, BacklogPoint(as_of=d, order_book_cr=ob, order_inflow_cr=oi, revenue_executed_cr=rev,
                                            cancellations_cr=0.0 if oi else None, adjustments_cr=0.0 if oi else None,
                                            available_at=T1))
    out = backlog.reconcile_series(store.backlog_series(cid, T1))
    assert [r["state"] for r in out] == [backlog.INCOMPLETE, backlog.RECONCILED, backlog.UNEXPLAINED]
    assert out[2]["residual_cr"] == pytest.approx(-400.0)
