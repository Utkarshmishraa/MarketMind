"""The mood's measured record: fixed-time reads with what followed, the day's wall / IV marks, the news events seen per
class, and the base-rate sentences shown with every mood.

Two homes, one schema (owners.yaml domain "market mood"):
- live reads   ideas data folder ``mood.sqlite3`` (the ideas service writes: the recorder stores each fixed-time read
               it served and fills its outcome later);
- rebuilt reads jobs-state ``mood/mood_history.sqlite3`` (the after-close job ideas.mood.history_job writes, from the
               archived option chains; ideas reads it read-only, like the paper ledger).
Outcomes (pinned by core/ideas/tests/test_mood_record.py):
- close_move_pct     = (the session's close - the underlying at the read) / the underlying at the read x 100
- next_hour_move_pct = (the underlying at the next session's open + next_hour_minutes - the session's close) / close x 100
Every connection goes through shared.observability.sqlite_pool (WAL + busy_timeout).
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

from shared.contracts.kite_names import trader_name

LIVE, REBUILT = "live", "rebuilt"
DB_ENV, HISTORY_ENV = "MOOD_DB", "MOOD_HISTORY_DB"

SCHEMA = """
CREATE TABLE IF NOT EXISTS mood_reads (
    day TEXT NOT NULL, point TEXT NOT NULL, symbol TEXT NOT NULL, basis TEXT NOT NULL, read_at TEXT NOT NULL,
    label TEXT NOT NULL, score REAL, confidence TEXT, parts_json TEXT NOT NULL, spot REAL,
    close_spot REAL, close_move_pct REAL, next_day TEXT, next_hour_spot REAL, next_hour_move_pct REAL,
    PRIMARY KEY (day, point, symbol, basis));
CREATE TABLE IF NOT EXISTS mood_marks (
    day TEXT NOT NULL, symbol TEXT NOT NULL, kind TEXT NOT NULL, at TEXT NOT NULL,
    call_wall REAL, put_wall REAL, atm_iv REAL, PRIMARY KEY (day, symbol, kind));
CREATE TABLE IF NOT EXISTS mood_news_events (
    day TEXT NOT NULL, symbol TEXT NOT NULL, event_class TEXT NOT NULL, stories INTEGER NOT NULL,
    same_day_move_pct REAL, next_day_move_pct REAL, PRIMARY KEY (day, symbol, event_class));
"""


def live_path() -> Path:
    value = os.environ.get(DB_ENV, "").strip()
    if value:
        return Path(value)
    from shared.data_dirs import IDEAS_DATA_DIR
    return IDEAS_DATA_DIR / "mood.sqlite3"


def history_path() -> Path:
    value = os.environ.get(HISTORY_ENV, "").strip()
    if value:
        return Path(value)
    state = os.environ.get("MIA_JOBS_STATE_DIR", "").strip()
    if state:
        return Path(state) / "mood" / "mood_history.sqlite3"
    from shared.data_dirs import BACKTEST_DATA_DIR
    return BACKTEST_DATA_DIR / "mood" / "mood_history.sqlite3"


class MoodStore:
    def __init__(self, path: Path | str | None = None, *, read_only: bool = False):
        self.path = Path(path) if path else live_path()
        self.read_only = read_only
        self._ready = False

    def usable(self) -> bool:
        return not self.read_only or self.path.exists()

    @contextmanager
    def connect(self) -> Iterator:
        from shared.observability.sqlite_pool import pooled_connection
        if not self.read_only and not self._ready:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with pooled_connection(self.path, busy_ms=500 if self.read_only else 30000) as conn:
            if self.read_only:   # the jobs-state copy: SELECT only, never a schema or a write (as the paper ledger's read)
                conn.execute("PRAGMA query_only = ON")
                try:
                    yield conn
                finally:
                    conn.execute("PRAGMA query_only = OFF")   # the pooled connection is reused by this thread
                return
            if not self._ready:
                conn.executescript(SCHEMA)
                self._ready = True
            yield conn

    # ── reads at fixed times ───────────────────────────────────────────────────────────────────────────────────────
    def has_read(self, day: str, point: str, symbol: str, basis: str = LIVE) -> bool:
        with self.connect() as conn:
            return conn.execute("SELECT 1 FROM mood_reads WHERE day=? AND point=? AND symbol=? AND basis=?",
                                (day, point, symbol, basis)).fetchone() is not None

    def put_read(self, *, day: str, point: str, symbol: str, basis: str, read_at: str, mood: dict, spot: float | None) -> None:
        parts = [{k: p.get(k) for k in ("key", "reading", "status", "reason")} for p in mood.get("parts") or []]
        with self.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO mood_reads (day, point, symbol, basis, read_at, label, score, confidence,"
                         " parts_json, spot) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (day, point, symbol, basis, read_at, mood["label"], mood.get("score"), mood.get("confidence"),
                          json.dumps(parts, sort_keys=True), spot))

    def open_outcomes(self, kind: str, since_day: str = "") -> list[dict]:
        """Reads still waiting for their close (kind 'close') or next-hour (kind 'next') outcome, from ``since_day`` on
        (older open rows are given up: never read again)."""
        col = "close_spot" if kind == "close" else "next_hour_spot"
        extra = "" if kind == "close" else " AND close_spot IS NOT NULL"
        with self.connect() as conn:
            cur = conn.execute(f"SELECT day, point, symbol, basis, spot, close_spot FROM mood_reads WHERE {col} IS NULL{extra}"
                               " AND day >= ?", (since_day,))
            return [dict(zip(("day", "point", "symbol", "basis", "spot", "close_spot"), r)) for r in cur.fetchall()]

    def set_close(self, day: str, symbol: str, close: float) -> int:
        with self.connect() as conn:
            cur = conn.execute("UPDATE mood_reads SET close_spot=?, close_move_pct=ROUND((? - spot) / spot * 100, 3) "
                               "WHERE day=? AND symbol=? AND close_spot IS NULL AND spot > 0", (close, close, day, symbol))
            return cur.rowcount

    def set_next_hour(self, day: str, symbol: str, next_day: str, spot: float) -> int:
        with self.connect() as conn:
            cur = conn.execute("UPDATE mood_reads SET next_day=?, next_hour_spot=?, next_hour_move_pct="
                               "ROUND((? - close_spot) / close_spot * 100, 3) WHERE day=? AND symbol=? AND "
                               "next_hour_spot IS NULL AND close_spot > 0", (next_day, spot, spot, day, symbol))
            return cur.rowcount

    def reads(self, symbol: str) -> list[dict]:
        if not self.usable():
            return []
        cols = ("day", "point", "symbol", "basis", "label", "score", "close_move_pct", "next_hour_move_pct", "parts_json")
        with self.connect() as conn:
            try:
                cur = conn.execute(f"SELECT {', '.join(cols)} FROM mood_reads WHERE symbol=?", (symbol,))
            except Exception:  # noqa: BLE001 - a history file without the table yet reads as no rows
                return []
            rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        for r in rows:
            try:
                r["parts"] = {p["key"]: p.get("reading") for p in json.loads(r.pop("parts_json") or "[]")}
            except (ValueError, TypeError, KeyError):
                r["parts"] = {}
        return rows

    # ── the day's marks (walls and ATM IV at the first read and the last read) ─────────────────────────────────────
    def put_mark(self, day: str, symbol: str, kind: str, at: str, walls: dict, atm_iv) -> None:
        verb = "INSERT OR IGNORE" if kind == "open" else "INSERT OR REPLACE"
        with self.connect() as conn:
            conn.execute(f"{verb} INTO mood_marks (day, symbol, kind, at, call_wall, put_wall, atm_iv) VALUES (?,?,?,?,?,?,?)",
                         (day, symbol, kind, at, walls.get("call_wall"), walls.get("put_wall"), atm_iv))

    def mark(self, day: str, symbol: str, kind: str) -> dict | None:
        if not self.usable():
            return None
        with self.connect() as conn:
            row = conn.execute("SELECT call_wall, put_wall, atm_iv, at FROM mood_marks WHERE day=? AND symbol=? AND kind=?",
                               (day, symbol, kind)).fetchone()
        return dict(zip(("call_wall", "put_wall", "atm_iv", "at"), row)) if row else None

    # ── news events per class ───────────────────────────────────────────────────────────────────────────────────────
    def put_news(self, day: str, symbol: str, by_class: dict) -> None:
        with self.connect() as conn:
            for kind, n in by_class.items():
                conn.execute("INSERT INTO mood_news_events (day, symbol, event_class, stories) VALUES (?,?,?,?) "
                             "ON CONFLICT(day, symbol, event_class) DO UPDATE SET stories=MAX(stories, excluded.stories)",
                             (day, symbol, kind, int(n)))

    def news_open(self, since_day: str = "") -> list[dict]:
        with self.connect() as conn:
            cur = conn.execute("SELECT day, symbol, event_class FROM mood_news_events WHERE next_day_move_pct IS NULL"
                               " AND day >= ?", (since_day,))
            return [dict(zip(("day", "symbol", "event_class"), r)) for r in cur.fetchall()]

    def set_news_moves(self, day: str, symbol: str, same_day, next_day) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE mood_news_events SET same_day_move_pct=COALESCE(same_day_move_pct, ?), "
                         "next_day_move_pct=? WHERE day=? AND symbol=?", (same_day, next_day, day, symbol))

    def news_moves(self) -> list[dict]:
        if not self.usable():
            return []
        with self.connect() as conn:
            cur = conn.execute("SELECT event_class, same_day_move_pct, next_day_move_pct FROM mood_news_events "
                               "WHERE same_day_move_pct IS NOT NULL")
            return [dict(zip(("event_class", "same_day", "next_day"), r)) for r in cur.fetchall()]


# ── the base rate and the class effects (pure) ──────────────────────────────────────────────────────────────────────

def merge_reads(live: list[dict], rebuilt: list[dict]) -> list[dict]:
    """One read per (day, point): a live read wins over a rebuilt one of the same moment."""
    seen = {(r["day"], r["point"]): r for r in rebuilt}
    seen.update({(r["day"], r["point"]): r for r in live})
    return list(seen.values())


def base_rate(reads: list[dict], *, symbol: str, label: str, point: str, min_sessions: int,
              word_of: Callable[[dict], str] | None = None) -> dict:
    """'When the mood read X at this time of day, SYMBOL closed higher on a of b sessions' with counts; below
    ``min_sessions`` the sentence says it is not measured yet (with how many sessions there are).

    T-3834: ``word_of`` gives the word a stored row counts under now (ideas.mood.compose.word_for: its raw score placed by
    today's cut-offs), so a label change never splits the record; without it the stored label text is compared."""
    word = word_of or (lambda r: r.get("label"))
    symbol = trader_name(symbol) or symbol   # T-4220: 'NIFTY Next 50', never the exchange root 'NIFTYNXT50'
    same = [r for r in reads if word(r) == label and r.get("point") == point and r.get("close_move_pct") is not None]
    n = len(same)
    up = sum(1 for r in same if r["close_move_pct"] > 0)
    nxt = [r for r in same if r.get("next_hour_move_pct") is not None]
    nxt_up = sum(1 for r in nxt if r["next_hour_move_pct"] > 0)
    bases = sorted({r.get("basis") for r in same if r.get("basis")})
    out = {"label": label, "point": point, "sessions": n, "closed_higher": up, "next_hour_sessions": len(nxt),
           "next_hour_higher": nxt_up, "min_sessions": int(min_sessions), "basis": bases,
           "measured": n >= int(min_sessions)}
    if n == 0:
        out["text"] = f"Not measured yet: no stored session where the mood read {label} at {point}."
    elif n < int(min_sessions):
        out["text"] = (f"Not measured yet: {n} of the {min_sessions} sessions needed (so far {symbol} closed higher on "
                       f"{up} of {n} after a {label} read at {point}).")
    else:
        out["text"] = f"When the mood read {label} at {point}, {symbol} closed higher on {up} of {n} sessions."
        if nxt:
            out["text"] += f" The next session's first hour was higher on {nxt_up} of {len(nxt)}."
    return out


def record_table(reads: list[dict], *, symbol: str, point: str, min_sessions: int,
                 word_of: Callable[[dict], str] | None = None) -> dict:
    """The index's measured record by mood label at one read time (T-3747: "how often each mood label was right next
    session on our own recorded history"): for every label the mood read at ``point`` in a stored session, the sessions
    counted, on how many the underlying closed higher the same session and the next session's first hour was higher,
    beside what every session did (the base rate). A label is MEASURED from ``min_sessions`` sessions and has an EDGE only
    when it is measured and the 95 % Wilson interval of its closed-higher rate leaves the base rate ('above' or 'below');
    otherwise it is 'same' and says so. RESEARCH, UNCALIBRATED: information only, never a gate, a size or a vote.
    Live reads only (a rebuilt read carries one part, not the label). Pure."""
    from ideas.ideas.picks_scoring import wilson
    from ideas.mood.compose import LABELS
    word = word_of or (lambda r: r.get("label"))
    symbol = trader_name(symbol) or symbol
    counted = [r for r in reads if r.get("point") == point and r.get("close_move_pct") is not None]
    base_n, base_up = len(counted), sum(1 for r in counted if r["close_move_pct"] > 0)
    base = base_up / base_n if base_n else None
    rows = []
    for label in [x for x in LABELS if any(word(r) == x for r in counted)]:
        same = [r for r in counted if word(r) == label]
        n, up = len(same), sum(1 for r in same if r["close_move_pct"] > 0)
        nxt = [r for r in same if r.get("next_hour_move_pct") is not None]
        nxt_up = sum(1 for r in nxt if r["next_hour_move_pct"] > 0)
        ci = wilson(up, n)
        measured = n >= int(min_sessions)
        vs = None
        if measured and ci is not None and base is not None:
            vs = "above" if ci[0] > base else "below" if ci[1] < base else "same"
        text = f"{label}: {symbol} closed higher on {up} of {n} sessions"
        if nxt:
            text += f", the next session's first hour on {nxt_up} of {len(nxt)}"
        text += f" (every session: {base_up} of {base_n})."
        if not measured:
            text = f"Not measured yet ({n} of the {min_sessions} sessions needed). " + text
        rows.append({"label": label, "sessions": n, "closed_higher": up, "interval": ci, "next_hour_sessions": len(nxt),
                     "next_hour_higher": nxt_up, "measured": measured, "vs_every_session": vs, "edge": vs in ("above", "below"),
                     "text": text})
    return {"point": point, "sessions": base_n, "closed_higher": base_up, "min_sessions": int(min_sessions),
            "status": "UNCALIBRATED", "label": "RESEARCH", "information_only": True, "rows": rows}


def lean_word(reading: int) -> str:
    return "bullish" if reading > 0 else "bearish" if reading < 0 else "neutral"


def part_rate(reads: list[dict], *, symbol: str, key: str, reading: int, point: str, min_sessions: int,
              name: str = "") -> dict:
    """One part's own record: when this part leaned the same way (bullish / bearish / neutral) at this time of day,
    how often the underlying closed higher. Live and rebuilt reads count (one per session and time)."""
    sign = (reading > 0) - (reading < 0)
    symbol = trader_name(symbol) or symbol   # T-4220: the plain index name, as in base_rate
    same = [r for r in reads if r.get("point") == point and r.get("close_move_pct") is not None
            and (r.get("parts") or {}).get(key) is not None
            and ((r["parts"][key] > 0) - (r["parts"][key] < 0)) == sign]
    n, up = len(same), sum(1 for r in same if r["close_move_pct"] > 0)
    what = f"{name or key} read {lean_word(reading)} at {point}"
    if n < int(min_sessions):
        text = f"Not measured yet: {n} of the {min_sessions} sessions needed." + \
               (f" So far {symbol} closed higher on {up} of {n} when {what}." if n else "")
    else:
        text = f"When {what}, {symbol} closed higher on {up} of {n} sessions."
    return {"sessions": n, "closed_higher": up, "measured": n >= int(min_sessions), "text": text,
            "basis": sorted({r.get("basis") for r in same if r.get("basis")})}


def _median(values: list[float]) -> float | None:
    vals = sorted(values)
    if not vals:
        return None
    mid = len(vals) // 2
    return round(vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2, 2)


def class_effects(moves: list[dict], min_events: int) -> dict:
    """Per news event class: how many recorded events, the median same-day and next-day move of the stock and how often
    it rose; NOT_ENOUGH_DATA below ``min_events``."""
    by: dict[str, list[dict]] = {}
    for m in moves:
        by.setdefault(m["event_class"], []).append(m)
    out = {}
    for kind, rows in sorted(by.items()):
        same = [r["same_day"] for r in rows if r.get("same_day") is not None]
        nxt = [r["next_day"] for r in rows if r.get("next_day") is not None]
        if len(same) < int(min_events):
            out[kind] = {"status": "NOT_ENOUGH_DATA", "events": len(same), "min_events": int(min_events)}
            continue
        out[kind] = {"status": "OK", "events": len(same), "median_same_day_pct": _median(same),
                     "same_day_up": sum(1 for v in same if v > 0), "median_next_day_pct": _median(nxt),
                     "next_day_events": len(nxt), "next_day_up": sum(1 for v in nxt if v > 0)}
    return out
