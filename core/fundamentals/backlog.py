"""Order-book (backlog) reconciliation (audit section 6.3).

    closing = opening + new firm orders - revenue executed - cancellations + adjustments
    residual = reported closing - expected closing
    RECONCILED   |residual| / reported closing <= tolerance
    UNEXPLAINED  a larger residual (shown, never hidden)
    DERIVED      no reported inflow: inflow = closing - opening + revenue + cancellations - adjustments (labelled, so
                 nothing is left to check)
    INCOMPLETE   the opening or closing book, or the revenue executed, is missing: nothing is computed (null)

Cancellations and adjustments that are not reported count as unknown, not zero: the check then says so in ``assumed``
(they are taken as 0 only to compute the residual, and the state can be at best RECONCILED_ASSUMING_ZERO).
The tolerance is a registered setting (config/fundamentals.yaml reconcile.tolerance_pct), UNCALIBRATED.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

RECONCILED, ASSUMING_ZERO, UNEXPLAINED, DERIVED, INCOMPLETE = (
    "RECONCILED", "RECONCILED_ASSUMING_ZERO", "UNEXPLAINED", "DERIVED", "INCOMPLETE")


@dataclass(frozen=True)
class Reconciliation:
    state: str
    expected_closing_cr: float | None
    residual_cr: float | None
    residual_pct: float | None
    inflow_cr: float | None
    inflow_basis: str | None          # REPORTED | DERIVED | None
    assumed: tuple[str, ...] = field(default_factory=tuple)
    missing: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict:
        return asdict(self)


def reconcile(opening: float | None, closing: float | None, *, inflow: float | None, revenue: float | None,
              cancellations: float | None = None, adjustments: float | None = None,
              tolerance_pct: float = 2.0) -> Reconciliation:
    missing = tuple(n for n, v in (("opening", opening), ("closing", closing), ("revenue_executed", revenue)) if v is None)
    if missing:
        return Reconciliation(INCOMPLETE, None, None, None, inflow, "REPORTED" if inflow is not None else None,
                              missing=missing)
    assumed = tuple(n for n, v in (("cancellations", cancellations), ("adjustments", adjustments)) if v is None)
    canc, adj = cancellations or 0.0, adjustments or 0.0
    if inflow is None:
        derived = closing - opening + revenue + canc - adj
        return Reconciliation(DERIVED, closing, None, None, derived, "DERIVED", assumed=assumed)
    expected = opening + inflow - revenue - canc + adj
    residual = closing - expected
    pct = abs(residual) / abs(closing) * 100.0 if closing else None
    ok = pct is not None and pct <= tolerance_pct or (pct is None and abs(residual) < 1e-9)
    state = (ASSUMING_ZERO if assumed else RECONCILED) if ok else UNEXPLAINED
    return Reconciliation(state, expected, residual, pct, inflow, "REPORTED", assumed=assumed)


def reconcile_series(rows: list[dict], tolerance_pct: float = 2.0) -> list[dict]:
    """Each backlog row (oldest first, as ``Store.backlog_series`` returns them) against the row before it. The first
    row has no opening: INCOMPLETE."""
    out = []
    for prev, row in zip([None, *rows[:-1]], rows):
        rec = reconcile(prev["order_book_cr"] if prev else None, row["order_book_cr"], inflow=row["order_inflow_cr"],
                        revenue=row["revenue_executed_cr"], cancellations=row["cancellations_cr"],
                        adjustments=row["adjustments_cr"], tolerance_pct=tolerance_pct)
        out.append({"row_id": row.get("row_id"), "as_of_date": row["as_of_date"], **rec.as_dict()})
    return out


def announced_coverage(announced_firm_cr: float | None, inflow_cr: float | None) -> dict:
    """How much of the period's inflow the company announced as firm orders. Above 100 % is flagged, never capped:
    announcements and the reported inflow then disagree (timing, scope or an LOI counted early)."""
    if announced_firm_cr is None or inflow_cr is None or inflow_cr <= 0:
        return {"value_pct": None, "flag": None}
    pct = announced_firm_cr / inflow_cr * 100.0
    return {"value_pct": pct, "flag": "ABOVE_100_PCT" if pct > 100.0 else None}
