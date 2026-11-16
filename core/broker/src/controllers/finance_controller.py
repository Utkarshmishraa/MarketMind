from __future__ import annotations

from fastapi import APIRouter

from src.dto.domain_dto import (
    AuditResponse,
    LedgerMaintenanceResponse,
    OrdersResponse,
    PortfolioResponse,
    SettingsResponse,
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
