"""T-3515 (owner 14 Nov 2026): the stored capture coverage record shared by its one writer (the collector,
collector.capture_pool.RawCapture) and its readers (research reports that used option quotes, e.g.
backtest.tools.friction_table). Standard library only.

The record ``<collector data root>/capture/coverage-<day>.json`` (schema ``mm.capture_coverage.v2``) counts, per session,
the intended, planned, subscribed and seen F&O contracts by exchange / underlying / expiry / strike band with the last
time each group was seen, and lists the contracts subscribed and seen by canonical ``EXCHANGE:SYMBOL`` id. It is a
count of what was captured, never a claim that the market was captured completely.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, List, Mapping, Optional


def coverage_path(root: Path, day: str) -> Path:
    """The one stored coverage record of a session day (``root``: the collector's data root)."""
    return Path(root) / "capture" / f"coverage-{day}.json"


def read_coverage(root: Path, day: str) -> Optional[dict]:
    """A stored coverage record (read-only); None when that day has none or it is unreadable."""
    try:
        body = json.loads(coverage_path(root, day).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def _names(rows: Iterable[str]) -> set:
    return {str(x).strip().upper().split(":")[-1] for x in rows if str(x).strip()}


def used_coverage_line(records: Mapping[str, Optional[dict]], used: Mapping[str, Iterable[str]]) -> str:
    """The one line a research report that used option quotes states about those contracts' capture. ``records``:
    session day -> its stored coverage record or None; ``used``: session day -> the contracts used (canonical ids or
    bare tradingsymbols). Counts only; a session without a record is named as unknown."""
    contracts = subscribed = seen = unknown_n = 0
    unknown: List[str] = []
    sessions = 0
    for day in sorted(used):
        names = _names(used[day])
        if not names:
            continue
        sessions += 1
        contracts += len(names)
        lists = (records.get(day) or {}).get("contracts")
        if not isinstance(lists, dict):
            unknown.append(day)
            unknown_n += len(names)
            continue
        subscribed += len(names & _names(lists.get("subscribed") or ()))
        seen += len(names & _names(lists.get("seen") or ()))
    if not contracts:
        return "Quote coverage: no option contracts were used."
    line = (f"Quote coverage: {contracts:,} contract-sessions used over {sessions} sessions; of the "
            f"{contracts - unknown_n:,} with a capture coverage record, {subscribed:,} were subscribed by the capture "
            f"and {seen:,} were seen")
    if unknown:
        more = "..." if len(unknown) > 3 else ""
        line += f"; {len(unknown)} sessions have no coverage record ({', '.join(unknown[:3])}{more}): unknown there"
    return line + ". A count, never a claim of complete capture."
