"""Deterministic company metrics from stored facts: order-book ratios, margins, returns, leverage and cash conversion.

Every result is a ``Metric``: its value, the numerator and denominator it was computed from (with their periods), the
unit, the basis (consolidated / standalone), what was missing, what was derived, and a confidence that drops when
inputs are incomplete. A missing input gives value None, never a zero. Two inputs that do not belong together (a
quarter's inflow against a year's revenue, a standalone figure against a consolidated one, money against a share
count, a book at the wrong date) raise ``MixedInputs``: nothing here silently mixes units or periods.
"""
from __future__ import annotations

import calendar
from dataclasses import asdict, dataclass, field, replace
from datetime import date

CONFIDENCE = ("HIGH", "MEDIUM", "LOW", "NONE")
MONTHS = {"Q": 3, "H": 6, "9M": 9, "FY": 12, "TTM": 12}


class MixedInputs(ValueError):
    """Two inputs of different units, bases or periods were combined."""


def month_end(d: date, months_back: int) -> date:
    y, m = divmod(d.year * 12 + (d.month - 1) - months_back, 12)
    return date(y, m + 1, calendar.monthrange(y, m + 1)[1])


@dataclass(frozen=True)
class Quantity:
    """One input figure. FLOW = over [start, end] (revenue, inflow); STOCK = a point at ``end`` (order book, debt)."""
    value: float | None
    unit: str                   # INR_CR | INR_PER_SHARE | SHARES | PCT | X | YEARS
    end: date
    basis: str
    start: date | None = None   # None for a stock
    quality: str = "REPORTED"   # REPORTED | DERIVED | ASSUMED
    audited: bool | None = None
    name: str = ""

    @property
    def flow(self) -> bool:
        return self.start is not None

    @property
    def period(self) -> str:
        return f"{self.start.isoformat()}..{self.end.isoformat()}" if self.flow else f"at {self.end.isoformat()}"


def flow(name: str, value: float | None, end: date, months: int, basis: str = "CONSOLIDATED", unit: str = "INR_CR",
         **kw) -> Quantity:
    return Quantity(value, unit, end, basis, start=month_end(end, months), name=name, **kw)


def stock(name: str, value: float | None, end: date, basis: str = "CONSOLIDATED", unit: str = "INR_CR", **kw) -> Quantity:
    return Quantity(value, unit, end, basis, start=None, name=name, **kw)


@dataclass(frozen=True)
class Metric:
    name: str
    value: float | None
    unit: str
    numerator: dict
    denominator: dict | None
    period: str
    basis: str
    confidence: str
    missing: tuple[str, ...] = field(default_factory=tuple)
    notes: tuple[str, ...] = field(default_factory=tuple)
    label: str = "COMPUTED"    # a ratio of reported facts; never MODELLED

    def as_dict(self) -> dict:
        return asdict(self)


def _q(q: Quantity) -> dict:
    return {"name": q.name, "value": q.value, "unit": q.unit, "period": q.period, "basis": q.basis, "quality": q.quality}


def confidence(inputs: list[Quantity], extra_downgrades: int = 0) -> str:
    """HIGH, minus one level per derived / assumed / unaudited input and per extra downgrade; NONE when one is missing."""
    if any(q.value is None for q in inputs):
        return "NONE"
    steps = extra_downgrades + sum(q.quality != "REPORTED" for q in inputs) + sum(q.audited is False for q in inputs)
    return CONFIDENCE[min(steps, 2)]


def _same_basis(*qs: Quantity) -> str:
    bases = {q.basis for q in qs}
    if len(bases) != 1:
        raise MixedInputs(f"bases differ: {sorted(bases)} ({', '.join(q.name for q in qs)})")
    return bases.pop()


def _same_unit(*qs: Quantity) -> str:
    units = {q.unit for q in qs}
    if len(units) != 1:
        raise MixedInputs(f"units differ: {sorted(units)} ({', '.join(q.name for q in qs)})")
    return units.pop()


def _same_period(*qs: Quantity) -> None:
    if any(not q.flow for q in qs) or len({(q.start, q.end) for q in qs}) != 1:
        raise MixedInputs(f"periods differ: {[q.period for q in qs]} ({', '.join(q.name for q in qs)})")


def _ratio(name: str, num: Quantity, den: Quantity, unit: str, inputs: list[Quantity], *, scale: float = 1.0,
           period: str, basis: str, minus_one: bool = False, notes: tuple[str, ...] = (), downgrades: int = 0) -> Metric:
    missing = tuple(q.name for q in inputs if q.value is None)
    value = None
    if not missing:
        if den.value == 0:
            missing, notes = ("denominator is zero",), notes
        else:
            value = num.value / den.value
            value = (value - 1.0 if minus_one else value) * scale
    return Metric(name, value, unit, _q(num), _q(den), period, basis,
                  "NONE" if value is None else confidence(inputs, downgrades), missing, notes)


# ---- order-book metrics ----
def book_to_bill(inflow: Quantity, revenue: Quantity) -> Metric:
    """New orders over revenue of the SAME period (x)."""
    basis = _same_basis(inflow, revenue); _same_unit(inflow, revenue); _same_period(inflow, revenue)
    return _ratio("book_to_bill", inflow, revenue, "X", [inflow, revenue], period=inflow.period, basis=basis)


def order_book_to_trailing_revenue(order_book: Quantity, revenue_ttm: Quantity) -> Metric:
    """Order book at a date over the twelve months of revenue ending that date (years of revenue)."""
    basis = _same_basis(order_book, revenue_ttm); _same_unit(order_book, revenue_ttm)
    if order_book.flow or not revenue_ttm.flow or revenue_ttm.end != order_book.end \
            or revenue_ttm.start != month_end(order_book.end, 12):
        raise MixedInputs(f"needs a book at a date and the 12 months ending then: {order_book.period} vs {revenue_ttm.period}")
    return _ratio("order_book_to_trailing_revenue", order_book, revenue_ttm, "YEARS", [order_book, revenue_ttm],
                  period=f"at {order_book.end.isoformat()}", basis=basis)


def _against_opening(name: str, amount: Quantity, opening: Quantity) -> Metric:
    basis = _same_basis(amount, opening); _same_unit(amount, opening)
    if opening.flow or not amount.flow or opening.end != amount.start:
        raise MixedInputs(f"{name} needs the book at the START of the period: {opening.period} vs {amount.period}")
    return _ratio(name, amount, opening, "PCT", [amount, opening], scale=100.0, period=amount.period, basis=basis)


def execution_rate(revenue: Quantity, opening_book: Quantity) -> Metric:
    """Revenue of the period over the order book at its start (percent)."""
    return _against_opening("execution_rate", revenue, opening_book)


def cancellation_rate(cancellations: Quantity, opening_book: Quantity) -> Metric:
    return _against_opening("cancellation_rate", cancellations, opening_book)


def inflow_growth(inflow: Quantity, inflow_year_before: Quantity) -> Metric:
    """Inflow over the same-length period a year earlier, minus one (percent)."""
    basis = _same_basis(inflow, inflow_year_before); _same_unit(inflow, inflow_year_before)
    if not (inflow.flow and inflow_year_before.flow) or inflow_year_before.end != month_end(inflow.end, 12) \
            or inflow_year_before.start != month_end(inflow.start, 12):
        raise MixedInputs(f"needs the same period a year earlier: {inflow.period} vs {inflow_year_before.period}")
    return _ratio("inflow_growth", inflow, inflow_year_before, "PCT", [inflow, inflow_year_before], scale=100.0,
                  minus_one=True, period=inflow.period, basis=basis)


# ---- margins ----
def _margin(name: str, part: Quantity, revenue: Quantity, notes: tuple[str, ...] = ()) -> Metric:
    basis = _same_basis(part, revenue); _same_unit(part, revenue); _same_period(part, revenue)
    return _ratio(name, part, revenue, "PCT", [part, revenue], scale=100.0, period=revenue.period, basis=basis,
                  notes=notes)


def gross_margin(revenue: Quantity, cost_of_materials: Quantity) -> Metric:
    _same_period(revenue, cost_of_materials)
    gross = replace(revenue, name="gross_profit", quality="DERIVED" if revenue.value is not None else revenue.quality,
                    value=None if None in (revenue.value, cost_of_materials.value)
                    else revenue.value - cost_of_materials.value)
    m = _margin("gross_margin", gross, revenue, ("gross profit = revenue - cost of materials",))
    return replace(m, missing=tuple(q.name for q in (revenue, cost_of_materials) if q.value is None) or m.missing)


def ebitda_margin(ebitda: Quantity, revenue: Quantity) -> Metric:
    return _margin("ebitda_margin", ebitda, revenue)


def ebit_margin(ebit: Quantity, revenue: Quantity) -> Metric:
    return _margin("ebit_margin", ebit, revenue)


def net_margin(pat: Quantity, revenue: Quantity) -> Metric:
    return _margin("net_margin", pat, revenue)


def derive_ebitda(ebit: Quantity, depreciation: Quantity) -> Quantity:
    """EBITDA = EBIT + depreciation and amortisation (DERIVED), when the filing gives no EBITDA line."""
    _same_basis(ebit, depreciation); _same_unit(ebit, depreciation); _same_period(ebit, depreciation)
    value = None if None in (ebit.value, depreciation.value) else ebit.value + depreciation.value
    return replace(ebit, name="ebitda", value=value, quality="DERIVED")


def derive_ebit(pbt: Quantity, finance_cost: Quantity) -> Quantity:
    """EBIT = profit before tax + finance cost (DERIVED; other income stays inside, as the filing reports it)."""
    _same_basis(pbt, finance_cost); _same_unit(pbt, finance_cost); _same_period(pbt, finance_cost)
    value = None if None in (pbt.value, finance_cost.value) else pbt.value + finance_cost.value
    return replace(pbt, name="ebit", value=value, quality="DERIVED")


# ---- returns, leverage, cash ----
def _average(name: str, opening: Quantity | None, closing: Quantity) -> tuple[Quantity, tuple[str, ...], int]:
    """Average of the opening and closing stocks; only the closing one when the opening is missing (one level down)."""
    if opening is not None and opening.value is not None and closing.value is not None:
        _same_basis(opening, closing); _same_unit(opening, closing)
        return (replace(closing, name=name, value=(opening.value + closing.value) / 2.0, quality="DERIVED",
                        start=None), ("average of opening and closing",), 0)
    return replace(closing, name=name), ("closing value only (no opening)",), 1


def capital_employed(net_worth: Quantity, total_debt: Quantity, minority: Quantity | None = None) -> Quantity:
    parts = [net_worth, total_debt] + ([minority] if minority is not None else [])
    _same_basis(*parts); _same_unit(*parts)
    if len({q.end for q in parts}) != 1 or any(q.flow for q in parts):
        raise MixedInputs("capital employed needs balance-sheet figures at one date")
    value = None if any(q.value is None for q in parts) else sum(q.value for q in parts)
    return replace(net_worth, name="capital_employed", value=value, quality="DERIVED")


def _return_on(name: str, profit: Quantity, opening: Quantity | None, closing: Quantity) -> Metric:
    if not profit.flow or closing.flow or closing.end != profit.end or (opening is not None and opening.end != profit.start):
        raise MixedInputs(f"{name}: the year's profit against the stock at its end (and start): "
                          f"{profit.period} vs {closing.period}")
    if profit.end != month_end(profit.end, 0) or (profit.end.year * 12 + profit.end.month) - \
            (profit.start.year * 12 + profit.start.month) != 12:
        raise MixedInputs(f"{name} needs twelve months of profit (FY or TTM), not {profit.period}")
    avg, notes, down = _average(f"average {closing.name}", opening, closing)
    basis = _same_basis(profit, avg); _same_unit(profit, avg)
    return _ratio(name, profit, avg, "PCT", [profit, closing], scale=100.0, period=profit.period, basis=basis,
                  notes=notes, downgrades=down)


def roce(ebit: Quantity, ce_opening: Quantity | None, ce_closing: Quantity) -> Metric:
    return _return_on("roce", ebit, ce_opening, ce_closing)


def roe(pat_attributable: Quantity, nw_opening: Quantity | None, nw_closing: Quantity) -> Metric:
    return _return_on("roe", pat_attributable, nw_opening, nw_closing)


def net_debt(total_debt: Quantity, cash: Quantity, liquid_investments: Quantity | None = None) -> Metric:
    parts = [total_debt, cash] + ([liquid_investments] if liquid_investments is not None else [])
    basis = _same_basis(*parts); _same_unit(*parts)
    if len({q.end for q in parts}) != 1 or any(q.flow for q in parts):
        raise MixedInputs("net debt needs balance-sheet figures at one date")
    missing = tuple(q.name for q in (total_debt, cash) if q.value is None)
    notes, down = (), 0
    if liquid_investments is None or liquid_investments.value is None:
        notes, down = ("liquid investments not reported: not subtracted",), 1
    value = None if missing else total_debt.value - cash.value - (
        liquid_investments.value if liquid_investments is not None and liquid_investments.value is not None else 0.0)
    return Metric("net_debt", value, total_debt.unit, _q(total_debt), _q(cash), total_debt.period, basis,
                  "NONE" if value is None else confidence([total_debt, cash], down), missing, notes)


def interest_coverage(ebit: Quantity, finance_cost: Quantity) -> Metric:
    basis = _same_basis(ebit, finance_cost); _same_unit(ebit, finance_cost); _same_period(ebit, finance_cost)
    return _ratio("interest_coverage", ebit, finance_cost, "X", [ebit, finance_cost], period=ebit.period, basis=basis)


def cash_conversion(cfo: Quantity, ebitda: Quantity) -> Metric:
    """Operating cash flow over EBITDA of the same period (percent)."""
    basis = _same_basis(cfo, ebitda); _same_unit(cfo, ebitda); _same_period(cfo, ebitda)
    return _ratio("cash_conversion", cfo, ebitda, "PCT", [cfo, ebitda], scale=100.0, period=cfo.period, basis=basis)


# ---- from stored facts ----
class FactSet:
    """Store rows (``Store.facts_as_of``) as Quantities. Twelve-month figures come from a full year, or from four
    consecutive quarters of the same basis (DERIVED); anything short of that is missing, never a part-year sum."""

    def __init__(self, rows: list[dict]) -> None:
        self.rows = {(r["line_item"], r["period_end"], r["period_type"], r["basis"]): r for r in rows}

    def _row(self, item: str, end: date, period_type: str, basis: str) -> dict | None:
        return self.rows.get((item, end.isoformat(), period_type, basis))

    @staticmethod
    def _audited(row: dict | None) -> bool | None:
        return None if row is None or row.get("audited") is None else bool(row["audited"])

    def flow(self, item: str, end: date, period_type: str, basis: str = "CONSOLIDATED") -> Quantity:
        row = self._row(item, end, period_type, basis)
        return flow(item, row["value_norm"] if row else None, end, MONTHS[period_type], basis,
                    unit=(row or {}).get("norm_unit") or "INR_CR", audited=self._audited(row))

    def stock(self, item: str, end: date, basis: str = "CONSOLIDATED") -> Quantity:
        row = next((r for k, r in self.rows.items() if k[0] == item and k[1] == end.isoformat() and k[3] == basis), None)
        return stock(item, row["value_norm"] if row else None, end, basis,
                     unit=(row or {}).get("norm_unit") or "INR_CR", audited=self._audited(row))

    def ttm(self, item: str, end: date, basis: str = "CONSOLIDATED") -> Quantity:
        fy = self._row(item, end, "FY", basis)
        if fy is not None and fy["value_norm"] is not None:
            return flow(item, fy["value_norm"], end, 12, basis, unit=fy["norm_unit"], audited=self._audited(fy))
        quarters = [self._row(item, month_end(end, 3 * i), "Q", basis) for i in range(4)]
        if all(q is not None and q["value_norm"] is not None for q in quarters):
            return flow(item, sum(q["value_norm"] for q in quarters), end, 12, basis, unit=quarters[0]["norm_unit"],
                        quality="DERIVED", audited=False if any(self._audited(q) is False for q in quarters) else None)
        return flow(item, None, end, 12, basis)
