import sqlite3
from datetime import datetime, timedelta, timezone

from src.dto.ai_insight_dto import AIInsightCardDTO
from src.services.ai_orchestrator import AIOrchestrator
from src.services.market_feed import _connect_db


class AllocationEngine:
    @staticmethod
    def allocate(salary_amount: float) -> list[dict]:
        rules = [
            ("essentials", 0.50),
            ("emergency_fund", 0.20),
            ("investment", 0.20),
            ("buffer", 0.10),
        ]
        out = []
        for bucket, ratio in rules:
            out.append({"bucket": bucket, "amount": round(float(salary_amount) * ratio, 2), "ratio": ratio})
        return out


class ForecastEngine:
    @staticmethod
    def project(daily_net: float, opening_balance: float, window_days: int = 14) -> list[dict]:
        from market_contracts.session_date import ist_today   # F4: the IST day, not the container's UTC day
        now = ist_today()
        points = []
        for idx in range(window_days):
            date = now + timedelta(days=idx)
            projected = round(float(opening_balance) + daily_net * idx, 2)
            points.append({"date": date.isoformat(), "projectedBalance": projected})
        return points


def _ensure_finance_db() -> None:
    with _connect_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS bank_account (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                bank_name TEXT NOT NULL,
                currency TEXT NOT NULL,
                opening_balance REAL NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transaction_entry (
                id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                type TEXT NOT NULL,
                category TEXT NOT NULL,
                amount REAL NOT NULL,
                note TEXT NOT NULL,
                posted_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS salary_credit_event (
                id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                amount REAL NOT NULL,
                posted_at TEXT NOT NULL,
                note TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{int(datetime.now(timezone.utc).timestamp() * 1000)}"


def create_bank_account(payload: dict) -> dict:
    _ensure_finance_db()
    account_id = _new_id("acc")
    with _connect_db() as conn:
        conn.execute(
            """
            INSERT INTO bank_account (id, name, bank_name, currency, opening_balance, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                account_id,
                payload["name"],
                payload["bankName"],
                payload.get("currency", "INR"),
                float(payload["openingBalance"]),
                _now_iso(),
            ),
        )
        conn.commit()
    return get_bank_account(account_id)


def _sum_transactions(conn: sqlite3.Connection, account_id: str) -> float:
    inc = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM transaction_entry WHERE account_id=? AND type='income'",
        (account_id,),
    ).fetchone()[0]
    exp = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) FROM transaction_entry WHERE account_id=? AND type='expense'",
        (account_id,),
    ).fetchone()[0]
    return float(inc) - float(exp)


def _row_to_account(conn: sqlite3.Connection, row: tuple) -> dict:
    account_id, name, bank_name, currency, opening_balance, created_at = row
    delta = _sum_transactions(conn, account_id)
    return {
        "id": account_id,
        "name": name,
        "bankName": bank_name,
        "currency": currency,
        "currentBalance": round(float(opening_balance) + delta, 2),
        "createdAt": created_at,
    }


def get_bank_account(account_id: str) -> dict:
    _ensure_finance_db()
    with _connect_db() as conn:
        row = conn.execute(
            "SELECT id, name, bank_name, currency, opening_balance, created_at FROM bank_account WHERE id=?",
            (account_id,),
        ).fetchone()
        if not row:
            raise ValueError("Account not found")
        return _row_to_account(conn, row)


def list_bank_accounts() -> dict:
    _ensure_finance_db()
    with _connect_db() as conn:
        rows = conn.execute(
            "SELECT id, name, bank_name, currency, opening_balance, created_at FROM bank_account ORDER BY created_at DESC"
        ).fetchall()
        items = [_row_to_account(conn, row) for row in rows]
    return {"items": items, "total": len(items)}


def create_transaction(payload: dict) -> dict:
    _ensure_finance_db()
    transaction_id = _new_id("txn")
    with _connect_db() as conn:
        account = conn.execute("SELECT id FROM bank_account WHERE id=?", (payload["accountId"],)).fetchone()
        if not account:
            raise ValueError("Account not found")
        conn.execute(
            """
            INSERT INTO transaction_entry (id, account_id, type, category, amount, note, posted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transaction_id,
                payload["accountId"],
                payload["type"],
                payload["category"],
                float(payload["amount"]),
                payload.get("note", ""),
                payload["postedAt"],
            ),
        )
        conn.commit()
    return {
        "id": transaction_id,
        "accountId": payload["accountId"],
        "type": payload["type"],
        "category": payload["category"],
        "amount": float(payload["amount"]),
        "note": payload.get("note", ""),
        "postedAt": payload["postedAt"],
    }


def list_transactions(account_id: str | None = None) -> dict:
    _ensure_finance_db()
    with _connect_db() as conn:
        if account_id:
            rows = conn.execute(
                """
                SELECT id, account_id, type, category, amount, note, posted_at
                FROM transaction_entry
                WHERE account_id=?
                ORDER BY posted_at DESC
                """,
                (account_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, account_id, type, category, amount, note, posted_at
                FROM transaction_entry
                ORDER BY posted_at DESC
                """
            ).fetchall()

    items = [
        {
            "id": row[0],
            "accountId": row[1],
            "type": row[2],
            "category": row[3],
            "amount": float(row[4]),
            "note": row[5],
            "postedAt": row[6],
        }
        for row in rows
    ]
    return {"items": items, "total": len(items)}


def _build_finance_card(title: str, summary: str, account_id: str, forecast_delta: float) -> dict:
    card_payload = {
        "id": _new_id("ai-fin"),
        "moduleTag": "finance",
        "title": title,
        "summary": summary,
        "confidence": 0.9,
        "sourceCount": 1,
        "timestamp": _now_iso(),
        "detail": {
            "accountId": account_id,
            "allocationSummary": summary,
            "forecastWindowDays": 14,
            "forecastDelta": round(float(forecast_delta), 2),
        },
    }
    card = AIOrchestrator.handle("finance_allocation_explain", {
        "accountId": account_id,
        "salaryAmount": 0.0,
        "currency": "INR",
        "buckets": [
            {"bucket": "essentials", "amount": 0.0, "ratio": 0.5},
            {"bucket": "emergency_fund", "amount": 0.0, "ratio": 0.2},
            {"bucket": "investment", "amount": 0.0, "ratio": 0.2},
            {"bucket": "buffer", "amount": 0.0, "ratio": 0.1},
        ],
        "explanationCard": card_payload,
    })
    return AIInsightCardDTO(**card["explanationCard"]).model_dump()


def process_salary_credit(payload: dict) -> dict:
    _ensure_finance_db()
    account = get_bank_account(payload["accountId"])

    transaction_payload = {
        "accountId": payload["accountId"],
        "type": "income",
        "category": "salary",
        "amount": float(payload["amount"]),
        "note": payload.get("note", "Salary credit"),
        "postedAt": payload["postedAt"],
    }
    create_transaction(transaction_payload)

    event_id = _new_id("sal")
    with _connect_db() as conn:
        conn.execute(
            """
            INSERT INTO salary_credit_event (id, account_id, amount, posted_at, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                payload["accountId"],
                float(payload["amount"]),
                payload["postedAt"],
                payload.get("note", "Salary credit"),
                _now_iso(),
            ),
        )
        conn.commit()

    buckets = AllocationEngine.allocate(float(payload["amount"]))
    forecast_delta = sum(item["amount"] for item in buckets if item["bucket"] in {"investment", "buffer"})
    explanation = _build_finance_card(
        title="Salary allocation explanation",
        summary="Deterministic budget split generated and validated.",
        account_id=payload["accountId"],
        forecast_delta=forecast_delta,
    )

    return {
        "accountId": account["id"],
        "salaryAmount": float(payload["amount"]),
        "currency": account["currency"],
        "buckets": buckets,
        "explanationCard": explanation,
    }


def get_forecast() -> dict:
    accounts = list_bank_accounts()["items"]
    forecast_accounts = []
    for account in accounts:
        txns = list_transactions(account["id"])["items"]
        if txns:
            daily_net = 0.0
            for txn in txns[:30]:
                sign = 1.0 if txn["type"] == "income" else -1.0
                daily_net += sign * float(txn["amount"])
            daily_net = daily_net / max(1, min(30, len(txns)))
        else:
            daily_net = 0.0
        forecast_accounts.append(
            {
                "accountId": account["id"],
                "points": ForecastEngine.project(daily_net=daily_net, opening_balance=account["currentBalance"], window_days=14),
            }
        )

    forecast_delta = 0.0
    if forecast_accounts and forecast_accounts[0]["points"]:
        points = forecast_accounts[0]["points"]
        forecast_delta = float(points[-1]["projectedBalance"]) - float(points[0]["projectedBalance"])

    card_payload = {
        "id": _new_id("ai-fin-forecast"),
        "moduleTag": "finance",
        "title": "Balance forecast explanation",
        "summary": "Simple rule-based trend projection.",
        "confidence": 0.84,
        "sourceCount": 1,
        "timestamp": _now_iso(),
        "detail": {
            "accountId": accounts[0]["id"] if accounts else "n/a",
            "allocationSummary": "Projected from recent transaction flow.",
            "forecastWindowDays": 14,
            "forecastDelta": round(forecast_delta, 2),
        },
    }
    explained = AIOrchestrator.handle(
        "finance_forecast_explain",
        {
            "currency": "INR",
            "accounts": forecast_accounts,
            "explanationCard": card_payload,
        },
    )
    return explained
