"""The lane row's one-line label ("NIFTY 25100 CE · entry 182 · stop 150 · T1 230 · OI 4.2k lots · spread 0.6% · 5 s"),
moved out of record.py (T-4012) to keep it inside the lane's 400-line module size. Pure."""
from __future__ import annotations

from ideas.ideas.option_lane.check import lots


def _price(value) -> str:
    return "?" if value is None else f"{value:g}"


def label(decision: Decision) -> str:
    """'NIFTY 25100 CE · entry 182 · stop 150 · T1 230 · OI 4.2k lots · spread 0.6% · 5 s'."""
    t, c, facts = decision.trigger, decision.contract, (decision.verdict.facts if decision.verdict else {})
    name = f"{c.underlying} {c.strike:g} {c.option_type}" if c is not None else f"{t.root} {t.side}"
    parts = [decision.maturity_words, name] if decision.maturity_words else [name]
    if decision.entry is not None:
        parts += [f"entry {_price(decision.entry)}", f"stop {_price(decision.stop)}"]
        if decision.targets:
            parts.append(f"T1 {_price(decision.targets[0])}")
    elif facts.get("ask") is not None:
        parts.append(f"ask {_price(facts['ask'])}")
    if facts.get("oi_lots") is not None:
        parts.append(f"OI {lots(facts['oi_lots'])} lots")
    if facts.get("half_spread_pct") is not None:
        parts.append(f"spread {facts['half_spread_pct']:g}%")
    cost = ((decision.audit or {}).get("execution") or {}).get("est_cost_words")
    if cost and decision.entry is not None:
        parts.append(cost)
    parts.append(f"{decision.delay_s:.0f} s")
    return " · ".join(parts)
