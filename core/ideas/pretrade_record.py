"""T-4087: the record of what each check before you trade showed (table ``pretrade_checks`` of the ideas store).

Bookkeeping only: a row is the bid, ask and lines the owner saw at one time for one contract, kept so a fill after the close
can be set against the ask it showed (``pretrade.slippage``, the join with the owner's fills is read from the trades service
over HTTP by the after-close job: ideas never imports trades). It changes no alert, approval or position and places no order.
Append-only: a row is never rewritten.
"""
from __future__ import annotations

TABLE = """
CREATE TABLE IF NOT EXISTS pretrade_checks (
  check_id INTEGER PRIMARY KEY AUTOINCREMENT, checked_at TEXT NOT NULL, contract TEXT NOT NULL, lots INTEGER, quantity INTEGER,
  stop REAL, bid REAL, ask REAL, quote_as_of TEXT, lines_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS pretrade_checks_contract ON pretrade_checks(contract, checked_at);
"""
COLUMNS = ("checked_at", "contract", "lots", "quantity", "stop", "bid", "ask", "quote_as_of", "lines_json")


def save(store, row: dict) -> int:
    """Append one row (``pretrade.record_row``); returns its id."""
    with store.connect() as conn:
        conn.executescript(TABLE)
        cur = conn.execute(f"INSERT INTO pretrade_checks ({','.join(COLUMNS)}) VALUES ({','.join('?' * len(COLUMNS))})",
                           tuple(row.get(c) for c in COLUMNS))
        return int(cur.lastrowid)


def checks_of(conn, contract: str, since: str | None = None) -> list[dict]:
    """The rows kept for ``contract`` (oldest first), from ``since`` (an ISO time) when given."""
    conn.executescript(TABLE)
    cur = conn.execute(f"SELECT check_id, {','.join(COLUMNS)} FROM pretrade_checks WHERE contract=? AND checked_at>=? "
                       "ORDER BY checked_at, check_id", (contract, since or ""))
    return [dict(zip(("check_id", *COLUMNS), r)) for r in cur.fetchall()]
