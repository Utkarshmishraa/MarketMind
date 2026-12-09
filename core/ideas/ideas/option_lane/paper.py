"""17 Nov 2026: the lane's paper mode per source (watch.PAPER_MODE: ``mode: paper`` in option_lane.index_expansion /
option_lane.shock; the index breakout / breakdown watch starts there after the 16 Nov replay, where the 6 alerts that
could be priced all missed target 1: local-data/live-checks/2026-11-17-index-expansion-replay.md).

A decision of such a source that passed every check (the four checks, the quality filters, the fire-time checks) becomes
PAPER before the session list, the open-alert cap and the budgets are applied (``mark``), so it takes none of them.
record.record then writes it exactly as an alert (the OPTION idea at the quoted ask plus slippage, held to its exit plan,
its NEW_IDEA event and Desk row: the paper ledger and the lane's own walk track it) but silent (``silence``: notify
false, so no later event reaches the inbox; ``mode: paper`` in its lane facts, so ideas/ideas/paper_only.py labels the
row and alerts/facts.from_inbox makes no alert of it: no sound, notification or confirmation step). The lane log keeps
it as REFUSED with failed_check ``paper`` (``logged``: the log's state list has a CHECK, so no new state), so no ALERTED
count ever includes it; record.decided_ids names it fire.PAPER."""
from __future__ import annotations

from dataclasses import replace

from ideas.ideas import paper_only
from ideas.ideas.option_lane import watch
from ideas.ideas.option_lane.check import Verdict
from ideas.ideas.option_lane.fire import PAPER as PAPER_CHECK

PAPER = "PAPER"   # the decision's state (record.PAPER); never stored as a state


def mark(decisions: list, scfg: dict | None, ecfg: dict | None, families: frozenset = frozenset()) -> list:
    """``decisions`` [(Decision, score)] with every ALERTED one of a source in paper mode, or of a paper only family
    (ideas/family_standing.py: the owner's list and the automatic demotions, 19 Nov 2026), turned PAPER."""
    paper = watch.paper_sources((watch.SHOCK, scfg), (watch.INDEX_EXPANSION, ecfg))
    return [(replace(d, state=PAPER) if d.state == "ALERTED" and (d.trigger.source in paper or d.trigger.family in families)
             else d, s) for d, s in decisions]


def without_edge(decisions, gate) -> frozenset:
    """The families of the ALERTED ``decisions`` (Decision objects) that ``gate`` (LaneDeps.edge_gate: family, grade -> why not, or None)
    holds to paper because they have no edge yet (owner 9 Dec 2026). Pure; no gate: none."""
    return frozenset() if gate is None else frozenset(
        d.trigger.family for d in decisions if d.state == "ALERTED" and gate(d.trigger.family, d.trigger.grade))


def silence(idea, facts: dict, lines: list) -> str:
    """Make a PAPER decision's idea silent and its Desk row paper (in place); returns the row's words."""
    idea.notify = False
    idea.silent_reasons["*"] = {"reason": paper_only.LANE_SILENT}
    facts.update(mode=paper_only.LANE_MODE, words=paper_only.LANE_REASON)
    lines.insert(0, paper_only.LANE_REASON)
    return paper_only.LANE_REASON


def logged(d, refused: str):
    """The lane log's form of a PAPER decision: ``refused`` (record.REFUSED) with the paper check and its words."""
    words = paper_only.LANE_REASON
    return replace(d, state=refused, words=words,
                   verdict=Verdict(False, PAPER_CHECK, True, words, dict(d.verdict.facts) if d.verdict else {}))
