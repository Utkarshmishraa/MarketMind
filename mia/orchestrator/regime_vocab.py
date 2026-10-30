"""T-279 (FT-46): one dated regime vocabulary.

Inventory of the three sources that disagreed:
  1. Orchestrator live regime (orchestrator/ideas/regime.py, ``MarketRegime``): TRENDING_BULLISH, TRENDING_BEARISH,
     RANGE_BOUND, BREAKOUT*, BREAKDOWN*, HIGH/LOW_VOLATILITY, UNCERTAIN, EVENT_RISK - intraday 5m evidence.
  2. The server ``/wealth/regime/current`` (TRENDING_LOW ...): a separate server label set, not interpretable here.
  3. Backtest gate (orchestrator/ideas/backtest_gate.py, replay_lab/selection/regime.py): ``market_trend`` in
     TREND_UP | TREND_DOWN | RANGE | UNAVAILABLE as of the previous daily close, and ``config/strategies.yaml``
     eligible_regimes keyed ``<trend>|<vol>``.
The CANONICAL vocabulary is (3): it is the one the gate decides with. This module only RENAMES (maps) labels for
display and idea evidence, always with the source and its date; it never feeds the gate, so no decision changes.
A label with no clean equivalent maps to ``UNMAPPED`` (kept verbatim in ``native``), never guessed.
"""
from __future__ import annotations

from typing import Any

CANONICAL_TRENDS = ("TREND_UP", "TREND_DOWN", "RANGE", "UNAVAILABLE")
UNMAPPED = "UNMAPPED"

_ORCHESTRATOR_LIVE = {"TRENDING_BULLISH": "TREND_UP", "TRENDING_BEARISH": "TREND_DOWN", "RANGE_BOUND": "RANGE",
                      # T-1342 (c) / T-1354: regime.classify_regime gives BREAKDOWN_FORMING for trend score -2 and
                      # TRENDING_BEARISH for <= -3 (BREAKOUT_FORMING / TRENDING_BULLISH the mirror): the same direction,
                      # one point weaker. They map to that direction with qualifier FORMING (kept on the block), never
                      # to a stronger label.
                      "BREAKDOWN_FORMING": "TREND_DOWN", "BREAKOUT_FORMING": "TREND_UP",
                      # T-2282 / T-2272 (owner 30 Oct 2026): LOW_VOLATILITY is sideways. regime.classify_regime gives it
                      # only for trend score -1..1 (the RANGE_BOUND scores) when ATR% is low, so it is RANGE: both sides
                      # allowed with range-day handling (alignment NEUTRAL), never UNMAPPED. Before, 30 Oct 10:20-10:35
                      # it read UNKNOWN, the regime fell back to the previous close and the AGAINST-trend hold judged
                      # ideas on yesterday's trend. HIGH_VOLATILITY, UNCERTAIN, BREAKOUT, BREAKDOWN, EVENT_RISK stay UNMAPPED.
                      "LOW_VOLATILITY": "RANGE"}
_QUALIFIER = {"BREAKDOWN_FORMING": "FORMING", "BREAKOUT_FORMING": "FORMING"}


def to_canonical(label: str | None, source: str = "ORCHESTRATOR_LIVE", as_of: str | None = None) -> dict[str, Any]:
    """Map ``label`` from ``source`` (ORCHESTRATOR_LIVE | BACKTEST_GATE | other) into the gate vocabulary."""
    text = str(label) if label else None
    if source == "BACKTEST_GATE":
        trend = text.split("|", 1)[0] if text else None
        mapped = trend if trend in CANONICAL_TRENDS else UNMAPPED
    elif source == "ORCHESTRATOR_LIVE":
        mapped = _ORCHESTRATOR_LIVE.get(text or "", UNMAPPED)
    else:
        mapped = UNMAPPED
    if not text:
        mapped = "UNAVAILABLE"
    out = {"canonical": mapped, "native": text, "source": source, "as_of": as_of, "vocabulary": "BACKTEST_GATE"}
    if source == "ORCHESTRATOR_LIVE" and text in _QUALIFIER:
        out["qualifier"] = _QUALIFIER[text]
    return out


def no_trend_reason(block: dict[str, Any]) -> str | None:
    """T-1980: the plain reason a mapped block has no trend word (None when it has one). An UNMAPPED live label is
    named in words (e.g. LOW VOLATILITY) and says why: the vocabulary keeps it without a direction, never guessed."""
    canonical = block.get("canonical")
    if canonical in ("TREND_UP", "TREND_DOWN", "RANGE"):
        return None
    native = block.get("native")
    if not native:
        return "no regime label in the snapshot"
    words = str(native).replace("_", " ")
    return (f"the live regime is {words}: it gives no up, down or range direction, so no bias is derived from it"
            if canonical == UNMAPPED else f"the regime {words} is not available")


def evidence_regime(snapshot: dict | None, captured_at: str | None) -> dict[str, Any] | None:
    """Idea-evidence regime block: the live snapshot expressed in the canonical vocabulary, dated by its capture
    time, with the native label kept. None when there is no snapshot (never fabricated)."""
    if not snapshot:
        return None
    return {**to_canonical(snapshot.get("regime"), "ORCHESTRATOR_LIVE", captured_at),
            "confidence": snapshot.get("confidence"), "basis": "intraday 5m (live regime snapshot)"}
