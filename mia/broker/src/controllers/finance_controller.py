from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from src.dto.domain_dto import (
    AuditResponse,
    LedgerMaintenanceResponse,
    OrdersResponse,
    PortfolioResponse,
    SettingsResponse,
)
from src.dto.finance_dto import (
    AllocationRecommendationDTO,
    BankAccountCreateDTO,
    BankAccountDTO,
    FinanceAccountsResponseDTO,
    FinanceTransactionsResponseDTO,
    ForecastDTO,
    SalaryCreditRequestDTO,
    TransactionCreateDTO,
    TransactionDTO,
)

router = APIRouter()


def _facade():
    from src.controllers import news_controller

    return news_controller


@router.get("/ledger-maintenance", response_model=LedgerMaintenanceResponse)
def ledger_maintenance() -> LedgerMaintenanceResponse:
    return LedgerMaintenanceResponse(**_facade().get_ledger_maintenance_view())


@router.get("/orders", response_model=OrdersResponse)
def orders_view() -> OrdersResponse:
    return OrdersResponse(**_facade().get_orders_view())


@router.get("/portfolio", response_model=PortfolioResponse)
def portfolio_view() -> PortfolioResponse:
    return PortfolioResponse(**_facade().get_portfolio_view())


@router.get("/audit", response_model=AuditResponse)
def audit_view() -> AuditResponse:
    return AuditResponse(**_facade().get_audit_view())


@router.get("/settings", response_model=SettingsResponse)
def settings_view() -> SettingsResponse:
    return SettingsResponse(**_facade().get_settings_view())


@router.post("/finance/accounts", response_model=BankAccountDTO)
def finance_create_account(payload: BankAccountCreateDTO) -> BankAccountDTO:
    created = _facade().create_bank_account(payload.model_dump())
    return BankAccountDTO(**created)


@router.get("/finance/accounts", response_model=FinanceAccountsResponseDTO)
def finance_list_accounts() -> FinanceAccountsResponseDTO:
    data = _facade().list_bank_accounts()
    return FinanceAccountsResponseDTO(**data)


@router.post("/finance/transactions", response_model=TransactionDTO)
def finance_create_transaction(payload: TransactionCreateDTO) -> TransactionDTO:
    try:
        created = _facade().create_transaction(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return TransactionDTO(**created)


@router.get("/finance/transactions", response_model=FinanceTransactionsResponseDTO)
def finance_list_transactions(account_id: str | None = Query(default=None)) -> FinanceTransactionsResponseDTO:
    data = _facade().list_transactions(account_id=account_id)
    return FinanceTransactionsResponseDTO(**data)


@router.post("/finance/salary-credit", response_model=AllocationRecommendationDTO)
def finance_salary_credit(payload: SalaryCreditRequestDTO) -> AllocationRecommendationDTO:
    try:
        data = _facade().process_salary_credit(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return AllocationRecommendationDTO(**data)


@router.get("/finance/forecast", response_model=ForecastDTO)
def finance_forecast() -> ForecastDTO:
    data = _facade().get_forecast()
    return ForecastDTO(**data)
