"""Daily bars, the last scan and the last valid contract check kept in the idea store. Repository role: SQLite reads and
writes only; fails on a locked database."""
from __future__ import annotations

import json
from datetime import date, datetime
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.sqlite_rows import rows_at_once
from ideas import clock as clk
from ideas.ideas.store_schema import DAILY_BAR_COLUMNS
from ideas.ideas.store_rows import _json


class MarketRowsMixin:
    """The daily bars, scan and contract-check part of ideas.ideas.store.IdeaStore."""

    def upsert_daily_bars(self, symbol: str, bars: list[Bar]) -> None:
        with self.connect() as conn:
            conn.executemany("INSERT OR REPLACE INTO idea_daily_bars VALUES (?,?,?,?,?,?,?)",
                             [(symbol, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume) for b in bars])

    def replace_daily_bars(self, symbol: str, bars: list[Bar]) -> None:
        """T-498: swap a symbol's whole daily series in ONE transaction (after Kite re-adjusted its history for a
        corporate action). Readers see the old series or the new one, never a mix."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM idea_daily_bars WHERE symbol=?", (symbol,))
            conn.executemany("INSERT INTO idea_daily_bars VALUES (?,?,?,?,?,?,?)",
                             [(symbol, b.session.isoformat(), b.open, b.high, b.low, b.close, b.volume) for b in bars])

    def daily_bars(self, symbol: str) -> list[Bar]:
        # T-2671 / T-2672 (case file card_facts up to 3.1 s, watch 3.1 s in session; 4 Nov copy beside one busy
        # thread: NIFTY_50's 319 bars 1 ms alone -> 280 ms): one sqlite3 step for the whole series (sqlite_rows)
        with self.connect() as conn:
            rows = rows_at_once(conn, "idea_daily_bars", DAILY_BAR_COLUMNS, where="symbol=?", params=(symbol,),
                                order="session")
        return [Bar(datetime.combine(date.fromisoformat(r["session"]), datetime.min.time(), IST), r["open"], r["high"],
                    r["low"], r["close"], r["volume"]) for r in rows]

    def daily_bars_since(self, symbols: list[str], since: date) -> dict[str, list[Bar]]:
        """T-3098: several names' stored day candles from ``since`` on, one read ({symbol: bars in session order})."""
        out: dict[str, list[Bar]] = {}
        if not symbols:
            return out
        marks = ",".join("?" * len(symbols))
        with self.connect() as conn:
            rows = rows_at_once(conn, "idea_daily_bars", ("symbol", *DAILY_BAR_COLUMNS),
                                where=f"symbol IN ({marks}) AND session>=?", params=(*symbols, since.isoformat()),
                                order="symbol, session")
        for r in rows:
            out.setdefault(r["symbol"], []).append(
                Bar(datetime.combine(date.fromisoformat(r["session"]), datetime.min.time(), IST), r["open"], r["high"],
                    r["low"], r["close"], r["volume"]))
        return out

    def last_daily_session(self, symbol: str) -> date | None:
        with self.connect() as conn:
            row = conn.execute("SELECT MAX(session) AS s FROM idea_daily_bars WHERE symbol=?", (symbol,)).fetchone()
        return date.fromisoformat(row["s"]) if row and row["s"] else None

    def save_scan(self, scan: dict) -> None:
        with self.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO idea_scans VALUES (?,?,?,?,?,?)",
                         (scan["scan_id"], scan["created_at"], scan["as_of"], self.mode, scan.get("config_version"),
                          _json(scan)))

    def latest_scan(self) -> dict | None:
        with self.connect() as conn:
            row = conn.execute("SELECT payload_json FROM idea_scans ORDER BY created_at DESC LIMIT 1").fetchone()
        return json.loads(row["payload_json"]) if row else None

    _CONTRACT_WRITE_GAP_S = 300   # a VALID check is re-recorded at most every 5 minutes per contract

    def remember_valid_contract(self, symbol: str, token: int, session: date, reason: str) -> None:
        key, now = (symbol, int(token), session.isoformat()), clk.now()
        seen = self.__dict__.setdefault("_contract_written", {})
        if key in seen and (now - seen[key]).total_seconds() < self._CONTRACT_WRITE_GAP_S:
            return
        with self.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO contract_checks VALUES (?,?,?,?,?)", (*key, reason, now.isoformat()))
        seen[key] = now
        self.__dict__.get("_contract_read", {}).pop(key, None)   # T-262: the next read sees this write

    _CONTRACT_READ_TTL_S = 2.0   # T-262: one GET /monitor asks for the same contracts hundreds of times

    def last_valid_contract(self, symbol: str, token: int, session: date) -> dict | None:
        """The kept VALID check of today, or None. T-262: while the catalogue is not loaded, every contract check of one
        /monitor read lands here (600+ calls, a new SQLite connection each); answers are reused for 2 s per contract,
        and a write by this store replaces its own entry at once."""
        found = self.last_valid_contracts([(symbol, token)], session).get((symbol, int(token)))
        return dict(found) if found else None

    def last_valid_contracts(self, contracts, session: date) -> dict[tuple[str, int], dict | None]:
        """T-1680: last_valid_contract for many (symbol, token) pairs of one session in ONE SQLite read (the ideas list
        checked 400 contracts with a new connection each, ~130 ms a read). Same memo and answers as the single read:
        {(symbol, token): {reason, at, at_hhmm} | None}."""
        day, mark = session.isoformat(), clk.monotonic()
        memo = self.__dict__.setdefault("_contract_read", {})
        out: dict[tuple[str, int], dict | None] = {}
        missing: set[tuple[str, int]] = set()
        for symbol, token in contracts:
            pair = (symbol, int(token))
            hit = memo.get((*pair, day))
            if hit is not None and mark - hit[0] < self._CONTRACT_READ_TTL_S:
                out[pair] = hit[1]
            else:
                missing.add(pair)
        if missing:
            symbols = sorted({s for s, _ in missing})
            rows = []
            with self.connect() as conn:
                for start in range(0, len(symbols), 500):
                    chunk = symbols[start:start + 500]
                    rows += conn.execute("SELECT tradingsymbol, instrument_token, reason, checked_at FROM contract_checks"
                                         f" WHERE session=? AND tradingsymbol IN ({','.join('?' * len(chunk))})",
                                         (day, *chunk)).fetchall()
            kept = {(r["tradingsymbol"], int(r["instrument_token"])): r for r in rows}
            if len(memo) + len(missing) > 5000:
                memo.clear()
            for pair in missing:
                row = kept.get(pair)
                found = None if row is None else {"reason": row["reason"], "at": row["checked_at"],
                                                  "at_hhmm": clk.ist_hhmm(datetime.fromisoformat(row["checked_at"]))}
                memo[(*pair, day)] = (mark, found)
                out[pair] = found
        return {pair: (dict(found) if found else None) for pair, found in out.items()}
