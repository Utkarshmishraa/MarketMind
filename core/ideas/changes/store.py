"""The what-changed feed's store (T-3755 slice 2): the items the feed said, one row each, and the grades that build each
class's record. Plain tables in the ideas trading database, made once at startup (``ensure``, never by a GET), reached
only through ``Repository.connect()`` (WAL + busy_timeout). Information only: nothing here is read by a gate.

market_changes   one row per item (id is a hash of subject, class, level and the minute, so a repeated pass cannot say
                 the same item twice); ``payload`` is the whole item as the feed served it.
change_grades    one row per graded item (grading.grade_item's counts): the record of a class is built from these.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from ideas.changes import grading

TABLES = (
    """CREATE TABLE IF NOT EXISTS market_changes (
        id TEXT PRIMARY KEY,
        at TEXT NOT NULL,
        session TEXT NOT NULL,
        tier TEXT NOT NULL,
        class TEXT NOT NULL,
        subject_key TEXT NOT NULL,
        level TEXT NOT NULL,
        direction INTEGER NOT NULL,
        score REAL NOT NULL,
        payload TEXT NOT NULL,
        recorded_at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS idx_market_changes_at ON market_changes(at)",
    "CREATE INDEX IF NOT EXISTS idx_market_changes_session ON market_changes(session, tier)",
    """CREATE TABLE IF NOT EXISTS change_grades (
        item_id TEXT PRIMARY KEY,
        class TEXT NOT NULL,
        followed INTEGER NOT NULL,
        base_followed INTEGER NOT NULL,
        base_n INTEGER NOT NULL,
        graded_at TEXT NOT NULL)""",
)


class ChangeStore:
    def __init__(self, repo):
        self.repo = repo

    def ensure(self) -> None:
        with self.repo.connect() as c:
            for statement in TABLES:
                c.execute(statement)

    def add(self, items: list[dict], session: str, recorded_at: datetime) -> int:
        """Store the items; one already stored (same id) is left as it was. Returns how many were new."""
        if not items:
            return 0
        added = 0
        with self.repo.connect() as c:
            for item in items:
                cur = c.execute(
                    "INSERT OR IGNORE INTO market_changes (id, at, session, tier, class, subject_key, level, direction, score,"
                    " payload, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (item["id"], item["at"], session, item["tier"], item["class"], _subject_key(item), str(item["level"]),
                     int(item["direction"]), float(item["score"]), json.dumps(item, sort_keys=True, allow_nan=False),
                     recorded_at.isoformat()))
                added += cur.rowcount or 0
        return added

    def items(self, *, session: str | None = None, since: str | None = None, tier: str | None = None,
              limit: int = 50) -> list[dict]:
        """The stored items, newest first. ``since`` = an ISO time: items at or after it."""
        where, args = [], []
        if session:
            where.append("session = ?")
            args.append(session)
        if since:
            where.append("at >= ?")
            args.append(since)
        if tier:
            where.append("tier = ?")
            args.append(tier)
        sql = "SELECT payload FROM market_changes" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY at DESC, id LIMIT ?"
        with self.repo.connect() as c:
            rows = c.execute(sql, (*args, int(limit))).fetchall()
        return [json.loads(r[0]) for r in rows]

    def latest_session(self) -> str | None:
        with self.repo.connect() as c:
            row = c.execute("SELECT session FROM market_changes ORDER BY at DESC LIMIT 1").fetchone()
        return row[0] if row else None

    def add_grade(self, item_id: str, class_key: str, grade: dict, graded_at: datetime) -> None:
        with self.repo.connect() as c:
            c.execute("INSERT OR REPLACE INTO change_grades (item_id, class, followed, base_followed, base_n, graded_at)"
                      " VALUES (?,?,?,?,?,?)", (item_id, class_key, int(bool(grade["followed"])),
                                                int(grade["base_followed"]), int(grade["base_n"]), graded_at.isoformat()))

    def ungraded(self, session: str) -> list[dict]:
        """The session's items that point a way (up or down) and have no grade yet, oldest first."""
        with self.repo.connect() as c:
            rows = c.execute("SELECT payload FROM market_changes WHERE session = ? AND direction != 0 AND id NOT IN"
                             " (SELECT item_id FROM change_grades) ORDER BY at, id", (session,)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def record(self, class_key: str, cfg: dict) -> dict:
        """The class's record from its graded items (grading.record): n, followed, base, lift, label."""
        with self.repo.connect() as c:
            rows = c.execute("SELECT followed, base_followed, base_n FROM change_grades WHERE class = ?", (class_key,)).fetchall()
        return grading.record(class_key, [{"followed": bool(r[0]), "base_followed": r[1], "base_n": r[2]} for r in rows], cfg)

    def prune(self, now: datetime, keep_days: int) -> int:
        """Delete items older than ``keep_days``; their grades stay (a class's record outlives its lines). Returns the
        items deleted."""
        cutoff = (now - timedelta(days=int(keep_days))).isoformat()
        with self.repo.connect() as c:
            return c.execute("DELETE FROM market_changes WHERE at < ?", (cutoff,)).rowcount or 0


def _subject_key(item: dict) -> str:
    s = item["subject"]
    return str(s.get("position_id") or s.get("symbol") or s.get("root") or s.get("name"))
