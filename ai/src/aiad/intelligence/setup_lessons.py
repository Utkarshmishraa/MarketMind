"""Lessons of more setups for the read's round-2 fine-tune (T-3623, owner 15 Nov 2026). Standard library only.

Source: the backtest's own trade records (``backtest/trades.jsonl`` of the replay-data volume), read once, read-only, from a
throwaway container (``--network none``, the volume mounted read-only). Only development-span sessions (before 2024-04-26, the
first embargo session before the research holdout ``research_split.holdout_from`` 2024-04-30) are kept; a later row is dropped
unread past its session date. Families with development-span records (15 Nov census: Breakout, Breakdown and the BUY/SELL
Pullback families have records only from 2024-04-30, so none): the 44 EMA pullback (calls and puts: two setups), the BANKNIFTY
ST30 trial, and the NIFTY ORB60 and gap-down trials pooled as one setup (the gap-down trial alone has 102 sessions, under ~200).
The live paper ledger is 2026, inside the holdout, so it is never read.

A lesson keeps ONLY the record's entry-moment fields (``ENTRY_FIELDS``: the plan, the contract, the fill at the next bar's
open, and the regime cell the engine takes from the previous close) and its existing label: ``works`` = the net after costs
above zero (``net_rupees``), with the engine's own outcome word. Every other field (exit, costs, first touch, managed exit) is
never copied, except the session's close (``session_close_at``): the engine's same-day plan exit, which the engine takes
from shared.session, read from any development record of that session (a plan, known before the session opens; None when no
record of the session carries one). Each record is written once per interval (5minute and minute); one lesson per setup, name and session is kept
(the 5minute record, else the earliest entry).

Splits, the round-1 pullback set's years (``pullback_audit.YEARS``) so round 1's splits sit inside these unchanged: train
2018-2021, validation 2022-2023, held_back 2024 to the development end; an ``EMBARGO_DAYS`` gap before each next split's first
day. Per setup and split at most ``CAPS`` lessons, picked by the sha256 of the id (deterministic, no year favoured).

    python setup_lessons.py build --trades /data/backtest/trades.jsonl --out <lessons.jsonl>
    python setup_lessons.py audit --lessons <lessons.jsonl>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

DEVELOPMENT_END = date(2024, 4, 26)
YEARS = {"train": (2018, 2021), "validation": (2022, 2023), "held_back": (2024, 2024)}
SPLITS = ("train", "validation", "held_back")
EMBARGO_DAYS = 5   # calendar days dropped before the next split's first day (at least two sessions; every label is same-day)
SETUPS = {("INTRADAY_44EMA_PULLBACK", "CE"): "ema44_pullback_calls", ("INTRADAY_44EMA_PULLBACK", "PE"): "ema44_pullback_puts",
          ("TRIAL_NIFTY_ORB60", "CE"): "nifty_open_trials", ("TRIAL_NIFTY_ORB60", "PE"): "nifty_open_trials",
          ("TRIAL_NIFTY_GAPDOWN_GO", "PE"): "nifty_open_trials",
          ("TRIAL_BANKNIFTY_ST30", "CE"): "banknifty_st30", ("TRIAL_BANKNIFTY_ST30", "PE"): "banknifty_st30"}
CAPS = {"train": 500, "validation": 120, "held_back": 80}
ENTRY_FIELDS = ("family", "symbol", "side", "session", "entry_at", "interval", "entry", "stop", "t1", "expiry", "strike", "iv",
                "underlying_invalidation", "market_trend", "market_vol", "alignment", "atr_percentile", "vol_bucket", "sector",
                "layer", "premium_basis", "fill_basis", "session_close_at")
LABEL_FIELDS = ("net_rupees", "outcome")   # read for the label only, never a fact


def split_of(session: date) -> str | None:
    """The split of a session, None in an embargo gap or past the development end."""
    if session >= DEVELOPMENT_END:
        return None
    for name in SPLITS:
        first, last = YEARS[name]
        if first <= session.year <= last:
            nxt = date(last + 1, 1, 1) if name != "held_back" else DEVELOPMENT_END
            return name if session <= nxt - timedelta(days=EMBARGO_DAYS) or name == "held_back" else None
    return None


def lesson_of(row: dict[str, Any], closes: dict[str, str] | None = None) -> dict[str, Any] | None:
    setup = SETUPS.get((row.get("family"), row.get("side")))
    if not setup or not row.get("horizon_complete") or row.get("horizon_end") != row.get("session"):
        return None
    session = date.fromisoformat(row["session"])
    split = split_of(session)
    if split is None:
        return None
    entry = {k: row.get(k) for k in ENTRY_FIELDS}
    entry["session_close_at"] = (closes or {}).get(row["session"])
    hhmm = row["entry_at"][11:16]
    return {"id": f"{row['family']}-{row['symbol']}-{row['session']}-{hhmm.replace(':', '')}-{row['side']}", "setup": setup,
            "split": split, "date": row["session"], "time_ist": hhmm, "underlying": row["symbol"], "entry": entry,
            "outcome": {"works": float(row["net_rupees"]) > 0, "label": row["outcome"], "basis": "net after costs above zero"}}


def _rank(lesson: dict[str, Any]) -> tuple[int, str]:
    return (0 if lesson["entry"]["interval"] == "5minute" else 1, lesson["entry"]["entry_at"])


def build(lines: Iterable[str], caps: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """The lessons from the trade records' lines: development span, one per setup / name / session, capped per setup and split."""
    caps = caps or CAPS
    rows, closes = [], {}
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        if str(row.get("session", "9999")) >= DEVELOPMENT_END.isoformat():
            continue   # a holdout or embargo record: dropped on its date, nothing else of it read
        rows.append(row)
        plan = (row.get("managed_exit") or {}).get("plan_exit_at")
        if row.get("label_horizon") == "SAME_DAY_PLAN_EXIT" and plan and str(plan).startswith(row["session"]):
            closes[row["session"]] = plan   # the engine's same-day plan exit (its shared.session close): a plan, not an outcome
    best: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        lesson = lesson_of(row, closes)
        if lesson is None:
            continue
        key = (lesson["setup"], lesson["underlying"], lesson["date"])
        if key not in best or _rank(lesson) < _rank(best[key]):
            best[key] = lesson
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for lesson in best.values():
        groups.setdefault((lesson["setup"], lesson["split"]), []).append(lesson)
    out = []
    for (setup, split), rows in sorted(groups.items()):
        rows.sort(key=lambda r: hashlib.sha256(r["id"].encode()).hexdigest())
        out.extend(sorted(rows[:caps[split]], key=lambda r: (r["date"], r["id"])))
    return out


def fingerprint(lessons: list[dict[str, Any]]) -> str:
    body = "\n".join(json.dumps(r, sort_keys=True) for r in sorted(lessons, key=lambda r: r["id"]))
    return hashlib.sha256(body.encode()).hexdigest()[:12]


def audit(lessons: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts per setup and split, duplicates, leakage (fields beyond the entry moment, dates, split order), fingerprints."""
    leaks: list[str] = []
    per: dict[str, dict[str, Any]] = {}
    for r in lessons:
        extra = set(r["entry"]) - set(ENTRY_FIELDS)
        if extra or set(r) - {"id", "setup", "split", "date", "time_ist", "underlying", "entry", "outcome"}:
            leaks.append(f"{r['id']}: fields beyond the entry moment: {sorted(extra)[:3]}")
        day = date.fromisoformat(r["date"])
        if day >= DEVELOPMENT_END or split_of(day) != r["split"]:
            leaks.append(f"{r['id']}: {day} outside its split or past the development end")
        if r["entry"]["session"] != r["date"] or not str(r["entry"]["entry_at"]).startswith(r["date"]):
            leaks.append(f"{r['id']}: entry not on its own session")
        s = per.setdefault(r["setup"], {k: {"n": 0, "works": 0, "first": None, "last": None, "years": Counter()} for k in SPLITS})
        b = s[r["split"]]
        b["n"] += 1
        b["works"] += int(r["outcome"]["works"])
        b["years"][r["date"][:4]] += 1
        b["first"] = min(b["first"] or r["date"], r["date"])
        b["last"] = max(b["last"] or r["date"], r["date"])
    chronological = True
    for setup, s in per.items():
        order = [s[k] for k in SPLITS if s[k]["n"]]
        chronological &= all(a["last"] < b["first"] for a, b in zip(order, order[1:]))
        for k in SPLITS:
            s[k]["years"] = dict(sorted(s[k]["years"].items()))
            s[k]["fingerprint"] = hashlib.sha256("\n".join(sorted(r["id"] for r in lessons
                                                                  if r["setup"] == setup and r["split"] == k)).encode()).hexdigest()[:12]
    ids = Counter(r["id"] for r in lessons)
    events = Counter((r["setup"], r["underlying"], r["date"]) for r in lessons)
    dup_ids = [k for k, n in ids.items() if n > 1]
    dup_events = [list(k) for k, n in events.items() if n > 1]
    return {"fingerprint": fingerprint(lessons), "lessons": len(lessons), "setups": per, "duplicate_ids": dup_ids,
            "duplicate_events": dup_events, "leaks": leaks[:50], "chronological": chronological,
            "passed": not leaks and chronological and not dup_ids and not dup_events}


def read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--trades", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    a = sub.add_parser("audit")
    a.add_argument("--lessons", type=Path, required=True)
    args = p.parse_args(argv)
    if args.cmd == "build":
        if args.out.exists():
            print(f"refused: {args.out} exists (a lesson set is written once)", file=sys.stderr)
            return 2
        with args.trades.open(encoding="utf-8") as f:
            lessons = build(f)
        args.out.write_text("".join(json.dumps(r) + "\n" for r in lessons), encoding="utf-8")
        report = audit(lessons)
    else:
        report = audit(read(args.lessons))
    print(json.dumps(report, indent=1, default=str))
    return 0 if report["passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
