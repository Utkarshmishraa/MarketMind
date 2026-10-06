#!/usr/bin/env python3
"""T-375 (audit N-009): mutation-score floor for the decision modules.

Runs the Agent N mutant catalogue (docs/audit/2026-10/tools/N/mutants.py: single-line, hand-written bugs in risk_gate,
risk, picks, early_exit, liquidity, risk_budget, option_guide, alert_budget, rules, outcomes, indicators, candles, pipeline,
reward_risk, router, insight signals) against the CURRENT tests and fails when the share of mutants the tests kill is below
a floor. A green test run says the tests pass; this says they can fail.

    python scripts/mutation_floor.py --set semantic --floor 0.5            # the 27 canaries (release-gate INFO stage)
    python scripts/mutation_floor.py --set all --floor 0.55 --workers 4    # the whole catalogue (about 20 min serial)
    python scripts/mutation_floor.py --ids G09,L07 --floor 1.0             # chosen mutants

Safety: the repository is never written. `mia/` is copied once per worker into a temp directory and each mutant is applied
to, and restored in, that private copy. Tests run there with the interpreter given by --python (default: this one).
No network, no Kite, no credentials. A mutant is KILLED when the selected tests fail or error, SURVIVED when they all pass.
A module whose unmutated tests are not green is reported BASELINE_RED and left out of the score (a mutant cannot be
judged against a red net); the run then exits 2 when that leaves nothing to score.

Exit codes: 0 score >= floor, 1 score < floor, 2 setup problem (no catalogue, nothing scorable).
The release gate runs this as an informational stage (it never fails the gate yet).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CATALOGUE = REPO / "docs" / "audit" / "2026-10" / "tools" / "N" / "mutants.py"

# The 27 semantic survivors of W2-N section 3.2 (a safety rule, sign, unit or data-handling rule broken silently).
SEMANTIC = ("IS1 IS2 IS3 IS4 PL1 PL2 PL3 K01 K03 I01 I03 I04 I06 I07 R16 R08 G09 L07 G10 G21 A05 B02 OG03 OG08 OG12 "
            "P06 E08").split()

# Tests added by T-375 that extend each module's own net (selected with -k so a survivor does not run all 600 cases).
EXTRA = {
    "risk_gate": [("orchestrator/tests/test_semantic_rules.py", "test_g09 or test_g10 or test_g21"), ("orchestrator/tests/test_invalid_inputs.py", "test_gate_")],
    "risk": [("orchestrator/tests/test_semantic_rules.py", "test_r16 or test_r08"), ("orchestrator/tests/test_invalid_inputs.py", "test_risk_ and not test_risk_budget_")],
    "picks": [("orchestrator/tests/test_semantic_rules.py", "test_p06"), ("orchestrator/tests/test_invalid_inputs.py", "test_picks_"),
              ("orchestrator/tests/test_temporal_invariance.py", "picks")],
    "early_exit": [("orchestrator/tests/test_semantic_rules.py", "test_e08"), ("orchestrator/tests/test_invalid_inputs.py", "test_early_exit_")],
    "liquidity": [("orchestrator/tests/test_semantic_rules.py", "test_l07"), ("orchestrator/tests/test_invalid_inputs.py", "test_liquidity_ or test_real_quote")],
    "risk_budget": [("orchestrator/tests/test_semantic_rules.py", "test_b02"), ("orchestrator/tests/test_invalid_inputs.py", "test_risk_budget_")],
    "option_guide": [("orchestrator/tests/test_semantic_rules.py", "test_og"), ("orchestrator/tests/test_invalid_inputs.py", "test_option_guide_")],
    "alert_budget": [("orchestrator/tests/test_semantic_rules.py", "test_a05"), ("orchestrator/tests/test_invalid_inputs.py", "test_alert_budget_")],
    "indicators": [("orchestrator/tests/test_semantic_rules.py", "test_i0")],
    "candles": [("orchestrator/tests/test_semantic_rules.py", "test_k0")],
    "rules": [("signal_engine/tests/test_invalid_inputs.py", "test_rules_")],
    "outcomes": [("signal_engine/tests/test_invalid_inputs.py", "test_outcomes_")],
}
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules", ".git", "*.sqlite3", "*.sqlite3-*", ".pytest_cache",
                                "athena", "data", "*.log")


def load_catalogue(path: Path):
    spec = importlib.util.spec_from_file_location("mutation_catalogue", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def selection(module: str, owner: dict, net: str) -> list[tuple[str, str | None]]:
    """[(test file relative to mia/, -k expression or None)] for one module."""
    chosen = [(f, None) for f in owner.get(module, [])]
    if net == "extended":
        chosen += EXTRA.get(module, [])
    return chosen


def pytest_args(chosen: list[tuple[str, str | None]]) -> list[list[str]]:
    """One pytest invocation per distinct -k expression (pytest has one -k per run)."""
    groups: dict[str | None, list[str]] = {}
    for name, expr in chosen:
        groups.setdefault(expr, []).append(name)
    return [[*files, *(["-k", expr] if expr else [])] for expr, files in groups.items()]


def run_pytest(python: str, workdir: Path, args: list[str], timeout: int) -> tuple[bool, str]:
    cmd = [python, "-m", "pytest", *args, "-x", "-q", "-p", "no:cacheprovider", "-W", "ignore", "--no-header"]
    try:
        proc = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    except subprocess.TimeoutExpired:
        return False, "timeout"
    ok = proc.returncode == 0
    return ok, (proc.stdout.strip().splitlines() or [""])[-1]


def apply(source: str, mutant: dict) -> str | None:
    old, new, idx = mutant["old"], mutant["new"], mutant.get("idx")
    count = source.count(old)
    if count == 0 or (idx is None and count != 1) or (idx is not None and idx >= count):
        return None
    if idx is None:
        return source.replace(old, new, 1)
    parts = source.split(old)
    return old.join(parts[: idx + 1]) + new + old.join(parts[idx + 1:])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mia", type=Path, default=REPO / "mia", help="the mia/ directory to test (default: this checkout)")
    ap.add_argument("--catalogue", type=Path, default=CATALOGUE)
    ap.add_argument("--set", choices=["semantic", "all"], default="semantic", dest="which")
    ap.add_argument("--ids", help="comma-separated mutant ids (overrides --set)")
    ap.add_argument("--net", choices=["owner", "extended"], default="extended",
                    help="owner = the module's own test files (Agent N stage 1); extended adds the T-375 tests")
    ap.add_argument("--floor", type=float, default=float(os.getenv("MUTATION_FLOOR", "0.5")),
                    help="minimum kill rate 0..1 (default 0.5 or $MUTATION_FLOOR)")
    ap.add_argument("--workers", type=int, default=int(os.getenv("MUTATION_WORKERS", "3")))
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--timeout", type=int, default=420, help="seconds per pytest run")
    ap.add_argument("--json", type=Path, help="write the per-mutant results here")
    args = ap.parse_args(argv)

    if not args.catalogue.is_file():
        print(f"mutation floor: catalogue not found: {args.catalogue}", file=sys.stderr)
        return 2
    if not (args.mia / "orchestrator").is_dir():
        print(f"mutation floor: {args.mia} is not a mia/ tree", file=sys.stderr)
        return 2
    cat = load_catalogue(args.catalogue)
    wanted = set(args.ids.split(",")) if args.ids else (set(SEMANTIC) if args.which == "semantic" else None)
    todo = [m for m in cat.MUTANTS if m["id"] != "SANITY" and (wanted is None or m["id"] in wanted)]
    if not todo:
        print("mutation floor: no mutants selected", file=sys.stderr)
        return 2

    root = Path(tempfile.mkdtemp(prefix="mutation-floor."))
    started = time.time()
    try:
        workdirs = []
        for i in range(max(1, args.workers)):
            copy = root / f"w{i}" / "mia"
            shutil.copytree(args.mia, copy, ignore=IGNORE)
            workdirs.append(copy)
        # one shared baseline per module (tests must be green unmutated before a survivor means anything)
        baseline: dict[str, tuple[bool, str]] = {}
        lock = threading.Lock()

        def baseline_for(module: str, workdir: Path) -> tuple[bool, str]:
            with lock:
                if module in baseline:
                    return baseline[module]
            state = (True, "")
            for group in pytest_args(selection(module, cat.OWNER, args.net)):
                ok, tail = run_pytest(args.python, workdir, group, args.timeout)
                if not ok:
                    state = (False, tail)
                    break
            with lock:
                baseline.setdefault(module, state)
                return baseline[module]

        def one(index: int, mutant: dict) -> dict:
            workdir = workdirs[index]
            result = {"id": mutant["id"], "module": mutant["module"], "desc": mutant["desc"]}
            ok, tail = baseline_for(mutant["module"], workdir)
            if not ok:
                return {**result, "result": "BASELINE_RED", "tail": tail}
            path = workdir / mutant["file"]
            original = path.read_text(encoding="utf-8")
            mutated = apply(original, mutant)
            if mutated is None:
                return {**result, "result": "BAD_PATTERN"}
            path.write_text(mutated, encoding="utf-8")
            try:
                survived = True
                tail = ""
                for group in pytest_args(selection(mutant["module"], cat.OWNER, args.net)):
                    green, tail = run_pytest(args.python, workdir, group, args.timeout)
                    if not green:
                        survived = False
                        break
            finally:
                path.write_text(original, encoding="utf-8")
            return {**result, "result": "SURVIVED" if survived else "KILLED", "tail": tail}

        buckets = [todo[i::len(workdirs)] for i in range(len(workdirs))]

        def work(i: int) -> list[dict]:
            return [one(i, m) for m in buckets[i]]

        with ThreadPoolExecutor(len(workdirs)) as pool:
            results = [r for part in pool.map(work, range(len(workdirs))) for r in part]
    finally:
        shutil.rmtree(root, ignore_errors=True)

    scored = [r for r in results if r["result"] in ("KILLED", "SURVIVED")]
    killed = [r for r in scored if r["result"] == "KILLED"]
    survivors = [r for r in scored if r["result"] == "SURVIVED"]
    skipped = [r for r in results if r["result"] not in ("KILLED", "SURVIVED")]
    if args.json:
        args.json.write_text(json.dumps(sorted(results, key=lambda r: r["id"]), indent=1), encoding="utf-8")
    if not scored:
        print(f"mutation floor: nothing scorable ({len(skipped)} skipped: "
              f"{sorted({r['result'] for r in skipped})}) in {time.time() - started:.0f}s", file=sys.stderr)
        return 2
    rate = len(killed) / len(scored)
    by_module: dict[str, list[int]] = {}
    for r in scored:
        cell = by_module.setdefault(r["module"], [0, 0])
        cell[1] += 1
        cell[0] += r["result"] == "KILLED"
    per = ", ".join(f"{m} {k}/{n}" for m, (k, n) in sorted(by_module.items()))
    verdict = "ABOVE" if rate >= args.floor else "BELOW"
    print(f"mutation floor: {len(killed)}/{len(scored)} killed = {rate:.0%} ({verdict} the {args.floor:.0%} floor; net={args.net}); "
          f"{per}; survivors: {' '.join(r['id'] for r in survivors) or 'none'}"
          + (f"; not scored: {' '.join(r['id'] + ':' + r['result'] for r in skipped)}" if skipped else "")
          + f"; {time.time() - started:.0f}s")
    return 0 if rate >= args.floor else 1


if __name__ == "__main__":
    sys.exit(main())
