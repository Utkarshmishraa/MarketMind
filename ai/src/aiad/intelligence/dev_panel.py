"""The frozen 200-item dev panel of the round-3 tracks (T-3623, owner 15 Nov 2026 night plan). Evaluation only.

The panel picks every round-3 setting (Track A explainer, Track B classifier ablations and checkpoints); the 620-item audit (the
validation split of ``setup_read`` / ``pullback_testset``) only confirms a winner once, and the locked 2024 split (held_back) is
read once for a frozen winner. So the panel is drawn OUTSIDE the audit where the pool allows: the validation-span (2022-2023)
trade lessons the round-2 caps left out (``pool``: the same ``setup_lessons.lesson_of`` on the backtest's trade records, every
line past 2023 dropped on its session text before it is parsed, so no held-back or holdout record is read). Where that pool is
short (the BANKNIFTY trial and the 20 EMA touches have no rows outside the audit) the audit is SPLIT: those panel items leave
the audit, and ``audit_ids`` names the remainder that confirms a winner.

200 = 120 representative (24 per setup, the natural outcome mix) + 80 hard: 20 near the decision line (numeric probability
nearest 0.5, setups with an item-level probability first), 20 numeric mistakes (the numeric reader's call was wrong), 20 rare
setups (the BANKNIFTY and NIFTY trials), 20 hard regimes (high VIX or the day's trend against the side; a sideways day for a
touch). Entry-time facts only (the lesson's entry fields, the touch's bar-close facts); one item per session per setup where the
pool allows. Picks are by sha256(seed:id), so the panel is the same on every machine; the manifest records its sha256.

    python -m aiad.intelligence.dev_panel pool --trades /data/backtest/trades.jsonl --out <pool.jsonl>
    python -m aiad.intelligence.dev_panel freeze --lessons <round-2 lessons> --pool <pool.jsonl> --out <panel folder>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable

from aiad.intelligence import setup_lessons

SEED = 3650
REPRESENTATIVE_PER_SETUP = 24
HARD = ("near_line", "numeric_mistake", "rare_setup", "hard_regime")
HARD_EACH = 20
RARE = ("banknifty_st30", "nifty_open_trials")
PULLBACK = "pullback20_touch"
POOL_LAST_DAY = "2023-12-31"   # the validation span's end; every later line is dropped unparsed
_SESSION = re.compile(r'"session"\s*:\s*"(\d{4}-\d{2}-\d{2})"')


def pool(lines: Iterable[str], audit_ids: set[str]) -> list[dict[str, Any]]:
    """Validation-span trade lessons outside the audit, uncapped, one per setup / name / session (``setup_lessons.build``)."""
    kept = []
    for line in lines:
        m = _SESSION.search(line)
        if m and m.group(1) <= POOL_LAST_DAY:
            kept.append(line)
    rows = setup_lessons.build(kept, caps={"train": 0, "validation": 10**6, "held_back": 0})
    return [r for r in rows if r["split"] == "validation" and r["id"] not in audit_ids]


def _key(i: dict[str, Any]) -> str:
    return hashlib.sha256(f"{SEED}:{i['id']}".encode()).hexdigest()


def hard_regime(i: dict[str, Any]) -> bool:
    if i["setup"] == PULLBACK:
        return i.get("regime") == "sideways"
    return i.get("market_vol") == "HIGH_VOL" or i.get("alignment") == "AGAINST"


def candidates(lessons: list[dict[str, Any]], pool_rows: list[dict[str, Any]], touches: list[dict[str, Any]],
               numeric: dict[str, float], base: dict[str, float]) -> list[dict[str, Any]]:
    """One record per candidate: its id, setup, session, source, entry-time regime fields, known outcome and numeric p."""
    out = []
    for src, rows in (("pool", pool_rows), ("audit", [r for r in lessons if r["split"] == "validation"])):
        for r in rows:
            p = base[r["setup"]]
            out.append({"id": r["id"], "setup": r["setup"], "date": r["date"], "source": src, "positive": bool(r["outcome"]["works"]),
                        "p": p, "item_p": False, "market_vol": r["entry"].get("market_vol"), "alignment": r["entry"].get("alignment")})
    for t in touches:
        out.append({"id": t["id"], "setup": PULLBACK, "date": t["date"], "source": "audit", "positive": bool(t["outcome"]["held_day"]),
                    "p": numeric[t["id"]], "item_p": True, "regime": t.get("regime")})
    return out


def _pick(rows: list[dict[str, Any]], n: int, taken: set[str], sessions: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """``n`` rows not yet taken, new sessions of their setup first (a repeat session only when the pool runs short)."""
    free = [r for r in rows if r["id"] not in taken]
    fresh = [r for r in free if (r["setup"], r["date"]) not in sessions]
    out = (fresh + [r for r in free if r not in fresh])[:n]
    for r in out:
        taken.add(r["id"])
        sessions.add((r["setup"], r["date"]))
    return out


def _round_robin(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by.setdefault(r["setup"], []).append(r)
    out, k = [], 0
    while any(k < len(v) for v in by.values()):
        out += [by[s][k] for s in sorted(by) if k < len(by[s])]
        k += 1
    return out


def freeze(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The 200: representative per setup (pool before audit), then each hard group in turn; every pick labelled with its group."""
    cands = sorted(cands, key=lambda r: (r["source"] != "pool", _key(r)))
    taken: set[str] = set()
    sessions: set[tuple[str, str]] = set()
    panel = []
    for s in sorted({r["setup"] for r in cands}):
        panel += [{**r, "group": "representative"} for r in _pick([r for r in cands if r["setup"] == s], REPRESENTATIVE_PER_SETUP,
                                                                   taken, sessions)]
    near = sorted(cands, key=lambda r: (not r["item_p"], round(abs(r["p"] - 0.5), 4), r["source"] != "pool", _key(r)))
    mistakes = _round_robin([r for r in cands if (r["p"] >= 0.5) != r["positive"]])
    rare = _round_robin([r for r in cands if r["setup"] in RARE])
    regimes = _round_robin([r for r in cands if hard_regime(r)])
    for group, rows in zip(HARD, (near, mistakes, rare, regimes)):
        panel += [{**r, "group": group} for r in _pick(rows, HARD_EACH, taken, sessions)]
    return panel


def sha(rows: list[dict[str, Any]]) -> str:
    return hashlib.sha256("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows).encode()).hexdigest()


def manifest(panel: list[dict[str, Any]], audit_all: list[str], lessons_fp: str, pool_fp: str) -> dict[str, Any]:
    from collections import Counter
    taken = {r["id"] for r in panel}
    audit_left = [i for i in audit_all if i not in taken]
    sessions = Counter((r["setup"], r["date"]) for r in panel)
    return {"label": "AI dev panel (frozen); entry-time facts only; picks every round-3 setting", "seed": SEED, "items": len(panel),
            "sha256": sha(panel), "groups": dict(Counter(r["group"] for r in panel)), "setups": dict(Counter(r["setup"] for r in panel)),
            "sources": dict(Counter(r["source"] for r in panel)), "works": sum(r["positive"] for r in panel),
            "repeat_sessions": sum(n - 1 for n in sessions.values() if n > 1),
            "audit_split": {"audit_items": len(audit_all), "panel_from_audit": len(audit_all) - len(audit_left),
                            "audit_left": len(audit_left),
                            "why": "no validation-span rows outside the audit for the BANKNIFTY trial and the 20 EMA touches"},
            "audit_ids_sha256": hashlib.sha256("\n".join(sorted(audit_left)).encode()).hexdigest(),
            "lessons": lessons_fp, "pool": pool_fp, "held_back_read": False}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("pool")
    a.add_argument("--trades", type=Path, required=True)
    a.add_argument("--audit-lessons", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--lessons", type=Path, required=True)
    f.add_argument("--pool", type=Path, required=True)
    f.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    if args.out.exists():
        print(f"refused: {args.out} exists (written once)", file=sys.stderr)
        return 2
    if args.cmd == "pool":
        audit_ids = {r["id"] for r in setup_lessons.read(args.audit_lessons) if r["split"] == "validation"}
        with args.trades.open(encoding="utf-8") as fh:
            rows = pool(fh, audit_ids)
        args.out.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        print(json.dumps({"pool": len(rows), "per_setup": {s: sum(r["setup"] == s for r in rows) for s in sorted({r["setup"] for r in rows})}}))
        return 0
    from aiad.intelligence import pullback, pullback_testset, setup_read
    lessons, pool_rows = setup_lessons.read(args.lessons), setup_lessons.read(args.pool)
    base = {k: v["p"] for k, v in setup_read.base_rates(lessons).items()}
    touches = pullback_testset.items("validation")
    numeric = {}
    for t in touches:
        v = pullback.verdict_of(pullback.PullbackContext.model_validate(pullback_testset.context_of(t)))
        numeric[t["id"]] = v["probability"] if v.get("probability") is not None else v["base_rate"]
    panel = freeze(candidates(lessons, pool_rows, touches, numeric, base))
    audit_all = [r["id"] for r in lessons if r["split"] == "validation"] + [t["id"] for t in touches]
    args.out.mkdir(parents=True)
    body = "".join(json.dumps(r, sort_keys=True) + "\n" for r in panel)
    (args.out / "panel.jsonl").write_text(body, encoding="utf-8")
    m = manifest(panel, audit_all, setup_lessons.fingerprint(lessons), setup_lessons.fingerprint(pool_rows))
    (args.out / "audit_ids.txt").write_text("\n".join(sorted(i for i in audit_all if i not in {r["id"] for r in panel})) + "\n")
    (args.out / "manifest.json").write_text(json.dumps(m, indent=1), encoding="utf-8")
    (args.out / "panel.jsonl.sha256").write_text(f"{m['sha256']}  panel.jsonl\n")
    print(json.dumps(m, indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
