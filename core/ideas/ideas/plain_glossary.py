"""T-1359 (owner 22 Oct 2026: "user is not market expert"): the four card questions, served once.

The Desk's cards carry only the answers to the four plain_facts questions; the questions themselves (and the label) are
served once on the Desk's existing day-policy read (GET /api/ideas/desk/day-policy, key ``glossary``), so no new route
and no per-card copy. T-2551 (1 Nov 2026): the term list that used to be served here is in the web app's one glossary
(core/web/lib/glossary.ts); no page read it from here any more, so it is deleted (one source).
"""
from __future__ import annotations

from ideas.ideas.plain_facts import QUESTIONS


def glossary() -> dict:
    """The block the Desk renders once: the four card questions (id -> question) and the label."""
    return {"questions": dict(QUESTIONS), "label": "Plain words - not advice"}
