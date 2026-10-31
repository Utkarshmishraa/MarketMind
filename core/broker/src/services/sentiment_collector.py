"""
Sentiment Collector — Phase 4.

Performs rule-based VADER sentiment analysis on news headlines already
stored in the local DB (market_events table) so no external API key is needed.
Optionally accepts a direct text list for testing.

VADER is a lexicon-based analyser that works well for financial short-text
without requiring GPU or network access.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.services.wealth_db import connect_db, ensure_wealth_schema

_vader_available = False
try:
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer as _VADER
    _analyzer = _VADER()
    _vader_available = True
except ImportError:
    _analyzer = None  # type: ignore[assignment]


def _label(compound: float) -> str:
    if compound >= 0.05:
        return "positive"
    if compound <= -0.05:
        return "negative"
    return "neutral"


def _score_text(text: str) -> tuple[float, str]:
    if not _vader_available or not _analyzer:
        return 0.0, "neutral"
    scores   = _analyzer.polarity_scores(str(text))
    compound = float(scores["compound"])
    return compound, _label(compound)


def _summary(sentiments: list[dict]) -> dict:
    compounds = [s["sentiment_compound"] for s in sentiments]
    avg_compound = sum(compounds) / len(compounds) if compounds else 0.0
    pos_count = sum(1 for s in sentiments if s["sentiment_label"] == "positive")
    neg_count = sum(1 for s in sentiments if s["sentiment_label"] == "negative")
    return {"count": len(sentiments), "positiveCount": pos_count, "negativeCount": neg_count,
            "neutralCount": len(sentiments) - pos_count - neg_count, "avgCompound": round(avg_compound, 4),
            "overallLabel": _label(avg_compound)}


def score_recent_headlines(hours: int = 24) -> list[dict]:
    """Score the market_event headlines of the last `hours` hours with VADER and store each one not stored before
    (same headline and capture time) in sentiment_events. Returns every scored headline of the window.

    T-1259: news_events calls this after each projection of the AI app's stories, so the sentiment feed follows them;
    the stored rows are never duplicated however often it runs."""
    ensure_wealth_schema()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with connect_db() as conn:
        rows = conn.execute(
            """
            SELECT headline, source, captured_at
            FROM market_events
            WHERE captured_at >= ?
            ORDER BY captured_at DESC
            LIMIT 200
            """,
            (cutoff,),
        ).fetchall()
        now_iso = datetime.now(timezone.utc).isoformat()
        sentiments = []
        for headline, source, captured_at in rows:
            compound, label = _score_text(str(headline))
            sentiments.append({
                "captured_at":        captured_at or now_iso,
                "source":             str(source or ""),
                "headline":           str(headline or "")[:400],
                "sentiment_compound": compound,
                "sentiment_label":    label,
                "url":                "",
            })
        conn.executemany(
            """
            INSERT INTO sentiment_events
                (captured_at, source, headline, sentiment_compound, sentiment_label, url)
            SELECT :captured_at, :source, :headline, :sentiment_compound, :sentiment_label, :url
            WHERE NOT EXISTS (SELECT 1 FROM sentiment_events WHERE captured_at = :captured_at AND headline = :headline)
            """,
            sentiments,
        )
        conn.commit()
    return sentiments


def analyse_recent_headlines(hours: int = 24) -> dict:
    """
    Score market_event headlines from the last `hours` hours using VADER.

    Persists newly scored events to sentiment_events and returns an aggregate market sentiment summary, labelled with
    how current the news-derived events are.
    """
    from src.services import news_events

    freshness = news_events.current()   # T-1259: market_events are projected from AIAD news; never waits
    sentiments = score_recent_headlines(hours=hours)
    out = {**_summary(sentiments), "freshness": freshness}
    if sentiments:
        out["analysedAt"] = datetime.now(timezone.utc).isoformat()
    return out


def get_latest_sentiment(limit: int = 20) -> dict:
    """The most recently scored sentiment events, labelled with how current the news-derived events are (T-1259: the
    read starts a projection of the AI app's stories when one is due and never waits for it)."""
    from src.services import news_events

    freshness = news_events.current()
    ensure_wealth_schema()
    with connect_db() as conn:
        rows = conn.execute(
            """
            SELECT captured_at, source, headline, sentiment_compound, sentiment_label
            FROM sentiment_events
            ORDER BY captured_at DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    items = [
        {"capturedAt": r[0], "source": r[1], "headline": r[2],
         "compound": r[3], "label": r[4]}
        for r in rows
    ]
    return {"items": items, "freshness": freshness}
