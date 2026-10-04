"""Local development read models. Never expose the repository to remote callers."""
import ipaddress
import os
from fastapi import APIRouter, Depends, HTTPException, Request
from src.services.development_workspace import board_snapshot, batch_snapshot


def local_development(request: Request):
    enabled = os.getenv('MIA_DEVELOPMENT_BOARD_ENABLED', 'true').lower() == 'true'
    production = any(os.getenv(key, '').lower() == 'production' for key in ('APP_ENV', 'ENVIRONMENT', 'ATHENA_ENV'))
    try:
        address = ipaddress.ip_address(request.client.host if request.client else '')
        local = address.is_loopback
    except ValueError:
        local = False
    if not enabled or production or not local:
        raise HTTPException(404, 'Local development workspace unavailable')


router = APIRouter(dependencies=[Depends(local_development)])


@router.get('/development/board')
def development_board():
    try:
        return board_snapshot()
    except (FileNotFoundError, PermissionError):
        raise HTTPException(503, 'Shared task sheet unavailable')


@router.get('/operations/batches')
def batches():
    return batch_snapshot()
