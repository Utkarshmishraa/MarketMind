import sys
from pathlib import Path

from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[3]
AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (REPO_ROOT, AI_APP_ROOT):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))


from src.app_factory import create_app  # noqa: E402


def test_finance_module_end_to_end(monkeypatch, tmp_path):
    db_path = tmp_path / "finance.db"
    monkeypatch.setenv("DB_PATH", str(db_path))

    app = create_app()
    client = TestClient(app)

    created = client.post(
        "/finance/accounts",
        json={
            "name": "Salary Account",
            "bankName": "SBI",
            "currency": "INR",
            "openingBalance": 10000,
        },
    )
    assert created.status_code == 200
    account = created.json()
    assert account["name"] == "Salary Account"

    accounts = client.get("/finance/accounts")
    assert accounts.status_code == 200
    assert accounts.json()["total"] >= 1

    txn = client.post(
        "/finance/transactions",
        json={
            "accountId": account["id"],
            "type": "expense",
            "category": "rent",
            "amount": 2000,
            "note": "rent paid",
            "postedAt": "2026-07-01T00:00:00+00:00",
        },
    )
    assert txn.status_code == 200
    assert txn.json()["type"] == "expense"

    salary = client.post(
        "/finance/salary-credit",
        json={
            "accountId": account["id"],
            "amount": 50000,
            "postedAt": "2026-07-01T00:00:00+00:00",
            "note": "monthly salary",
        },
    )
    assert salary.status_code == 200
    payload = salary.json()
    assert payload["salaryAmount"] == 50000
    assert len(payload["buckets"]) == 4
    assert payload["explanationCard"]["moduleTag"] == "finance"

    forecast = client.get("/finance/forecast")
    assert forecast.status_code == 200
    f = forecast.json()
    assert f["currency"] == "INR"
    assert len(f["accounts"]) >= 1
