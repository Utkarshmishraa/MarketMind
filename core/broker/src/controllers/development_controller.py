"""Local development read models. Never expose the repository to remote callers."""
import ipaddress
import os
from fastapi import APIRouter, Depends, HTTPException, Request
from src.services.development_workspace import SECTIONS, board_snapshot, board_summary, batch_snapshot, section_page


def local_development(request: Request):
    enabled = os.getenv('MIA_DEVELOPMENT_BOARD_ENABLED', 'true').lower() == 'true'
    production = any(os.getenv(key, '').lower() == 'production' for key in ('APP_ENV', 'ENVIRONMENT', 'SERVER_ENV'))
    try:
        address = ipaddress.ip_address(request.client.host if request.client else '')
        local = address.is_loopback
    except ValueError:
        local = False
    # In local Docker, the client reaches the server from the private Compose bridge.
    # Trust that route only when deployment explicitly marks this process as an
    # internal Docker service; other callers remain loopback-only.
    internal_docker = os.getenv('MARKETMIND_DOCKER_NETWORK') == '1'
    if not enabled or production or not (local or internal_docker):
        raise HTTPException(404, 'Local development workspace unavailable')


router = APIRouter(dependencies=[Depends(local_development)])


@router.get('/development/board')
def development_board():
    try:
        return board_snapshot()
    except (FileNotFoundError, PermissionError):
        raise HTTPException(503, 'Shared task sheet unavailable')


@router.get('/development/summary')
def development_summary(section: str | None = None, offset: int = 0, limit: int = 100, q: str = ''):
    """The first view (no section), or T-2589: one page of the full list behind a section's count
    (?section=needs_you|in_progress|todo|built|finished_week&offset=&limit=&q=)."""
    try:
        if section is None:
            return board_summary()
        return section_page(section, offset, limit, q)
    except KeyError:
        raise HTTPException(404, f'No board section {section!r}; sections: {", ".join(SECTIONS)}')
    except (FileNotFoundError, PermissionError):
        raise HTTPException(503, 'Shared task sheet unavailable')


@router.get('/operations/batches')
def batches():
    return batch_snapshot()
