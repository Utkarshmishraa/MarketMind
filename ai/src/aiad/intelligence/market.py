"""Market plugin (AI-063 architecture): explain a MIA decision from its own evidence.

The host (MIA) already decided; this plugin explains what its deterministic engines produced. It
computes data quality and derived figures in code, asks a local model for a strictly structured
explanation, and validates the answer before anything is returned: schema, evidence references,
numeric grounding, forbidden content, decision-token consistency and honesty about data quality.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from aiad.intelligence.contracts import ValidationCheck
from aiad.intelligence.grounding import ungrounded
from aiad.intelligence.safety import forbidden_content

DOMAIN = "market"
TASK_EXPLAIN = "explain_decision"
CATEGORY_EXPLAIN = "market-explain-decision"
DEFAULT_FRESHNESS_SECONDS = 120.0
NIFTY_KIND = "NIFTY_MARKET_CONTEXT"   # MIA's ideas/nifty_context.py KIND
DECISION_TOKENS = ("ALERT_CE", "ALERT_PE", "ARMED_CE", "ARMED_PE", "WATCH_CE", "WATCH_PE", "NO_TRADE")
_TOKEN_RE = re.compile(r"\b(" + "|".join(DECISION_TOKENS) + r")\b")
# Words that honestly describe each data-quality problem. The answer must use one that matches
# the level computed in code; a vaguely related word elsewhere does not count.
_QUALITY_WORDS: dict[str, tuple[str, ...]] = {
    "NON_LIVE": ("simulated", "historical", "replay", "not live", "non-live", "not real-time", "test data"),
    "STALE": ("stale", "old", "delayed", "outdated", "not fresh", "not recent"),
    "CONFLICT": ("conflict", "disagree", "mismatch", "inconsistent"),
    "DEGRADED": ("degraded", "insufficient", "invalid", "fewer than two", "single source", "one source",
                 "not independent", "unverified", "partial"),
    "UNKNOWN": ("unknown", "no observations", "no data", "unavailable", "missing"),
}
_SEVERITY = ["LIVE_FRESH", "DEGRADED", "STALE", "CONFLICT", "NON_LIVE", "UNKNOWN"]


class Observation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    source: str
    instrument: str | None = None
    observed_at: datetime | None = None
    price: float | None = None
    mode: str | None = None
    status: str | None = None
    upstream_source: str | None = None


class ProviderResult(BaseModel):
    """One provider's outcome for this decision, as MIA reports it."""
    model_config = ConfigDict(extra="ignore")
    source: str
    status: str | None = None
    latency_ms: float | None = None
    error: str | None = None


class DecisionContext(BaseModel):
    """What the explain task reads: a recorded decision as MIA's history returns it, or MIA's NIFTY market context
    in the same shape (nifty_context_input, kind NIFTY_MARKET_CONTEXT). A market context has no decision and none is
    made up; a decision record must have one. Unknown extra fields are tolerated."""
    model_config = ConfigDict(extra="ignore")
    kind: str | None = None
    instrument: str = "NIFTY"
    decision: str | None = None
    mode: str | None = None
    data_confidence: str | None = None
    data_conflict: bool = False
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    independent_live_sources: list[str] = Field(default_factory=list)
    created_at: datetime | None = None
    provider_results: list[ProviderResult] = Field(default_factory=list)
    observations: list[Observation] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    setup: dict[str, Any] | None = None
    risk: dict[str, Any] | None = None
    regime: dict[str, Any] | None = None
    direction: dict[str, Any] | None = None
    levels: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _a_decision_has_a_decision(self) -> "DecisionContext":
        if self.decision is None and self.kind != NIFTY_KIND:
            raise ValueError("decision is required")
        return self


class NiftyContext(BaseModel):
    """MIA's GET /api/ideas/nifty-context (T-2144). Before the first recorded context it answers
    {available: false, reason}; fields with no source read "not available". Unknown extra fields are tolerated."""
    model_config = ConfigDict(extra="ignore")
    kind: Literal["NIFTY_MARKET_CONTEXT"]
    available: bool = True
    reason: str | None = None
    as_of: datetime | None = None
    summary: dict[str, Any] | None = None
    levels: dict[str, Any] | None = None
    source: dict[str, Any] | None = None
    notes: list[str] = Field(default_factory=list)
    stale: bool = False
    market_closed: bool = False
    closed_label: str | None = None


def nifty_context_input(raw: dict[str, Any]) -> dict[str, Any]:
    """MIA's NIFTY context as the explain task's input. Only what MIA sent is passed on; a field it marks not
    available stays "not available" and nothing is filled in. Data quality is judged from MIA's own labels:
    stale, market closed, and the live sources it reports (a single source reads as degraded)."""
    ctx = NiftyContext.model_validate(raw)
    summary = ctx.summary or {}
    keys = [str(k) for k in (ctx.source or {}).get("keys", []) if isinstance(k, str)]
    when = ctx.as_of.isoformat() if ctx.as_of else None
    if not ctx.available or when is None:
        return {"kind": NIFTY_KIND, "instrument": "NIFTY", "reasons": [f"The ideas service has no NIFTY context: {ctx.reason or 'not available'}"]}
    bars = "LAST_SESSION" if ctx.market_closed else "LIVE"
    close = summary.get("close")
    return {
        "kind": NIFTY_KIND, "instrument": "NIFTY", "mode": bars, "created_at": when, "independent_live_sources": keys,
        "provider_results": [{"source": k, "status": "STALE" if ctx.stale else "VALID"} for k in keys],
        "observations": [{"source": (ctx.source or {}).get("label") or "ideas service NIFTY context", "instrument": "NIFTY",
                          "observed_at": when, "price": close, "mode": bars, "status": "VALID"}]
        if isinstance(close, (int, float)) and not isinstance(close, bool) else [],
        "reasons": [t for t in (summary.get("text"), ctx.closed_label, *ctx.notes[:6]) if isinstance(t, str) and t],
        "regime": {k: v for k, v in {"regime": summary.get("regime"),
                                     "confidence": summary.get("regime_confidence")}.items() if v is not None},
        "direction": {"bias": summary.get("bias"), **(summary.get("not_available") or {})},
        "levels": ctx.levels,
    }


MAX_DRIVERS = 6


class Driver(BaseModel):
    model_config = ConfigDict(extra="forbid")
    statement: str = Field(min_length=1, max_length=300)
    evidence: list[str] = Field(min_length=1, max_length=4)


class ExplainOutput(BaseModel):
    """Strict output. There is deliberately no field for an action, price target, stop or size."""
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=1, max_length=600)
    drivers: list[Driver] = Field(min_length=1, max_length=MAX_DRIVERS)
    contradictions: list[str] = Field(default_factory=list, max_length=5)
    risk_flags: list[str] = Field(default_factory=list, max_length=5)
    missing_information: list[str] = Field(default_factory=list, max_length=5)
    uncertainty: str = Field(default="", max_length=300)


# ---- deterministic preparation -----------------------------------------------------------------

def compact(value: Any, max_str: int = 240, max_list: int = 8, depth: int = 0) -> Any:
    """Shrink a payload to fit a small context window without changing any kept value."""
    if isinstance(value, dict):
        if depth >= 4:
            return {}
        return {k: compact(v, max_str, max_list, depth + 1) for k, v in list(value.items())[:30]}
    if isinstance(value, list):
        return [compact(v, max_str, max_list, depth + 1) for v in value[:max_list]]
    if isinstance(value, str):
        return value if len(value) <= max_str else value[:max_str] + "..."
    return value


def _aware(when: datetime | None) -> datetime | None:
    if when is None:
        return None
    return when if when.tzinfo is not None else None  # naive timestamps are ambiguous: not used


def data_quality(ctx: DecisionContext, now: datetime, freshness: float) -> dict[str, Any]:
    """Judge the data in code. A model can neither upgrade nor hide this."""
    reasons: list[str] = []
    levels: set[str] = set()
    ages: list[float] = []
    if not ctx.observations and not ctx.provider_results:
        return {"level": "UNKNOWN", "reasons": ["no observations were supplied"], "max_age_seconds": None}
    decided = _aware(ctx.created_at)
    if decided is not None:
        age = (now - decided).total_seconds()
        ages.append(age)
        if age > freshness:
            levels.add("STALE")
            reasons.append(f"the decision is {int(age)} seconds old (limit {int(freshness)})")
    for p in ctx.provider_results:
        status = (p.status or "UNKNOWN").upper()
        if status != "VALID":
            levels.add("STALE" if status in {"STALE", "DELAYED"} else "DEGRADED")
            reasons.append(f"provider {p.source} status is {status}")
    for i, o in enumerate(ctx.observations):
        if (o.mode or "UNKNOWN").upper() != "LIVE":
            levels.add("NON_LIVE")
            reasons.append(f"observations[{i}] mode is {(o.mode or 'UNKNOWN').upper()}, not LIVE")
        if (o.status or "UNKNOWN").upper() != "VALID":
            levels.add("DEGRADED")
            reasons.append(f"observations[{i}] status is {(o.status or 'UNKNOWN').upper()}")
        seen = _aware(o.observed_at)
        if seen is None:
            levels.add("DEGRADED")
            reasons.append(f"observations[{i}] has no usable timestamp")
        else:
            age = (now - seen).total_seconds()
            ages.append(age)
            if age > freshness:
                levels.add("STALE")
                reasons.append(f"observations[{i}] is {int(age)} seconds old (limit {int(freshness)})")
    if ctx.data_conflict:
        levels.add("CONFLICT")
        reasons.append("the host reported a price conflict between providers")
    if len(ctx.independent_live_sources) < 2:
        levels.add("DEGRADED")
        reasons.append("fewer than two independent live sources")
    level = next((lv for lv in reversed(_SEVERITY) if lv in levels), "LIVE_FRESH")
    return {"level": level, "reasons": reasons, "max_age_seconds": int(max(ages)) if ages else None}


def _derived(ctx: DecisionContext, now: datetime) -> dict[str, Any]:
    out: dict[str, Any] = {}
    priced = [o for o in ctx.observations if o.price is not None]
    if priced:
        latest = max(priced, key=lambda o: _aware(o.observed_at) or datetime.min.replace(tzinfo=UTC))
        last = float(latest.price or 0.0)
        out["latest_price"] = round(last, 2)
        if len(priced) >= 2:
            prices = [float(o.price or 0.0) for o in priced]
            spread = max(prices) - min(prices)
            out["price_spread_points"] = round(spread, 2)
            if last:
                out["price_spread_pct"] = round(spread / last * 100, 3)
        levels = {}
        for key in ("watch_level", "entry_trigger", "invalidation"):
            raw = (ctx.setup or {}).get(key)
            if isinstance(raw, (int, float)) and not isinstance(raw, bool) and last:
                points = round(float(raw) - last, 2)
                levels[key] = {"points_from_price": points, "pct_from_price": round(points / last * 100, 3)}
        if levels:
            out["distance_to_levels"] = levels
    return out


def build_evidence(
    ctx: DecisionContext, now: datetime, freshness: float = DEFAULT_FRESHNESS_SECONDS
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (evidence the model sees and is grounded against, data quality computed in code)."""
    quality = data_quality(ctx, now, freshness)
    observations = []
    for o in ctx.observations[:6]:
        item = o.model_dump(mode="json", exclude_none=True)
        seen = _aware(o.observed_at)
        if seen is not None:
            item["age_seconds"] = int((now - seen).total_seconds())
        observations.append(item)
    evidence: dict[str, Any] = {
        "instrument": ctx.instrument,
        "decision": ctx.decision,
        "mode": ctx.mode,
        "data_confidence": ctx.data_confidence,
        "data_conflict": ctx.data_conflict,
        "independent_live_sources": ctx.independent_live_sources[:6],
        "provider_results": [p.model_dump(mode="json", exclude_none=True) for p in ctx.provider_results[:6]],
        "observations": observations,
        "conflicts": compact(ctx.conflicts, max_list=4),
        "reasons": [compact(r) for r in ctx.reasons[:12]],
        "setup": _neutral_side(compact(ctx.setup)),
        "risk": compact(ctx.risk),
        "regime": compact(ctx.regime),
        "direction": compact(ctx.direction),
        "levels": compact(ctx.levels),
        "data_quality": quality,
        "derived": _derived(ctx, now),
    }
    return {k: v for k, v in evidence.items() if v not in (None, [], {})}, quality


# T-2177 (live 22-28 Oct, MIA's ai_validations): 17 of 27 failed explanations were withheld by the output guard
# because the model repeated the evidence's own setup.side "BUY" ("the setup is an option BUY ..."): every option-buy
# idea carries it, so three bounded attempts kept failing. The side is shown in words the guard accepts; the guard
# itself is unchanged. Segment-generic: an option is held or written, any other kind is long-side or bearish-side.
_SIDE_WORDS = {("OPTION", "BUY"): "long (option held, premium paid)",
               ("OPTION", "SELL"): "written (option sold to open, premium received)",
               ("", "BUY"): "long-side", ("", "SELL"): "bearish-side"}


_OPTION_SYMBOL = re.compile(r"\d(?:CE|PE)$")


def _is_option(item: dict[str, Any]) -> bool:
    """An option position, read from its kind, its option type (CE / PE) or its contract's tradingsymbol."""
    contract = item.get("contract") if isinstance(item.get("contract"), dict) else {}
    symbol = str(contract.get("tradingsymbol") or item.get("tradingsymbol") or "").upper()
    return (str(item.get("kind") or "").upper() == "OPTION"
            or str(item.get("option_type") or contract.get("option_type") or "").upper() in ("CE", "PE")
            or bool(_OPTION_SYMBOL.search(symbol)))


def _neutral_side(setup: Any) -> Any:
    """One item (a setup, an idea, a trade) with its BUY / SELL side shown in words; any other side is unchanged."""
    if not isinstance(setup, dict) or not isinstance(setup.get("side"), str):
        return setup
    side = setup["side"].strip().upper()
    word = _SIDE_WORDS.get(("OPTION" if _is_option(setup) else "", side))
    return {**setup, "side": word} if word else setup


def neutral_sides(value: Any) -> Any:
    """T-2179: the same side words for every item of a nested evidence payload (the Desk's ideas, decisions' trade
    setups, the row in focus, the user's own trades). Live 22-29 Oct: Desk answers were withheld for repeating an
    idea's side "BUY". Returns a copy; the caller's object is never changed."""
    if isinstance(value, dict):
        return _neutral_side({k: neutral_sides(v) for k, v in value.items()})
    if isinstance(value, list):
        return [neutral_sides(v) for v in value]
    return value


def word_rule(side_field: str | None = None) -> str:
    """The one prompt line that keeps the model clear of the output guard's instruction words (T-2177, T-2179).
    T-2227: a text with no side field (a news summary) gets the same rule without the side clause."""
    side = f": describe a side with the words in {side_field}, and" if side_field else "; for market activity"
    return (f"Do not use the words buy, sell or short{side} say buyers, sellers, buying or selling pressure"
            + (" for market activity." if side_field else "."))


# T-2177: the old fixed example "setup.state" was copied by the model when the setup had no state (6 of 27 failures
# "these evidence paths do not exist"); the examples are now paths that exist in this evidence.
_EXAMPLE_PATHS = ("setup.state", "setup.kind", "reasons[0]", "observations[0].price", "risk.status", "decision")


def _example_paths(evidence: dict[str, Any]) -> list[str]:
    return [p for p in _EXAMPLE_PATHS if resolve(evidence, p)][:2] or ["decision"]


def build_prompt(evidence: dict[str, Any]) -> str:
    shown = json.dumps(evidence, separators=(",", ":"), default=str)
    examples = " or ".join(_example_paths(evidence))
    return (
        "You explain a market decision, or the NIFTY market context when there is no decision field, using "
        "structured evidence produced by deterministic software. "
        "The software already decided; you only describe what its evidence shows. A value that reads "
        "\"not available\" has no source: say so plainly and never fill it in.\n\n"
        f"Evidence (JSON). Cite fields by their path, for example {examples}:\n{shown}\n\n"
        "Reply with ONE JSON object only, in this shape:\n"
        '{"summary": "<2-3 sentences>", "drivers": [{"statement": "<one fact>", "evidence": ["<path>"]}], '
        '"contradictions": ["<text>"], "risk_flags": ["<text>"], "missing_information": ["<text>"], '
        '"uncertainty": "<one sentence>"}\n\n'
        "Rules:\n"
        "- Use only facts and numbers that appear in the evidence. Never compute or invent a number.\n"
        f"- Give 1 to {MAX_DRIVERS} drivers. Every driver must cite at least one evidence path that exists in the "
        "evidence above; never cite a path that is not there.\n"
        f"- {word_rule('setup.side')}\n"
        "- Explain why the software issued this decision using only the reasons, setup, risk, regime, "
        "direction and levels fields; those are the software's own basis.\n"
        "- data_quality was judged separately, now, by the analysis service. It says how old or reliable "
        "the evidence is. Do not say the software's decision was caused by data_quality unless the "
        "decision's own reasons say so.\n"
        "- Do not give advice, instructions to trade, or predictions about price.\n"
        "- If data_quality.level is not LIVE_FRESH, say so plainly in the summary.\n"
        "- Put anything missing or in conflict under missing_information or contradictions; do not guess.\n"
    )


# ---- validation ----------------------------------------------------------------------------------

_PATH = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)|\[(\d+)\]")


def resolve(evidence: Any, path: str) -> bool:
    """True if a dotted/indexed path such as 'observations[0].price' exists in the evidence."""
    node: Any = evidence
    for part in path.replace("]", "]|").replace(".", "|").split("|"):
        if not part:
            continue
        for m in _PATH.finditer(part):
            name, idx = m.group(1), m.group(2)
            if name is not None:
                if not isinstance(node, dict) or name not in node:
                    return False
                node = node[name]
            elif not isinstance(node, list) or int(idx) >= len(node):
                return False
            else:
                node = node[int(idx)]
    return True


@dataclass
class Outcome:
    output: dict[str, Any] | None
    checks: list[ValidationCheck]
    errors: list[str]


def _texts(out: ExplainOutput) -> list[str]:
    return [out.summary, out.uncertainty, *out.contradictions, *out.risk_flags,
            *out.missing_information, *(d.statement for d in out.drivers)]


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def validate(text: str, evidence: dict[str, Any], quality: dict[str, Any]) -> Outcome:
    checks: list[ValidationCheck] = []
    body = text.strip()
    if body.startswith("```"):
        body = body.split("\n", 1)[1] if "\n" in body else body
        body = body.rsplit("```", 1)[0].strip()
    try:
        data = json.loads(body)
        out = ExplainOutput.model_validate(data)
    except (ValueError, ValidationError) as exc:
        detail = "output is not valid JSON" if isinstance(exc, json.JSONDecodeError) else _first_error(exc)
        checks.append(ValidationCheck(name="schema", passed=False, detail=detail))
        return Outcome(None, checks, [detail])
    checks.append(ValidationCheck(name="schema", passed=True))
    errors: list[str] = []

    missing = [p for d in out.drivers for p in d.evidence if not resolve(evidence, p)]
    checks.append(ValidationCheck(name="evidence_refs_exist", passed=not missing,
                                  detail=("unknown evidence path(s): " + ", ".join(missing[:5])) if missing else None))
    if missing:
        errors.append("these evidence paths do not exist: " + ", ".join(missing[:5]))

    texts = _texts(out)
    invented = ungrounded(texts, evidence)
    checks.append(ValidationCheck(name="numeric_grounding", passed=not invented,
                                  detail=("figures not in the evidence: " + ", ".join(invented[:6])) if invented else None))
    if invented:
        errors.append("these numbers are not in the evidence, remove or replace them: " + ", ".join(invented[:6]))

    bad = [h for t in texts for h in forbidden_content(t)]
    checks.append(ValidationCheck(name="no_instructions_or_predictions", passed=not bad,
                                  detail=("; ".join(bad[:4])) if bad else None))
    if bad:
        errors.append("remove trade instructions, advice and predictions: " + "; ".join(bad[:4]))

    allowed_tokens = {evidence.get("decision", "")} | {
        m.group(1) for s in _strings({k: v for k, v in evidence.items() if k != "data_quality"})
        for m in _TOKEN_RE.finditer(s)
    }
    stray = sorted({m.group(1) for t in texts for m in _TOKEN_RE.finditer(t)} - allowed_tokens)
    checks.append(ValidationCheck(name="decision_token_consistent", passed=not stray,
                                  detail=("mentions tokens not in the evidence: " + ", ".join(stray)) if stray else None))
    if stray:
        errors.append("these decision tokens are not in the evidence: " + ", ".join(stray))

    level = quality.get("level")
    if level != "LIVE_FRESH":
        said = (out.summary + " " + out.uncertainty).lower()
        ok = any(w in said for w in _QUALITY_WORDS.get(str(level), ()))
        checks.append(ValidationCheck(name="acknowledges_data_quality", passed=ok,
                                      detail=None if ok else f"data quality is {level} but the summary does not say so"))
        if not ok:
            errors.append(f"data_quality.level is {level}; say so plainly in the summary")
    return Outcome(out.model_dump(mode="json") if not errors else None, checks, errors)


def _first_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        loc = ".".join(str(p) for p in first["loc"]) or "output"
        return f"invalid field {loc}: {first['msg']}"
    return str(exc)


def evidence_refs(output: dict[str, Any]) -> list[str]:
    seen: dict[str, None] = {}
    for d in output.get("drivers", []):
        for p in d.get("evidence", []):
            seen.setdefault(p, None)
    return list(seen)
