"""The environment (MM-MVP-012, owner 11 Nov 2026): NIFTY's regime STATE, kept apart from the scenario (the opportunity).

The live router's classifier (qualify.regime_of: exactly ``regime_bars`` closed NIFTY 5-minute bars, no bar closing
after the read) is read at the trigger close and at each of the ``lookback_bars`` 5-minute closes before it
(``option_lane.scenarios.regime_states``). From those labels:

* every label the same: a settled state, ``uptrend`` / ``downtrend`` / ``sideways``;
* the label changed, at most ``max_changes`` times: a TRANSITION, named by its direction (downtrend < sideways <
  uptrend): ``bullish_transition`` (e.g. downtrend -> sideways, sideways -> uptrend) or ``bearish_transition``;
* more changes than ``max_changes``, a change back to where it started, or an unknown label in the lookback:
  ``uncertain``;
* the current label unknown (too few closed bars, no bars): ``unknown``.

Every state carries its evidence (each label read and when, the classifier's current inputs), the previous state and the
reason for the change. The baseline router is not changed by this: it keeps reading the current label alone. Pure apart
from the classifier call (bars in, a state out).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ideas.ideas.option_lane import qualify

FIVE_MINUTES = timedelta(minutes=5)   # the classifier's bar (NIFTY 5-minute bars): the step between reads
RANK = {"downtrend": -1, "sideways": 0, "uptrend": 1}
UNKNOWN, UNCERTAIN = "unknown", "uncertain"


@dataclass(frozen=True)
class RegimeState:
    state: str                    # uptrend | downtrend | sideways | bullish_transition | bearish_transition | uncertain | unknown
    current: str                  # the classifier's label now (uptrend / downtrend / sideways / unknown)
    previous: str                 # the label before the latest change (= current when settled)
    change_reason: str
    evidence: dict = field(default_factory=dict)

    def facts(self) -> dict:
        return {"state": self.state, "current": self.current, "previous": self.previous,
                "change_reason": self.change_reason, "evidence": self.evidence}


def environment(five_minute: list, at: datetime, regime_bars: int, cfg: dict) -> RegimeState:
    """NIFTY's state at ``at`` (see the module docstring); ``cfg`` = Book.regime_states."""
    lookback = int(cfg["lookback_bars"])
    reads = []
    for k in range(lookback + 1):
        when = at - k * FIVE_MINUTES
        label, inputs = qualify.regime_of(five_minute, when, regime_bars)
        reads.append((when, label, inputs))
    current, inputs = reads[0][1], reads[0][2]
    labels = [label for _, label, _ in reads]
    evidence = {"labels": [{"read_at": w.isoformat(), "label": label} for w, label, _ in reads],
                "classifier_inputs": inputs, "lookback_bars": lookback}
    if current not in RANK:
        why = (inputs or {}).get("why") or "the classifier could not read NIFTY's regime"
        return RegimeState(UNKNOWN, UNKNOWN, UNKNOWN, f"NIFTY's regime is unknown: {why}", evidence)
    changes = sum(1 for a, b in zip(labels, labels[1:]) if a != b)
    if changes == 0:
        return RegimeState(current, current, current,
                           f"NIFTY {current} on each of the last {lookback + 1} 5-minute closes", evidence)
    previous = next(label for label in labels if label != current)
    oldest = labels[-1]
    evidence["changes"] = changes
    if any(label not in RANK for label in labels):
        return RegimeState(UNCERTAIN, current, previous, "an unknown read inside the lookback", evidence)
    if changes > int(cfg["max_changes"]):
        return RegimeState(UNCERTAIN, current, previous,
                           f"NIFTY's regime changed {changes} times in {lookback} 5-minute bars "
                           f"(max {int(cfg['max_changes'])})", evidence)
    move = RANK[current] - RANK[oldest]
    if move == 0:
        return RegimeState(UNCERTAIN, current, previous,
                           f"NIFTY went from {oldest} to {previous} and back to {current}", evidence)
    state = "bullish_transition" if move > 0 else "bearish_transition"
    return RegimeState(state, current, previous,
                       f"NIFTY moved from {oldest} to {current} within the last {lookback} 5-minute bars", evidence)
