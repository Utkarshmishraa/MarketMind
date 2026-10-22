"""T-1359 (owner 22 Oct 2026: "user is not market expert"): the one shared glossary behind the Desk's '?' marks.

Plain words for the terms a card shows. Facts only: no term here says what to do (D-008, D-009). Served once, on the
Desk's existing day-policy read (GET /api/orchestrator/desk/day-policy, key ``glossary``), so no new route and no
per-card copy. The four plain_facts questions are listed with it, so the card list carries only their answers.
"""
from __future__ import annotations

from orchestrator.ideas.plain_facts import QUESTIONS

GLOSSARY = (
    {"term": "premium", "aka": ["option price", "LTP"],
     "text": "The price of one option unit. One lot costs the premium times the lot size."},
    {"term": "stop", "aka": ["SL", "stop loss", "stoploss"],
     "text": "The price at which the idea is wrong. If the option price falls to it, the plan ends at a loss."},
    {"term": "targets", "aka": ["T1", "T2", "T3"],
     "text": "The prices the plan aims for: T1 is the first, T2 the second, T3 the third."},
    {"term": "open interest", "aka": ["OI"],
     "text": "How many contracts of this option are still open in the market. More means more people trade it."},
    {"term": "spread", "aka": ["bid-ask spread", "bid", "ask"],
     "text": "The gap between the best price buyers offer (bid) and sellers ask (ask). A wide gap costs money to exit."},
    {"term": "reward:risk", "aka": ["R:R", "RR"],
     "text": "The possible gain at a target divided by the possible loss at the stop. 2 means the gain is twice the loss."},
    {"term": "expiry", "aka": ["expiry date"],
     "text": "The last day the option exists. After it the option is settled and stops trading."},
    {"term": "lot", "aka": ["lot size"],
     "text": "The fixed number of units the exchange lets you trade in one go for this contract."},
)


def glossary() -> dict:
    """The block the Desk renders once: the terms and the four card questions (id -> question)."""
    return {"terms": [dict(t, aka=list(t["aka"])) for t in GLOSSARY],
            "questions": dict(QUESTIONS),
            "label": "Plain words - not advice"}
