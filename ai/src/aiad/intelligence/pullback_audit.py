"""Audit of the pullback read's fixed test set (T-3623, owner 15 Nov 2026): counts, duplicates, missing fields, leakage, fingerprints.

Counts by class (held the day or not), year, instrument, timeframe and regime, per split. Duplicates: the same touch id, or two
touches of one name in one session (the set is grouped by event, so there must be none). Missing: facts the bench could not compute
for a touch (None), named per fact. Leakage: the facts are exactly the bench's facts at the close of the touch bar (no outcome,
return or later candle is a fact; ``FORBIDDEN`` words never appear in a fact name or in the read's facts), no stored news is given,
every touch is before the development end and inside its split's years, and the splits are chronological with no shared session.
That the bench's facts read no later candle is the bench's own tested rule (core backtest/tests/test_t3207_pullback_model_bench.py).

    python -m aiad.intelligence.pullback_audit
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from datetime import date
from typing import Any

from aiad.intelligence import pullback_testset

DEVELOPMENT_END = date(2024, 4, 26)   # the first embargo session before the research holdout (2024-04-30), backtest.yaml research_split
YEARS = {"train": (2018, 2021), "validation": (2022, 2023), "held_back": (2024, 2024)}
FEATURES = ("depth_atr", "close_vs_line", "closed_back", "vol_log_ratio", "vol_missing", "minutes_left", "sqrt_left", "trend_age", "trend_gap",
            "ema_slope", "daily_gap", "daily_same", "weekly_gap", "weekly_same", "nifty_same", "nifty_dist", "nifty_day_pct", "atr_bp",
            "day_atr_pct", "gap", "to_year_extreme", "from_year_opposite", "rsi", "is_short")   # core shared.contracts.pullback_features
FORBIDDEN = ("held", "outcome", "ret_", "prem_", "next_close", "result", "future_")   # the start of any part of a fact name


def _names(value: Any, prefix: str = "") -> list[str]:
    if isinstance(value, dict):
        return [n for k, v in value.items() for n in [f"{prefix}{k}", *_names(v, f"{prefix}{k}.")]]
    return []


def audit(rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    rows = rows if rows is not None else [i for s in pullback_testset.SPLITS for i in pullback_testset.items(s)]
    by_split: dict[str, Any] = {}
    for split in pullback_testset.SPLITS:
        mine = [r for r in rows if r["split"] == split]
        by_split[split] = {
            "n": len(mine), "held": sum(r["outcome"]["held_day"] for r in mine), "not_held": sum(not r["outcome"]["held_day"] for r in mine),
            "years": dict(sorted(Counter(r["date"][:4] for r in mine).items())), "lanes": dict(Counter(r["lane"] for r in mine)),
            "timeframes": dict(Counter(r.get("timeframe", "5m") for r in mine)), "regimes": dict(Counter(r.get("regime", "unknown") for r in mine)),
            "sides": dict(Counter(r["side"] for r in mine)), "instruments": len({r["underlying"] for r in mine}),
            "top_instruments": Counter(r["underlying"] for r in mine).most_common(5),
            "first": min((r["date"] for r in mine), default=None), "last": max((r["date"] for r in mine), default=None),
            "fingerprint": hashlib.sha256("\n".join(sorted(r["id"] for r in mine)).encode()).hexdigest()[:12]}
    ids = Counter(r["id"] for r in rows)
    events = Counter((r["underlying"], r["date"]) for r in rows)
    missing = Counter(f for r in rows for f, v in r["features"].items() if v is None)
    leaks = []
    for r in rows:
        if tuple(r["features"]) != FEATURES:
            leaks.append(f"{r['id']}: facts are not exactly the bench's facts")
        facts = _names(pullback_testset.context_of(r)["facts"])
        bad = [n for n in [*r["features"], *facts] if any(part.lower().startswith(FORBIDDEN) for part in n.split("."))]
        if bad:
            leaks.append(f"{r['id']}: a fact named like an outcome: {', '.join(bad[:3])}")
        day = date.fromisoformat(r["date"])
        first, last = YEARS[r["split"]]
        if day >= DEVELOPMENT_END or not first <= day.year <= last:
            leaks.append(f"{r['id']}: {day} outside its split or past the development end")
        if pullback_testset.context_of(r)["news"].get("available") is not False:
            leaks.append(f"{r['id']}: news given")
    order = [by_split[s] for s in pullback_testset.SPLITS if by_split[s]["n"]]
    chronological = all(a["last"] < b["first"] for a, b in zip(order, order[1:]))
    return {"file_fingerprint": pullback_testset.testset_sha(), "items": len(rows), "splits": by_split,
            "duplicate_ids": [k for k, n in ids.items() if n > 1], "duplicate_events": [list(k) for k, n in events.items() if n > 1],
            "missing_facts": dict(missing.most_common()), "leaks": leaks, "chronological": chronological,
            "passed": not leaks and chronological and not [k for k, n in ids.items() if n > 1] and not [k for k, n in events.items() if n > 1]}


def main(argv: list[str] | None = None) -> int:
    report = audit()
    print(json.dumps(report, indent=1))
    return 0 if report["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
