"""T-166 manual trade journal: what the user traded by hand, recorded as evidence only.

The user trades 1 lot manually while MIA stays in SHADOW. These records say what the *user* did; they never
place, size, approve or reject anything, never feed MIA's risk engine and never reach Telegram. Every record
carries ``source: "MANUAL"`` and ``evidence_only: true`` so it cannot be confused with an MIA idea or a
paper trade. The post-market review joins them to MIA's decisions by session date, contract/idea and time.

Rupee P&L is gross (exit - entry) x lots x lot_size for a long position, before brokerage, taxes and slippage.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

import market_schedule

IST = timezone(timedelta(hours=5, minutes=30))
FUTURE_SKEW = timedelta(minutes=2)


def fill_window(session: date) -> tuple[time, time] | None:
    """Window in which a fill on ``session`` can be valid, from config/session_schedule.yaml (T-360, RV-005): the
    era's earliest continuous open to the latest close of continuous trading or the closing auction (since 3 Aug 2026
    F&O trades to 15:40; before that 15:30). None when no schedule row covers the date (rejected: fail closed)."""
    return market_schedule.load().trading_window(session)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS manual_trades (
    id TEXT PRIMARY KEY,
    session TEXT NOT NULL,
    created_at TEXT NOT NULL,
    entry_at TEXT NOT NULL,
    exit_at TEXT,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_manual_trades_session ON manual_trades(session, entry_at);
"""


def today_ist() -> date:
    return datetime.now(IST).date()


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} needs a timezone (send IST as +05:30)")
    return value


def _check_in_session(value: datetime, session: date, name: str, now: datetime) -> None:
    local = value.astimezone(IST)
    if local.date() != session:
        raise ValueError(f"{name} must be on the session date {session.isoformat()} (IST)")
    window = fill_window(session)
    if window is None:
        raise ValueError(f"{name}: no verified exchange session schedule for {session.isoformat()}")
    if not window[0] <= local.time() <= window[1]:
        raise ValueError(f"{name} must be within market hours {window[0]:%H:%M}-{window[1]:%H:%M} IST")
    if value > now + FUTURE_SKEW:
        raise ValueError(f"{name} is in the future")


class ManualTradeIn(BaseModel):
    """A manual trade as the user entered it. Exit may be added later with PATCH."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    session: date | None = None
    contract: str = Field(min_length=1, max_length=80)
    idea_id: str | None = Field(default=None, max_length=120)  # optional link to the MIA idea it followed
    side: Literal["BUY"] = "BUY"  # long options / long positions only
    lots: int = Field(ge=1, le=50)
    lot_size: int = Field(ge=1, le=100_000)  # no silent default (T-146): rupee P&L needs the real lot
    entry_at: datetime
    entry_price: float = Field(gt=0, allow_inf_nan=False)
    exit_at: datetime | None = None
    exit_price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    reason: str = Field(min_length=1, max_length=500)
    note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _times(self):
        _aware(self.entry_at, "entry_at")
        if (self.exit_at is None) != (self.exit_price is None):
            raise ValueError("exit_at and exit_price go together")
        if self.exit_at is not None:
            _aware(self.exit_at, "exit_at")
            if self.exit_at <= self.entry_at:
                raise ValueError("exit_at must be after entry_at")
        return self


class ManualExitIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    exit_at: datetime
    exit_price: float = Field(gt=0, allow_inf_nan=False)
    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _tz(self):
        _aware(self.exit_at, "exit_at")
        return self


def _with_pnl(record: dict[str, Any]) -> dict[str, Any]:
    if record.get("exit_price") is None:
        record.update(status="OPEN", pnl_points=None, pnl_rupees=None)
    else:
        points = round(record["exit_price"] - record["entry_price"], 2)
        record.update(status="CLOSED", pnl_points=points,
                      pnl_rupees=round(points * record["lots"] * record["lot_size"], 2))
    return record


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(IST).isoformat() if value is not None else None


class ManualTradeStore:
    """Stores manual trades in the Tracker's SQLite through ``TradeRepository.connect()`` (WAL + busy_timeout)."""

    def __init__(self, repo) -> None:
        self.repo = repo

    def _ensure(self, conn) -> None:
        conn.executescript(_SCHEMA)

    def create(self, body: ManualTradeIn, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        session = body.session or body.entry_at.astimezone(IST).date()
        _check_in_session(body.entry_at, session, "entry_at", now)
        if body.exit_at is not None:
            _check_in_session(body.exit_at, session, "exit_at", now)
        record = {
            "id": f"manual-{uuid4().hex[:12]}",
            "source": "MANUAL",
            "evidence_only": True,
            "session": session.isoformat(),
            "created_at": now.astimezone(timezone.utc).isoformat(),
            "contract": body.contract,
            "idea_id": body.idea_id or None,
            "side": body.side,
            "lots": body.lots,
            "lot_size": body.lot_size,
            "entry_at": _iso(body.entry_at),
            "entry_price": float(body.entry_price),
            "exit_at": _iso(body.exit_at),
            "exit_price": float(body.exit_price) if body.exit_price is not None else None,
            "reason": body.reason,
            "note": body.note,
            "revisions": [],
        }
        _with_pnl(record)
        with self.repo.connect() as conn:
            self._ensure(conn)
            conn.execute(
                "INSERT INTO manual_trades(id, session, created_at, entry_at, exit_at, payload) VALUES (?,?,?,?,?,?)",
                (record["id"], record["session"], record["created_at"], record["entry_at"], record["exit_at"],
                 json.dumps(record, sort_keys=True)))
        return record

    def add_exit(self, trade_id: str, body: ManualExitIn, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        with self.repo.connect() as conn:
            self._ensure(conn)
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT payload FROM manual_trades WHERE id=?", (trade_id,)).fetchone()
            if row is None:
                raise KeyError(trade_id)
            record = json.loads(row["payload"])
            session = date.fromisoformat(record["session"])
            _check_in_session(body.exit_at, session, "exit_at", now)
            if body.exit_at <= datetime.fromisoformat(record["entry_at"]):
                raise ValueError("exit_at must be after entry_at")
            if record.get("exit_price") is not None:
                # A correction keeps the earlier values: this is evidence, not an editable ledger.
                record.setdefault("revisions", []).append({
                    "revised_at": now.astimezone(timezone.utc).isoformat(),
                    "exit_at": record["exit_at"], "exit_price": record["exit_price"]})
            record["exit_at"] = _iso(body.exit_at)
            record["exit_price"] = float(body.exit_price)
            if body.note:
                record["note"] = body.note
            _with_pnl(record)
            conn.execute("UPDATE manual_trades SET exit_at=?, payload=? WHERE id=?",
                         (record["exit_at"], json.dumps(record, sort_keys=True), trade_id))
        return record

    def list(self, session: date) -> list[dict[str, Any]]:
        with self.repo.connect() as conn:
            self._ensure(conn)
            rows = conn.execute("SELECT payload FROM manual_trades WHERE session=? ORDER BY entry_at, created_at",
                                (session.isoformat(),)).fetchall()
        return [json.loads(row["payload"]) for row in rows]


def summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
    closed = [i for i in items if i.get("pnl_rupees") is not None]
    return {
        "count": len(items),
        "open": len(items) - len(closed),
        "closed": len(closed),
        "gross_pnl_rupees": round(sum(i["pnl_rupees"] for i in closed), 2),
        "pnl_basis": "gross (exit - entry) x lots x lot_size; before brokerage, taxes and slippage",
    }


def manual_trades_router(repo) -> APIRouter:
    store = ManualTradeStore(repo)
    router = APIRouter()

    @router.post("/api/tracker/manual-trades", status_code=201)
    async def create(body: ManualTradeIn) -> dict[str, Any]:
        try:
            return {"status": "recorded", "trade": store.create(body)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.patch("/api/tracker/manual-trades/{trade_id}")
    async def add_exit(trade_id: str, body: ManualExitIn) -> dict[str, Any]:
        try:
            return {"status": "updated", "trade": store.add_exit(trade_id, body)}
        except KeyError as exc:
            raise HTTPException(404, "Manual trade not found") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("/api/tracker/manual-trades")
    async def list_trades(session: date | None = Query(default=None, description="ISO date YYYY-MM-DD (IST)")) -> dict[str, Any]:
        day = session or today_ist()
        items = store.list(day)
        return {"session": day.isoformat(), "source": "MANUAL", "evidence_only": True,
                "items": items, "summary": summarize(items)}

    return router
