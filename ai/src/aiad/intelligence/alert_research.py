"""T-3656 card 2 (owner spec 16 Nov 2026): the Round 3 research predictor (Track B run C step 100) on live alerts.
RESEARCH ONLY - NOT A TRADING SIGNAL.

Every new live alert's immutable entry-time snapshot (its alert_fact_log FACTS body, identified by ``snapshot_sha``) is scored
by the adapter, whether it agrees with the numeric reader or not; the AI prediction and the numeric one are logged apart (core
``ideas.alerts.second_opinion research-import``) and measured apart on the same snapshots.

Why a batch: the adapter is a LoRA on the full Qwen3-8B weights (transformers + peft, 4-bit), a second resident 8B model beside
the Ollama models on the 12 GB GPU. So it never runs in the ai service: ``score`` runs off-market / after the close in the
training venv on the host, over core's export of unscored snapshots; ``metrics`` writes the rolling live figures the AI page
shows (``AIAD_MODEL_EVAL_DIR``/live/research_predictor.json), apart from the historical round results.

    python -m aiad.intelligence.alert_research score --off-market --export <export.jsonl> --out <preds.jsonl>
    python -m aiad.intelligence.alert_research metrics --export <export.jsonl> --preds <preds.jsonl> --out <eval dir>/live/research_predictor.json

Nothing here reaches a gate, an approval, eligibility, sizing or an order.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from aiad.intelligence import alert_explainer, round3_data, text

LABEL = "RESEARCH ONLY - NOT A TRADING SIGNAL"
SCHEMA = "mm.ai_live_research.v1"
LIVE_FILE = "live/research_predictor.json"
MODE = "after-close batch: the adapter would be a second resident 8B model on the GPU, so it never scores in session"
# T-3790: the model files live on E: (owner 16 Nov 2026: storage on E:, never D: or C:), WSL path of E:\MarketMind-models;
# ``path`` and ``base`` are relative to it
MODELS_ROOT = "/mnt/e/MarketMind-models"
ADAPTER = {"run": "B2-runC", "step": 100, "path": "round3-runs/B2-runC/step-100",
           "adapter_sha256": "6a8a5bb2e98b255743f9a5b8ea5bc807360e69baefca3ce524f72413a8e0ed2e",
           "base": "Qwen3-8B-b968826d9c46dd6066d109eabc6255188de91218",
           "platt": (0.306611, 4.119361), "calibration": "Platt fitted on the dev panel only, frozen before the audit"}
MODEL_ID = f"round3-{ADAPTER['run']}-step{ADAPTER['step']}"
# The three outcome definitions, never mixed: the predictor was trained on net after costs (provisional until the cost path is
# verified), the numeric second opinion on the first target before the stop; the line holding is a 20 EMA touch's.
DEFINITIONS = ("first_target_before_stop", "net_after_costs", "line_held_day")
OWN_DEFINITION = "net_after_costs"


def snapshot_sha(facts: dict[str, Any]) -> str:
    """The id of an immutable snapshot: sha256 of its canonical JSON (core writes FACTS bodies the same way)."""
    return hashlib.sha256(json.dumps(facts, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def row_of(snap: dict[str, Any]) -> dict[str, Any]:
    """The Track B row of one snapshot: entry-time facts and the base rate, never the numeric verdict (an independent read).
    Refuses a snapshot whose sha does not match (changed after it was logged) or that carries future data."""
    facts = snap["facts"]
    if snapshot_sha(facts) != snap["snapshot_sha"]:
        raise ValueError(f"snapshot {snap['alert_id']} changed after it was logged")
    ev = alert_explainer.evidence_of(facts, snap.get("numeric"))
    ev.pop("verdict", None)
    user = text.build_prompt(text.TextContext(purpose="classifier", prompt=round3_data.INSTRUCTIONS_B, evidence=ev, format="text",
                                              max_tokens=64))
    return {"id": snap["alert_id"], "messages": [{"role": "user", "content": user}]}


def calibrated(p_raw: float) -> float:
    a, b = ADAPTER["platt"]
    p = max(1e-6, min(1 - 1e-6, float(p_raw)))
    return 1.0 / (1.0 + math.exp(-(a + b * math.log(p / (1 - p)))))


def predictions(snaps: list[dict[str, Any]], p_hold: Callable[[list[dict[str, Any]]], dict[str, float]], now: datetime,
                done: set[str] = frozenset()) -> list[dict[str, Any]]:
    """One prediction per not yet scored snapshot (every one, agreeing with the numeric reader or not)."""
    rows, refused = [], []
    for s in snaps:
        if s["alert_id"] in done:
            continue
        try:
            rows.append(row_of(s))
        except (ValueError, KeyError) as exc:
            refused.append({"alert_id": s.get("alert_id"), "refused": str(exc)[:200]})
    ps = p_hold(rows) if rows else {}
    by = {s["alert_id"]: s for s in snaps}
    out = [{"alert_id": rid, "snapshot_sha": by[rid]["snapshot_sha"], "model": MODEL_ID, "label": LABEL, "p_raw": round(p, 4),
            "p_hold": round(calibrated(p), 4), "call": "H" if calibrated(p) >= 0.5 else "F", "definition": OWN_DEFINITION,
            "scored_at": now.isoformat(timespec="seconds")} for rid, p in ps.items()]
    return out + refused


# ── the rolling live figures ──

def _card(ps: list[float], ys: list[bool]) -> dict[str, Any]:
    n = len(ys)
    if not n:
        return {"n": 0}
    calls = [p >= 0.5 for p in ps]
    tp = sum(c and y for c, y in zip(calls, ys))
    tn = sum((not c) and (not y) for c, y in zip(calls, ys))
    fp = sum(c and (not y) for c, y in zip(calls, ys))
    fn = n - tp - tn - fp
    pos = tp + fn
    hold = tp / pos if pos else None
    fail = tn / (n - pos) if n - pos else None
    prev = pos / n
    brier = sum((p - y) ** 2 for p, y in zip(ps, ys)) / n
    prev_brier = prev * (1 - prev)
    r = lambda v: None if v is None else round(v, 4)  # noqa: E731
    return {"n": n, "accuracy": r((tp + tn) / n), "balanced_accuracy": r((hold + fail) / 2) if hold is not None and fail is not None else None,
            "hold_recall": r(hold), "fail_recall": r(fail), "confusion": {"said_hold_held": tp, "said_hold_failed": fp,
                                                                          "said_fail_held": fn, "said_fail_failed": tn},
            "brier": r(brier), "prevalence": r(prev), "prevalence_brier": r(prev_brier),
            "skill": r(1 - brier / prev_brier) if prev_brier else None}


def metrics(export: list[dict[str, Any]], preds: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    """Counts (raw alerts, unique opportunities, duplicates, resolved, unresolved) and, per outcome definition, the AI and
    numeric cards on the same unique, resolved snapshots, overall, per setup and per market type."""
    ai = {p["alert_id"]: p for p in preds if p.get("p_hold") is not None}
    first = [e for e in export if not e.get("duplicate")]
    counts = {"raw_alerts": len(export), "unique_opportunities": len(first), "duplicates": len(export) - len(first),
              "ai_scored": sum(e["alert_id"] in ai for e in first)}
    by_def: dict[str, Any] = {}
    for d in DEFINITIONS:
        rows = []
        for e in first:
            o = ((e.get("outcomes") or {}).get("definitions") or {}).get(d) or {}
            num = (e.get("numeric") or {}).get("probability")
            if o.get("label") in (0, 1) and e["alert_id"] in ai and num is not None:
                rows.append({"ai": ai[e["alert_id"]]["p_hold"], "num": float(num), "y": bool(o["label"]),
                             "setup": (e.get("facts") or {}).get("family") or "UNKNOWN",
                             "market": "index" if (e.get("facts") or {}).get("is_index") else "stock",
                             "provisional": bool(o.get("provisional"))})
        groups = {"overall": rows,
                  **{f"setup:{s}": [x for x in rows if x["setup"] == s] for s in sorted({x["setup"] for x in rows})},
                  **{f"market:{m}": [x for x in rows if x["market"] == m] for m in sorted({x["market"] for x in rows})}}
        by_def[d] = {"provisional": any(x["provisional"] for x in rows) or d == "net_after_costs",
                     "groups": {g: {"ai": _card([x["ai"] for x in xs], [x["y"] for x in xs]),
                                    "numeric": _card([x["num"] for x in xs], [x["y"] for x in xs])} for g, xs in groups.items()}}
    resolved = sum(1 for e in first if ((e.get("outcomes") or {}).get("definitions") or {}))
    counts.update(resolved=resolved, unresolved=len(first) - resolved)
    return {"schema": SCHEMA, "label": LABEL, "model": MODEL_ID, "mode": MODE, "own_definition": OWN_DEFINITION,
            "evaluated_at": now.isoformat(timespec="seconds"), "counts": counts, "definitions": by_def}


def read_live(folder: Path | None) -> dict[str, Any] | None:
    """The live figures file for the AI page; None when there is none (or it is not this schema)."""
    f = folder / LIVE_FILE if folder else None
    try:
        doc = json.loads(f.read_text(encoding="utf-8")) if f and f.is_file() else None
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and doc.get("schema") == SCHEMA else None


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def _p_hold_fn(base: str, adapter: str, batch: int) -> Callable[[list[dict[str, Any]]], dict[str, float]]:  # pragma: no cover - GPU
    from aiad.intelligence import round3_infer, round3_train
    model, tok = round3_infer.load(base, adapter)
    labels = round3_train.label_ids(tok)
    return lambda rows: round3_train.p_hold(model, tok, rows, labels, batch)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score")
    s.add_argument("--off-market", action="store_true")
    s.add_argument("--export", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--base", default=f"{MODELS_ROOT}/{ADAPTER['base']}")
    s.add_argument("--adapter", default=f"{MODELS_ROOT}/{ADAPTER['path']}")
    s.add_argument("--batch", type=int, default=4)
    m = sub.add_parser("metrics")
    m.add_argument("--export", type=Path, required=True)
    m.add_argument("--preds", type=Path, required=True)
    m.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    now = datetime.now(timezone.utc)
    if a.cmd == "score":
        if not a.off_market:
            print("the research scorer runs off-market only (say --off-market after checking shared.session)", file=sys.stderr)
            return 2
        done = {r["alert_id"] for r in _jsonl(a.out)}
        out = predictions(_jsonl(a.export), _p_hold_fn(a.base, a.adapter, a.batch), now, done)
        with a.out.open("a", encoding="utf-8") as f:
            f.write("".join(json.dumps(r, sort_keys=True) + "\n" for r in out))
        print(f"research predictions written: {sum('p_hold' in r for r in out)}, refused: {sum('refused' in r for r in out)}")
        return 0
    doc = metrics(_jsonl(a.export), _jsonl(a.preds), now)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    print(json.dumps(doc["counts"]))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
