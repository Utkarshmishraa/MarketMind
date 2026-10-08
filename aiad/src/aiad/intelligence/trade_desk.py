"""Trade desk Q&A (T-178): answer questions about the trades, ideas and decisions that land in MIA's Orchestrator.

AIAD pulls the evidence from MIA (read-only), compacts it, and the model answers ONLY from that evidence. Checks on
every answer: not empty, no trade instructions / advice / price predictions, and every figure in the answer must
appear in the evidence (grounding); a figure stated as a stop must be a stop level. Advisory only (R-069): MIA's
decisions never depend on an answer.

Review 8 Oct 2026 (docs/reviews/2026-10/mia-aiad-data-review-2026-10-08.md):
- S3: whole-session totals (every idea and decision of the session) plus a labelled, representative sample.
- S4: initial vs current stop, STOP_TRAILED's new_stop (its price is only the bar close), return_pct, realised legs and
  the price basis (option premium vs stock price).
- S5: replay data says REPLAY in the evidence and the prompt makes the answer say so.
- S6: the user's own trades (compact, read-only, advisory) instead of the false "nothing is traded".
"""
from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aiad.intelligence.contracts import ValidationCheck
from aiad.intelligence.grounding import TRIVIAL_INTEGERS, _matches, figures_in, ungrounded

DOMAIN = "market"
TASK_ANSWER = "answer_question"
EVIDENCE_CHARS = 9500          # SYSTEM + question + evidence must stay under the 12000-char prompt cap (runner.py)

# Plain-language meaning of the Orchestrator's block codes (shared with docs/MONDAY_RUNBOOK.md).
GLOSSARY = {
    "OPTION_PREMIUM_UNAVAILABLE": "no fresh option price for the ATM contract",
    "OPTION_SPREAD_UNAVAILABLE": "no fresh bid and ask for the ATM contract",
    "OPTION_VOLUME_UNAVAILABLE": "no option volume reading",
    "OPTION_OI_UNAVAILABLE": "no option open-interest reading",
    "OPTION_STOP_UNAVAILABLE": "no stop level could be derived for the option contract",
    "OPTION_TARGET_UNAVAILABLE": "no target level could be derived for the option contract",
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


# S4: what an event's price means. STOP_TRAILED's price is the bar close that moved the stop; the new stop is
# detail.new_stop (206/206 live events differed), so it is sent as new_stop and the close as bar_close.
PRICE_MEANING = {"NEW_IDEA": "entry level", "IDEA": "entry level", "ACTIVATED": "entry level",
                 "WATCHLIST": "price when watch-listed", "APPROACHING": "price near the entry",
                 "TARGET_HIT": "target level reached", "STOP_HIT": "exit at the stop (bar close for an invalidation)",
                 "TRAILING_STOP_HIT": "exit at the trailed stop", "TIME_EXIT": "bar close at the time exit",
                 "EXPIRY_EXIT": "bar close at the expiry exit", "CONVERTED": "flash stop level",
                 "IDEA_CANCELLED": "price when cancelled", "IDEA_EXPIRED": "price when expired"}
REPLAY_LABEL = "REPLAY (historical test data, not live)"
LIVE_LABEL = "LIVE (MIA shadow mode: MarketMind does not trade its ideas)"


def price_basis(i: dict[str, Any]) -> str:
    return ("option premium (Rs per unit), not the underlying price" if str(i.get("kind") or "").upper() == "OPTION"
            else "stock price (Rs)")


def initial_stop(i: dict[str, Any]) -> Any:
    """The stop in force at entry: MIA's read-time annotation, else exit_state, else the first trail's previous stop,
    else (never trailed) the current stop."""
    if i.get("initial_stop") is not None:
        return i["initial_stop"]
    state = i.get("exit_state") if isinstance(i.get("exit_state"), dict) else {}
    if state.get("initial_stop") is not None:
        return state["initial_stop"]
    for e in i.get("events") or []:
        detail = e.get("detail") if isinstance(e, dict) and isinstance(e.get("detail"), dict) else {}
        if e.get("type") == "STOP_TRAILED" and detail.get("previous_stop") is not None:
            return detail["previous_stop"]
    return i.get("stop")


def compact_event(e: dict[str, Any]) -> dict[str, Any]:
    kind = str(e.get("type") or "")
    detail = e.get("detail") if isinstance(e.get("detail"), dict) else {}
    out: dict[str, Any] = {"type": kind, "at": e.get("at")}
    if kind == "STOP_TRAILED":
        out.update(new_stop=detail.get("new_stop"), previous_stop=detail.get("previous_stop"), bar_close=e.get("price"))
    else:
        out.update(price=e.get("price"),
                   price_is=PRICE_MEANING.get("TARGET_HIT" if kind.startswith("TARGET_") else kind, "price at the event"))
        if detail.get("new_stop") is not None:
            out["new_stop"] = detail["new_stop"]
    for key in ("return_pct", "flash_leg_return_pct", "reason"):
        if detail.get(key) is not None:
            out[key] = _short(detail[key], 60)
    return out


def is_replay(i: dict[str, Any]) -> bool:
    return str(i.get("mode") or "").upper() in ("TEST", "REPLAY") or i.get("provenance") == "REPLAYED_INTO_LIVE"


def compact_idea(i: dict[str, Any]) -> dict[str, Any]:
    contract = i.get("contract") or {}
    first, now = initial_stop(i), i.get("stop")
    out = {
        "idea_id": i.get("idea_id"), "symbol": i.get("symbol"), "kind": i.get("kind"), "family": i.get("family"),
        "horizon": i.get("horizon"), "side": i.get("side"), "status": i.get("status"), "entry_at": i.get("entry_at"),
        "price_basis": price_basis(i), "entry": i.get("entry"), "initial_stop": first, "current_stop": now,
        "stop_trailed": first is not None and now is not None and first != now,
        "targets": i.get("targets"), "targets_hit": i.get("targets_hit"), "score": i.get("score"),
        "contract": {k: contract.get(k) for k in ("tradingsymbol", "strike", "option_type", "expiry", "lot_size")
                     if k in contract} or None,
        "realised_legs": [{k: leg.get(k) for k in ("horizon", "entry", "exit", "return_pct")}
                          for leg in (i.get("realised_legs") or [])[:4] if isinstance(leg, dict)],
        "reasons": _short((i.get("reasons") or [])[:3], 100),
        "events": [compact_event(e) for e in (i.get("events") or [])[-6:] if isinstance(e, dict)],
    }
    if is_replay(i):
        out["data_mode"] = REPLAY_LABEL
    return out


NOT_A_TRADE = ("NO_TRADE", "CONTEXT")


def _counts(values: list[Any], top: int | None = None) -> dict[str, int]:
    counts: dict[str, int] = {}
    for v in values:
        key = str(v) if v not in (None, "") else "UNKNOWN"
        counts[key] = counts.get(key, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    return dict(ranked[:top] if top else ranked)


def block_histogram(decisions: list[dict[str, Any]], only: tuple[str, ...] | None = None,
                    top: int = 12) -> dict[str, int]:
    """Block codes counted over every given (compacted) decision, optionally only of some decision kinds."""
    return _counts([b for d in decisions if only is None or d.get("decision") in only for b in d.get("blocks") or []],
                   top)


def _sample_ideas(ideas: list[dict[str, Any]], focus_id: Any) -> list[dict[str, Any]]:
    """Representative order (S3): the focus idea, then alternately the latest and the morning's earliest, so trimming
    from the end keeps both ends of the session. Each item says why it was chosen."""
    order: list[tuple[str, dict]] = []
    seen: set[Any] = set()

    def add(tag: str, idea: dict) -> None:
        key = idea.get("idea_id") or id(idea)
        if key not in seen:
            seen.add(key)
            order.append((tag, idea))

    for idea in ideas:
        if focus_id is not None and idea.get("idea_id") == focus_id:
            add("focus", idea)
    oldest_first = sorted(ideas, key=lambda x: str(x.get("entry_at") or ""))
    for latest, morning in zip(reversed(oldest_first), oldest_first):
        add("latest", latest)
        add("morning", morning)
    return [{"sampled_as": tag, **compact_idea(idea)} for tag, idea in order]


HOW_TO_READ = ("session_totals counts EVERY idea and decision MIA returned for this session (the *_complete flags "
               "say whether the read reached the start of the session). Lists named *_sample hold only a few items: "
               "sampled_as says why each was chosen (latest, morning, focus). Never count a sample as the day's "
               "total. personal_trades is the user's own trades: read-only and advisory.")


def _focus_id(focus: dict | None) -> Any:
    if not isinstance(focus, dict):
        return None
    for key in ("idea", "idea_review"):
        item = focus.get(key)
        if isinstance(item, dict):
            inner = item.get("idea") if isinstance(item.get("idea"), dict) else {}
            return item.get("idea_id") or inner.get("idea_id")
    return None


def gather(decisions: list[dict], ideas: list[dict], focus: dict | None, session: str | None, *,
           mode: str = "live", decisions_complete: bool = True, ideas_complete: bool = True,
           personal: dict | None = None) -> dict[str, Any]:
    """Evidence for one question: whole-session totals, a representative sample and (live) the user's own trades,
    trimmed to EVIDENCE_CHARS. Totals are computed before any trimming, so trimming never changes them."""
    replay = mode == "replay"
    decisions = [compact_decision(d) for d in decisions]
    # T-409 (8 Oct 2026): the NIFTY engine now records read-only CONTEXT cycles; they are neither trades nor blocks.
    traded = [d for d in decisions if d["decision"] not in NOT_A_TRADE]
    no_trade = [d for d in decisions if d["decision"] == "NO_TRADE"]
    context = [d for d in decisions if d["decision"] == "CONTEXT"]
    times = sorted(str(d["time"]) for d in decisions if d.get("time"))
    entries = sorted(str(i.get("entry_at")) for i in ideas if i.get("entry_at"))
    all_blocks = block_histogram(decisions)
    if replay or personal is None:
        personal = {"available": False, "reason": "not included in replay mode" if replay else "not read"}
    else:
        personal = json.loads(json.dumps(personal, default=str))      # trimmed below; never the caller's object
    evidence: dict[str, Any] = {
        "session": session,
        "data_mode": REPLAY_LABEL if replay else LIVE_LABEL,
        "how_to_read": HOW_TO_READ,
        "session_totals": {
            "ideas_total": len(ideas), "ideas_complete": ideas_complete,
            "ideas_by_status": _counts([i.get("status") for i in ideas]),
            "ideas_by_family": _counts([i.get("family") for i in ideas], 8),
            "ideas_by_kind": _counts([i.get("kind") for i in ideas]),
            "ideas_with_trailed_stop": sum(1 for i in ideas if initial_stop(i) not in (None, i.get("stop"))),
            "ideas_with_a_target_hit": sum(1 for i in ideas if (i.get("targets_hit") or 0) > 0),
            "first_idea_at": entries[0] if entries else None, "last_idea_at": entries[-1] if entries else None,
            "decisions_total": len(decisions), "decisions_complete": decisions_complete,
            "decisions_by_decision": _counts([d["decision"] for d in decisions]),
            "blocks_over_all_decisions": all_blocks,
            "first_decision_at": times[0] if times else None, "last_decision_at": times[-1] if times else None,
        },
        "focus": _short(focus, 300) if focus else None,
        "ideas_sample": _sample_ideas(ideas, _focus_id(focus)),
        "entry_decisions_sample": traded[:8],
        "no_trade_summary": {"count": len(no_trade), "latest": no_trade[:2]},
        "context_summary": {"count": len(context), "latest": context[:1]},
        "personal_trades": personal,
        # A list, not a dict keyed by code: codes like MARKET_SESSION_UNAVAILABLE would look like secret keys.
        "block_meanings": [{"code": k, "meaning": GLOSSARY[k]} for k in all_blocks if k in GLOSSARY],
    }

    def size() -> int:
        return len(json.dumps(evidence, default=str))

    def listed(key: str) -> list:
        value = personal.get(key)
        return value if isinstance(value, list) else []

    # (list, minimum kept) in the order they give way; the totals never shrink
    plan = [(evidence["ideas_sample"], 3), (evidence["entry_decisions_sample"], 2),
            (evidence["no_trade_summary"]["latest"], 1), (listed("closed_legs_latest"), 0),
            (evidence["context_summary"]["latest"], 0), (evidence["ideas_sample"], 1),
            (evidence["entry_decisions_sample"], 0), (evidence["block_meanings"], 0), (listed("open_legs"), 1),
            (evidence["ideas_sample"], 0), (evidence["no_trade_summary"]["latest"], 0), (listed("open_legs"), 0)]
    for items, keep in plan:
        while size() > EVIDENCE_CHARS - 220 and len(items) > keep:     # 220: room for sample_sizes
            items.pop()
    evidence["sample_sizes"] = {
        "ideas_shown": len(evidence["ideas_sample"]), "ideas_total": len(ideas),
        "entry_decisions_shown": len(evidence["entry_decisions_sample"]), "entry_decisions_total": len(traded),
        "truncated": len(evidence["ideas_sample"]) < len(ideas) or len(evidence["entry_decisions_sample"]) < len(traded)}
    return evidence


SYSTEM = (
    "You are the MarketMind trade desk assistant. Answer the user's question using ONLY the EVIDENCE JSON: MIA's "
    "Orchestrator decisions and ideas (with events and risk blocks) and, when present, the user's own trades. Read "
    "how_to_read first: whole-session counts are in session_totals; *_sample lists are only a sample, so take counts "
    "from session_totals and say so when you describe sampled items. If data_mode says REPLAY, say that the answer is "
    "about historical test data, not live. Name the idea id or decision time you rely on. Explain block codes in "
    "plain words using block_meanings. An idea's risk is entry versus initial_stop; current_stop is the stop after "
    "trailing; in a STOP_TRAILED event the stop is new_stop (bar_close is only the candle close). price_basis says "
    "whether levels are option premiums or stock prices. MarketMind never places orders and does not trade MIA's "
    "ideas; personal_trades holds the user's own trades (read-only), and its budget, limits and rules_broken are "
    "advisory, never gates. If the evidence does not contain the answer, say exactly what is missing. Describe what "
    "the evidence shows as facts and conditions. Never tell the user to buy, sell, enter, exit, go long or go short, "
    "never present a target or level as advice, never give advice and never predict prices. Keep it under 180 words."
)


def build_prompt(ctx: DeskContext) -> str:
    return (f"{SYSTEM}\n\nQUESTION: {ctx.question.strip()}\n\nEVIDENCE JSON:\n"
            f"{json.dumps(ctx.evidence, default=str, separators=(',', ':'))}")


_STOP_WORD = re.compile(r"\bstop(?:[- ]loss)?s?\b", re.IGNORECASE)


def stop_levels(evidence: Any) -> list[float]:
    """Every number the evidence states as a stop: values under keys naming a stop (initial_stop, current_stop,
    new_stop, previous_stop, ...) and the price of stop-exit events. Never bar_close."""
    found: list[float] = []

    def walk(v: Any, key: str = "") -> None:
        if isinstance(v, dict):
            kind = str(v.get("type") or "")
            stop_exit = "STOP" in kind and kind != "STOP_TRAILED"
            for k, item in v.items():
                walk(item, str(k))
                if stop_exit and k == "price" and isinstance(item, (int, float)) and not isinstance(item, bool):
                    found.append(float(item))
        elif isinstance(v, list):
            for item in v:
                walk(item, key)
        elif isinstance(v, (int, float)) and not isinstance(v, bool) and "stop" in key.lower():
            found.append(float(v))

    walk(evidence)
    return found


def misattributed_stops(answer: str, evidence: Any) -> list[str]:
    """S4: the first figure stated right after the word "stop" must be a stop in the evidence. Catches "the stop was
    trailed to 18.9" when 18.9 is only the bar close of the STOP_TRAILED event (new_stop 16.5)."""
    stops = stop_levels(evidence)
    bad: list[str] = []
    for m in _STOP_WORD.finditer(answer):
        window = re.split(r"[;\n]|\.(?!\d)", answer[m.end(): m.end() + 40], maxsplit=1)[0]
        figs = [f for f in figures_in(window)
                if not f.percent and not (f.decimals == 0 and abs(f.value) in TRIVIAL_INTEGERS)]
        if figs and not _matches(figs[0], stops):
            bad.append(figs[0].raw)
    return list(dict.fromkeys(bad))


def grounding_check(answer: str, ctx: DeskContext) -> tuple[ValidationCheck, list[str]]:
    loose = ungrounded([answer], ctx.evidence)
    wrong_stop = [f for f in misattributed_stops(answer, ctx.evidence) if f not in loose]
    detail = "; ".join(loose[:4] + [f"{f} (not a stop level)" for f in wrong_stop[:3]]) or None
    check = ValidationCheck(name="grounded_in_evidence", passed=not loose and not wrong_stop, detail=detail)
    errors = [f"use only figures from the evidence; these are not in it: {', '.join(loose[:4])}"] if loose else []
    if wrong_stop:
        errors.append("these figures are stated as a stop but are not a stop level in the evidence: "
                      f"{', '.join(wrong_stop[:3])}; an idea's stops are initial_stop, current_stop and an event's "
                      "new_stop (bar_close is the candle close, not a stop)")
    return check, errors
