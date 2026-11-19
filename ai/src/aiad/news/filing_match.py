"""T-4067: one card for one filing that both exchanges publish.

A company that is listed on NSE and BSE sends its announcement to both, so the two feeds carry it twice. A BSE item and
an NSE item are ONE filing when they are about the same company (the one resolver, aiad.news.entities), on the same
day (IST) and say the same thing: the share of the shorter one's words that the other also has is at least
SIMILAR_SHARE (never fewer than MIN_COMMON words in common). The first one seen is the story; the other joins it as a
second source ("NSE corporate announcements" and "BSE" both named, aiad.news.store.upsert). Two filings of one exchange
on one day (two "Updates") stay two cards: a story takes ONE report per exchange.

Only a short list of normalised words of the filing's own subject line is kept for the match (never shown, never the
text: filing_match table, pruned with its story). Intimation and Outcome of a board meeting share two of three words
and stay two filings (SIMILAR_SHARE 0.8). The match rate is counted per run (``filing_twins`` in the run's summary) so
a real measure can tune the rule.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")
SIMILAR_SHARE = 0.8
MIN_COMMON = 2
MAX_WORDS = 40
_STOP = frozenset("""a an and are as at be by for from has have in is it its of on or that the this to under was were
with pursuant read regulation regulations sebi lodr listing obligations disclosure requirements schedule iii please find
enclosed attached herewith kindly dear sir madam company ltd limited exchange""".split())
# "intimation" and "outcome" stay out of the list on purpose: they tell a board meeting's notice from its result
TABLE = """
    CREATE TABLE IF NOT EXISTS news_filing_match (dedup_key TEXT NOT NULL, exchange TEXT NOT NULL, symbol TEXT NOT NULL,
        day TEXT NOT NULL, words TEXT NOT NULL, PRIMARY KEY (dedup_key, exchange));
    CREATE INDEX IF NOT EXISTS news_filing_match_by_day ON news_filing_match (symbol, day);
"""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE)


def words(text: str) -> list[str]:
    """The filing's subject words: lower case, letters and digits, plurals folded, filler words dropped, once each."""
    out: dict[str, None] = {}
    for w in re.findall(r"[a-z0-9]+", str(text or "").lower()):
        w = w[:-1] if len(w) > 4 and w.endswith("s") else w
        if len(w) > 1 and w not in _STOP:
            out[w] = None
    return list(out)[:MAX_WORDS]


def day_of(published_iso: str | None) -> str | None:
    """The IST calendar day of a story's time (the day the two exchanges' copies must share), None when undated."""
    try:
        moment = datetime.fromisoformat(str(published_iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(IST).date().isoformat()


def info_for(raw: dict) -> dict | None:
    """What the store needs to find a filing's twin, from a collected report (aiad.news.official): its exchange, the
    company (the one resolver's symbol), the day and the subject words; None for anything that cannot be matched."""
    from aiad.news import official

    exchange, day = official.exchange_of(raw.get("sourceId")), day_of(raw.get("publishedAt"))
    symbol = (raw.get("tickers") or [None])[0]
    if not exchange or not symbol or not day or not raw.get("matchWords"):
        return None
    return {"exchange": exchange, "symbol": str(symbol), "day": day, "words": list(raw["matchWords"])}


def similar(a: list[str], b: list[str]) -> bool:
    common = len(set(a) & set(b))
    small = min(len(a), len(b))
    return bool(small) and common >= MIN_COMMON and common / small >= SIMILAR_SHARE


def find(conn: sqlite3.Connection, info: dict) -> str | None:
    """The dedup key of the story already holding this filing from the OTHER exchange, else None: same company, same
    day, similar words, and no report of this filing's own exchange yet."""
    rows = conn.execute(
        "SELECT dedup_key, words FROM news_filing_match WHERE symbol = ? AND day = ? AND exchange != ? AND dedup_key NOT IN "
        "(SELECT dedup_key FROM news_filing_match WHERE exchange = ?) ORDER BY dedup_key",
        (info["symbol"], info["day"], info["exchange"], info["exchange"])).fetchall()
    return next((key for key, held in rows if similar(info["words"], held.split())), None)


def record(conn: sqlite3.Connection, key: str, info: dict) -> None:
    conn.execute("INSERT OR IGNORE INTO news_filing_match VALUES (?, ?, ?, ?, ?)",
                 (key, info["exchange"], info["symbol"], info["day"], " ".join(info["words"])))


def prune(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM news_filing_match WHERE dedup_key NOT IN (SELECT dedup_key FROM news_items)")
