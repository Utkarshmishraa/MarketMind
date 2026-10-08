"""Trade desk Q&A (T-178): answer questions about the trades, ideas and decisions that land in MIA's Orchestrator.

AIAD pulls the evidence from MIA (read-only), compacts it, and the model answers ONLY from that evidence. Checks on
every answer: not empty, no trade instructions / advice / price predictions, and every figure in the answer must
appear in the evidence (grounding). Advisory only (R-069): MIA's decisions never depend on an answer.
"""
from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aiad.intelligence.contracts import ValidationCheck
from aiad.intelligence.grounding import ungrounded

DOMAIN = "market"
TASK_ANSWER = "answer_question"
EVIDENCE_CHARS = 9000          # keeps the prompt inside the local model's comfortable context

# Plain-language meaning of the Orchestrator's block codes (shared with docs/MONDAY_RUNBOOK.md).
GLOSSARY = {
    "OPTION_PREMIUM_UNAVAILABLE": "no fresh option price for the ATM contract",
    "OPTION_SPREAD_UNAVAILABLE": "no fresh bid and ask for the ATM contract",
    "OPTION_VOLUME_UNAVAILABLE": "no option volume reading",
    "OPTION_OI_UNAVAILABLE": "no option open-interest reading",
    "EXCESSIVE_BID_ASK_SPREAD": "the option's bid/ask spread is wider than the configured limit",
    "INSUFFICIENT_OPTION_VOLUME": "option volume below the configured minimum",
    "INSUFFICIENT_OPTION_OI": "option open interest below the configured minimum",
    "ENTRY_TRIGGER_UNAVAILABLE": "the forecast has no entry trigger level",
    "MARKET_SESSION_UNAVAILABLE": "no open market session",
    "LOW_DATA_CONFIDENCE": "data quality too low for a decision",
    "PROVIDER_DISAGREEMENT": "fewer than two independent fresh price sources agree",
    "WEAK_DIRECTION_SIGNAL": "no clear direction",
    "WEAK_REGIME_CONFIDENCE": "market structure unclear",
    "UNFAVORABLE_REGIME": "the regime does not support directional option buying",
    "OPENING_SESSION_NO_TRADE": "within the opening minutes, when entries are not allowed",
    "LAST_15_MINUTES": "less than 15 minutes to the close",
    "TOO_CLOSE_TO_MARKET_CLOSE": "less than 30 minutes to the close",
    "PAST_ENTRY_CUTOFF": "after the last entry time",
    "MAX_TRADES_PER_DAY_REACHED": "the daily trade limit is used up",
    "MAX_CONSECUTIVE_LOSSES_REACHED": "the consecutive-loss limit is reached",
    "MAX_DAILY_LOSS_REACHED": "your daily loss budget is used",
    "COOLDOWN_ACTIVE": "waiting period after a stop-loss",
    "DAILY_RISK_STATE_UNAVAILABLE": "today's trades and losses could not be read from the Trade Tracker",
    "EXPIRY_DAY_EARLY_BLOCK": "expiry day, before the allowed entry time",
    "EXPIRY_DAY_CAUTION": "expiry day caution",
    "HIGH_VOLATILITY_CAUTION": "high-volatility caution",
    "HIGHER_TIMEFRAME_UNAVAILABLE": "no higher-timeframe context",
    "HOURLY_CONTEXT_UNAVAILABLE": "no hourly context",
    "HOURLY_CONTEXT_CONFLICT": "the hourly trend points the other way",
}


class DeskContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=3, max_length=500)
    evidence: dict[str, Any]


def _short(value: Any, limit: int = 160) -> Any:
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    if isinstance(value, list):
        return [_short(v, limit) for v in value[:12]]
    if isinstance(value, dict):
        return {k: _short(v, limit) for k, v in list(value.items())[:20]}
    return value


def compact_decision(d: dict[str, Any]) -> dict[str, Any]:
    risk = d.get("risk") or {}
    blocks = risk.get("reasons") or risk.get("blocks") or []
    return {
        "decision_id": d.get("decision_id"), "time": d.get("created_at"), "instrument": d.get("instrument"),
        "decision": d.get("decision"), "mode": d.get("mode"), "direction": d.get("direction"),
        "regime": (d.get("regime") or {}).get("regime") if isinstance(d.get("regime"), dict) else d.get("regime"),
        "data_confidence": d.get("data_confidence"), "independent_live_sources": d.get("independent_live_sources"),
        "risk_status": risk.get("status") or risk.get("decision"),
        "blocks": [b for b in blocks if isinstance(b, str)][:12],
        "reasons": [r for r in (d.get("reasons") or []) if isinstance(r, str) and not r.isupper()][:4],
        "trade_setup": _short(d.get("trade_setup")) if d.get("trade_setup") else None,
    }


def compact_idea(i: dict[str, Any]) -> dict[str, Any]:
    contract = i.get("contract") or {}
    return {
        "idea_id": i.get("idea_id"), "symbol": i.get("symbol"), "kind": i.get("kind"), "segment": i.get("segment"),
        "family": i.get("family"), "horizon": i.get("horizon"), "side": i.get("side"), "status": i.get("status"),
        "opened_session": i.get("opened_session"), "entry_at": i.get("entry_at"), "entry": i.get("entry"),
        "stop": i.get("stop"), "targets": i.get("targets"), "targets_hit": i.get("targets_hit"),
        "score": i.get("score"), "notify": i.get("notify"),
        "contract": {k: contract.get(k) for k in ("tradingsymbol", "strike", "option_type", "expiry", "lot_size") if k in contract} or None,
        "reasons": _short(i.get("reasons") or [], 120),
        "events": [{"type": e.get("type"), "at": e.get("at"), "price": e.get("price")} for e in (i.get("events") or [])[-8:]],
    }


NOT_A_TRADE = ("NO_TRADE", "CONTEXT")


def gather(decisions: list[dict], ideas: list[dict], focus: dict | None, session: str | None) -> dict[str, Any]:
    """Evidence for one question, newest first, trimmed to EVIDENCE_CHARS."""
    decisions = [compact_decision(d) for d in decisions]
    # T-409 (8 Oct 2026): the NIFTY engine now records read-only CONTEXT cycles; they are neither trades nor blocks.
    traded = [d for d in decisions if d["decision"] not in NOT_A_TRADE]
    no_trade = [d for d in decisions if d["decision"] == "NO_TRADE"]
    block_counts: dict[str, int] = {}
    for d in no_trade:
        for b in d["blocks"]:
            block_counts[b] = block_counts.get(b, 0) + 1
    evidence: dict[str, Any] = {
        "session": session,
        "focus": _short(focus, 300) if focus else None,
        "ideas": [compact_idea(i) for i in ideas][:25],
        "non_no_trade_decisions": traded[:15],
        "no_trade_summary": {"count": len(no_trade), "most_common_blocks": dict(sorted(block_counts.items(), key=lambda kv: -kv[1])[:10]),
                             "latest": no_trade[:3]},
        # A list, not a dict keyed by code: codes like MARKET_SESSION_UNAVAILABLE would look like secret keys.
        "block_meanings": [{"code": k, "meaning": GLOSSARY[k]} for k in block_counts if k in GLOSSARY],
    }
    for key in ("ideas", "non_no_trade_decisions"):        # trim lists until the evidence fits
        while len(json.dumps(evidence, default=str)) > EVIDENCE_CHARS and evidence[key]:
            evidence[key].pop()
    return evidence


SYSTEM = (
    "You are the MarketMind trade desk assistant. Answer the user's question using ONLY the EVIDENCE JSON, which "
    "comes from MIA's Orchestrator (decisions, ideas, their events and risk blocks). Name the idea id or decision "
    "time you rely on. Explain block codes in plain words using block_meanings. If the evidence does not contain "
    "the answer, say exactly what is missing. MIA runs in SHADOW mode: nothing is traded. Describe what the "
    "evidence shows (an idea's side, entry, stop, targets, status and events; a decision's blocks) as facts and "
    "conditions. Never tell the user to buy, sell, enter, exit, go long or go short, never present a target or "
    "level as advice, never give advice and never predict prices. Keep it under 180 words."
)


def build_prompt(ctx: DeskContext) -> str:
    return (f"{SYSTEM}\n\nQUESTION: {ctx.question.strip()}\n\nEVIDENCE JSON:\n"
            f"{json.dumps(ctx.evidence, default=str, separators=(',', ':'))}")


def grounding_check(answer: str, ctx: DeskContext) -> tuple[ValidationCheck, list[str]]:
    loose = ungrounded([answer], ctx.evidence)
    check = ValidationCheck(name="grounded_in_evidence", passed=not loose, detail="; ".join(loose[:4]) or None)
    errors = [f"use only figures from the evidence; these are not in it: {', '.join(loose[:4])}"] if loose else []
    return check, errors
