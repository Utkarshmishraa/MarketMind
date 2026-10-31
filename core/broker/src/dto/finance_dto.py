from typing import Literal

from pydantic import BaseModel

from src.dto.ai_insight_dto import AIInsightCardDTO


class BankAccountCreateDTO(BaseModel):
    name: str
    bankName: str
    currency: str = "INR"
    openingBalance: float


class SalaryCreditRequestDTO(BaseModel):
    accountId: str
    amount: float
    postedAt: str
    note: str = "Salary credit"


class BankAccountDTO(BaseModel):
    id: str
    name: str
    bankName: str
    currency: str
    currentBalance: float
    createdAt: str


class TransactionCreateDTO(BaseModel):
    accountId: str
    type: Literal["income", "expense"]
    category: str
    amount: float
    note: str = ""
    postedAt: str


class TransactionDTO(BaseModel):
    id: str
    accountId: str
    type: Literal["income", "expense"]
    category: str
    amount: float
    note: str
    postedAt: str


class AllocationBucketDTO(BaseModel):
    bucket: Literal["essentials", "emergency_fund", "investment", "buffer"]
    amount: float
    ratio: float


class AllocationRecommendationDTO(BaseModel):
    accountId: str
    salaryAmount: float
    currency: str
    buckets: list[AllocationBucketDTO]
    explanationCard: AIInsightCardDTO


class ForecastPointDTO(BaseModel):
    date: str
    projectedBalance: float


class AccountForecastDTO(BaseModel):
    accountId: str
    points: list[ForecastPointDTO]


class ForecastDTO(BaseModel):
    currency: str
    accounts: list[AccountForecastDTO]
    explanationCard: AIInsightCardDTO


class FinanceAccountsResponseDTO(BaseModel):
    items: list[BankAccountDTO]
    total: int


class FinanceTransactionsResponseDTO(BaseModel):
    items: list[TransactionDTO]
    total: int
