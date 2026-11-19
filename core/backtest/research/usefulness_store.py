"""T-3779: the stored usefulness record per awareness feature (RESEARCH / UNCALIBRATED, decision support only).

``usefulness.report`` is the pure weekly report; this is what it reads and what it leaves behind:

* ``events.jsonl``: one line per time a feature was SEEN, OPENED or FOLLOWED (``feature``, ``session``, ``kind`` and the
  ``subject`` it was about, e.g. a position id). A repeat of the same (feature, session, kind, subject) is the same event
  (a retried write never counts twice), so counts are per distinct thing shown, not per page refresh.
* ``trades.jsonl``: one line per closed trade: its ``session``, its ``net`` result after charges and the ``features`` that
  were shown or used for it. The latest line of a ``trade_id`` wins (a trade is re-graded, never counted twice).
* ``reports/<as_of>.json``: the weekly report, written once per day it is run (a second run the same day keeps the first,
  so a day's record is what it was when it was made; a changed record is the next day's file).

Plain append-only files, not SQLite, for the reason of backtest.research.registry (the research runs in WSL on the Windows
data folder, where WAL cannot be relied on, and the files must read from Windows too); nothing live reads them yet. No clock
is read here: the caller passes ``at`` / ``as_of``. Location: ``$MM_USEFULNESS_DIR`` when set, else
``<repo>/local-data/research/usefulness``. Ownership: the research/backtest domain (writers ``core/backtest/``).

Nothing is invented: an unknown feature or kind is refused, a trade with no net is stored but never counted, and a feature
with no events reports zeros (never a result), exactly as ``usefulness.report`` does.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from backtest.research import usefulness

KINDS = ("seen", "opened", "followed")


def root() -> Path:
    explicit = os.getenv("MM_USEFULNESS_DIR", "").strip()
    if explicit:
        return Path(explicit)
    return Path(__file__).resolve().parents[3] / "local-data" / "research" / "usefulness"


def _append(path: Path, row: dict[str, Any]) -> None:
    """One whole line appended and flushed to disk: a crash leaves a complete earlier line or none of this one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(row, sort_keys=True, default=str) + "\n"
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())


def _lines(path: Path) -> list[dict[str, Any]]:
    """The rows of a file; a half-written last line (a crash mid-append) is skipped, never raised."""
    if not path.exists():
        return []
    rows = []
    for text in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(text)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def record_event(feature: str, session: str, kind: str, at: str, subject: str = "", base: Path | None = None) -> None:
    """One feature seen, opened or followed on ``session`` (an IST trading day, 'YYYY-MM-DD'), about ``subject``."""
    if feature not in usefulness.FEATURES:
        raise ValueError(f"unknown awareness feature {feature!r}; known: {', '.join(usefulness.FEATURES)}")
    if kind not in KINDS:
        raise ValueError(f"unknown event kind {kind!r}; known: {', '.join(KINDS)}")
    _append((base or root()) / "events.jsonl",
            {"feature": feature, "session": str(session), "kind": kind, "subject": str(subject), "at": str(at)})


def record_trade(trade_id: str, session: str, net: float | None, features: list[str], at: str,
                 base: Path | None = None) -> None:
    """A closed trade with its result after charges (None when it is not known yet) and the features shown or used for it."""
    unknown = [f for f in features if f not in usefulness.FEATURES]
    if unknown:
        raise ValueError(f"unknown awareness feature(s) {unknown!r}; known: {', '.join(usefulness.FEATURES)}")
    _append((base or root()) / "trades.jsonl",
            {"trade_id": str(trade_id), "session": str(session), "net": net, "features": sorted(set(features)), "at": str(at)})


def events(base: Path | None = None) -> list[dict[str, Any]]:
    """The distinct events (first line of each (feature, session, kind, subject) kept), in the order written."""
    seen: set[tuple] = set()
    out = []
    for row in _lines((base or root()) / "events.jsonl"):
        key = (row.get("feature"), row.get("session"), row.get("kind"), row.get("subject"))
        if key not in seen and row.get("kind") in KINDS:
            seen.add(key)
            out.append({k: row[k] for k in ("feature", "session", "kind") if k in row})
    return out


def trades(base: Path | None = None) -> list[dict[str, Any]]:
    """The closed trades, the latest line of each ``trade_id`` winning."""
    latest: dict[str, dict[str, Any]] = {}
    for row in _lines((base or root()) / "trades.jsonl"):
        if row.get("trade_id") is not None:
            latest[str(row["trade_id"])] = row
    return [{"session": r.get("session"), "net": r.get("net"), "features": r.get("features") or []} for r in latest.values()]


def weekly_record(as_of: str, base: Path | None = None) -> dict[str, Any]:
    """The report over everything stored, written once as ``reports/<as_of>.json`` and returned (an existing file of that
    day is returned as it is). ``as_of`` is the IST day it was made, 'YYYY-MM-DD'."""
    folder = (base or root()) / "reports"
    target = folder / f"{as_of}.json"
    if target.exists():
        return json.loads(target.read_text(encoding="utf-8"))
    record = {"as_of": str(as_of), **usefulness.report(events(base), trades(base))}
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "x", encoding="utf-8") as handle:
            json.dump(record, handle, indent=2, sort_keys=True, default=str)
    except FileExistsError:   # a second run raced this one: the first stays
        return json.loads(target.read_text(encoding="utf-8"))
    return record


def history(base: Path | None = None) -> list[dict[str, Any]]:
    """Every stored weekly record, oldest first (what the Research card and the weekly coach note read)."""
    folder = (base or root()) / "reports"
    if not folder.is_dir():
        return []
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]
