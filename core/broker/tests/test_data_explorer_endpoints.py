import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.app_factory import create_app


@pytest.fixture
def client():
    # T-170: built per test, never at import. create_app() at collection time (no PYTEST_CURRENT_TEST yet)
    # started the ticker scanner and news scheduler threads for the whole session.
    with TestClient(create_app()) as test_client:
        yield test_client
