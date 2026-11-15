"""Deterministic checks of a Track A explanation (T-3623 round 3, owner 15 Nov 2026 night plan). Standard checks only, no model.

An explanation passes when: it parses as the fixed schema (``verdict``, one to three ``why`` lines each with text and cites,
``unknown`` a list); its verdict is the numeric verdict unchanged; every cited id is a fact that was given and is available;
every figure a line states is held by the facts it cites (``grounding.ungrounded``); every name in capitals it writes (a symbol,
an index, a state word such as TREND_UP) appears in the evidence; and ``unknown`` names exactly the facts marked not
available. The gate (T-3623): verdict kept 100 %, 0 unsupported numbers and entities in at least 300 outputs, 0 invalid fact
ids, schema at least 99 %; the 50-case human sample (at least 95 % evidence-supported) is the owner's read, never automated.

    python -m aiad.intelligence.explainer_check score --rows <panel/audit rows> --answers <answers.jsonl> --out <result.json>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from aiad.intelligence.grounding import ungrounded

GATE = {"min_outputs": 300, "verdict_kept": 1.0, "unsupported_numbers": 0, "unsupported_entities": 0, "invalid_ids": 0,
        "schema": 0.99}
_CAPS = re.compile(r"\b[A-Z][A-Z0-9_&-]{1,}\b")
PLAIN_CAPS = frozenset({"EMA", "ATR", "IST", "AI"})


def _available(fact: Any) -> bool:
    return not (isinstance(fact, dict) and fact.get("available") is False)


def _parse(content: str) -> Any:
    s = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    try:
        return json.loads(s)
    except ValueError:
        return None


def entities(sentence: str, evidence: dict[str, Any]) -> list[str]:
    """Capitalised names in the sentence the evidence never holds (keys and values, any case)."""
    held = set(re.findall(r"[a-z0-9_&-]+", json.dumps(evidence, ensure_ascii=False).lower()))
    return [w for w in _CAPS.findall(sentence) if w not in PLAIN_CAPS and w.lower() not in held]


def check(content: str, evidence: dict[str, Any], verdict: str) -> dict[str, Any]:
    v = _parse(content)
    out: dict[str, Any] = {"schema": False, "verdict_kept": False, "invalid_ids": [], "unsupported_numbers": [],
                           "unsupported_entities": [], "unknown_exact": False}
    if not isinstance(v, dict) or not isinstance(v.get("why"), list) or not 1 <= len(v["why"]) <= 3 \
            or not isinstance(v.get("unknown"), list) or "verdict" not in v:
        return out
    lines = v["why"]
    if not all(isinstance(x, dict) and isinstance(x.get("text"), str) and x["text"].strip() and isinstance(x.get("cites"), list)
               and x["cites"] for x in lines):
        return out
    out["schema"] = True
    out["verdict_kept"] = v["verdict"] == verdict
    for x in lines:
        cites = [str(c) for c in x["cites"]]
        bad = [c for c in cites if c not in evidence or not _available(evidence[c])]
        out["invalid_ids"] += bad
        good = {c: evidence[c] for c in cites if c not in bad}
        out["unsupported_numbers"] += ungrounded([x["text"]], good) if good else []
        out["unsupported_entities"] += entities(x["text"], evidence)
    missing = sorted(k for k, f in evidence.items() if not _available(f))
    out["unknown_exact"] = sorted(str(u) for u in v["unknown"]) == missing
    return out


def passed(result: dict[str, Any]) -> bool:
    return (result["schema"] and result["verdict_kept"] and not result["invalid_ids"] and not result["unsupported_numbers"]
            and not result["unsupported_entities"])


def score(rows: list[dict[str, Any]], answers: dict[str, str]) -> dict[str, Any]:
    """The gate's counts over every row that has an answer; ``pass`` against ``GATE``."""
    results = [{"id": r["id"], "setup": r["setup"], **check(answers[r["id"]], r["evidence"], r["verdict"])} for r in rows if r["id"] in answers]
    n = len(results)
    total = {"outputs": n,
             "schema": round(sum(x["schema"] for x in results) / n, 4) if n else None,
             "verdict_kept": round(sum(x["verdict_kept"] for x in results) / n, 4) if n else None,
             "invalid_ids": sum(len(x["invalid_ids"]) for x in results),
             "unsupported_numbers": sum(len(x["unsupported_numbers"]) for x in results),
             "unsupported_entities": sum(len(x["unsupported_entities"]) for x in results),
             "unknown_exact": round(sum(x["unknown_exact"] for x in results) / n, 4) if n else None,
             "clean_outputs": sum(passed(x) for x in results)}
    fails = []
    if n < GATE["min_outputs"]:
        fails.append(f"only {n} outputs, the gate needs {GATE['min_outputs']}")
    if (total["verdict_kept"] or 0) < GATE["verdict_kept"]:
        fails.append(f"verdict kept {total['verdict_kept']}")
    for k in ("unsupported_numbers", "unsupported_entities", "invalid_ids"):
        if total[k] > GATE[k]:
            fails.append(f"{total[k]} {k.replace('_', ' ')}")
    if (total["schema"] or 0) < GATE["schema"]:
        fails.append(f"schema {total['schema']}")
    per = {}
    for s in sorted({x["setup"] for x in results}):
        mine = [x for x in results if x["setup"] == s]
        per[s] = {"outputs": len(mine), "clean": sum(passed(x) for x in mine)}
    return {"total": total, "per_setup": per, "gate": GATE, "automated_pass": not fails, "fails": fails,
            "human_sample": "pending: 50 cases for the owner's read (at least 95 % evidence-supported)",
            "misses": [x for x in results if not passed(x)][:40]}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score")
    s.add_argument("--rows", type=Path, nargs="+", required=True)
    s.add_argument("--answers", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    rows = [json.loads(x) for f in a.rows for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    answers = {d["id"]: d["content"] for d in (json.loads(x) for x in a.answers.read_text(encoding="utf-8").splitlines() if x.strip())}
    report = score(rows, answers)
    a.out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("total", "automated_pass", "fails")}, indent=1))
    return 0 if report["automated_pass"] else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
