"""T-2642 (owner mandate Part 8.1): THE provenance vocabulary of every number MarketMind shows. Exactly six plain
labels; every older label (the backtest layers REAL_OPTION / MODELLED, the outcome record's REAL_OPTION / MODELLED /
EQUITY / REPLAY / TEST, the paper ledger's LIVE / REPLAY / SIMULATED / DEMO, the envelopes' 'PAPER / SIMULATED',
'REPLAY / SIMULATED', 'TEST / HISTORICAL REPLAY', 'TEST DATA (SIMULATED)', ...) maps onto one of them here, and the
web's one helper (core/web/lib/ui-core/provenance.js) carries the same table (tests/test_t2642_provenance.py checks
the two are equal). A raw label stays the stored fact; the screen shows ``label_of(raw, context)``.

Context: the same raw word means different things in two places. REAL_OPTION / EQUITY in the backtest are real
recorded prices of past sessions (REAL HISTORICAL MARKET DATA); in an outcome record or the paper ledger they are a
live session's idea priced on paper from real quotes (LIVE-DATA PAPER OUTCOME). LIVE on a market read is REAL LIVE
MARKET DATA; on a paper ledger row it is a LIVE-DATA PAPER OUTCOME. Every other raw label means one thing anywhere.

Paper proof (T-2688's proven rule) counts LIVE-DATA PAPER OUTCOME only: MODELLED / SYNTHETIC (a modelled option
price, a backtest), HISTORICAL REPLAY and TEST FIXTURE / DEMO never count. ``record_label`` is the one rule that
labels an idea's paper result (moved here from ideas/outcome_records so the paper proof and the outcome records read
the same rule). Pure: no I/O, no service import.
"""
from __future__ import annotations

from enum import Enum


class Provenance(str, Enum):
    REAL_LIVE = "REAL LIVE MARKET DATA"
    REAL_HISTORICAL = "REAL HISTORICAL MARKET DATA"
    MODELLED = "MODELLED / SYNTHETIC"
    REPLAY = "HISTORICAL REPLAY"
    TEST = "TEST FIXTURE / DEMO"
    PAPER_OUTCOME = "LIVE-DATA PAPER OUTCOME"


LABELS = tuple(p.value for p in Provenance)
CONTEXTS = ("market", "backtest", "paper")

# raw label (upper case) -> member name, the same in every context
_ANY = {
    "MODELLED": "MODELLED", "MODELLED|5MINUTE": "MODELLED", "MODELLED|MINUTE": "MODELLED",
    "MODELLED_BACKTEST": "MODELLED", "SYNTHETIC": "MODELLED", "BACKTEST": "MODELLED",
    "REPLAY": "REPLAY", "REPLAY / SIMULATED": "REPLAY", "REPLAYED_INTO_LIVE": "REPLAY",
    "TEST / HISTORICAL REPLAY": "REPLAY", "TEST / HISTORICAL REPLAY (SIMULATED)": "REPLAY",
    "TEST DATA": "REPLAY", "TEST DATA (SIMULATED)": "REPLAY", "RESEARCH / SIMULATED": "MODELLED",
    "TEST": "TEST", "DEMO": "TEST", "MOCK": "TEST", "SIMULATED": "TEST", "FIXTURE": "TEST",
    "PAPER": "PAPER_OUTCOME", "PAPER / SIMULATED": "PAPER_OUTCOME", "PAPER_LIVE": "PAPER_OUTCOME",
    "PAPER / SIMULATED (LIVE IDEAS)": "PAPER_OUTCOME",
    "PAPER / SIMULATED OUTCOMES · YOUR OWN REVIEW": "PAPER_OUTCOME", "PAPER · NOT YOUR TRADE": "PAPER_OUTCOME",
}
# raw labels whose meaning depends on where they are stored
_BY_CONTEXT = {
    "market": {"LIVE": "REAL_LIVE", "REAL_OPTION": "REAL_LIVE", "EQUITY": "REAL_LIVE"},
    "backtest": {"REAL_OPTION": "REAL_HISTORICAL", "REAL_OPTION|MINUTE": "REAL_HISTORICAL",
                 "EQUITY": "REAL_HISTORICAL", "LIVE": "REAL_HISTORICAL"},
    "paper": {"LIVE": "PAPER_OUTCOME", "REAL_OPTION": "PAPER_OUTCOME", "EQUITY": "PAPER_OUTCOME"},
}


def table() -> dict[str, dict[str, str]]:
    """{context: {raw: plain label}} with the context-free labels in every context (the web helper's copy is checked
    against it)."""
    return {ctx: {raw: Provenance[name].value for raw, name in {**_ANY, **_BY_CONTEXT[ctx]}.items()} for ctx in CONTEXTS}


def of(raw, context: str) -> Provenance:
    """The vocabulary member of a stored label. A label already in the vocabulary is itself. Raises KeyError for an
    unknown label or context (a new label must be added here, never guessed)."""
    if context not in CONTEXTS:
        raise KeyError(f"unknown provenance context {context!r}")
    word = str(raw or "").strip().upper()
    if word in LABELS:
        return Provenance(word)
    name = _BY_CONTEXT[context].get(word) or _ANY.get(word)
    if name is None:
        raise KeyError(f"unmapped provenance label {raw!r} ({context})")
    return Provenance[name]


def label_of(raw, context: str) -> str:
    """The plain label shown on screen for a stored label."""
    return of(raw, context).value


def record_label(row: dict, paper: dict | None, quote: dict | None) -> str:
    """The stored label of one idea's paper result (ideas/outcome_records, paper_scores.type_records): REAL_OPTION /
    MODELLED / EQUITY / REPLAY / TEST. An option is REAL_OPTION when a recorded quote priced it (the paper entry fill
    ALERT_QUOTE / TAPE / LANE_ASK (= ideas.paper_ledger.QUOTED_ENTRY: shared code does not import ideas), else a bid /
    ask stored with the alert), MODELLED otherwise."""
    store = str(row.get("provenance") or "").upper()
    if store == "REPLAY":
        return "REPLAY"
    if store in ("SIMULATED", "DEMO", "TEST", "MOCK"):
        return "TEST"
    if str(row.get("kind") or "").upper() != "OPTION":
        return "EQUITY"
    basis = (paper or {}).get("entry_fill_basis")
    if basis in ("ALERT_QUOTE", "TAPE", "LANE_ASK"):
        return "REAL_OPTION"
    if basis is None and quote and (quote.get("bid") or quote.get("ask")):
        return "REAL_OPTION"
    return "MODELLED"


def counts_as_paper_proof(provenance: Provenance) -> bool:
    """True only for a LIVE-DATA PAPER OUTCOME: modelled, replayed and test numbers never prove an idea type."""
    return provenance is Provenance.PAPER_OUTCOME
