"""The company research records (Pydantic, ``extra="forbid"``): identity, one financial fact, one corporate order
event, one order-book (backlog) point and one filing document with its provenance.

Rules kept by the records themselves:
- the ORIGINAL value and unit are stored as reported; ``normalise`` gives the comparable value (rupees crore for money,
  rupees per share for EPS, a share count for shares, percent for ratios) and refuses a unit it cannot convert
  (a USD figure without a stated rate stays un-normalised: null, never guessed);
- quarterly, half-year, nine-month and full-year periods and standalone / consolidated figures are separate keys;
- a missing figure stays null (``value=None``); nothing is filled with zero;
- an order's status class says how firm it is: only SIGNED_CONTRACT and CONFIRMED_AWARD count as firm inflow.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "fundamentals.v1"
QUOTE_MAX = 240   # an evidence quote is short: facts and short quotes only on disk


class Statement(str, Enum):
    PL = "PL"          # profit and loss
    BS = "BS"          # balance sheet
    CF = "CF"          # cash flow


class PeriodType(str, Enum):
    Q = "Q"            # one quarter
    H = "H"            # half year
    M9 = "9M"          # nine months
    FY = "FY"          # full financial year


class Basis(str, Enum):
    CONSOLIDATED = "CONSOLIDATED"
    STANDALONE = "STANDALONE"


# Controlled line-item list (audit section 6.4) -> (statement, kind of unit). Flow items belong to a period;
# balance-sheet items are a point at the period end.
LINE_ITEMS: dict[str, tuple[Statement, str]] = {
    "revenue": (Statement.PL, "MONEY"), "other_income": (Statement.PL, "MONEY"),
    "cost_of_materials": (Statement.PL, "MONEY"), "employee_cost": (Statement.PL, "MONEY"),
    "other_expenses": (Statement.PL, "MONEY"), "ebitda": (Statement.PL, "MONEY"),
    "depreciation": (Statement.PL, "MONEY"), "ebit": (Statement.PL, "MONEY"), "finance_cost": (Statement.PL, "MONEY"),
    "pbt": (Statement.PL, "MONEY"), "tax": (Statement.PL, "MONEY"), "pat": (Statement.PL, "MONEY"),
    "minority_interest_pl": (Statement.PL, "MONEY"), "pat_attributable": (Statement.PL, "MONEY"),
    "eps_basic": (Statement.PL, "PER_SHARE"), "eps_diluted": (Statement.PL, "PER_SHARE"),
    "shares_basic": (Statement.PL, "SHARES"), "shares_diluted": (Statement.PL, "SHARES"),
    "total_debt": (Statement.BS, "MONEY"), "cash": (Statement.BS, "MONEY"),
    "liquid_investments": (Statement.BS, "MONEY"), "net_worth": (Statement.BS, "MONEY"),
    "minority_interest_bs": (Statement.BS, "MONEY"), "total_assets": (Statement.BS, "MONEY"),
    "current_liabilities": (Statement.BS, "MONEY"), "receivables": (Statement.BS, "MONEY"),
    "inventory": (Statement.BS, "MONEY"), "payables": (Statement.BS, "MONEY"),
    "shares_outstanding": (Statement.BS, "SHARES"),
    "cfo": (Statement.CF, "MONEY"), "capex": (Statement.CF, "MONEY"),
}

# unit as reported -> (kind, multiplier to the normalised unit)
_MONEY_TO_CR = {"INR": 1e-7, "RUPEE": 1e-7, "THOUSAND": 1e-4, "LAKH": 1e-2, "MILLION": 1e-1, "CRORE": 1.0,
                "BILLION": 1e2}
_SHARES = {"COUNT": 1.0, "THOUSAND": 1e3, "LAKH": 1e5, "MILLION": 1e6, "CRORE": 1e7}
NORMAL_UNIT = {"MONEY": "INR_CR", "PER_SHARE": "INR_PER_SHARE", "SHARES": "SHARES"}


class UnitError(ValueError):
    """A unit that cannot be converted to the normalised unit of its line item."""


def normalise(kind: str, value: float | None, unit: str, currency: str = "INR") -> float | None:
    """The comparable value of a reported figure, or None when it is missing. A non-INR money figure is refused
    (UnitError) rather than converted at a guessed rate."""
    if value is None:
        return None
    unit = unit.upper()
    if kind == "MONEY":
        if currency.upper() != "INR":
            raise UnitError(f"{currency} figure needs a stated exchange rate; kept un-normalised")
        if unit not in _MONEY_TO_CR:
            raise UnitError(f"unknown money unit {unit}")
        return value * _MONEY_TO_CR[unit]
    if kind == "PER_SHARE":
        if unit not in ("INR", "RUPEE", "INR_PER_SHARE"):
            raise UnitError(f"per-share figure must be rupees per share, not {unit}")
        if currency.upper() != "INR":
            raise UnitError(f"{currency} per-share figure needs a stated exchange rate")
        return value
    if kind == "SHARES":
        if unit not in _SHARES:
            raise UnitError(f"unknown share-count unit {unit}")
        return value * _SHARES[unit]
    raise UnitError(f"unknown unit kind {kind}")


class Company(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nse_symbol: str | None = Field(default=None, max_length=40)
    bse_code: str | None = Field(default=None, pattern=r"^\d{6}$")
    isin: str | None = Field(default=None, pattern=r"^IN[A-Z0-9]{9}\d$")
    name: str = Field(min_length=1, max_length=200)
    industry: str | None = None
    fy_end_month: int = Field(default=3, ge=1, le=12)

    @model_validator(mode="after")
    def _one_id(self) -> "Company":
        if not (self.nse_symbol or self.bse_code or self.isin):
            raise ValueError("a company needs an NSE symbol, a BSE code or an ISIN")
        if self.nse_symbol:
            self.nse_symbol = self.nse_symbol.strip().upper()
        return self


class Method(str, Enum):
    XBRL = "XBRL"
    TABLE = "TABLE"        # a results PDF / page table read by code
    LLM = "LLM"            # the local model; NEEDS_REVIEW until the number is found in the source
    RULE = "RULE"          # the rule-based numeric reader
    MANUAL = "MANUAL"      # typed by the owner


class FactState(str, Enum):
    ACCEPTED = "ACCEPTED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class FinancialFact(BaseModel):
    """One reported figure. ``value`` and ``unit`` are as reported; missing = None (never zero)."""
    model_config = ConfigDict(extra="forbid")
    line_item: str
    period_end: date
    period_type: PeriodType
    basis: Basis
    value: float | None
    unit: str = "CRORE"
    currency: str = "INR"
    audited: bool | None = None
    doc_id: int | None = None
    page: int | None = None
    evidence: str = Field(default="", max_length=QUOTE_MAX)
    method: Method = Method.MANUAL
    state: FactState = FactState.ACCEPTED
    available_at: datetime

    @field_validator("line_item")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in LINE_ITEMS:
            raise ValueError(f"unknown line item {v!r}; the list is fundamentals.records.LINE_ITEMS")
        return v

    @property
    def statement(self) -> Statement:
        return LINE_ITEMS[self.line_item][0]

    @property
    def kind(self) -> str:
        return LINE_ITEMS[self.line_item][1]

    def normalised(self) -> float | None:
        return normalise(self.kind, self.value, self.unit, self.currency)


class OrderStatus(str, Enum):
    SIGNED_CONTRACT = "SIGNED_CONTRACT"
    CONFIRMED_AWARD = "CONFIRMED_AWARD"
    LOI = "LOI"                        # letter of intent: not yet a contract
    PROVISIONAL = "PROVISIONAL"        # lowest bidder (L1) or similar, award pending
    PIPELINE = "PIPELINE"              # bids or enquiries the company names
    GUIDANCE = "GUIDANCE"              # management's expected inflow
    UNVERIFIED_MEDIA = "UNVERIFIED_MEDIA"   # a media report with no filing behind it


FIRM = frozenset({OrderStatus.SIGNED_CONTRACT, OrderStatus.CONFIRMED_AWARD})


class OrderKind(str, Enum):
    WIN = "WIN"
    AMENDMENT = "AMENDMENT"
    CANCELLATION = "CANCELLATION"


class OrderEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    announced_at: datetime | None    # the publisher's time; None when the source states none (never the fetch time)
    kind: OrderKind = OrderKind.WIN
    status: OrderStatus
    value: float | None = None
    unit: str = "CRORE"
    currency: str = "INR"
    customer: str | None = Field(default=None, max_length=200)
    customer_type: str | None = None
    segment: str | None = None
    duration_months: float | None = Field(default=None, ge=0)
    doc_id: int | None = None
    source_url: str | None = None
    evidence: str = Field(default="", max_length=QUOTE_MAX)
    method: Method = Method.MANUAL
    available_at: datetime

    def value_cr(self) -> float | None:
        return normalise("MONEY", self.value, self.unit, self.currency)

    @property
    def firm(self) -> bool:
        return self.status in FIRM


class BacklogPoint(BaseModel):
    """One order-book figure as of a date (a segment or the whole company), with the flows of the period ending then.
    Missing flows stay None; the reconciliation says what it could and could not check."""
    model_config = ConfigDict(extra="forbid")
    as_of: date
    segment: str = "TOTAL"
    order_book_cr: float | None
    order_inflow_cr: float | None = None
    revenue_executed_cr: float | None = None
    cancellations_cr: float | None = None
    adjustments_cr: float | None = None
    basis: Literal["REPORTED", "DERIVED"] = "REPORTED"
    doc_id: int | None = None
    evidence: str = Field(default="", max_length=QUOTE_MAX)
    available_at: datetime


class DocKind(str, Enum):
    RESULT = "RESULT"
    ANNUAL_REPORT = "ANNUAL_REPORT"
    PRESENTATION = "PRESENTATION"
    TRANSCRIPT = "TRANSCRIPT"
    ORDER_ANNOUNCEMENT = "ORDER_ANNOUNCEMENT"
    ANNOUNCEMENT = "ANNOUNCEMENT"
    XBRL = "XBRL"


class FilingDocument(BaseModel):
    """A fetched document's provenance. ``published_at`` is the publisher's time (None when it states none);
    ``retrieved_at`` is when this machine read it; they are never merged."""
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=8, max_length=2000)
    source_id: str
    publisher: str
    kind: DocKind = DocKind.ANNOUNCEMENT
    title: str = Field(default="", max_length=400)
    published_at: datetime | None = None
    retrieved_at: datetime
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mime: str = ""
    pages: int | None = None
    bytes: int = 0
