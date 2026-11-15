"""T-3023: one IST session's account rows as the nightly Kite archive copies them (backtest.tools.kite_archive), and
the positions held that day (the raw capture retention's keep list, backtest.tools.raw_retention), read by their
owner. Those jobs read the tracker database file themselves before; they now ask this read over the trades API
(GET /api/trades/personal/day-archive, shared.contracts.tracker_day_read), so only trades knows its store.

Every table is read whole for the day (every column, as stored), SELECT only. A table the store does not have yet (a
store from before that table's migration) is None, never an empty list. Evidence only: no decision, no order."""
from __future__ import annotations

import re

# dataset -> (query, its parameters per day, the table it needs)
QUERIES: dict[str, tuple[str, int, str]] = {
    "account_positions": ("SELECT * FROM personal_positions WHERE substr(COALESCE(opened_at, ''), 1, 10) = ? "
                          "OR substr(COALESCE(closed_at, ''), 1, 10) = ?", 2, "personal_positions"),
    # T-1828: a position's advisory levels live in personal_trade_advice (every version), archived with its rows
    "account_position_advice": ("SELECT a.* FROM personal_trade_advice a JOIN personal_positions p ON p.id = a.position_id "
                                "WHERE substr(COALESCE(p.opened_at, ''), 1, 10) = ? "
                                "OR substr(COALESCE(p.closed_at, ''), 1, 10) = ?", 2, "personal_trade_advice"),
    "account_orders": ("SELECT * FROM broker_orders WHERE session = ?", 1, "broker_orders"),
    "account_order_events": ("SELECT e.* FROM broker_order_events e JOIN broker_orders o ON o.order_id = e.order_id "
                             "WHERE o.session = ?", 1, "broker_order_events"),
    "account_position_events": ("SELECT * FROM personal_events WHERE substr(at, 1, 10) = ?", 1, "personal_events"),
    # T-3302: every position open during the day (opened on or before it, not closed before it): the raw capture
    # retention keeps the contracts these name (backtest.tools.raw_retention)
    "positions_held": ("SELECT position_key, payload FROM personal_positions WHERE "
                       "substr(COALESCE(opened_at, first_seen), 1, 10) <= ? AND "
                       "(closed_at IS NULL OR substr(closed_at, 1, 10) >= ?)", 2, "personal_positions"),
}
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def day_rows(repo, day: str) -> dict[str, list[dict] | None]:
    """{dataset: rows (each a column -> value dict) | None (table not in the store)} for ``day`` (YYYY-MM-DD)."""
    if not DAY.match(day or ""):
        raise ValueError("day must be YYYY-MM-DD")
    out: dict[str, list[dict] | None] = {}
    with repo.connect() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for dataset, (query, params, needs) in QUERIES.items():
            if needs not in tables:
                out[dataset] = None
                continue
            cur = conn.execute(query, (day,) * params)
            columns = [c[0] for c in cur.description]
            out[dataset] = [dict(zip(columns, row)) for row in cur.fetchall()]
    return out
