from collections import Counter
from datetime import datetime, timezone
from hashlib import sha1
import math
import re

from src.dto.news_consolidated_dto import ConsolidatedNewsCardDTO, StockDeepDiveDTO
from src.services.ai_orchestrator import AIOrchestrator
from src.services.market_feed import list_news, refresh_cache


def _num(value, default: float) -> float:
    """Numeric field from a stored story; missing, null, malformed or non-finite values use the default
    (one story with ``confidence: null`` used to fail the whole consolidated feed)."""
    try:
        number = float(value) if value is not None else float(default)
    except (TypeError, ValueError):
        return float(default)
    return number if math.isfinite(number) else float(default)  # "NaN"/"Infinity" would break JSON


def _signal_to_sentiment(signal: str) -> str:
    s = str(signal or "HOLD").upper()
    if s == "BUY":
        return "positive"
    if s == "SELL":
        return "negative"
    return "neutral"


def _sentiment_to_signal(sentiment: str) -> str:
    s = str(sentiment or "neutral").lower()
    if s == "positive":
        return "BUY"
    if s == "negative":
        return "SELL"
    return "WATCH"


def _topic_tokens(text: str) -> tuple[str, ...]:
    stop = {
        "the",
        "and",
        "for",
        "with",
        "from",
        "today",
        "news",
        "market",
        "markets",
        "stock",
        "stocks",
        "shares",
        "share",
        "india",
        "global",
        "limited",
        "ltd",
        "company",
        "companies",
        "update",
        "analysis",
        "report",
    }
    words = re.findall(r"[a-z0-9]+", str(text or "").lower())
    filtered = [word for word in words if len(word) >= 4 and word not in stop]
    return tuple(sorted(dict.fromkeys(filtered))[:6])


def _story_cluster_key(item: dict) -> str:
    tickers = [str(t).upper() for t in (item.get("tickers") or []) if str(t).strip()]
    primary_ticker = tickers[0] if tickers else "UNMAPPED"
    topic = _topic_tokens(item.get("title", ""))
    topic_key = " ".join(topic) if topic else "topicless"
    return f"{primary_ticker}|{topic_key}"


def _card_id(cluster_key: str, representative: dict) -> str:
    seed = f"{cluster_key}|{representative.get('title', '')}|{representative.get('publishedAt', '')}"
    digest = sha1(seed.encode('utf-8')).hexdigest()[:12]
    return f"consolidated-{digest}"


def _card_signature(card: dict) -> tuple[str, ...]:
    title_tokens = set(_topic_tokens(card.get("title", "")))
    detail = card.get("detail", {}) or {}
    drivers = set(_topic_tokens(" ".join(detail.get("keyDrivers", []) or [])))
    risks = set(_topic_tokens(" ".join(detail.get("riskFlags", []) or [])))
    ticker = str(detail.get("ticker", "UNMAPPED") or "UNMAPPED").upper()
    return tuple(sorted(title_tokens.union(drivers).union(risks).union({ticker})))


def _valid_tickers(values: list[str]) -> list[str]:
    return [
        str(t).strip().upper()
        for t in (values or [])
        if str(t).strip() and str(t).strip().upper() != "UNMAPPED"
    ]


def _has_clear_primary_ticker(ticker_counts: Counter) -> bool:
    if not ticker_counts:
        return False
    if len(ticker_counts) == 1:
        return True
    _ticker, top_hits = ticker_counts.most_common(1)[0]
    total_hits = sum(ticker_counts.values())
    # Skip broad market or basket stories that mention several unrelated stocks
    # once each; those don't support a meaningful single-stock card/deep-dive.
    return top_hits >= 2 or (top_hits / max(1, total_hits)) >= 0.6


def _merge_similar_cards(cards: list[dict]) -> list[dict]:
    merged: list[dict] = []
    for card in cards:
        card_signature = set(_card_signature(card))
        matched = False
        for existing in merged:
            existing_signature = set(_card_signature(existing))
            if not card_signature or not existing_signature:
                continue
            overlap = len(card_signature.intersection(existing_signature))
            union = len(card_signature.union(existing_signature))
            similarity = overlap / max(1, union)
            if similarity >= 0.35:
                existing_sources = int(existing.get("sourceCount", 0))
                incoming_sources = int(card.get("sourceCount", 0))
                existing["sourceCount"] = existing_sources + incoming_sources
                existing["confidence"] = round(max(_num(existing.get("confidence"), 0), _num(card.get("confidence"), 0)), 2)

                # Keep primary summary as the representative card's text;
                # accumulate structured parts for frontend evidence table
                existing_parts = existing.get("summaryParts") or [existing.get("summary", "")]
                incoming_parts = card.get("summaryParts") or [card.get("summary", "")]
                merged_parts = list(dict.fromkeys(existing_parts + incoming_parts))  # dedup, order preserved
                existing["summaryParts"] = merged_parts
                # Keep primary summary unchanged (first part = representative story)

                existing_detail = existing.get("detail", {}) or {}
                incoming_detail = card.get("detail", {}) or {}
                existing_drivers = list(dict.fromkeys((existing_detail.get("keyDrivers", []) or []) + (incoming_detail.get("keyDrivers", []) or [])))
                existing_risks = list(dict.fromkeys((existing_detail.get("riskFlags", []) or []) + (incoming_detail.get("riskFlags", []) or [])))
                existing_detail["keyDrivers"] = existing_drivers[:5]
                existing_detail["riskFlags"] = existing_risks[:5]
                if incoming_detail.get("ticker") and existing_detail.get("ticker") in {"", "UNMAPPED"}:
                    existing_detail["ticker"] = incoming_detail.get("ticker")
                existing["detail"] = existing_detail
                matched = True
                break
        if not matched:
            merged.append(card)
    return merged


class NewsConsolidationService:
    @staticmethod
    def consolidated_cards(
        region: str,
        large_only: bool,
        include_us_macro: bool,
        min_sources: int,
        ai_model: str,
    ) -> list[dict]:
        payload = list_news(
            region=region,
            large_only=large_only,
            include_us_macro=include_us_macro,
            min_sources=max(1, min_sources),
            offset=0,
            limit=200,
            force=False,
        )
        items = payload.get("items", [])

        by_cluster = {}
        for item in items:
            by_cluster.setdefault(_story_cluster_key(item), []).append(item)

        cards = []
        for cluster_key, stories in by_cluster.items():
            stories = sorted(stories, key=lambda x: _num(x.get("rankScore"), 0), reverse=True)
            rep = stories[0]

            source_set = set()
            factors = []
            tickers = []
            for story in stories:
                source_set.update(story.get("verification", {}).get("sources", []))
                factors.extend(story.get("macroFactors", []))
                tickers.extend(_valid_tickers(story.get("tickers", [])))

            factor_counts = Counter(factors)
            key_drivers = [name for name, _ in factor_counts.most_common(3)]
            risk_flags = [f for f in key_drivers if any(k in f for k in ["risk", "shock", "aversion", "swing", "sell"])][:3]

            ticker_counts = Counter(tickers)
            if not _has_clear_primary_ticker(ticker_counts):
                continue
            primary_ticker = ticker_counts.most_common(1)[0][0]

            headline = str(rep.get("title", "")).replace(";", ",").strip()
            headline = (headline[:120] + "...") if len(headline) > 120 else headline
            summary = (
                f"{len(stories)} related stories consolidated for {primary_ticker}"
                f"{f' ({headline})' if headline else ''}; "
                f"{len(source_set)} independent source checks; top view: {rep.get('whyThisCall', 'No summary available.')}"
            )
            card_payload = {
                "id": f"consolidated-{primary_ticker.lower()}",
                "moduleTag": "news",
                "title": rep.get("title", f"{primary_ticker} consolidated intelligence"),
                "summary": summary,
                "confidence": _num(rep.get("confidence"), 0.5),
                "sourceCount": len(source_set),
                "timestamp": rep.get("publishedAt") or datetime.now(timezone.utc).isoformat(),
                "detail": {
                    "ticker": primary_ticker,
                    "sentiment": _signal_to_sentiment(rep.get("signal", "WATCH")),
                    "keyDrivers": key_drivers,
                    "riskFlags": risk_flags,
                },
            }

            card = AIOrchestrator.handle("news_consolidate", card_payload)
            card["id"] = _card_id(cluster_key, rep)
            # Seed summaryParts with the initial single summary for this card
            if not card.get("summaryParts"):
                card["summaryParts"] = [card.get("summary", "")]
            cards.append(ConsolidatedNewsCardDTO(**card).model_dump())

        cards = _merge_similar_cards(cards)
        cards.sort(key=lambda c: (_num(c.get("confidence"), 0), int(c.get("sourceCount", 0))), reverse=True)
        return cards

    @staticmethod
    def stock_deep_dive(ticker: str, ai_model: str) -> dict:
        state = refresh_cache(False)
        ticker = str(ticker or "").upper()

        stories = [item for item in state.get("items", []) if ticker in _valid_tickers(item.get("tickers", []))]
        if not stories:
            raise ValueError("Ticker not found in current live cache")

        stories = sorted(stories, key=lambda x: _num(x.get("rankScore"), 0), reverse=True)
        top = stories[:8]
        story_count = len(top)

        signals = Counter([str(s.get("signal", "WATCH")).upper() for s in top])
        dominant_signal = signals.most_common(1)[0][0] if signals else "WATCH"
        sentiment = _signal_to_sentiment(dominant_signal)

        confidence = round(sum(_num(s.get("confidence"), 0.5) for s in top) / max(1, len(top)), 2)
        factors = Counter([f for s in top for f in s.get("macroFactors", [])])
        key_drivers = [name for name, _ in factors.most_common(5)]

        risk_flags = []
        for factor in key_drivers[:5]:
            if any(k in factor for k in ["risk", "shock", "aversion", "swing"]):
                risk_flags.append(factor)
        if dominant_signal == "SELL":
            risk_flags.append("Dominant SELL signal across clustered stories")
        if story_count <= 1:
            risk_flags.append("Low news volume: only 1 verified stock-linked story in the current window")
        risk_flags = list(dict.fromkeys(risk_flags))

        correlated = [s.get("title", "") for s in top if s.get("title")][:6]
        stance = _sentiment_to_signal(sentiment)
        if story_count <= 1:
            coverage_note = "Coverage is thin, so this is an early read rather than a high-conviction call."
        elif confidence < 0.65:
            coverage_note = "Story signals are mixed, so conviction stays moderate."
        else:
            coverage_note = "Multiple verified stories point in a consistent direction."
        thesis = (
            f"{ticker}: {stance} on current stock-linked news flow. "
            f"Reviewed {story_count} verified {'story' if story_count == 1 else 'stories'}; "
            f"average confidence is {round(confidence * 100)}%. {coverage_note}"
        )

        deep_payload = {
            "ticker": ticker,
            "thesis": thesis,
            "sentiment": sentiment,
            "confidence": confidence,
            "storyCount": story_count,
            "keyDrivers": key_drivers,
            "riskFlags": risk_flags,
            "correlatedHeadlines": correlated,
            "technicalSummary": "Technical view is heuristic and event-driven in Phase 3; no execution signals are emitted.",
            "generatedAt": datetime.now(timezone.utc).isoformat(),
        }

        deep = AIOrchestrator.handle("news_deep_dive", deep_payload)
        return StockDeepDiveDTO(**deep).model_dump()
