"""T-1067 (owner 19 Oct 2026: "it's a trading platform, not a news platform, but it should use news as evidence"): what
the AI news store keeps past its window.

The window is the store's existing setting, AIAD_NEWS_RETENTION_DAYS (default 90 days, contracts.RETENTION_DAYS_DEFAULT):
a story not seen for that long is pruned, except a company event, which stays as evidence for the company it names:

  RESULTS            a named company's results (quarterly / annual results, earnings, profit, revenue, guidance)
  CORPORATE_ACTION   a named company's corporate action (dividend, bonus issue, stock split, buyback, rights issue,
                     merger, demerger, acquisition, record date, board meeting, delisting, open offer, QIP)

Deterministic words only (no model), and only for a story tagged with at least one company symbol; a market-wide
story is never kept past the window. Every prune is counted, never silent: the rows before and after, how many were
removed and how many old company events were kept are returned and stored in news_retention_runs.
"""
from __future__ import annotations

import re
from typing import Any

RESULTS = "RESULTS"
CORPORATE_ACTION = "CORPORATE_ACTION"
_RESULTS = re.compile(
    r"\b(?:q[1-4](?:\s*fy\s*\d{2,4})?|quarterly|quarter|results?|earnings|net\s+profit|profit|revenue|ebitda|"
    r"guidance)\b", re.IGNORECASE)
_ACTIONS = re.compile(
    r"\b(?:dividends?|bonus\s+(?:issue|shares?)|(?:stock|share)\s+split|split\s+of\s+shares|buy-?backs?|"
    r"rights\s+issue|mergers?|amalgamation|demerger|acquisitions?|acquires?|record\s+date|board\s+meeting|"
    r"delist(?:ing|ed)?|open\s+offer|preferential\s+(?:issue|allotment)|qip)\b", re.IGNORECASE)


def company_event(story: dict[str, Any]) -> str | None:
    """RESULTS / CORPORATE_ACTION for a story about a named company, else None. Actions win over results words."""
    if not [s for s in story.get("symbols") or [] if str(s).strip()]:
        return None
    text = f"{story.get('title') or ''} {story.get('summary') or ''}"
    if _ACTIONS.search(text):
        return CORPORATE_ACTION
    if _RESULTS.search(text):
        return RESULTS
    return None
