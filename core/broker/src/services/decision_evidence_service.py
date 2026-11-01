from __future__ import annotations

import json
import sqlite3
import statistics
import time
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)

from src.services.market_regime import get_current_regime
from src.services.wealth_db import connect_db


_CANDLE_DIR = BROKER_DATA_DIR / "zerodha"
_MARKET_CACHE_TTL_SECONDS = 600
_market_cache: tuple[float, dict | None] = (0.0, None)


def _return_pct(candles: list[dict], sessions: int = 20) -> float | None:
    closes = [float(row["close"]) for row in candles if row.get("close") is not None]
    if len(closes) <= sessions or closes[-sessions - 1] <= 0:
        return None
    return round((closes[-1] / closes[-sessions - 1] - 1) * 100, 2)


def _load_cached_candles(symbol: str) -> list[dict]:
    path = _CANDLE_DIR / f"candles_{symbol}_day.json"
    if not path.exists():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return rows if isinstance(rows, list) else []


def _reliability_from_samples(sample_count: int) -> dict:
    count = max(0, int(sample_count or 0))
    if count >= 30:
        return {"label": "HIGH", "score": 90}
    if count >= 10:
        return {"label": "MEDIUM", "score": 65}
    return {"label": "LOW", "score": 35}


def _extract_corporate_event_counts(rows: list[tuple]) -> dict[str, int]:
    buckets = {
        "announcements": 0,
        "filings": 0,
        "earnings": 0,
        "insiderTransactions": 0,
        "bulkBlockDeals": 0,
        "regulatoryActions": 0,
        "managementCommentary": 0,
    }
    keywords = {
        "announcements": ("announcement", "board meeting", "press release"),
        "filings": ("filing", "exchange filing", "disclosure"),
        "earnings": ("earnings", "result", "quarter", "guidance"),
        "insiderTransactions": ("insider", "promoter buy", "promoter sell"),
        "bulkBlockDeals": ("bulk deal", "block deal"),
        "regulatoryActions": ("sebi", "regulatory", "penalty", "compliance"),
        "managementCommentary": ("commentary", "management said", "conference call"),
    }

    for _impact, _confidence, headline, _captured_at, payload_json in rows:
        blob = f"{str(headline or '')} {str(payload_json or '')}".lower()
        for bucket, terms in keywords.items():
            if any(term in blob for term in terms):
                buckets[bucket] += 1
    return buckets


def get_market_evidence() -> dict | None:
    global _market_cache
    cached_at, cached = _market_cache
    if time.monotonic() - cached_at < _MARKET_CACHE_TTL_SECONDS:
        return cached
    regime = get_current_regime()
    if regime.get("status") == "UNAVAILABLE" or not regime.get("regime") or regime.get("regime") == "UNAVAILABLE":
        _market_cache = (time.monotonic(), None)
        return None
    # D-005 / T-957: the Orchestrator's regime, information only; it never enters a health score.
    label = str(regime["regime"]).replace("_", " ").title()
    volatility = regime.get("volatilityCategory")
    note = "ideas service NIFTY regime (information only, not a signal)"
    if volatility:
        note += f"; volatility {str(volatility).lower()}"
    if regime.get("status") and regime.get("status") != "LIVE":
        note += f"; {regime['status']}: {regime.get('reason') or 'not live'}"
    result = {
        "score": None,
        "label": label,
        "note": note,
        "completion": 100,
        "capturedAt": regime.get("asOf") or regime.get("capturedAt"),
        "source": regime.get("source"),
        "status": regime.get("status"),
    }
    _market_cache = (time.monotonic(), result)
    return result


def get_sector_evidence(candles: list[dict], peers: list[dict]) -> dict | None:
    stock_return = _return_pct(candles)
    if stock_return is None:
        return None
    peer_returns: list[float] = []
    peer_symbols: list[str] = []
    for peer in peers:
        if str(peer.get("sector") or "").lower() == "benchmark":
            continue
        symbol = str(peer.get("symbol") or "").strip().upper()
        peer_return = _return_pct(_load_cached_candles(symbol))
        if symbol and peer_return is not None:
            peer_returns.append(peer_return)
            peer_symbols.append(symbol)
    if not peer_returns:
        return None
    median_return = round(statistics.median(peer_returns), 2)
    relative = round(stock_return - median_return, 2)
    score = round(max(0, min(100, 50 + relative * 3)))
    return {
        "score": score,
        "label": f"{relative:+.1f}% vs sector peers",
        "note": f"20-session return {stock_return:+.1f}% versus {median_return:+.1f}% peer median ({len(peer_returns)} cached peer{'s' if len(peer_returns) != 1 else ''})",
        "completion": 100 if len(peer_returns) >= 3 else 50,
        "peerCount": len(peer_returns),
        "peerSymbols": peer_symbols,
    }


def get_news_evidence(symbol: str) -> dict | None:
    """The symbol's news layer from market_events, labelled with how current those events are (T-1259: they are
    projected from AIAD news by news_events; a reader starts that projection when it is due and never waits)."""
    from src.services import news_events

    freshness = news_events.current()
    evidence = _news_evidence_from_events(symbol)
    return None if evidence is None else {**evidence, "freshness": freshness}


def _news_evidence_from_events(symbol: str) -> dict | None:
    try:
        with connect_db() as conn:
            rows = conn.execute(
                """
                SELECT impact, confidence, headline, captured_at, payload_json
                FROM market_events
                WHERE UPPER(symbol) = ? AND capture_date >= date('now', '-30 days')
                ORDER BY captured_at DESC
                LIMIT 20
                """,
                (symbol.upper(),),
            ).fetchall()
            recent_rows = conn.execute(
                """
                SELECT COUNT(1)
                FROM market_events
                WHERE UPPER(symbol) = ?
                  AND capture_date >= date('now', '-7 days')
                  AND (
                    UPPER(impact) IN ('BUY', 'SELL', 'BREAKOUT', 'BREAKDOWN', 'HIGH RISK')
                    OR confidence >= 0.6
                  )
                """,
                (symbol.upper(),),
            ).fetchone()
            corpus_count = int(conn.execute(
                """
                SELECT COUNT(1)
                FROM market_events
                WHERE capture_date >= date('now', '-30 days')
                """
            ).fetchone()[0])
    except sqlite3.Error:
        return None
    if not rows:
        if corpus_count <= 0:
            return None
        return {
            "score": 50,
            "label": "No material news in 7 days",
            "note": f"No material symbol-linked news/corporate events in the last 7 days ({corpus_count} events reviewed in the 30-day local corpus)",
            "completion": 100,
            "eventCount": 0,
            "materialEventCount7d": 0,
            "corporateEvents": {
                "announcements": 0,
                "filings": 0,
                "earnings": 0,
                "insiderTransactions": 0,
                "bulkBlockDeals": 0,
                "regulatoryActions": 0,
                "managementCommentary": 0,
            },
            "latestAt": None,
        }
    impact_values = {
        "BUY": 1.0,
        "BREAKOUT": 1.0,
        "SELL": -1.0,
        "BREAKDOWN": -1.0,
        "HIGH RISK": -1.0,
        "WATCH": 0.0,
    }
    weighted = 0.0
    total_weight = 0.0
    for impact, confidence, _headline, _captured_at, _payload_json in rows:
        weight = max(0.1, min(1.0, float(confidence or 0)))
        weighted += impact_values.get(str(impact or "").upper(), 0.0) * weight
        total_weight += weight
    normalized = weighted / total_weight if total_weight else 0.0
    score = round(max(0, min(100, 50 + normalized * 35)))
    latest = rows[0]
    material_count_7d = int((recent_rows[0] if recent_rows else 0) or 0)
    corporate_events = _extract_corporate_event_counts(rows)
    return {
        "score": score,
        "label": "Positive" if score >= 60 else "Caution" if score <= 40 else "Mixed",
        "note": (
            f"{len(rows)} symbol-tagged event{'s' if len(rows) != 1 else ''} in 30 days; "
            f"material events in last 7 days: {material_count_7d}; latest: {str(latest[2] or '')[:120]}"
        ),
        "completion": 100,
        "eventCount": len(rows),
        "materialEventCount7d": material_count_7d,
        "corporateEvents": corporate_events,
        "latestAt": latest[3],
    }


def get_historical_evidence(strategies: list[dict]) -> dict | None:
    closed_trades = sum(int((strategy.get("backtest") or {}).get("totalTrades") or 0) for strategy in strategies)
    wins = sum(int((strategy.get("backtest") or {}).get("wins") or 0) for strategy in strategies)
    if closed_trades <= 0:
        return None
    win_rate = round(wins / closed_trades * 100, 1)
    completion = 100 if closed_trades >= 30 else 70 if closed_trades >= 10 else 40
    reliability = _reliability_from_samples(closed_trades)
    return {
        "score": max(0, min(100, win_rate)),
        "label": f"{win_rate:.1f}% closed-trade win rate",
        "note": f"{wins} wins across {closed_trades} closed trades from {len(strategies)} deterministic strategies",
        "completion": completion,
        "closedTrades": closed_trades,
        "sampleSize": closed_trades,
        "wins": wins,
        "reliability": reliability,
        "isProbabilityCalibration": False,
    }


def get_ownership_evidence(fundamentals: dict | None) -> dict | None:
    f = fundamentals or {}
    insider = f.get("heldPercentInsiders")
    institutional = f.get("heldPercentInstitutions")
    if insider is None and institutional is None:
        return None
    insider_pct = round(float(insider or 0) * 100, 1)
    institutional_pct = round(float(institutional or 0) * 100, 1)
    score = 50
    if institutional_pct >= 30:
        score += 15
    if insider_pct >= 5:
        score += 10
    if insider_pct <= 1 and institutional_pct <= 5:
        score -= 15
    score = max(0, min(100, score))
    return {
        "score": score,
        "label": f"Insider {insider_pct:.1f}% · Institutional {institutional_pct:.1f}%",
        "note": "Ownership concentration from latest fundamentals snapshot.",
        "completion": 100,
        "insiderPct": insider_pct,
        "institutionalPct": institutional_pct,
    }


def get_governance_evidence(fundamentals: dict | None) -> dict | None:
    f = fundamentals or {}
    risk_fields = [
        f.get("auditRisk"),
        f.get("boardRisk"),
        f.get("compensationRisk"),
        f.get("shareHolderRightsRisk"),
        f.get("overallRisk"),
    ]
    scored = [int(value) for value in risk_fields if value is not None]
    if not scored:
        return None
    avg_risk = sum(scored) / len(scored)
    # Yahoo governance risks are 1 (best) to 10 (worst).
    score = round(max(0, min(100, 100 - avg_risk * 9.5)))
    return {
        "score": score,
        "label": f"Governance risk {avg_risk:.1f}/10",
        "note": "Derived from audit, board, compensation, rights, and overall governance risk metrics.",
        "completion": 100,
        "averageRisk": round(avg_risk, 2),
    }


def get_management_commentary_evidence(news_evidence: dict | None) -> dict | None:
    if not news_evidence:
        return None
    corporate = news_evidence.get("corporateEvents") or {}
    commentary_count = int(corporate.get("managementCommentary") or 0)
    if commentary_count <= 0:
        return {
            "score": 50,
            "label": "No management commentary in 30-day corpus",
            "note": "No earnings-call/management-commentary events were linked in local sources.",
            "completion": 100,
            "commentaryCount": 0,
        }
    score = min(85, 55 + commentary_count * 6)
    return {
        "score": score,
        "label": f"{commentary_count} management-commentary event{'s' if commentary_count != 1 else ''}",
        "note": "Management commentary signal extracted from local corporate-event/news corpus.",
        "completion": 100,
        "commentaryCount": commentary_count,
    }


def collect_decision_evidence(
    symbol: str,
    candles: list[dict],
    peers: list[dict],
    strategies: list[dict],
    fundamentals: dict | None = None,
) -> dict:
    news = get_news_evidence(symbol)
    return {
        "market": get_market_evidence(),
        "sector": get_sector_evidence(candles, peers),
        "news": news,
        "historical": get_historical_evidence(strategies),
        "ownership": get_ownership_evidence(fundamentals),
        "governance": get_governance_evidence(fundamentals),
        "management": get_management_commentary_evidence(news),
    }
