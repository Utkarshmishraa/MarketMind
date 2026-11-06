"""T-1585: the one trial ledger. Every attempted variant of every tool counts towards the bar a result must clear
(the Deflated Sharpe Ratio's trial count, the PBO matrix and a yearly trial budget), because the more is tried, the
higher the bar (quant review 24 Oct 2026, local-data/plugin-reviews/quant-specialist-2026-10-24.md #5).

Two append-only parts, read together by ``all_trials``:

* the runtime ledger under the replay data root (``validation.yaml backtest_gate.trial_ledger``): certification
  attempts (``backtest.core.certify``, one row per attempted cell) and user strategy nights
  (``strategy_lab.user_replay``, scope USER);
* the committed study register ``backtest/research_trials.jsonl``: every non-baseline variant of every
  pre-registered replay study, per evidence layer, added with ``register`` when the study's report is committed
  (studies run offline in a throwaway container; they never write live data).

The yearly budget (``backtest_gate.trial_budget_per_family_year``) is a WARNING on the certification report, never a
gate. Pure Python on purpose: user strategies import this without the live idea pipeline (T-1244).

    python -m backtest.trial_ledger register --ticket T-1590 --module backtest.tools.payoff_shape_study \\
        --layers REAL_OPTION MODELLED --evaluated-at 2026-10-25 --config-version <12-hex> --family STAGED
    python -m backtest.trial_ledger budget          # trials per family and year against the budget
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
from collections import Counter
from pathlib import Path
from shared.data_dirs import BACKTEST_DATA_DIR   # T-2508: the data keeps its folder (core/replay_lab/data)

STUDY_REGISTER = Path(__file__).resolve().parent / "research_trials.jsonl"
STUDY_KEY = ("ticket", "study", "layer", "variant", "config_version")
# T-3123 (owner, 6 Nov 2026): tries of Test a setup count per setup in their own research file (backtest.setup_runs TRIES_FILE),
# not in the certification count of every family; a promoted setup carries its total. Rows of it already written stay on file
# and leave the count here.
OWN_COUNT_FAMILIES = ("ALERT_FILTER_EMA_ST",)


def append_jsonl(path: Path, rows: list[dict]) -> None:
    """Append rows as one sorted, compact JSON object per line (LF)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        for r in rows:
            handle.write(json.dumps(r, sort_keys=True, separators=(",", ":"), default=str) + "\n")


def read_rows(path: Path) -> list[dict]:
    """Every row, read only. A line that is not a JSON object still counts as a trial (it never lowers the count)."""
    if not path.is_file():
        return []
    out = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                try:
                    row = json.loads(line)
                except ValueError:
                    row = None
                out.append(row if isinstance(row, dict) else {})
    return out


def append_numbered(path: Path, row: dict) -> None:
    """Append one attempt with the next trial number (the count of rows already in the file + 1)."""
    append_jsonl(path, [{**row, "trial_number": len(read_rows(path)) + 1}])


def ledger_path(root: Path | None = None) -> Path:
    """The runtime ledger: ``root`` (default MIA_BACKTEST_DATA_DIR, else core/replay_lab/data) / its validation.yaml
    path."""
    from backtest.splits import load_validation
    if root is None:
        env = os.getenv("MIA_BACKTEST_DATA_DIR", "").strip()
        root = Path(env) if env else BACKTEST_DATA_DIR
    rel = (load_validation().get("backtest_gate") or {}).get("trial_ledger", "backtest/trials.jsonl")
    return Path(root) / rel


def all_trials(path: Path, register: Path = STUDY_REGISTER) -> list[dict]:
    """The runtime ledger's rows followed by the study register's: the one trial count (T-3123: without the setups, which
    count in their own file)."""
    return [r for r in read_rows(path) + read_rows(register) if r.get("family") not in OWN_COUNT_FAMILIES]


def study_rows(ticket: str, module: str, layers: list[str], evaluated_at: str, config_version: str,
               family: str) -> list[dict]:
    """One row per non-baseline variant (the first of the module's VARIANTS is the baseline, the live rule) per layer."""
    variants = list(getattr(importlib.import_module(module), "VARIANTS"))
    return study_rows_for(ticket, module, layers, evaluated_at, config_version, family, variants[1:])


def study_rows_for(ticket: str, module: str, layers: list[str], evaluated_at: str, config_version: str,
                   family: str, variants: list[str]) -> list[dict]:
    """One row per given variant per layer (T-2758: a pre-registered study names its trials in its own file)."""
    return [{"source": "STUDY", "scope": "RESEARCH", "ticket": ticket, "study": module, "family": family,
             "layer": layer, "variant": name, "evaluated_at": evaluated_at, "config_version": config_version,
             "status": "STUDY_VARIANT", "development": None}
            for layer in layers for name in variants]


def register(rows: list[dict], path: Path = STUDY_REGISTER) -> int:
    """Append the rows not registered yet (same ticket, study, layer, variant and config version); returns how many."""
    seen = {tuple(r.get(k) for k in STUDY_KEY) for r in read_rows(path)}
    new = []
    for r in rows:
        key = tuple(r.get(k) for k in STUDY_KEY)
        if key not in seen:
            seen.add(key)
            new.append(r)
    if new:
        append_jsonl(path, new)
    return len(new)


def budget(rows: list[dict], per_family_year: int | None) -> dict:
    """Trials per (family, year of evaluation) against the yearly budget; a warning only, never a gate."""
    if not per_family_year:
        return {"state": "UNAVAILABLE", "reason": "validation.yaml backtest_gate.trial_budget_per_family_year is not set"}
    counts = Counter((r.get("family") or "UNKNOWN", str(r.get("evaluated_at") or "")[:4] or "UNKNOWN") for r in rows)
    cells = [{"family": f, "year": y, "trials": n, "budget": int(per_family_year), "over": n > int(per_family_year)}
             for (f, y), n in sorted(counts.items())]
    return {"state": "OK", "budget_per_family_year": int(per_family_year), "total": len(rows),
            "over_budget": [c for c in cells if c["over"]], "families": cells, "note": "warning only: never a gate"}


def study_evidence(trials: list[dict], spent: list[dict], per_family_year: int | None) -> dict:
    """T-2872: the one attempted-trial count across every study and tool (``all_trials``: the runtime ledger and the
    study register), its yearly budget (``budget`` per family and year, plus each year's total against the budget of
    the families tried that year) and the holdouts already read (``holdout_once`` ledger rows). Warning only: never a
    gate. Pure."""
    per = budget(trials, per_family_year)
    years: dict[str, dict] = {}
    for cell in per.get("families") or []:
        year = years.setdefault(cell["year"], {"year": cell["year"], "trials": 0, "families": 0, "budget": 0,
                                               "over_budget_families": 0})
        year["trials"] += cell["trials"]
        year["families"] += 1
        year["budget"] += cell["budget"]
        year["over_budget_families"] += int(cell["over"])
    sources = Counter(str(r.get("source") or r.get("scope") or "UNKNOWN") for r in trials)
    return {"attempted_trials": len(trials), "by_source": dict(sorted(sources.items())), "budget": per,
            "years": [years[y] for y in sorted(years)],
            "holdouts_spent": len(spent), "holdouts": [{k: r.get(k) for k in ("spent_at", "prereg_file", "digest")}
                                                       | {"ticket": (r.get("detail") or {}).get("ticket")}
                                                       for r in spent],
            "basis": "every attempted variant of every study and certification attempt counts (T-1585); the yearly "
                     "budget is validation.yaml backtest_gate.trial_budget_per_family_year per family; a holdout is "
                     "read once (core/backtest/holdout_spent.jsonl)",
            "note": "warning only: never a gate"}


def study_evidence_now(root: Path | None = None) -> dict:
    """``study_evidence`` of the files now on disk, recomputed only when one of them changes (config_cache.memo_by_stat);
    a read failure is stated UNAVAILABLE with its reason."""
    try:
        from config_cache import memo_by_stat
        from backtest.core import holdout_once
        from backtest.splits import VALIDATION_PATH, load_validation
        runtime, spent = ledger_path(root), holdout_once.LEDGER
        files = [runtime, STUDY_REGISTER, spent, Path(VALIDATION_PATH)]
        return memo_by_stat(("t2872_study_evidence", *map(str, files)), files, lambda: study_evidence(
            all_trials(runtime, STUDY_REGISTER), holdout_once.ledger_rows(spent),
            (load_validation().get("backtest_gate") or {}).get("trial_budget_per_family_year")) | {"state": "OK"})
    except Exception as exc:  # noqa: BLE001 - display only: stated, never zero
        return {"state": "UNAVAILABLE", "reason": f"trial ledger unreadable ({type(exc).__name__})"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    reg = sub.add_parser("register")
    reg.add_argument("--ticket", required=True)
    reg.add_argument("--module", required=True)
    reg.add_argument("--layers", nargs="+", required=True)
    reg.add_argument("--evaluated-at", required=True)
    reg.add_argument("--config-version", required=True)
    reg.add_argument("--family", required=True)
    sub.add_parser("budget")
    args = parser.parse_args(argv)
    if args.cmd == "register":
        added = register(study_rows(args.ticket, args.module, args.layers, args.evaluated_at, args.config_version,
                                    args.family))
        print(f"{added} study trials registered in {STUDY_REGISTER}")
        return 0
    from backtest.splits import load_validation
    per = (load_validation().get("backtest_gate") or {}).get("trial_budget_per_family_year")
    print(json.dumps(budget(all_trials(ledger_path()), per), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
