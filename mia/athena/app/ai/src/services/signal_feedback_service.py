"""
Signal Feedback Service — Phase 7.

Stores user feedback (acted / ignored / simulated) against a specific
ticker_alert and uses it to update strategy_performance win rates via
Bayesian updating.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from src.services.wealth_db import connect_db, ensure_wealth_schema

VALID_ACTIONS = {"ACTED", "IGNORED", "SIMULATED"}


def record_feedback(
    signal_id: int,
    action_taken: str,
    outcome_pct: float | None = None,
    notes: str = "",
) -> dict:
    """
    Persist user feedback for a signal.

    Parameters
    ----------
    signal_id    : id from ticker_alerts
    action_taken : 'ACTED' | 'IGNORED' | 'SIMULATED'
    outcome_pct  : actual % P&L if known (None = not yet known)
    notes        : free-text note
    """
    ensure_wealth_schema()
    action = action_taken.upper()
    if action not in VALID_ACTIONS:
        return {"error": f"action_taken must be one of {VALID_ACTIONS}"}

    now_iso = datetime.now(timezone.utc).isoformat()

    with connect_db() as conn:
        # Resolve symbol + signal_type from the alert
        alert_row = conn.execute(
            "SELECT symbol, signal FROM ticker_alerts WHERE id = ?",
            (signal_id,),
        ).fetchone()

        symbol     = alert_row[0] if alert_row else ""
        signal_typ = alert_row[1] if alert_row else ""

        conn.execute(
            """
            INSERT INTO signal_feedback
                (signal_id, symbol, signal_type, action_taken, outcome_pct, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (signal_id, symbol, signal_typ, action, outcome_pct, notes.strip()[:500], now_iso),
        )

        # If we have an outcome, Bayesian-update strategy_performance
        if outcome_pct is not None and signal_typ:
            _bayesian_update(conn, signal_typ, float(outcome_pct))

        conn.commit()

    return {
        "signalId":   signal_id,
        "symbol":     symbol,
        "signalType": signal_typ,
        "action":     action,
        "outcomePct": outcome_pct,
        "recordedAt": now_iso,
    }


def _bayesian_update(conn: sqlite3.Connection, signal_type: str, outcome_pct: float) -> None:
    """
    Incrementally update win_rate and avg_win_pct/avg_loss_pct using a running mean.
    """
    row = conn.execute(
        "SELECT total_trades, winning_trades, avg_win_pct, avg_loss_pct "
        "FROM strategy_performance WHERE strategy_name = ?",
        (signal_type,),
    ).fetchone()

    if not row:
        # Bootstrap entry
        win   = 1 if outcome_pct > 0 else 0
        conn.execute(
            """
            INSERT INTO strategy_performance
                (strategy_name, total_trades, winning_trades, win_rate,
                 avg_win_pct, avg_loss_pct, avg_win_loss, updated_at)
            VALUES (?, 1, ?, ?, ?, ?, ?, datetime('now'))
            """,
            (
                signal_type, win, 1.0 if win else 0.0,
                outcome_pct if win else 0.0,
                abs(outcome_pct) if not win else 0.0,
                outcome_pct / abs(outcome_pct) if outcome_pct != 0 else 2.0,
            ),
        )
        return

    total, wins, avg_win, avg_loss = int(row[0]), int(row[1]), float(row[2]), float(row[3])
    new_total = total + 1
    is_win    = outcome_pct > 0

    if is_win:
        new_wins    = wins + 1
        new_avg_win = (avg_win * wins + outcome_pct) / new_wins if new_wins > 0 else outcome_pct
        new_avg_loss = avg_loss
    else:
        new_wins     = wins
        loss_count   = total - wins
        new_loss_count = loss_count + 1
        new_avg_loss = (avg_loss * loss_count + abs(outcome_pct)) / new_loss_count if new_loss_count > 0 else abs(outcome_pct)
        new_avg_win  = avg_win

    new_wr      = new_wins / new_total
    new_awl     = new_avg_win / new_avg_loss if new_avg_loss > 0 else 2.0

    conn.execute(
        """
        UPDATE strategy_performance
        SET total_trades   = ?,
            winning_trades = ?,
            win_rate       = ?,
            avg_win_pct    = ?,
            avg_loss_pct   = ?,
            avg_win_loss   = ?,
            updated_at     = datetime('now')
        WHERE strategy_name = ?
        """,
        (new_total, new_wins, round(new_wr, 4),
         round(new_avg_win, 4), round(new_avg_loss, 4), round(new_awl, 4),
         signal_type),
    )


def get_feedback_history(
    symbol: str | None = None,
    signal_type: str | None = None,
    limit: int = 50,
) -> list[dict]:
    ensure_wealth_schema()
    params: list = []
    where: list[str] = []
    if symbol:
        where.append("symbol = ?")
        params.append(symbol.upper())
    if signal_type:
        where.append("signal_type = ?")
        params.append(signal_type.upper())
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    params.append(limit)
    with connect_db() as conn:
        rows = conn.execute(
            f"SELECT id, signal_id, symbol, signal_type, action_taken, "
            f"outcome_pct, notes, created_at FROM signal_feedback "
            f"{clause} ORDER BY created_at DESC LIMIT ?",
            params,
        ).fetchall()
    return [
        {"id": r[0], "signalId": r[1], "symbol": r[2], "signalType": r[3],
         "action": r[4], "outcomePct": r[5], "notes": r[6], "createdAt": r[7]}
        for r in rows
    ]


def get_strategy_performance() -> list[dict]:
    """Return the full strategy_performance table."""
    ensure_wealth_schema()
    with connect_db() as conn:
        rows = conn.execute(
            "SELECT strategy_name, total_trades, winning_trades, win_rate, "
            "avg_win_pct, avg_loss_pct, avg_win_loss, sharpe, updated_at "
            "FROM strategy_performance ORDER BY win_rate DESC"
        ).fetchall()
    return [
        {"strategy": r[0], "totalTrades": r[1], "winningTrades": r[2],
         "winRate": r[3], "avgWinPct": r[4], "avgLossPct": r[5],
         "avgWinLoss": r[6], "sharpe": r[7], "updatedAt": r[8]}
        for r in rows
    ]
