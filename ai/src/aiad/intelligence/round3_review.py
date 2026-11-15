"""Round 3's outside-review figures (T-3655, outside review 16 Nov 2026), from the night's existing results only: nothing is
trained or re-read by a model. Standard library only.

Added to the experiment folder's ``final_report.json`` (each round's ``review``, the AI page's round cards show it):

- per setup and reader: the confusion matrix, balanced accuracy, hold and fail recall, the actual class rates, the
  constant-prevalence Brier (the test set's own hold share said every time: p x (1 - p)) and the Brier skill score
  (1 - Brier / that), rebuilt exactly from the scored tables (``fails every time`` is right on every fail, so its ``right``
  is the fail count; the recalls times the class counts are the matrix);
- Track B: the exact sample sizes and the dev panel's overlap taken out of the 620 manifest;
- the locked reads: n, class mix, balanced accuracy and the prevalence baseline per setup;
- Track C: raw alerts against unique opportunities (``DEDUP_MINUTES``), duplicates, per setup and per regime;
- where Track B's net-after-costs label comes from (the lessons' premium basis), in plain words.

    python -m aiad.intelligence.round3_review --exp <eval dir>/overnight_2026_11_15 --models <local-data/models>
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

# the live rule (core/ideas/alerts/second_opinion.py opportunity_ids, T-3656): alerts of one symbol, side and family this
# close in one session are one opportunity. Track C's rows carry no idea id, so only this half of the rule applies here.
DEDUP_MINUTES = 30
READER_NAMES = {"model": "tuned model"}
FAILS = "fails every time"


def _read(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def _rows(p: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def _r(v: float | None) -> float | None:
    return None if v is None else round(v, 4)


def reader_review(cell: dict[str, Any], holds: int) -> dict[str, Any]:
    """One reader's scored cell -> its confusion matrix, recalls, balanced accuracy, prevalence Brier and skill (the
    alert_research card's shape)."""
    n = int(cell["n"])
    fails = n - holds
    tp = round((cell.get("hold_recall") or 0) * holds)
    tn = round((cell.get("fail_recall") or 0) * fails)
    hold = tp / holds if holds else None
    fail = tn / fails if fails else None
    prev = holds / n
    prev_brier = prev * (1 - prev)
    brier = cell.get("brier")
    return {"n": n, "accuracy": _r((tp + tn) / n), "balanced_accuracy": _r((hold + fail) / 2) if hold is not None and fail is not None else None,
            "hold_recall": _r(hold), "fail_recall": _r(fail),
            "confusion": {"said_hold_held": tp, "said_hold_failed": fails - tn, "said_fail_held": holds - tp, "said_fail_failed": tn},
            "brier": brier, "prevalence": _r(prev), "prevalence_brier": _r(prev_brier),
            "skill": _r(1 - brier / prev_brier) if prev_brier and brier is not None else None}


def table_review(table: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Every setup of a scored table: its actual class rates and every reader's review. A setup without the
    'fails every time' reader has no class count and is left out."""
    out = {}
    for g, readers in table.items():
        f = readers.get(FAILS)
        if not f or not f.get("n"):
            continue
        n, fails = int(f["n"]), int(f["right"])
        holds = n - fails
        out[g] = {"n": n, "holds": holds, "fails": fails, "hold_share": _r(holds / n), "prevalence_brier": _r(holds / n * (1 - holds / n)),
                  "readers": {READER_NAMES.get(r, r): reader_review(c, holds) for r, c in readers.items() if c and c.get("n")}}
    return out


def track_b_samples(models: Path) -> dict[str, Any]:
    """Track B's exact sets and the dev panel's overlap with the 620 manifest, counted from the data files."""
    data = models / "round3-data-B2"
    ids = {s: {r["id"] for r in _rows(data / f"{s}.jsonl")} for s in ("train", "panel", "audit")}
    panel = _rows(models / "panel-r3" / "panel.jsonl")
    audit_ids = set((models / "panel-r3" / "audit_ids.txt").read_text(encoding="utf-8").split())
    from_audit = [r for r in panel if r["source"] == "audit"]
    manifest = len(audit_ids) + len(from_audit)
    locked = len(_rows(models / "round3-runs" / "locked-B" / "locked.jsonl"))
    touches_panel = sum(r["setup"] == "pullback20_touch" for r in panel)
    out = {"train": len(ids["train"]), "dev_panel": len(ids["panel"]), "practice_audit": len(ids["audit"]), "locked_2024": locked,
           "manifest_620": manifest, "panel_items_from_620_removed": len(from_audit), "audit_left": len(audit_ids),
           "touches_left_out_of_audit": len(audit_ids) - len(ids["audit"]), "touches_left_out_of_panel": touches_panel,
           "shared_ids": {"panel_and_audit": len(ids["panel"] & ids["audit"]), "train_and_audit": len(ids["train"] & ids["audit"]),
                          "train_and_panel": len(ids["train"] & ids["panel"])}}
    out["words"] = (f"Track B: {out['train']:,} lessons to learn from, a dev panel of {out['dev_panel']}, a practice audit of "
                    f"{out['practice_audit']} and a locked 2024 read of {locked}. The audit is the {manifest}-item manifest less "
                    f"the {len(from_audit)} items the dev panel drew from it ({len(audit_ids)} left) and less its "
                    f"{out['touches_left_out_of_audit']} 20 EMA touches; the panel is 200 less its {touches_panel} touches. "
                    f"Shared items: panel and audit {out['shared_ids']['panel_and_audit']}, training and audit "
                    f"{out['shared_ids']['train_and_audit']}.")
    return out


def label_source(models: Path) -> dict[str, Any]:
    """Where Track B's net-after-costs label comes from: the lessons' premium and fill basis, counted."""
    lessons = _rows(models / "setup-lessons-r2" / "lessons.jsonl")
    premium = Counter(str((r.get("entry") or {}).get("premium_basis")) for r in lessons)
    fill = Counter(str((r.get("entry") or {}).get("fill_basis")) for r in lessons)
    modelled = premium.get("MODELLED", 0)
    every = bool(lessons) and modelled == len(lessons)
    words = (f"Track B's label (the trade ended above costs) is the backtest's net rupees after costs. {modelled:,} of "
             f"{len(lessons):,} lessons price the option with a MODELLED premium (Black-Scholes on the underlying's bars), "
             f"not a real fill, so the label {'inherits' if every else 'partly inherits'} the modelled option P&L; any "
             "overstatement in it is in the labels too.")
    return {"lessons": len(lessons), "premium_basis": dict(premium), "fill_basis": dict(fill), "all_modelled": every, "words": words}


def _facts(row: dict[str, Any]) -> dict[str, Any]:
    text = row["messages"][0]["content"]
    return json.loads(text.split("numeric facts):\n", 1)[1].split("\n\nRules:", 1)[0])


def opportunities(rows: list[dict[str, Any]]) -> list[bool]:
    """A duplicate flag per row (input order): an alert of the same session, symbol, side and family within DEDUP_MINUTES of
    an opportunity's first alert is that opportunity."""
    keyed = []
    for i, r in enumerate(rows):
        f = _facts(r)
        s, clock = f.get("setup") or {}, f.get("clock") or {}
        hhmm = str(clock.get("alert_ist") or "00:00")
        keyed.append((r["date"], hhmm, i, (r["date"], s.get("symbol"), s.get("side"), s.get("family"))))
    dup = [False] * len(rows)
    first: dict[tuple, datetime] = {}
    for day, hhmm, i, key in sorted(keyed):
        at = datetime.fromisoformat(f"{day}T{hhmm}")
        held = first.get(key)
        if held and (at - held).total_seconds() <= DEDUP_MINUTES * 60:
            dup[i] = True
        else:
            first[key] = at
    return dup


def track_c_counts(rows: list[dict[str, Any]], regimes: dict[str, str] | None = None) -> dict[str, Any]:
    """Raw alerts, unique opportunities and duplicates (and, looser, the repeats of one symbol and side in a session, any
    family or time), overall and per setup (with the target-first share of the unique ones) and per regime (``regimes``: session -> regime; none recorded = one 'not recorded' group)."""
    dup = opportunities(rows)
    day_key = [(r["date"], (_facts(r).get("setup") or {}).get("symbol"), (_facts(r).get("setup") or {}).get("side")) for r in rows]

    def block(idx: list[int]) -> dict[str, Any]:
        uniq = [i for i in idx if not dup[i]]
        hits = sum(bool(rows[i]["positive"]) for i in uniq)
        return {"raw_alerts": len(idx), "unique_opportunities": len(uniq), "duplicates": len(idx) - len(uniq),
                "same_symbol_side_day": len(idx) - len({day_key[i] for i in idx}),
                "target_first_share": _r(hits / len(uniq)) if uniq else None}
    every = list(range(len(rows)))
    setups = sorted({r["setup"] for r in rows})
    reg = {i: (regimes or {}).get(rows[i]["date"], "not recorded") for i in every}
    return {**block(every), "per_setup": {s: block([i for i in every if rows[i]["setup"] == s]) for s in setups},
            "per_regime": {g: block([i for i in every if reg[i] == g]) for g in sorted(set(reg.values()))}}


def track_c(models: Path) -> dict[str, Any]:
    data = models / "round3-data-C"
    sets = {"train": _rows(data / "train.jsonl"), "practice": _rows(data / "panel.jsonl"),
            "locked": _rows(models / "round3-runs" / "locked-C" / "locked.jsonl")}
    out = {k: track_c_counts(v) for k, v in sets.items() if v}
    parts = [f"{k} {v['raw_alerts']} raw alerts = {v['unique_opportunities']} unique opportunities + {v['duplicates']} duplicates "
             f"({v['same_symbol_side_day']} repeat a symbol and side the same day)" for k, v in out.items()]
    out["rule"] = f"one opportunity = alerts of one session, symbol, side and family within {DEDUP_MINUTES} minutes of its first"
    out["regime_words"] = ("No regime fact is in Track C's rows (all 3 weeks are one rising market), so every alert is in one "
                           "'not recorded' regime group; a per-regime split needs more sessions")
    out["words"] = "Track C (research only): " + "; ".join(parts) + "."
    return out


def locked_review(locked: dict[str, Any]) -> dict[str, Any]:
    """Each locked read: n, class mix, balanced accuracy and the prevalence baseline, overall and per setup."""
    out = {}
    for name, doc in locked.items():
        if not isinstance(doc, dict) or "table" not in doc:
            continue
        t = table_review(doc["table"])
        o = t.get("overall") or {}
        tuned, num = (o.get("readers") or {}).get("tuned model") or {}, (o.get("readers") or {}).get("numeric reader") or {}
        out[name] = {"name": doc.get("name"), "rows": doc.get("rows"), "setups": t,
                     "words": (f"{doc.get('name')}: {o.get('n')} items, {o.get('holds')} held and {o.get('fails')} failed "
                               f"({round(100 * (o.get('hold_share') or 0))} % held). Balanced accuracy: tuned "
                               f"{tuned.get('balanced_accuracy')}, numeric {num.get('balanced_accuracy')}. Brier: tuned "
                               f"{tuned.get('brier')}, numeric {num.get('brier')}, the test set's own hold share every time "
                               f"{o.get('prevalence_brier')}")}
    return out


def build(exp: Path, models: Path) -> dict[str, Any]:
    """Adds each round's ``review`` to final_report.json (rewritten in place; every other key kept)."""
    final_p = exp / "final_report.json"
    final = _read(final_p)
    locked = _read(exp / "locked_test.json") if (exp / "locked_test.json").exists() else {}
    for r in final.get("rounds", []):
        review: dict[str, Any] = {"label": "outside review figures (T-3655), from the existing results only",
                                  "setups": table_review(r["scorecard"])}
        if r.get("track") == "classifier":
            review.update(samples=track_b_samples(models), label_source=label_source(models), locked=locked_review(locked),
                          track_c=track_c(models))
        r["review"] = review
    final["review_added"] = "T-3655: each round's review block"
    final_p.write_text(json.dumps(final, indent=1, default=str), encoding="utf-8")
    md = exp / "final_report.md"
    if md.exists():
        text = md.read_text(encoding="utf-8").split("\n## Outside review figures")[0].rstrip("\n")
        md.write_text(text + "\n\n" + review_md(final) + "\n", encoding="utf-8")
    return {"rounds": [r["id"] for r in final.get("rounds", [])]}


def review_md(final: dict[str, Any]) -> str:
    lines = ["## Outside review figures (T-3655)", ""]
    for r in final.get("rounds", []):
        rv = r.get("review") or {}
        o = (rv.get("setups") or {}).get("overall")
        if not o:
            continue
        lines.append(f"- {r['title']}: {o['n']} items, {o['holds']} held, {o['fails']} failed; prevalence Brier {o['prevalence_brier']}")
        for name, c in o["readers"].items():
            m = c["confusion"]
            lines.append(f"  - {name}: balanced {c['balanced_accuracy']}, hold recall {c['hold_recall']}, fail recall {c['fail_recall']}, "
                         f"Brier {c['brier']}, skill {c['skill']}; said hold {m['said_hold_held']} held / {m['said_hold_failed']} failed, "
                         f"said fail {m['said_fail_held']} held / {m['said_fail_failed']} failed")
        for k in ("samples", "label_source", "track_c"):
            if rv.get(k):
                lines.append(f"- {rv[k]['words']}")
        lines += [f"- {v['words']}" for v in (rv.get("locked") or {}).values()]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--exp", type=Path, required=True)
    p.add_argument("--models", type=Path, required=True)
    a = p.parse_args(argv)
    print(json.dumps(build(a.exp, a.models), indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
