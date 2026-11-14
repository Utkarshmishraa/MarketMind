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
SEARCHES = Path(__file__).resolve().parent / "research_searches.jsonl"
STUDY_KEY = ("ticket", "study", "layer", "variant", "config_version")
# T-3363: the unit of the one try count (``one_try_count``). A try is one combination a search scored and could have picked: one parameter
# set on one instrument group and one side, as the search defines its grid (setup_search: settings x symbol group x side x exit plan; a
# library rule: line x reading; a study variant: one variant per evidence layer; a Test-a-setup run: one settings set; the lane challenger:
# one grid candidate a night). A search row states its total in ``combinations_tried``; any other ``*_tried`` key is a part (a number, or a
# map of numbers per setup); the row counts the larger of its total and the sum of its parts, so a part is never dropped and a breakdown
# is never added twice.
TRY_UNIT = ("one try = one combination a search scored and could have picked: a parameter set on one instrument group and one side, as "
            "the search defines its grid (a search row's combinations_tried, or the sum of its other *_tried parts when larger); every "
            "search ever recorded counts, whatever rule it produced")
TOTAL_KEY = "combinations_tried"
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


def _tries_value(key: str, value) -> int:
    """A ``*_tried`` value as a count: a whole number, a map of them (per setup), or None (a part not run). Anything else is refused,
    so a new way of recording tries can never be silently counted as 0."""
    if value is None:
        return 0
    if isinstance(value, dict):
        return sum(_tries_value(key, v) for v in value.values())
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0 or int(value) != value:
        raise ValueError(f"{key}: {value!r} is not a count of tries")
    return int(value)


def search_tries(row: dict) -> int:
    """T-3363: one research_searches row's tries (TRY_UNIT): the larger of its stated total and the sum of its other ``*_tried`` parts."""
    parts = sum(_tries_value(k, v) for k, v in row.items() if k != TOTAL_KEY and "tried" in k)
    return max(_tries_value(TOTAL_KEY, row.get(TOTAL_KEY)), parts)


def ticket_tries(searches: list[dict], register: list[dict]) -> dict[str, int]:
    """T-3363: per ticket, the larger of its search rows' tries and its study-register rows (a study recorded in both counts once)."""
    searched: Counter = Counter()
    for r in searches:
        searched[str(r.get("ticket") or "UNKNOWN")] += search_tries(r)
    registered = Counter(str(r.get("ticket") or "UNKNOWN") for r in register)
    return {t: max(searched.get(t, 0), registered.get(t, 0)) for t in sorted(set(searched) | set(registered))}


def challenger_tries(folder: Path) -> int:
    """T-3363: the lane challenger's tries: every night's grid candidates (``<scorecard>/challengers/<session>.json`` ``candidates``)."""
    total = 0
    for path in sorted(Path(folder).glob("*.json")):
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        total += _tries_value("candidates", body.get("candidates") if isinstance(body, dict) else None)
    return total


# T-3496 (review 13 Nov 2026): every run of the options lane tuning loop (a manual backtest.research.tuning run or the
# nightly challenger) is one row of the runtime ledger with its candidates and the running total, and the holdout read
# it made (once per candidate set: backtest.research.tuning).
LANE_SOURCE = "LANE_TUNING"


def lane_rows(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r.get("source") == LANE_SOURCE]


def lane_tries(rows: list[dict]) -> int:
    """The lane tuning's running try count: every recorded run's candidates."""
    return sum(_tries_value("candidates", r.get("candidates")) for r in lane_rows(rows))


def record_lane_run(path: Path, row: dict) -> dict:
    """Append one lane tuning run (``candidates`` required) with ``lane_tries_total`` (this run included) and the next
    trial number; returns the row written. A ledger that cannot be written raises: the run is then not reported."""
    candidates = _tries_value("candidates", row.get("candidates"))
    rows = read_rows(path)
    out = {**row, "source": LANE_SOURCE, "scope": "RESEARCH", "candidates": candidates,
           "lane_tries_total": lane_tries(rows) + candidates, "trial_number": len(rows) + 1}
    append_jsonl(path, [out])
    return out


def default_sources() -> dict[str, Path | None]:
    """Where the runtime parts live on this machine: the setups' tries file (backtest.setup_runs, MIA_SETUP_TEST_RUNS_DIR) and the lane
    challenger's nights (MIA_SCORECARD_DIR/challengers); None when this machine has no such folder."""
    runs, scorecards = os.getenv("MIA_SETUP_TEST_RUNS_DIR", "").strip(), os.getenv("MIA_SCORECARD_DIR", "").strip()
    return {"setup_tries": Path(runs) / "tries.jsonl" if runs else None,
            "challengers": Path(scorecards) / "challengers" if scorecards else None}


def one_try_count(*, runtime: Path | None, searches: Path | None = None, register: Path | None = None,
                  setup_tries: Path | None = None, challengers: Path | None = None) -> dict:
    """T-3363: THE try count every multiple-testing bar reads (TRY_UNIT). Every search ever recorded, whatever rule it produced:
    research_searches.jsonl rows by their real tries (T-3121's 8.2 M included) or the study register's rows, per ticket the larger;
    the runtime ledger (certification attempts, user strategies, every nightly research-rule try); Test-a-setup tries; the lane
    challenger's candidates. A part this machine cannot see is listed in ``missing`` (the count is then a floor, said so)."""
    by_ticket = ticket_tries(read_rows(searches or SEARCHES), read_rows(register or STUDY_REGISTER))
    ledger = read_rows(runtime) if runtime is not None else []
    nights = challenger_tries(challengers) if challengers is not None and Path(challengers).is_dir() else 0
    # T-3496: a lane tuning row counts its candidates in the lane part (never also as one runtime try); the challenger's
    # night files and the ledger's lane rows describe the same runs, so the larger is the count, never their sum
    parts = {"studies": sum(by_ticket.values()), "runtime_ledger": len(ledger) - len(lane_rows(ledger)),
             "setup_tests": len(read_rows(setup_tries)) if setup_tries is not None else 0,
             "lane_challenger": max(nights, lane_tries(ledger))}
    missing = [k for k, p in (("runtime_ledger", runtime), ("setup_tests", setup_tries), ("lane_challenger", challengers)) if p is None]
    return {"total": sum(parts.values()), "parts": parts, "by_ticket": by_ticket, "missing": missing, "unit": TRY_UNIT}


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


def study_evidence(trials: list[dict], spent: list[dict], per_family_year: int | None, tries: dict | None = None) -> dict:
    """T-2872: the one attempted-trial count across every study and tool (``all_trials``: the runtime ledger and the
    study register), its yearly budget (``budget`` per family and year, plus each year's total against the budget of
    the families tried that year) and the holdouts already read (``holdout_once`` ledger rows). Warning only: never a
    gate. Pure."""
    from backtest.core import holdout_once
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
    # T-3363: with ``tries`` (one_try_count) the count shown is the one every bar reads; the budget stays per family and year of rows
    return {"attempted_trials": tries["total"] if tries else len(trials), "tries_unit": (tries or {}).get("unit"),
            "tries_parts": (tries or {}).get("parts"), "by_source": dict(sorted(sources.items())), "budget": per,
            "years": [years[y] for y in sorted(years)],
            "holdouts_spent": len(spent), "holdouts": [{k: r.get(k) for k in ("spent_at", "prereg_file", "digest", "window",
                                                                              "holdout_from", "reader", "read_on", "approval_ref")}
                                                       | {"ticket": (r.get("detail") or {}).get("ticket"),
                                                          "words": holdout_once.spent_words([r])}
                                                       for r in spent],
            "holdout_windows": holdout_once.summary(spent),   # T-3366: "holdout spent on <date> by <what>" per window
            "basis": "every attempted variant of every study and certification attempt counts (T-1585), every search by its "
                     "real number of combinations (T-3363, the count the research library's bar reads); the yearly "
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
        sources = default_sources()
        files = [runtime, STUDY_REGISTER, SEARCHES, spent, Path(VALIDATION_PATH), *[p for p in sources.values() if p is not None]]
        return memo_by_stat(("t2872_study_evidence", *map(str, files)), files, lambda: study_evidence(
            all_trials(runtime, STUDY_REGISTER), holdout_once.ledger_rows(spent),
            (load_validation().get("backtest_gate") or {}).get("trial_budget_per_family_year"),
            one_try_count(runtime=runtime, **sources)) | {"state": "OK"})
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
